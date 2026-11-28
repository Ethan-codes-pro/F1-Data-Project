"""Expand a historical backfill into idempotent ingest jobs.

Tiers
-----
catalog
    ``meetings`` and ``sessions`` for each configured year. A few dozen HTTP calls.
session
    One call per session for drivers, laps, results, pits, weather, and the other
    session-scoped endpoints. Roughly a few thousand calls for 2023 onward
    (a few hours at 30 requests/minute).
telemetry
    ``car_data`` and ``location`` split into time windows per driver. This is
    orders of magnitude larger and can run for days. Enable it only after the
    catalog and session tiers have cached sessions and drivers.

Empty API responses are stored and the job is marked completed, so race-only
endpoints are not requested again.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from openf1.endpoints import (
    SESSION_ENDPOINTS,
    TELEMETRY_ENDPOINTS,
    priority_for,
)
from openf1.fingerprint import canonicalize_params, fingerprint
from openf1.supabase_store import SupabaseStore

logger = logging.getLogger(__name__)

_ALLOWED_TIERS = ("catalog", "session", "telemetry")


@dataclass
class IngestConfig:
    years: list[int]
    tiers: list[str]
    telemetry_window_minutes: int = 5
    base_url: str = "https://api.openf1.org/v1"
    max_attempts: int = 5
    per_second: int = 3
    per_minute: int = 30

    def __post_init__(self) -> None:
        unknown = set(self.tiers) - set(_ALLOWED_TIERS)
        if unknown:
            raise ValueError(f"Unknown tiers: {sorted(unknown)}. Use {list(_ALLOWED_TIERS)}")
        if "session" in self.tiers and "catalog" not in self.tiers:
            raise ValueError("The session tier requires the catalog tier")
        if "telemetry" in self.tiers and "session" not in self.tiers:
            raise ValueError("The telemetry tier requires the session tier")
        if self.telemetry_window_minutes <= 0:
            raise ValueError("telemetry_window_minutes must be positive")
        if not self.years:
            raise ValueError("years must include at least one season")
        if self.per_second < 1 or self.per_minute < 1:
            raise ValueError("Rate limits must be at least 1")
        if self.max_attempts < 1:
            raise ValueError("max_attempts must be at least 1")


@dataclass
class SeedResult:
    catalog_jobs: int
    session_jobs: int
    telemetry_jobs: int


@dataclass(frozen=True)
class JobSpec:
    endpoint: str
    params: dict[str, Any]
    priority: int

    def row(self) -> dict[str, Any]:
        canonical = canonicalize_params(self.params)
        return {
            "endpoint": self.endpoint,
            "params": canonical,
            "params_fingerprint": fingerprint(self.endpoint, canonical),
            "priority": self.priority,
            "status": "pending",
        }


def catalog_job_specs(years: list[int]) -> list[JobSpec]:
    specs: list[JobSpec] = []
    for year in years:
        for endpoint in ("meetings", "sessions"):
            specs.append(
                JobSpec(
                    endpoint=endpoint,
                    params={"year": int(year)},
                    priority=priority_for(endpoint),
                )
            )
    return specs


def session_job_specs(sessions: list[dict[str, Any]]) -> list[JobSpec]:
    specs: list[JobSpec] = []
    for session in sessions:
        if not isinstance(session, dict):
            continue
        session_key = session.get("session_key")
        if session_key is None:
            continue
        params = {"session_key": int(session_key)}
        for endpoint in SESSION_ENDPOINTS:
            specs.append(
                JobSpec(
                    endpoint=endpoint,
                    params=dict(params),
                    priority=priority_for(endpoint),
                )
            )
    return specs


def telemetry_job_specs(
    session: dict[str, Any],
    drivers: list[dict[str, Any]],
    window_minutes: int,
) -> list[JobSpec]:
    if session.get("is_cancelled"):
        return []
    start_raw = session.get("date_start")
    end_raw = session.get("date_end")
    if not start_raw or not end_raw:
        return []
    start = _parse_ts(str(start_raw))
    end = _parse_ts(str(end_raw))
    if end <= start:
        return []

    driver_numbers: list[int] = []
    seen: set[int] = set()
    for driver in drivers:
        if not isinstance(driver, dict):
            continue
        number = driver.get("driver_number")
        if number is None:
            continue
        number = int(number)
        if number in seen:
            continue
        seen.add(number)
        driver_numbers.append(number)
    if not driver_numbers:
        return []

    specs: list[JobSpec] = []
    for window_start, window_end in _iter_windows(start, end, window_minutes):
        for driver_number in driver_numbers:
            params = {
                "session_key": int(session["session_key"]),
                "driver_number": driver_number,
                "date>=": _format_ts(window_start),
                "date<": _format_ts(window_end),
            }
            for endpoint in TELEMETRY_ENDPOINTS:
                specs.append(
                    JobSpec(
                        endpoint=endpoint,
                        params=dict(params),
                        priority=priority_for(endpoint),
                    )
                )
    return specs


def seed_jobs(store: SupabaseStore, config: IngestConfig) -> SeedResult:
    """Insert missing jobs. Existing fingerprints are left untouched."""
    catalog_jobs = 0
    session_jobs = 0
    telemetry_jobs = 0

    if "catalog" in config.tiers:
        catalog_jobs = store.enqueue_jobs([spec.row() for spec in catalog_job_specs(config.years)])

    if "session" in config.tiers:
        for record in store.cached_records("sessions"):
            session_jobs += store.enqueue_jobs(
                [spec.row() for spec in session_job_specs(record.get("body") or [])]
            )

    if "telemetry" in config.tiers:
        sessions_by_key = _sessions_by_key(store)
        for record in store.cached_records("drivers"):
            params = record.get("params") or {}
            session_key = params.get("session_key")
            if session_key is None:
                continue
            session = sessions_by_key.get(int(session_key))
            if session is None:
                logger.warning("no cached session for session_key=%s; telemetry not seeded", session_key)
                continue
            specs = telemetry_job_specs(session, record.get("body") or [], config.telemetry_window_minutes)
            telemetry_jobs += store.enqueue_jobs([spec.row() for spec in specs])

    logger.info(
        "seeded jobs catalog=%s session=%s telemetry=%s",
        catalog_jobs,
        session_jobs,
        telemetry_jobs,
    )
    return SeedResult(catalog_jobs, session_jobs, telemetry_jobs)


def expand_after_fetch(
    store: SupabaseStore,
    config: IngestConfig,
    job: dict[str, Any],
    body: list[Any],
) -> int:
    """Enqueue follow-up jobs after a catalog or drivers response is stored."""
    endpoint = job.get("endpoint")
    inserted = 0
    if endpoint == "sessions" and "session" in config.tiers:
        inserted += store.enqueue_jobs([spec.row() for spec in session_job_specs(body)])
    if endpoint == "drivers" and "telemetry" in config.tiers:
        params = job.get("params") or {}
        session_key = params.get("session_key")
        if session_key is None:
            return inserted
        session = store.find_session(int(session_key))
        if session is None:
            logger.warning("drivers fetched for session_key=%s but session metadata is missing", session_key)
            return inserted
        specs = telemetry_job_specs(session, body, config.telemetry_window_minutes)
        inserted += store.enqueue_jobs([spec.row() for spec in specs])
    if inserted:
        logger.info("expanded %s jobs after %s", inserted, endpoint)
    return inserted


def _sessions_by_key(store: SupabaseStore) -> dict[int, dict[str, Any]]:
    found: dict[int, dict[str, Any]] = {}
    for record in store.cached_records("sessions"):
        for session in record.get("body") or []:
            if not isinstance(session, dict) or session.get("session_key") is None:
                continue
            found[int(session["session_key"])] = session
    return found


def _parse_ts(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _format_ts(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat()


def _iter_windows(start: datetime, end: datetime, minutes: int):
    window = timedelta(minutes=minutes)
    cursor = start
    while cursor < end:
        nxt = min(cursor + window, end)
        yield cursor, nxt
        cursor = nxt
