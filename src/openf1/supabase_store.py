"""Supabase persistence for API responses and the ingest job queue."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from openf1.normalize import rows_for_endpoint

logger = logging.getLogger(__name__)

_BATCH_SIZE = 200
_PAGE_SIZE = 1000


class SupabaseStore:
    def __init__(self, client: Any) -> None:
        self._client = client

    def get_cached_body(self, params_fingerprint: str) -> list[Any] | None:
        result = (
            self._client.table("openf1_api_responses")
            .select("body")
            .eq("params_fingerprint", params_fingerprint)
            .limit(1)
            .execute()
        )
        rows = result.data or []
        if not rows:
            return None
        return rows[0]["body"]

    def save_response(
        self,
        *,
        endpoint: str,
        request_url: str,
        params: dict[str, Any],
        params_fingerprint: str,
        http_status: int,
        body: list[Any],
    ) -> None:
        # Typed rows go in first. If that write fails, the raw response is not cached,
        # so the job retries instead of treating a cache hit as finished.
        self.upsert_normalized(endpoint, body)
        row = {
            "endpoint": endpoint,
            "request_url": request_url,
            "params": params,
            "params_fingerprint": params_fingerprint,
            "http_status": http_status,
            "row_count": len(body),
            "body": body,
            "fetched_at": _now(),
        }
        (
            self._client.table("openf1_api_responses")
            .upsert(row, on_conflict="params_fingerprint", ignore_duplicates=True)
            .execute()
        )

    def upsert_normalized(self, endpoint: str, body: list[Any]) -> int:
        mapped = rows_for_endpoint(endpoint, body)
        if mapped is None:
            logger.warning("no typed table for endpoint=%s", endpoint)
            return 0
        spec, rows = mapped
        if not rows:
            return 0
        for start in range(0, len(rows), _BATCH_SIZE):
            chunk = rows[start : start + _BATCH_SIZE]
            (
                self._client.table(spec.table)
                .upsert(chunk, on_conflict=spec.on_conflict)
                .execute()
            )
        return len(rows)

    def backfill_normalized(self) -> dict[str, int]:
        """Copy every cached JSON body into the typed tables. Does not call OpenF1."""
        counts: dict[str, int] = {}
        offset = 0
        while True:
            result = (
                self._client.table("openf1_api_responses")
                .select("endpoint,body")
                .order("id")
                .range(offset, offset + _PAGE_SIZE - 1)
                .execute()
            )
            batch = result.data or []
            for record in batch:
                endpoint = record.get("endpoint") or ""
                written = self.upsert_normalized(endpoint, record.get("body") or [])
                counts[endpoint] = counts.get(endpoint, 0) + written
            if len(batch) < _PAGE_SIZE:
                return counts
            offset += _PAGE_SIZE

    def enqueue_jobs(self, jobs: list[dict[str, Any]]) -> int:
        if not jobs:
            return 0
        for start in range(0, len(jobs), _BATCH_SIZE):
            chunk = jobs[start : start + _BATCH_SIZE]
            (
                self._client.table("openf1_ingest_jobs")
                .upsert(chunk, on_conflict="params_fingerprint", ignore_duplicates=True)
                .execute()
            )
        return len(jobs)

    def claim_next_job(self) -> dict[str, Any] | None:
        result = self._client.rpc("claim_next_openf1_job", {}).execute()
        rows = result.data or []
        if not rows:
            return None
        if isinstance(rows, dict):
            return rows
        return rows[0]

    def complete_job(self, job_id: str) -> None:
        (
            self._client.table("openf1_ingest_jobs")
            .update(
                {
                    "status": "completed",
                    "completed_at": _now(),
                    "last_error": None,
                }
            )
            .eq("id", job_id)
            .execute()
        )

    def fail_or_requeue(self, job_id: str, attempts: int, error: str, max_attempts: int) -> str:
        status = "failed" if attempts >= max_attempts else "pending"
        payload: dict[str, Any] = {
            "status": status,
            "last_error": error[:2000],
            "started_at": None,
        }
        if status == "failed":
            payload["completed_at"] = _now()
        (
            self._client.table("openf1_ingest_jobs")
            .update(payload)
            .eq("id", job_id)
            .execute()
        )
        logger.warning("job %s -> %s after %s attempts: %s", job_id, status, attempts, error[:300])
        return status

    def reset_running_jobs(self) -> None:
        (
            self._client.table("openf1_ingest_jobs")
            .update({"status": "pending", "started_at": None})
            .eq("status", "running")
            .execute()
        )

    def requeue_failed_jobs(self) -> None:
        (
            self._client.table("openf1_ingest_jobs")
            .update(
                {
                    "status": "pending",
                    "started_at": None,
                    "completed_at": None,
                    "attempts": 0,
                    "last_error": None,
                }
            )
            .eq("status", "failed")
            .execute()
        )

    def job_status_counts(self) -> list[dict[str, Any]]:
        result = self._client.rpc("openf1_job_status_counts", {}).execute()
        return result.data or []

    def cached_records(self, endpoint: str) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        offset = 0
        while True:
            result = (
                self._client.table("openf1_api_responses")
                .select("params,body")
                .eq("endpoint", endpoint)
                .range(offset, offset + _PAGE_SIZE - 1)
                .execute()
            )
            batch = result.data or []
            rows.extend(batch)
            if len(batch) < _PAGE_SIZE:
                return rows
            offset += _PAGE_SIZE

    def find_session(self, session_key: int) -> dict[str, Any] | None:
        target = int(session_key)
        for record in self.cached_records("sessions"):
            for session in record.get("body") or []:
                if session.get("session_key") is None:
                    continue
                if int(session["session_key"]) == target:
                    return session
        return None

    def recent_responses(self, limit: int = 25) -> list[dict[str, Any]]:
        result = (
            self._client.table("openf1_api_responses")
            .select("endpoint,params,row_count,http_status,fetched_at")
            .order("fetched_at", desc=True)
            .limit(limit)
            .execute()
        )
        return result.data or []


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()
