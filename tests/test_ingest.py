"""Unit tests for rate limiting, fingerprints, job planning, and the HTTP cache."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

import httpx
from tenacity import wait_none

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from openf1.client import OpenF1Client, PermanentRequestError
from openf1.endpoints import SESSION_ENDPOINTS
from openf1.fingerprint import fingerprint
from openf1.planner import (
    IngestConfig,
    catalog_job_specs,
    session_job_specs,
    telemetry_job_specs,
)
from openf1.rate_limit import DualWindowRateLimiter


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


class MemoryStore:
    def __init__(self) -> None:
        self.rows: dict[str, list] = {}

    def get_cached_body(self, params_fingerprint: str):
        if params_fingerprint not in self.rows:
            return None
        return self.rows[params_fingerprint]

    def save_response(self, **kwargs) -> None:
        self.rows[kwargs["params_fingerprint"]] = kwargs["body"]


class RateLimitTests(unittest.TestCase):
    def _limiter(self, per_second: int, per_minute: int) -> tuple[DualWindowRateLimiter, FakeClock]:
        clock = FakeClock()
        limiter = DualWindowRateLimiter(
            per_second=per_second,
            per_minute=per_minute,
            clock=clock.monotonic,
            sleep=clock.sleep,
        )
        return limiter, clock

    def test_second_window_spaces_the_fourth_call(self) -> None:
        limiter, clock = self._limiter(3, 30)
        for _ in range(3):
            limiter.wait()
        self.assertEqual(clock.now, 0.0)
        limiter.wait()
        self.assertEqual(clock.now, 1.0)
        self.assertLessEqual(limiter.snapshot()["last_second"], 3)

    def test_minute_window_blocks_the_31st_call(self) -> None:
        limiter, clock = self._limiter(1000, 30)
        for _ in range(30):
            limiter.wait()
        self.assertEqual(clock.now, 0.0)
        limiter.wait()
        self.assertEqual(clock.now, 60.0)
        snapshot = limiter.snapshot()
        self.assertLessEqual(snapshot["last_minute"], 30)
        self.assertEqual(snapshot["total_acquired"], 31)

    def test_combined_windows_never_exceed_either_cap(self) -> None:
        limiter, clock = self._limiter(3, 30)
        for _ in range(30):
            limiter.wait()
            snapshot = limiter.snapshot()
            self.assertLessEqual(snapshot["last_second"], 3)
            self.assertLessEqual(snapshot["last_minute"], 30)
        self.assertEqual(clock.now, 9.0)
        limiter.wait()
        self.assertEqual(clock.now, 60.0)
        snapshot = limiter.snapshot()
        self.assertLessEqual(snapshot["last_second"], 3)
        self.assertLessEqual(snapshot["last_minute"], 30)
        self.assertEqual(snapshot["total_acquired"], 31)


class FingerprintTests(unittest.TestCase):
    def test_key_order_and_integer_floats_are_stable(self) -> None:
        left = fingerprint("laps", {"driver_number": 63, "session_key": 9161})
        right = fingerprint("laps", {"session_key": 9161.0, "driver_number": 63})
        self.assertEqual(left, right)
        self.assertNotEqual(left, fingerprint("pit", {"session_key": 9161, "driver_number": 63}))


class PlannerTests(unittest.TestCase):
    def test_catalog_jobs_cover_each_year(self) -> None:
        specs = catalog_job_specs([2023, 2024])
        self.assertEqual(
            sorted((spec.endpoint, spec.params["year"]) for spec in specs),
            [("meetings", 2023), ("meetings", 2024), ("sessions", 2023), ("sessions", 2024)],
        )
        self.assertLess(
            next(spec.priority for spec in specs if spec.endpoint == "meetings"),
            next(spec.priority for spec in specs if spec.endpoint == "sessions"),
        )

    def test_session_jobs_include_every_session_endpoint(self) -> None:
        specs = session_job_specs([{"session_key": 10}, {"session_key": "11"}, "skip"])
        self.assertEqual(len(specs), 2 * len(SESSION_ENDPOINTS))
        drivers = [spec for spec in specs if spec.endpoint == "drivers"]
        laps = [spec for spec in specs if spec.endpoint == "laps"]
        self.assertLess(drivers[0].priority, laps[0].priority)

    def test_telemetry_windows_cover_the_session_without_overlap(self) -> None:
        session = {
            "session_key": 9,
            "date_start": "2023-07-29T15:05:00+00:00",
            "date_end": "2023-07-29T15:16:00+00:00",
            "is_cancelled": False,
        }
        drivers = [{"driver_number": 1}, {"driver_number": 1}, {"driver_number": 44}]
        specs = telemetry_job_specs(session, drivers, 5)
        self.assertEqual(len(specs), 12)
        car = [spec for spec in specs if spec.endpoint == "car_data" and spec.params["driver_number"] == 1]
        self.assertEqual(len(car), 3)
        self.assertEqual(car[0].params["date<"], car[1].params["date>="])
        self.assertEqual(car[1].params["date<"], car[2].params["date>="])
        self.assertTrue(car[-1].params["date<"].startswith("2023-07-29T15:16:00"))
        self.assertGreater(car[0].priority, 40)

    def test_cancelled_session_skips_telemetry(self) -> None:
        session = {
            "session_key": 9,
            "date_start": "2023-07-29T15:05:00+00:00",
            "date_end": "2023-07-29T15:16:00+00:00",
            "is_cancelled": True,
        }
        self.assertEqual(telemetry_job_specs(session, [{"driver_number": 1}], 5), [])

    def test_tier_dependencies(self) -> None:
        with self.assertRaises(ValueError):
            IngestConfig(years=[2023], tiers=["telemetry"])
        with self.assertRaises(ValueError):
            IngestConfig(years=[2023], tiers=["session"])
        config = IngestConfig(years=[2023, 2024, 2025, 2026], tiers=["catalog", "session"])
        self.assertEqual(config.per_second, 3)
        self.assertEqual(config.per_minute, 30)


class ClientTests(unittest.TestCase):
    def test_second_fetch_uses_the_cache_and_skips_http(self) -> None:
        calls = {"n": 0}

        def handler(request: httpx.Request) -> httpx.Response:
            calls["n"] += 1
            return httpx.Response(200, json=[{"meeting_key": 1}])

        store = MemoryStore()
        limiter = DualWindowRateLimiter(3, 30)
        client = OpenF1Client(
            store,
            limiter,
            http=httpx.Client(transport=httpx.MockTransport(handler)),
        )
        try:
            first = client.fetch("meetings", {"year": 2023})
            second = client.fetch("meetings", {"year": 2023})
        finally:
            client.close()
        self.assertEqual(first, [{"meeting_key": 1}])
        self.assertEqual(second, first)
        self.assertEqual(calls["n"], 1)
        self.assertEqual(limiter.snapshot()["total_acquired"], 1)

    def test_empty_list_is_a_cache_hit(self) -> None:
        calls = {"n": 0}

        def handler(request: httpx.Request) -> httpx.Response:
            calls["n"] += 1
            return httpx.Response(200, json=[])

        client = OpenF1Client(
            MemoryStore(),
            DualWindowRateLimiter(3, 30),
            http=httpx.Client(transport=httpx.MockTransport(handler)),
        )
        try:
            self.assertEqual(client.fetch("intervals", {"session_key": 1}), [])
            self.assertEqual(client.fetch("intervals", {"session_key": 1}), [])
        finally:
            client.close()
        self.assertEqual(calls["n"], 1)

    def test_404_is_cached_as_an_empty_success(self) -> None:
        calls = {"n": 0}
        saved: dict = {}

        def handler(request: httpx.Request) -> httpx.Response:
            calls["n"] += 1
            return httpx.Response(404, text="not found")

        store = MemoryStore()
        original_save = store.save_response

        def save_response(**kwargs):
            saved.update(kwargs)
            original_save(**kwargs)

        store.save_response = save_response
        client = OpenF1Client(
            store,
            DualWindowRateLimiter(3, 30),
            http=httpx.Client(transport=httpx.MockTransport(handler)),
            retry_attempts=4,
            retry_wait=wait_none(),
        )
        try:
            self.assertEqual(client.fetch("intervals", {"session_key": 9}), [])
            self.assertEqual(client.fetch("intervals", {"session_key": 9}), [])
        finally:
            client.close()
        self.assertEqual(calls["n"], 1)
        self.assertEqual(saved["http_status"], 404)
        self.assertEqual(saved["body"], [])

    def test_retries_500_then_stores_success(self) -> None:
        calls = {"n": 0}

        def handler(request: httpx.Request) -> httpx.Response:
            calls["n"] += 1
            if calls["n"] == 1:
                return httpx.Response(500, text="unavailable")
            return httpx.Response(200, json=[{"driver_number": 1}])

        client = OpenF1Client(
            MemoryStore(),
            DualWindowRateLimiter(3, 30),
            http=httpx.Client(transport=httpx.MockTransport(handler)),
            retry_attempts=3,
            retry_wait=wait_none(),
        )
        try:
            body = client.fetch("drivers", {"session_key": 10})
        finally:
            client.close()
        self.assertEqual(body, [{"driver_number": 1}])
        self.assertEqual(calls["n"], 2)

    def test_client_error_is_permanent(self) -> None:
        calls = {"n": 0}

        def handler(request: httpx.Request) -> httpx.Response:
            calls["n"] += 1
            return httpx.Response(400, json={"detail": "bad filter"})

        client = OpenF1Client(
            MemoryStore(),
            DualWindowRateLimiter(3, 30),
            http=httpx.Client(transport=httpx.MockTransport(handler)),
            retry_attempts=4,
            retry_wait=wait_none(),
        )
        try:
            with self.assertRaises(PermanentRequestError):
                client.fetch("laps", {"session_key": 10})
        finally:
            client.close()
        self.assertEqual(calls["n"], 1)

    def test_telemetry_url_keeps_comparison_operators(self) -> None:
        seen: list[bytes] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen.append(request.url.raw_path)
            return httpx.Response(200, json=[])

        client = OpenF1Client(
            MemoryStore(),
            DualWindowRateLimiter(3, 30),
            http=httpx.Client(transport=httpx.MockTransport(handler)),
        )
        try:
            url = client._build_url(
                "car_data",
                {
                    "session_key": 9161,
                    "driver_number": 81,
                    "date>=": "2023-09-16T13:03:35+00:00",
                    "date<": "2023-09-16T13:08:35+00:00",
                },
            )
            client.fetch(
                "car_data",
                {
                    "session_key": 9161,
                    "driver_number": 81,
                    "date>=": "2023-09-16T13:03:35+00:00",
                    "date<": "2023-09-16T13:08:35+00:00",
                },
            )
        finally:
            client.close()
        self.assertIn("date>=2023-09-16T13:03:35+00:00", url)
        self.assertIn("date<2023-09-16T13:08:35+00:00", url)
        self.assertNotIn("date>==", url)
        self.assertNotIn("date<=", url)
        wire = seen[0].decode()
        self.assertIn("date%3E=", wire)
        self.assertNotIn("date%3E==", wire)
        self.assertIn("date%3C2023-09-16", wire)
        self.assertNotIn("date%3C=", wire)
        self.assertIn("session_key=9161", wire)


if __name__ == "__main__":
    unittest.main()
