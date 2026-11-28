"""Typed-row mapping for OpenF1 responses."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from openf1.normalize import TABLES, rows_for_endpoint
from openf1.supabase_store import SupabaseStore


class NormalizeTests(unittest.TestCase):
    def test_every_endpoint_has_a_table(self) -> None:
        self.assertEqual(len(TABLES), 18)

    def test_driver_row_uses_separate_columns(self) -> None:
        mapped = rows_for_endpoint(
            "drivers",
            [
                {
                    "session_key": 9158,
                    "meeting_key": 1219,
                    "driver_number": 1,
                    "first_name": "Max",
                    "last_name": "Verstappen",
                    "full_name": "Max VERSTAPPEN",
                    "name_acronym": "VER",
                    "broadcast_name": "M VERSTAPPEN",
                    "team_name": "Red Bull Racing",
                    "team_colour": "3671C6",
                    "headshot_url": "https://example.test/max.png",
                    "unexpected": "ignored",
                }
            ],
        )
        self.assertIsNotNone(mapped)
        spec, rows = mapped
        self.assertEqual(spec.table, "openf1_drivers")
        self.assertEqual(spec.on_conflict, "session_key,driver_number")
        self.assertEqual(rows[0]["first_name"], "Max")
        self.assertEqual(rows[0]["team_name"], "Red Bull Racing")
        self.assertEqual(rows[0]["driver_number"], 1)
        self.assertIsNone(rows[0]["country_code"])
        self.assertNotIn("unexpected", rows[0])

    def test_duplicate_conflict_keys_keep_the_last_row(self) -> None:
        _, rows = rows_for_endpoint(
            "meetings",
            [
                {"meeting_key": 10, "meeting_name": "First", "year": 2023},
                {"meeting_key": 10, "meeting_name": "Second", "year": 2024},
            ],
        )
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["meeting_name"], "Second")
        self.assertEqual(rows[0]["year"], 2024)

    def test_row_without_a_conflict_key_is_skipped(self) -> None:
        _, rows = rows_for_endpoint("sessions", [{"meeting_key": 1, "session_name": "Race"}])
        self.assertEqual(rows, [])

    def test_interval_gaps_stay_text(self) -> None:
        _, rows = rows_for_endpoint(
            "intervals",
            [
                {
                    "session_key": 1,
                    "driver_number": 44,
                    "date": "2023-09-17T13:31:02.395000+00:00",
                    "interval": "+1 LAP",
                    "gap_to_leader": 41.019,
                }
            ],
        )
        self.assertEqual(rows[0]["interval"], "+1 LAP")
        self.assertEqual(rows[0]["gap_to_leader"], "41.019")

    def test_qualifying_result_keeps_arrays(self) -> None:
        _, rows = rows_for_endpoint(
            "session_result",
            [
                {
                    "session_key": 2,
                    "driver_number": 1,
                    "duration": [90.1, 89.4, None],
                    "gap_to_leader": [0, 0.12, 0.4],
                    "dnf": False,
                }
            ],
        )
        self.assertEqual(rows[0]["duration"], [90.1, 89.4, None])
        self.assertEqual(rows[0]["gap_to_leader"], [0, 0.12, 0.4])
        self.assertIs(rows[0]["dnf"], False)

    def test_retired_position_code_does_not_drop_the_row(self) -> None:
        _, rows = rows_for_endpoint(
            "session_result",
            [
                {
                    "session_key": 2,
                    "driver_number": 44,
                    "position": "RT",
                    "dnf": True,
                }
            ],
        )
        self.assertEqual(len(rows), 1)
        self.assertIsNone(rows[0]["position"])
        self.assertIs(rows[0]["dnf"], True)

    def test_lap_segments_are_integers(self) -> None:
        _, rows = rows_for_endpoint(
            "laps",
            [
                {
                    "session_key": 9,
                    "driver_number": 63,
                    "lap_number": 8,
                    "segments_sector_1": [2049, 2051],
                    "is_pit_out_lap": False,
                }
            ],
        )
        self.assertEqual(rows[0]["segments_sector_1"], [2049, 2051])
        self.assertIsNone(rows[0]["segments_sector_2"])

    def test_race_control_blank_message_can_conflict(self) -> None:
        _, rows = rows_for_endpoint(
            "race_control",
            [
                {
                    "session_key": 3,
                    "date": "2023-06-04T14:21:01+00:00",
                    "category": None,
                    "message": None,
                    "flag": "GREEN",
                }
            ],
        )
        self.assertEqual(rows[0]["category"], "")
        self.assertEqual(rows[0]["message"], "")
        self.assertEqual(rows[0]["flag"], "GREEN")

    def test_unknown_endpoint_is_ignored(self) -> None:
        self.assertIsNone(rows_for_endpoint("not_an_endpoint", [{"a": 1}]))


class _Query:
    def __init__(self, log: list, table: str) -> None:
        self._log = log
        self._table = table

    def upsert(self, payload, **kwargs):
        self._log.append((self._table, payload, kwargs))
        return self

    def execute(self):
        return self


class _Client:
    def __init__(self) -> None:
        self.calls: list = []

    def table(self, name: str) -> _Query:
        return _Query(self.calls, name)


class StoreNormalizeTests(unittest.TestCase):
    def test_typed_rows_are_written_before_the_cache(self) -> None:
        client = _Client()
        SupabaseStore(client).save_response(
            endpoint="drivers",
            request_url="https://api.openf1.org/v1/drivers?session_key=1",
            params={"session_key": 1},
            params_fingerprint="abc",
            http_status=200,
            body=[{"session_key": 1, "driver_number": 1, "team_name": "Red Bull Racing"}],
        )
        self.assertEqual(client.calls[0][0], "openf1_drivers")
        self.assertEqual(client.calls[0][1][0]["team_name"], "Red Bull Racing")
        self.assertEqual(client.calls[0][2]["on_conflict"], "session_key,driver_number")
        self.assertEqual(client.calls[1][0], "openf1_api_responses")

    def test_empty_body_does_not_touch_a_typed_table(self) -> None:
        client = _Client()
        written = SupabaseStore(client).upsert_normalized("laps", [])
        self.assertEqual(written, 0)
        self.assertEqual(client.calls, [])


if __name__ == "__main__":
    unittest.main()
