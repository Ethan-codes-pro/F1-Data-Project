"""Supabase REST access and DEMO_MODE snapshot queries for the ontology server."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[2]
_meetings_cache: tuple[float, list[dict[str, Any]]] | None = None


def demo_dir() -> Path:
    override = os.environ.get("DEMO_DIR", "").strip()
    return Path(override) if override else ROOT / "demo"


_MEETING_COLUMNS = (
    "meeting_key,year,meeting_name,meeting_official_name,country_name,"
    "location,circuit_short_name,circuit_image,circuit_info_url,date_start,date_end,is_cancelled"
)

_DEMO_RESERVED = {"select", "order", "limit", "offset"}
_demo_cache: dict[str, Any] | None = None


def reset_caches() -> None:
    """Drop in-process caches. Used by tests that swap DEMO_DIR."""
    global _demo_cache, _meetings_cache
    _demo_cache = None
    _meetings_cache = None


def _demo_mode() -> bool:
    return os.environ.get("DEMO_MODE", "").strip() == "1"


def _demo_snapshot() -> dict[str, Any]:
    """Season rows from demo/snapshot.json, or DEMO_DIR when that variable is set."""
    global _demo_cache
    if _demo_cache is None:
        path = demo_dir() / "snapshot.json"
        if not path.exists():
            raise RuntimeError(
                f"DEMO_MODE=1 but {path} is missing. Provide demo/snapshot.json or set DEMO_DIR."
            )
        _demo_cache = json.loads(path.read_text())
    return _demo_cache


def _demo_match(value: Any, condition: str) -> bool:
    if condition == "not.is.null":
        return value is not None
    if condition.startswith("eq."):
        return value is not None and str(value) == condition[3:]
    if condition.startswith("in.(") and condition.endswith(")"):
        return value is not None and str(value) in condition[4:-1].split(",")
    if condition.startswith("ilike."):
        needle = condition[6:].replace("*", "").lower()
        return value is not None and needle in str(value).lower()
    raise ValueError(f"Demo mode does not support the filter {condition}")


def _demo_rows(table: str, params: dict[str, str]) -> list[dict[str, Any]]:
    """The PostgREST query subset this server uses, run against the snapshot rows."""
    rows = list(_demo_snapshot()["tables"].get(table, []))
    for column, condition in params.items():
        if column not in _DEMO_RESERVED:
            rows = [row for row in rows if _demo_match(row.get(column), condition)]
    for part in reversed([item for item in (params.get("order") or "").split(",") if item]):
        column, _, direction = part.partition(".")
        present = [row for row in rows if row.get(column) is not None]
        present.sort(key=lambda row: row[column], reverse=direction.startswith("desc"))
        rows = present + [row for row in rows if row.get(column) is None]
    rows = rows[int(params.get("offset") or 0) :]
    if params.get("limit"):
        rows = rows[: int(params["limit"])]
    select = params.get("select")
    if select and select != "*":
        columns = select.split(",")
        rows = [{column: row.get(column) for column in columns} for row in rows]
    return rows


def stored_meetings() -> list[dict[str, Any]]:
    """Race weekends already loaded into openf1_meetings."""
    global _meetings_cache
    if _demo_mode():
        return _demo_rows("openf1_meetings", {"select": _MEETING_COLUMNS, "order": "year.asc,date_start.asc"})
    now = time.time()
    if _meetings_cache is not None and now - _meetings_cache[0] < 120:
        return _meetings_cache[1]
    url = os.environ.get("SUPABASE_URL", "").strip().rstrip("/")
    key = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "").strip()
    if not url or not key:
        raise RuntimeError("Set SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY in .env")
    response = httpx.get(
        f"{url}/rest/v1/openf1_meetings",
        params={"select": _MEETING_COLUMNS, "order": "year.asc,date_start.asc", "limit": "200"},
        headers={"apikey": key, "Authorization": f"Bearer {key}"},
        timeout=30,
        trust_env=False,
    )
    if response.status_code != 200:
        raise RuntimeError(f"Could not read openf1_meetings ({response.status_code})")
    rows = response.json()
    if not isinstance(rows, list):
        raise RuntimeError("openf1_meetings did not return a row list")
    _meetings_cache = (now, rows)
    return rows


def _rest(table: str, params: dict[str, str]) -> list[dict[str, Any]]:
    if _demo_mode():
        return _demo_rows(table, params)
    url = os.environ.get("SUPABASE_URL", "").strip().rstrip("/")
    key = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "").strip()
    if not url or not key:
        raise RuntimeError("Set SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY in .env")
    headers = {"apikey": key, "Authorization": f"Bearer {key}"}
    rows: list[dict[str, Any]] = []
    offset = 0
    while True:
        query = dict(params)
        query.setdefault("limit", "1000")
        query["offset"] = str(offset)
        response = httpx.get(
            f"{url}/rest/v1/{table}",
            params=query,
            headers=headers,
            timeout=60,
            trust_env=False,
        )
        if response.status_code != 200:
            raise RuntimeError(f"Could not read {table} ({response.status_code})")
        batch = response.json()
        if not isinstance(batch, list):
            raise RuntimeError(f"{table} did not return a row list")
        rows.extend(batch)
        if len(batch) < int(query["limit"]):
            return rows
        offset += int(query["limit"])

def _chunks(values: list[int], size: int) -> list[list[int]]:
    return [values[index : index + size] for index in range(0, len(values), size)]

def _page(table: str, params: dict[str, str], limit: int) -> list[dict[str, Any]]:
    if _demo_mode():
        return _demo_rows(table, {**params, "limit": str(limit)})
    url = os.environ.get("SUPABASE_URL", "").strip().rstrip("/")
    key = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "").strip()
    if not url or not key:
        raise RuntimeError("Set SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY in .env")
    query = dict(params)
    query["limit"] = str(limit)
    response = httpx.get(
        f"{url}/rest/v1/{table}",
        params=query,
        headers={"apikey": key, "Authorization": f"Bearer {key}"},
        timeout=60,
        trust_env=False,
    )
    if response.status_code != 200:
        raise RuntimeError(f"Could not read {table} ({response.status_code})")
    batch = response.json()
    if not isinstance(batch, list):
        raise RuntimeError(f"{table} did not return a row list")
    return batch


def _count_rows(table: str, params: dict[str, str]) -> int:
    if _demo_mode():
        return len(_demo_rows(table, {key: value for key, value in params.items() if key != "select"}))
    url = os.environ.get("SUPABASE_URL", "").strip().rstrip("/")
    key = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "").strip()
    if not url or not key:
        raise RuntimeError("Set SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY in .env")
    query = dict(params)
    query.setdefault("select", "session_key")
    query["limit"] = "1"
    response = httpx.get(
        f"{url}/rest/v1/{table}",
        params=query,
        headers={
            "apikey": key,
            "Authorization": f"Bearer {key}",
            "Prefer": "count=exact",
        },
        timeout=60,
        trust_env=False,
    )
    if response.status_code not in (200, 206):
        raise RuntimeError(f"Could not read {table} ({response.status_code})")
    total = response.headers.get("content-range", "")
    if "/" in total and total.rsplit("/", 1)[-1].isdigit():
        return int(total.rsplit("/", 1)[-1])
    body = response.json()
    return len(body) if isinstance(body, list) else 0


def _query_int(params: dict[str, list[str]], name: str) -> int | None:
    raw = (params.get(name) or [""])[0].strip()
    if not raw:
        return None
    return int(raw)

