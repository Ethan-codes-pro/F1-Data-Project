"""Answer questions about the F1 ontology through OpenRouter.

The admin page posts to /ask. The public page reads GET /board and posts a role to /ask.
The key stays in .env and is never sent to the browser.
Meeting rows are read from Supabase so questions can name the stored race weekends.

Run from anywhere:

    python3 scripts/ontology_ask.py
"""

from __future__ import annotations

import json
import os
import re
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
ONTOLOGY_PATH = ROOT / "ontology_f1.json"
HOST = "127.0.0.1"
PORT = 8767

PUBLIC_ROLES = ("fan", "journalist", "race_engineer", "technical_analyst")
CAR_ROLES = ("race_engineer", "technical_analyst")
_RADIO_NOTE = "Recording URLs only. No transcript was stored, so do not quote the radio."
_EMPTY_TELEMETRY = "Telemetry was not loaded."
_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)

_ontology: dict[str, Any] = {}
_verbs: set[str] = set()
_entity_ids: set[str] = set()
_edge_keys: set[tuple[str, str, str]] = set()
_roles: dict[str, dict[str, Any]] = {}
_meetings_cache: tuple[float, list[dict[str, Any]]] | None = None
_MEETING_COLUMNS = (
    "meeting_key,year,meeting_name,meeting_official_name,country_name,"
    "location,circuit_short_name,circuit_image,circuit_info_url,date_start,date_end,is_cancelled"
)
_circuit_cache: dict[str, dict[str, Any]] = {}
_race_focus_cache: dict[int, tuple[float, dict[str, Any]]] = {}


def load_ontology() -> None:
    global _ontology, _verbs, _entity_ids, _edge_keys, _roles
    _ontology = json.loads(ONTOLOGY_PATH.read_text())
    _verbs = {verb["id"] for verb in _ontology.get("verb_registry") or []}
    _entity_ids = {entity["id"] for entity in _ontology["entities"]}
    banned = set(_ontology.get("meta", {}).get("not_types") or [])
    _entity_ids -= banned
    _edge_keys = set()
    for edge in _ontology["edges"]:
        verb = edge.get("verb")
        if verb not in _verbs:
            continue
        if edge["from"] not in _entity_ids or edge["to"] not in _entity_ids:
            continue
        _edge_keys.add((edge["from"], edge["to"], verb))
    _roles = {item["id"]: item for item in _ontology["role_registry"]}


def _schema_for_prompt() -> dict[str, Any]:
    entities = []
    for entity in _ontology["entities"]:
        if entity["id"] not in _entity_ids:
            continue
        row = {
            "id": entity["id"],
            "group": entity["group"],
            "table": entity["table"],
            "description": entity["description"],
            "key": entity["key"],
        }
        if entity.get("status"):
            row["status"] = entity["status"]
        if entity.get("attribute_details"):
            row["attributes"] = _attribute_summary(entity)
        if entity["id"] in _empty_entity_ids():
            row["availability"] = "Table exists, no rows."
        entities.append(row)
    edges = [
        {"from": edge["from"], "to": edge["to"], "verb": edge["verb"], "note": edge.get("note"), "on": edge.get("on") or []}
        for edge in _ontology["edges"]
        if (edge["from"], edge["to"], edge["verb"]) in _edge_keys
    ]
    return {
        "meta": _ontology["meta"],
        "entities": entities,
        "verb_registry": _ontology.get("verb_registry") or [],
        "edges": edges,
        "concept_registry": _ontology["concept_registry"],
    }


def _attribute_summary(entity: dict[str, Any]) -> list[dict[str, str]]:
    rows = []
    for item in entity.get("attribute_details") or []:
        if item.get("role") == "key":
            continue
        row = {"name": item["name"], "role": item.get("role", "")}
        if item.get("unit"):
            row["unit"] = item["unit"]
        rows.append(row)
    return rows


def _empty_entity_ids() -> list[str]:
    """Types whose source table may have no rows, such as telemetry derived from openf1_car_data."""
    return [
        entity["id"]
        for entity in _ontology["entities"]
        if entity["id"] in _entity_ids
        and (entity.get("status") == "empty" or "empty" in str((entity.get("data") or {}).get("availability", "")).lower())
    ]


_DEMO_DIR = ROOT / "demo"
_DEMO_RESERVED = {"select", "order", "limit", "offset"}
_demo_cache: dict[str, Any] | None = None


def _demo_mode() -> bool:
    return os.environ.get("DEMO_MODE", "").strip() == "1"


def _demo_snapshot() -> dict[str, Any]:
    """Season rows from demo/snapshot.json, written by scripts/build_demo_snapshot.py."""
    global _demo_cache
    if _demo_cache is None:
        path = _DEMO_DIR / "snapshot.json"
        if not path.exists():
            raise RuntimeError("DEMO_MODE=1 but demo/snapshot.json is missing. Run scripts/build_demo_snapshot.py")
        _demo_cache = json.loads(path.read_text())
    return _demo_cache


def _demo_match(value: Any, condition: str) -> bool:
    if condition == "not.is.null":
        return value is not None
    if condition.startswith("eq."):
        return value is not None and str(value) == condition[3:]
    if condition.startswith("in.(") and condition.endswith(")"):
        return value is not None and str(value) in condition[4:-1].split(",")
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


def overview(
    year: int | None,
    meeting_key: int | None,
    session_type: str | None,
) -> dict[str, Any]:
    meetings = stored_meetings()
    years = sorted({int(row["year"]) for row in meetings if row.get("year") is not None})
    if year is None and years:
        year = years[-1]
    season_meetings = [row for row in meetings if year is None or row.get("year") == year]
    chosen = season_meetings
    if meeting_key is not None:
        chosen = [row for row in season_meetings if row.get("meeting_key") == meeting_key]
    meeting_ids = {row.get("meeting_key") for row in chosen}
    sessions = _rest(
        "openf1_sessions",
        {
            "select": "session_key,meeting_key,year,session_name,session_type,date_start",
            "order": "date_start.asc",
            **({} if year is None else {"year": f"eq.{year}"}),
        },
    )
    sessions = [row for row in sessions if row.get("meeting_key") in meeting_ids]
    session_types = sorted({row.get("session_type") for row in sessions if row.get("session_type")})
    if session_type:
        sessions = [row for row in sessions if row.get("session_type") == session_type]
    session_ids = [int(row["session_key"]) for row in sessions if row.get("session_key") is not None]

    names: dict[tuple[int, int], str] = {}
    by_number: dict[int, str] = {}
    drivers: set[int] = set()
    results: list[dict[str, Any]] = []
    for chunk in _chunks(session_ids, 80):
        listed = ",".join(str(item) for item in chunk)
        for row in _rest(
            "openf1_drivers",
            {"select": "session_key,driver_number,full_name", "session_key": f"in.({listed})"},
        ):
            if row.get("driver_number") is None:
                continue
            number = int(row["driver_number"])
            drivers.add(number)
            names[(int(row["session_key"]), number)] = row.get("full_name") or ""
            if row.get("full_name"):
                by_number[number] = row["full_name"]
        results.extend(
            _rest(
                "openf1_session_result",
                {"select": "session_key,driver_number,position", "session_key": f"in.({listed})"},
            )
        )

    by_session = {int(row["session_key"]): row for row in sessions if row.get("session_key") is not None}
    by_meeting = {row.get("meeting_key"): row for row in chosen}
    winners = []
    seen_races: set[int] = set()
    for row in results:
        if row.get("position") != 1 or row.get("session_key") is None:
            continue
        session_key = int(row["session_key"])
        session = by_session.get(session_key)
        # Sprint is also stored as session_type Race. The winners list is the Grand Prix only.
        if session is None or session.get("session_name") != "Race":
            continue
        if session_key in seen_races:
            continue
        seen_races.add(session_key)
        meeting = by_meeting.get(session.get("meeting_key")) or {}
        winners.append(
            {
                "meeting_name": meeting.get("meeting_name") or session.get("session_name"),
                "driver_name": names.get((session_key, int(row["driver_number"])), "")
                or _lookup_name(int(row["driver_number"]))
                or f"#{row['driver_number']}",
                "date_start": session.get("date_start"),
            }
        )

    payload = {
        "years": years,
        "year": year,
        "season_meetings": [
            {"meeting_key": row.get("meeting_key"), "meeting_name": row.get("meeting_name")}
            for row in season_meetings
        ],
        "meetings": chosen,
        "session_types": session_types,
        "counts": {
            "meetings": len(chosen),
            "sessions": len(sessions),
            "drivers": len(drivers),
            "results": len(results),
        },
        "round_points": [],
        "winners": winners,
        "notes": {
            "round_points": "",
            "standings": "No championship rows for this race.",
            "winners": "" if winners else "No race results for this filter.",
        },
    }
    _bind_race(payload, year, meeting_key)
    race = payload.get("race") or {}
    payload["standings"] = race.get("standings") or []
    payload["notes"]["standings"] = race.get("standings_note") or "No championship rows for this race."
    return payload


def _empty_race(note: str) -> dict[str, Any]:
    return {
        "meeting_key": None,
        "meeting_name": None,
        "circuit_short_name": None,
        "image": None,
        "points": [],
        "rotation": None,
        "sectors": [],
        "speed_traps": {},
        "sector_best": [],
        "standings": [],
        "standings_note": note,
        "finish": [],
        "finish_note": note,
    }


def season_races(year: int | None) -> list[dict[str, Any]]:
    params = {
        "select": "meeting_key,date_start",
        "session_name": "eq.Race",
        "order": "date_start.asc",
    }
    if year is not None:
        params["year"] = f"eq.{year}"
    sessions = _rest("openf1_sessions", params)
    by_meeting = {row.get("meeting_key"): row for row in stored_meetings()}
    races = []
    for session in sessions:
        meeting = by_meeting.get(session.get("meeting_key"))
        if meeting is None:
            continue
        races.append(
            {
                "meeting_key": meeting.get("meeting_key"),
                "meeting_name": meeting.get("meeting_name"),
                "date_start": session.get("date_start"),
            }
        )
    return races


def _circuit_geometry(url: str | None) -> dict[str, Any]:
    empty = {"points": [], "times": [], "rotation": None}
    if _demo_mode():
        return _demo_snapshot().get("circuits", {}).get(url or "") or empty
    if not url or not str(url).startswith("https://api.multiviewer.app/"):
        return empty
    cached = _circuit_cache.get(url)
    if cached is not None:
        return cached
    try:
        response = httpx.get(url, timeout=20, trust_env=False)
    except httpx.HTTPError:
        return empty
    if response.status_code != 200:
        return empty
    data = response.json()
    if not isinstance(data, dict):
        return empty
    xs = data.get("x")
    ys = data.get("y")
    raw_times = data.get("trackPositionTime")
    points: list[list[float]] = []
    times: list[float] = []
    timed = (
        isinstance(xs, list)
        and isinstance(ys, list)
        and isinstance(raw_times, list)
        and len(raw_times) == len(xs)
    )
    if isinstance(xs, list) and isinstance(ys, list):
        for index, (x_value, y_value) in enumerate(zip(xs, ys)):
            if not isinstance(x_value, (int, float)) or not isinstance(y_value, (int, float)):
                timed = False
                continue
            points.append([float(x_value), float(y_value)])
            if timed and isinstance(raw_times[index], (int, float)):
                times.append(float(raw_times[index]))
            else:
                timed = False
    if not timed or len(times) != len(points):
        times = []
    elif len(times) < 2 or times[-1] <= times[0] or any(times[index] > times[index + 1] for index in range(len(times) - 1)):
        times = []
    payload = {"points": points, "times": times, "rotation": data.get("rotation")}
    if points:
        _circuit_cache[url] = payload
    return payload


def _positive(value: Any) -> float | None:
    if isinstance(value, (int, float)) and value > 0:
        return float(value)
    return None


def _flying_laps(laps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Laps that are not out-laps or in-laps, with all three sector times."""
    grouped: dict[int, list[dict[str, Any]]] = {}
    for lap in laps:
        number = lap.get("driver_number")
        if number is None:
            continue
        grouped.setdefault(int(number), []).append(lap)
    flying: list[dict[str, Any]] = []
    for number, rows in grouped.items():
        rows.sort(key=lambda row: row.get("lap_number") or 0)
        complete: list[tuple[int, dict[str, Any], list[float]]] = []
        for index, lap in enumerate(rows):
            if lap.get("is_pit_out_lap"):
                continue
            sectors = [
                _positive(lap.get("duration_sector_1")),
                _positive(lap.get("duration_sector_2")),
                _positive(lap.get("duration_sector_3")),
            ]
            if any(sector is None for sector in sectors):
                continue
            nxt = rows[index + 1] if index + 1 < len(rows) else None
            if nxt is not None and nxt.get("is_pit_out_lap"):
                continue
            complete.append((index, lap, [float(sector) for sector in sectors if sector is not None]))
        if not complete:
            continue
        last_index, last_lap, _sectors = complete[-1]
        if last_index == len(rows) - 1 and len(complete) > 1:
            others = [
                item[1].get("lap_duration")
                for item in complete[:-1]
                if isinstance(item[1].get("lap_duration"), (int, float))
            ]
            last_duration = last_lap.get("lap_duration")
            if others and isinstance(last_duration, (int, float)) and last_duration > min(others) * 1.07:
                complete = complete[:-1]
        for _index, lap, sectors in complete:
            duration = lap.get("lap_duration")
            flying.append(
                {
                    "driver_number": number,
                    "sectors": sectors,
                    "lap_duration": float(duration) if isinstance(duration, (int, float)) and duration > 0 else sum(sectors),
                }
            )
    return flying


def _fastest_sector_times(flying: list[dict[str, Any]]) -> list[float] | None:
    if not flying:
        return None

    def duration(lap: dict[str, Any]) -> float:
        value = lap.get("lap_duration")
        if isinstance(value, (int, float)) and value > 0:
            return float(value)
        return sum(lap["sectors"])

    return min(flying, key=duration)["sectors"]


def _sector_fractions(reference: list[float] | None) -> list[float]:
    if not reference or len(reference) != 3 or sum(reference) <= 0:
        return [1 / 3, 2 / 3]
    total = sum(reference)
    first = reference[0] / total
    second = (reference[0] + reference[1]) / total
    if not 0 < first < second < 1:
        return [1 / 3, 2 / 3]
    return [first, second]


def _outline_parameter(points: list[list[float]], times: list[float] | None) -> list[float] | None:
    """Distance along the lap. Uses the reference lap's clock when the outline has one."""
    if times and len(times) == len(points) and len(points) >= 2 and times[-1] > times[0]:
        return times
    if len(points) < 2:
        return None
    length = 0.0
    arc = [0.0]
    for index in range(len(points) - 1):
        dx = points[index + 1][0] - points[index][0]
        dy = points[index + 1][1] - points[index][1]
        length += (dx * dx + dy * dy) ** 0.5
        arc.append(length)
    if length <= 0:
        return None
    return arc


def _split_outline(
    points: list[list[float]],
    parameter: list[float],
    fractions: list[float],
) -> list[list[list[float]]]:
    """Three polylines. The point on each cut is shared so the colours meet."""
    start = parameter[0]
    span = parameter[-1] - start
    cuts = [start + span * fraction for fraction in fractions]
    segments: list[list[list[float]]] = [[points[0]], [], []]
    sector = 0
    for index in range(1, len(points)):
        previous = parameter[index - 1]
        current = parameter[index]
        while sector < 2 and previous < cuts[sector] <= current:
            gap = current - previous
            ratio = 0.0 if gap == 0 else (cuts[sector] - previous) / gap
            cut = [
                points[index - 1][0] + (points[index][0] - points[index - 1][0]) * ratio,
                points[index - 1][1] + (points[index][1] - points[index - 1][1]) * ratio,
            ]
            segments[sector].append(cut)
            sector += 1
            segments[sector].append(cut)
        segments[sector].append(points[index])
    return segments


_LAP_COLUMNS = (
    "driver_number,lap_number,lap_duration,duration_sector_1,"
    "duration_sector_2,duration_sector_3,i1_speed,i2_speed,st_speed,is_pit_out_lap"
)
_TRAPS = (("i1", "i1_speed"), ("i2", "i2_speed"), ("st", "st_speed"))


def _session_laps(session_key: int) -> list[dict[str, Any]]:
    return _rest(
        "openf1_laps",
        {
            "select": _LAP_COLUMNS,
            "session_key": f"eq.{session_key}",
            "order": "lap_number.asc",
        },
    )


def _named_flying(session_key: int) -> tuple[list[dict[str, Any]], dict[int, str], list[dict[str, Any]]]:
    laps = _session_laps(session_key)
    flying = _flying_laps(laps)
    if not flying:
        return [], {}, laps
    numbers = {int(lap["driver_number"]) for lap in flying}
    names = _with_known_names(_names(_session_drivers(session_key)), numbers)
    return flying, names, laps


def _speed_traps(laps: list[dict[str, Any]], names: dict[int, str]) -> dict[str, Any]:
    """Top reading at each fixed speed point, from every lap including in- and out-laps."""
    traps: dict[str, Any] = {}
    for key, column in _TRAPS:
        best: tuple[float, int] | None = None
        for lap in laps:
            value = _positive(lap.get(column))
            if value is None or lap.get("driver_number") is None:
                continue
            if best is None or value > best[0]:
                best = (value, int(lap["driver_number"]))
        if best is None:
            traps[key] = None
            continue
        number = best[1]
        traps[key] = {
            "speed": round(best[0]),
            "driver_number": number,
            "full_name": names.get(number) or _lookup_name(number) or f"#{number}",
        }
    return traps


def _sector_cards(
    pieces: list[list[list[float]]],
    race_stats: dict[str, list[dict[str, Any]]],
    quali_stats: dict[str, list[dict[str, Any]]],
) -> list[dict[str, Any]]:
    cards = []
    for index in range(3):
        race_row = race_stats["average"][index]
        quali_row = quali_stats["best"][index]
        cards.append(
            {
                "sector": index + 1,
                "points": pieces[index] if index < len(pieces) else [],
                "race_average": race_row["time"],
                "race_laps": race_row["laps"],
                "quali_best": quali_row["time"],
                "quali_drivers": quali_row["drivers"],
            }
        )
    return cards


def _sector_stats(flying: list[dict[str, Any]], names: dict[int, str]) -> dict[str, list[dict[str, Any]]]:
    best: list[dict[str, Any]] = []
    average: list[dict[str, Any]] = []
    for index in range(3):
        samples = [(lap["sectors"][index], lap["driver_number"]) for lap in flying]
        if not samples:
            best.append({"sector": index + 1, "time": None, "drivers": []})
            average.append({"sector": index + 1, "time": None, "laps": 0})
            continue
        fastest = round(min(time for time, _number in samples), 3)
        drivers: list[str] = []
        seen: set[str] = set()
        for time, number in samples:
            if round(time, 3) != fastest:
                continue
            name = names.get(number) or _lookup_name(number) or f"#{number}"
            if name not in seen:
                seen.add(name)
                drivers.append(name)
        best.append({"sector": index + 1, "time": fastest, "drivers": drivers})
        average.append(
            {
                "sector": index + 1,
                "time": round(sum(time for time, _number in samples) / len(samples), 3),
                "laps": len(samples),
            }
        )
    return {"best": best, "average": average}


def _finish_order(session_key: int) -> list[dict[str, Any]]:
    drivers = _session_drivers(session_key)
    results = _result_rows(session_key)
    numbers = {int(row["driver_number"]) for row in results if row.get("driver_number") is not None}
    names = _with_known_names(_names(drivers), numbers)
    rows = []
    for result in results:
        number = result.get("driver_number")
        if number is None:
            continue
        number = int(number)
        rows.append(
            {
                "position": result.get("position"),
                "driver_number": number,
                "full_name": names.get(number) or f"#{number}",
                "status": _result_status(result),
            }
        )
    rows.sort(
        key=lambda row: (
            row["status"] is not None or not isinstance(row["position"], int),
            row["position"] if isinstance(row["position"], int) else 999,
            row["full_name"],
        )
    )
    return rows


def race_focus(meeting_key: int) -> dict[str, Any]:
    cached = _race_focus_cache.get(meeting_key)
    now = time.time()
    if cached is not None and now - cached[0] < 120:
        return cached[1]
    meeting = next((row for row in stored_meetings() if row.get("meeting_key") == meeting_key), None)
    if meeting is None:
        raise ValueError(f"No meeting {meeting_key}")
    sessions = _rest(
        "openf1_sessions",
        {
            "select": "session_key,session_name,date_start",
            "meeting_key": f"eq.{meeting_key}",
            "order": "date_start.asc",
        },
    )
    race = next((row for row in sessions if row.get("session_name") == "Race"), None)
    qualifying = next((row for row in sessions if row.get("session_name") == "Qualifying"), None)
    geometry = _circuit_geometry(meeting.get("circuit_info_url"))
    finish: list[dict[str, Any]] = []
    finish_note = "No race result for this meeting."
    race_flying: list[dict[str, Any]] = []
    race_names: dict[int, str] = {}
    race_laps: list[dict[str, Any]] = []
    if race is not None and race.get("session_key") is not None:
        race_key = int(race["session_key"])
        finish = _finish_order(race_key)
        finish_note = "" if finish else "No classified results for this race."
        race_flying, race_names, race_laps = _named_flying(race_key)
    quali_flying: list[dict[str, Any]] = []
    quali_names: dict[int, str] = {}
    if qualifying is not None and qualifying.get("session_key") is not None:
        quali_flying, quali_names, _quali_laps = _named_flying(int(qualifying["session_key"]))
    race_stats = _sector_stats(race_flying, race_names)
    quali_stats = _sector_stats(quali_flying, quali_names)
    points = geometry["points"]
    parameter = _outline_parameter(points, geometry.get("times"))
    reference = _fastest_sector_times(quali_flying) or _fastest_sector_times(race_flying)
    pieces = _split_outline(points, parameter, _sector_fractions(reference)) if parameter else [[], [], []]
    standings: list[dict[str, Any]] = []
    standings_note = "No championship rows for this race."
    if race is not None and race.get("session_key") is not None:
        standings = _standings_for(int(race["session_key"]), race_names)
        standings.sort(key=lambda row: (-float(row.get("points_current") or 0), row.get("full_name") or ""))
        if standings:
            standings_note = f"After {meeting.get('meeting_name') or 'this race'}."
    payload = {
        "meeting_key": meeting_key,
        "meeting_name": meeting.get("meeting_name"),
        "circuit_short_name": meeting.get("circuit_short_name"),
        "image": meeting.get("circuit_image"),
        "points": points,
        "rotation": geometry["rotation"],
        "sectors": _sector_cards(pieces, race_stats, quali_stats),
        "speed_traps": _speed_traps(race_laps, race_names),
        "sector_best": race_stats["best"],
        "standings": standings,
        "standings_note": standings_note,
        "finish": finish,
        "finish_note": finish_note,
    }
    _race_focus_cache[meeting_key] = (now, payload)
    return payload


def _bind_race(
    payload: dict[str, Any],
    year: int | None,
    meeting_key: int | None,
) -> dict[str, Any]:
    races = season_races(year)
    chosen = meeting_key
    if chosen is None and races:
        chosen = races[-1]["meeting_key"]
    payload["races"] = races
    payload["race"] = race_focus(int(chosen)) if chosen is not None else _empty_race("No race in this season.")
    return payload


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


_name_cache: dict[int, str] = {}


def _display_name(row: dict[str, Any]) -> str:
    full = str(row.get("full_name") or "").strip()
    if full:
        return full
    combined = f"{str(row.get('first_name') or '').strip()} {str(row.get('last_name') or '').strip()}".strip()
    if combined:
        return combined
    broadcast = str(row.get("broadcast_name") or "").strip()
    if broadcast:
        return broadcast
    acronym = str(row.get("name_acronym") or "").strip()
    if acronym:
        return acronym
    number = row.get("driver_number")
    return f"#{number}" if number is not None else ""


def _names(drivers: list[dict[str, Any]]) -> dict[int, str]:
    named: dict[int, str] = {}
    for row in drivers:
        number = row.get("driver_number")
        if number is None:
            continue
        named[int(number)] = _display_name(row)
    return named


def _lookup_name(number: int) -> str | None:
    if number in _name_cache:
        return _name_cache[number]
    rows = _page(
        "openf1_drivers",
        {
            "select": "driver_number,full_name,first_name,last_name,name_acronym,broadcast_name",
            "driver_number": f"eq.{number}",
            "full_name": "not.is.null",
        },
        1,
    )
    if not rows:
        return None
    name = _display_name(rows[0])
    if name.startswith("#"):
        return None
    _name_cache[number] = name
    return name


def _with_known_names(names: dict[int, str], numbers: set[int]) -> dict[int, str]:
    """Fill numbers that are not in this session from any stored driver row."""
    merged = dict(names)
    for number in numbers:
        current = merged.get(number) or ""
        if current and not current.startswith("#"):
            continue
        found = _lookup_name(number)
        if found:
            merged[number] = found
    return merged


def _label(rows: list[dict[str, Any]], names: dict[int, str], only: set[int] | None = None) -> list[dict[str, Any]]:
    labeled = []
    for row in rows:
        number = row.get("driver_number")
        if only is not None and number not in only:
            continue
        item = dict(row)
        if number is not None:
            item["driver_name"] = names.get(int(number), f"#{number}")
        labeled.append(item)
    return labeled


def _label_overtakes(rows: list[dict[str, Any]], names: dict[int, str]) -> list[dict[str, Any]]:
    labeled = []
    for row in rows:
        item = dict(row)
        overtaking = row.get("overtaking_driver_number")
        overtaken = row.get("overtaken_driver_number")
        if overtaking is not None:
            item["overtaking_driver"] = names.get(int(overtaking), f"#{overtaking}")
        if overtaken is not None:
            item["overtaken_driver"] = names.get(int(overtaken), f"#{overtaken}")
        labeled.append(item)
    return labeled


def _public_meeting(meeting: dict[str, Any] | None) -> dict[str, Any] | None:
    if meeting is None:
        return None
    return {
        "meeting_key": meeting.get("meeting_key"),
        "year": meeting.get("year"),
        "meeting_name": meeting.get("meeting_name"),
        "country_name": meeting.get("country_name"),
        "location": meeting.get("location"),
        "circuit_short_name": meeting.get("circuit_short_name"),
        "date_start": meeting.get("date_start"),
        "date_end": meeting.get("date_end"),
        "is_cancelled": meeting.get("is_cancelled"),
    }


def _public_session(session: dict[str, Any] | None) -> dict[str, Any] | None:
    if session is None:
        return None
    return {
        "session_key": session.get("session_key"),
        "session_name": session.get("session_name"),
        "session_type": session.get("session_type"),
        "date_start": session.get("date_start"),
    }


def _public_driver(driver: dict[str, Any] | None) -> dict[str, Any] | None:
    if driver is None:
        return None
    return {
        "driver_number": driver.get("driver_number"),
        "full_name": driver.get("full_name"),
        "name_acronym": driver.get("name_acronym"),
        "team_name": driver.get("team_name"),
    }


def _pick_driver(drivers: list[dict[str, Any]], driver_number: int | None) -> dict[str, Any] | None:
    if driver_number is not None:
        found = next((row for row in drivers if row.get("driver_number") == driver_number), None)
        if found is not None:
            return found
    return drivers[0] if drivers else None


def _teammate(drivers: list[dict[str, Any]], driver: dict[str, Any] | None) -> dict[str, Any] | None:
    if driver is None:
        return None
    return next(
        (
            row
            for row in drivers
            if row.get("team_name") == driver.get("team_name") and row.get("driver_number") != driver.get("driver_number")
        ),
        None,
    )


def _result_status(result: dict[str, Any]) -> str | None:
    if result.get("dsq"):
        return "DSQ"
    if result.get("dns"):
        return "DNS"
    if result.get("dnf"):
        return "DNF"
    return None


def _median(values: list[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return round(ordered[mid], 3)
    return round((ordered[mid - 1] + ordered[mid]) / 2, 3)


def _resolve_weekend(year: int | None, meeting_key: int | None) -> dict[str, Any]:
    meetings = stored_meetings()
    years = sorted({int(row["year"]) for row in meetings if row.get("year") is not None})
    meeting = None
    if meeting_key is not None:
        meeting = next((row for row in meetings if row.get("meeting_key") == meeting_key), None)
        if meeting is None:
            raise ValueError(f"No meeting {meeting_key}")
        if year is None:
            year = int(meeting["year"]) if meeting.get("year") is not None else None
        elif meeting.get("year") != year:
            raise ValueError("Meeting is not in this season")
    if year is None and years:
        year = years[-1]
    season = [row for row in meetings if year is None or row.get("year") == year]
    if meeting is None and season:
        meeting = season[-1]
    sessions: list[dict[str, Any]] = []
    if meeting is not None and meeting.get("meeting_key") is not None:
        sessions = _rest(
            "openf1_sessions",
            {
                "select": "session_key,meeting_key,session_name,session_type,date_start",
                "meeting_key": f"eq.{int(meeting['meeting_key'])}",
                "order": "date_start.asc",
            },
        )
    races = [row for row in sessions if row.get("session_type") == "Race"]
    if races:
        session = races[-1]
        note = ""
    elif sessions:
        session = sessions[-1]
        note = "No race in this meeting. Showing the latest session."
    elif meeting is not None:
        session = None
        note = "No session stored for this meeting."
    else:
        session = None
        note = "No meetings stored."
    return {
        "years": years,
        "year": year,
        "season_meetings": [
            {"meeting_key": row.get("meeting_key"), "meeting_name": row.get("meeting_name")}
            for row in season
        ],
        "meeting": meeting,
        "sessions": sessions,
        "session": session,
        "session_note": note,
    }


def _session_drivers(session_key: int) -> list[dict[str, Any]]:
    return _rest(
        "openf1_drivers",
        {
            "select": "driver_number,full_name,first_name,last_name,name_acronym,broadcast_name,team_name,team_colour",
            "session_key": f"eq.{session_key}",
            "order": "driver_number.asc",
        },
    )


def _grid_rows(session_key: int) -> list[dict[str, Any]]:
    return _rest(
        "openf1_starting_grid",
        {
            "select": "position,driver_number,lap_duration",
            "session_key": f"eq.{session_key}",
            "order": "position.asc",
        },
    )


def _race_grid(session_key: int, sessions: list[dict[str, Any]], session_type: str | None) -> list[dict[str, Any]]:
    """Race grids in this database are stored on the qualifying session."""
    rows = _grid_rows(session_key)
    if rows or session_type != "Race":
        return rows
    exact = [row for row in sessions if row.get("session_type") == "Qualifying"]
    others = [
        row
        for row in sessions
        if row not in exact and "qualifying" in str(row.get("session_type") or "").lower()
    ]
    for group in (exact, others):
        for row in reversed(group):
            if row.get("session_key") is None or int(row["session_key"]) == session_key:
                continue
            found = _grid_rows(int(row["session_key"]))
            if found:
                return found
    return []


def _result_rows(session_key: int) -> list[dict[str, Any]]:
    return _rest(
        "openf1_session_result",
        {
            "select": "driver_number,position,duration,gap_to_leader,number_of_laps,dnf,dns,dsq",
            "session_key": f"eq.{session_key}",
            "order": "position.asc",
        },
    )


def _championship_rows(session_key: int) -> list[dict[str, Any]]:
    return _rest(
        "openf1_championship_drivers",
        {
            "select": "driver_number,position_start,position_current,points_start,points_current",
            "session_key": f"eq.{session_key}",
            "order": "position_current.asc",
        },
    )


def _stint_rows(session_key: int) -> list[dict[str, Any]]:
    return _rest(
        "openf1_stints",
        {
            "select": "driver_number,stint_number,compound,lap_start,lap_end,tyre_age_at_start",
            "session_key": f"eq.{session_key}",
            "order": "stint_number.asc",
        },
    )


def _pit_rows(session_key: int) -> list[dict[str, Any]]:
    return _page(
        "openf1_pit",
        {
            "select": "driver_number,lap_number,stop_duration,pit_duration",
            "session_key": f"eq.{session_key}",
            "order": "lap_number.asc",
        },
        200,
    )


def _lap_rows(session_key: int, driver_numbers: list[int]) -> list[dict[str, Any]]:
    if not driver_numbers:
        return []
    if len(driver_numbers) == 1:
        driver_filter = f"eq.{driver_numbers[0]}"
    else:
        driver_filter = "in.(" + ",".join(str(number) for number in driver_numbers) + ")"
    return _rest(
        "openf1_laps",
        {
            "select": (
                "driver_number,lap_number,lap_duration,duration_sector_1,"
                "duration_sector_2,duration_sector_3,is_pit_out_lap"
            ),
            "session_key": f"eq.{session_key}",
            "driver_number": driver_filter,
            "order": "lap_number.asc",
        },
    )


def _pass_counts(session_key: int) -> dict[int, int]:
    rows = _rest(
        "openf1_overtakes",
        {
            "select": "overtaking_driver_number",
            "session_key": f"eq.{session_key}",
        },
    )
    counts: dict[int, int] = {}
    for row in rows:
        number = row.get("overtaking_driver_number")
        if number is None:
            continue
        counts[int(number)] = counts.get(int(number), 0) + 1
    return counts


def _weather_summary(session_key: int) -> dict[str, Any]:
    rows = _page(
        "openf1_weather",
        {
            "select": "air_temperature,track_temperature,humidity,rainfall,wind_speed",
            "session_key": f"eq.{session_key}",
        },
        1000,
    )
    if not rows:
        return {"rows": 0}
    summary: dict[str, Any] = {"rows": len(rows)}
    for key in ("air_temperature", "track_temperature", "humidity", "wind_speed"):
        values = [row[key] for row in rows if isinstance(row.get(key), (int, float))]
        if key in ("air_temperature", "track_temperature"):
            values = [value for value in values if value > 0]
        if values:
            summary[f"{key}_min"] = round(min(values), 1)
            summary[f"{key}_max"] = round(max(values), 1)
    summary["rainfall"] = any(row.get("rainfall") not in (None, 0) for row in rows)
    return summary


def _weather_line(summary: dict[str, Any]) -> str:
    if not summary or not summary.get("rows"):
        return "No weather rows for this session."
    parts = []
    if "air_temperature_min" in summary:
        parts.append(f"Air {summary['air_temperature_min']:.0f}–{summary['air_temperature_max']:.0f}°C")
    if "track_temperature_min" in summary:
        parts.append(f"track {summary['track_temperature_min']:.0f}–{summary['track_temperature_max']:.0f}°C")
    parts.append("Rain" if summary.get("rainfall") else "No rain")
    return ", ".join(parts)


def _race_highlights(session_key: int) -> list[dict[str, Any]]:
    columns = "date,category,message,flag,scope,driver_number,lap_number"
    flagged = _page(
        "openf1_race_control",
        {
            "select": columns,
            "session_key": f"eq.{session_key}",
            "flag": "not.is.null",
            "order": "date.asc",
        },
        40,
    )
    safety = _page(
        "openf1_race_control",
        {
            "select": columns,
            "session_key": f"eq.{session_key}",
            "message": "ilike.*SAFETY*",
            "order": "date.asc",
        },
        20,
    )
    seen: set[tuple[Any, Any]] = set()
    highlights = []
    for row in flagged + safety:
        key = (row.get("date"), row.get("message"))
        if key in seen:
            continue
        seen.add(key)
        highlights.append(
            {
                "date": row.get("date"),
                "category": row.get("category"),
                "flag": row.get("flag"),
                "message": row.get("message"),
                "lap_number": row.get("lap_number"),
                "driver_number": row.get("driver_number"),
            }
        )
    return highlights


def _radio(session_key: int, driver_number: int | None = None) -> dict[str, Any]:
    params = {"session_key": f"eq.{session_key}"}
    if driver_number is not None:
        params["driver_number"] = f"eq.{driver_number}"
    return {"clips": _count_rows("openf1_team_radio", params), "note": _RADIO_NOTE}


def _telemetry(table: str, session_key: int) -> dict[str, Any]:
    count = _count_rows(table, {"session_key": f"eq.{session_key}"})
    if count == 0:
        return {"loaded": False, "rows": 0, "note": _EMPTY_TELEMETRY}
    return {"loaded": True, "rows": count}


def _telemetry_note(car: dict[str, Any], location: dict[str, Any]) -> str:
    parts = []
    for label, status in (("Car data", car), ("Location", location)):
        if status.get("loaded"):
            parts.append(f"{label} has {status['rows']} rows.")
        else:
            parts.append(f"{label} was not loaded.")
    return " ".join(parts)


def _sector_medians(laps: list[dict[str, Any]], stints: list[dict[str, Any]]) -> list[dict[str, Any]]:
    ordered = sorted(stints, key=lambda row: row.get("stint_number") or 0)
    buckets: dict[str, dict[str, Any]] = {}
    for lap in laps:
        if lap.get("is_pit_out_lap"):
            continue
        lap_number = lap.get("lap_number")
        if not isinstance(lap_number, int):
            continue
        best_start = -1
        compound = None
        for stint in ordered:
            start = stint.get("lap_start")
            end = stint.get("lap_end")
            if not isinstance(start, int) or lap_number < start or start < best_start:
                continue
            if end is None or (isinstance(end, int) and lap_number <= end):
                compound = stint.get("compound") or "Unknown"
                best_start = start
        if compound is None:
            continue
        bucket = buckets.setdefault(compound, {"s1": [], "s2": [], "s3": [], "laps": 0})
        bucket["laps"] += 1
        for source, dest in (
            ("duration_sector_1", "s1"),
            ("duration_sector_2", "s2"),
            ("duration_sector_3", "s3"),
        ):
            value = lap.get(source)
            if isinstance(value, (int, float)):
                bucket[dest].append(float(value))
    medians = []
    for compound, bucket in buckets.items():
        medians.append(
            {
                "compound": compound,
                "laps": bucket["laps"],
                "sector_1": _median(bucket["s1"]),
                "sector_2": _median(bucket["s2"]),
                "sector_3": _median(bucket["s3"]),
            }
        )
    return medians


def _points_gained(row: dict[str, Any]) -> float | None:
    current = row.get("points_current")
    start = row.get("points_start")
    if isinstance(current, (int, float)) and isinstance(start, (int, float)):
        return current - start
    return None


def _fan_view(
    session_key: int,
    drivers: list[dict[str, Any]],
    names: dict[int, str],
    sessions: list[dict[str, Any]] | None = None,
    session_type: str | None = None,
) -> dict[str, Any]:
    grid = {
        int(row["driver_number"]): row
        for row in _race_grid(session_key, sessions or [], session_type)
        if row.get("driver_number") is not None
    }
    results = {
        int(row["driver_number"]): row
        for row in _result_rows(session_key)
        if row.get("driver_number") is not None
    }
    champs = {
        int(row["driver_number"]): row
        for row in _championship_rows(session_key)
        if row.get("driver_number") is not None
    }
    passes = _pass_counts(session_key)
    field = []
    for driver in drivers:
        number = driver.get("driver_number")
        if number is None:
            continue
        number = int(number)
        result = results.get(number) or {}
        start = grid.get(number) or {}
        champ = champs.get(number) or {}
        status = _result_status(result)
        finish = result.get("position")
        grid_pos = start.get("position")
        places = None
        if status is None and isinstance(finish, int) and isinstance(grid_pos, int):
            places = grid_pos - finish
        field.append(
            {
                "driver_number": number,
                "full_name": names.get(number, f"#{number}"),
                "team_name": driver.get("team_name") or "",
                "grid": grid_pos,
                "finish": finish,
                "status": status,
                "places": places,
                "passes": passes.get(number, 0),
                "points": champ.get("points_current"),
                "points_gained": _points_gained(champ),
                "championship_position": champ.get("position_current"),
            }
        )
    field.sort(
        key=lambda row: (
            row["status"] is not None or not isinstance(row["finish"], int),
            row["finish"] if isinstance(row["finish"], int) else 999,
            row["full_name"],
        )
    )
    standings = [
        {
            "full_name": names.get(int(row["driver_number"]), f"#{row['driver_number']}"),
            "position_current": row.get("position_current"),
            "points_current": row.get("points_current"),
        }
        for row in _championship_rows(session_key)
        if row.get("driver_number") is not None
    ]
    classified = any(row["finish"] is not None or row["status"] for row in field)
    return {
        "field": field,
        "standings": standings,
        "note": "" if classified else "No classified results for this session.",
    }


def _journalist_view(session_key: int, names: dict[int, str]) -> dict[str, Any]:
    podium = []
    for row in _result_rows(session_key):
        if row.get("position") not in (1, 2, 3) or _result_status(row):
            continue
        number = row.get("driver_number")
        podium.append(
            {
                "position": row["position"],
                "driver_name": names.get(int(number), f"#{number}") if number is not None else "",
            }
        )
    podium.sort(key=lambda row: row["position"])
    scored = []
    for row in _championship_rows(session_key):
        gained = _points_gained(row)
        if gained is None:
            continue
        number = row.get("driver_number")
        scored.append(
            {
                "full_name": names.get(int(number), f"#{number}") if number is not None else "",
                "points": gained,
            }
        )
    scored.sort(key=lambda row: row["points"], reverse=True)
    weather = _weather_summary(session_key)
    highlights = _race_highlights(session_key)
    return {
        "podium": podium,
        "round_points": scored,
        "weather": weather,
        "weather_line": _weather_line(weather),
        "race_control": highlights[:20],
        "notes": {
            "podium": "" if podium else "No podium for this session.",
            "round_points": "" if scored else "No championship rows for this session.",
            "race_control": "" if highlights else "No flag or safety car messages for this session.",
        },
    }


def _chart_laps(rows: list[dict[str, Any]], names: dict[int, str]) -> list[dict[str, Any]]:
    laps = []
    for row in rows:
        if row.get("is_pit_out_lap") or not isinstance(row.get("lap_duration"), (int, float)):
            continue
        number = row.get("driver_number")
        if number is None:
            continue
        number = int(number)
        laps.append(
            {
                "driver_number": number,
                "driver_name": names.get(number, f"#{number}"),
                "lap_number": row.get("lap_number"),
                "lap_duration": row.get("lap_duration"),
            }
        )
    return laps


def _engineer_view(
    session_key: int,
    drivers: list[dict[str, Any]],
    names: dict[int, str],
    driver_number: int | None,
) -> dict[str, Any]:
    driver = _pick_driver(drivers, driver_number)
    if driver is None:
        return {"driver": None, "teammate": None, "stints": [], "pits": [], "laps": [], "note": "No drivers for this session."}
    mate = _teammate(drivers, driver)
    number = int(driver["driver_number"])
    numbers = [number] + ([int(mate["driver_number"])] if mate and mate.get("driver_number") is not None else [])
    only = set(numbers)
    stints = _label(_stint_rows(session_key), names, only=only)
    stints.sort(key=lambda row: (0 if row.get("driver_number") == number else 1, row.get("stint_number") or 0))
    pits = _label(_pit_rows(session_key), names, only=only)
    pits.sort(key=lambda row: (0 if row.get("driver_number") == number else 1, row.get("lap_number") or 0))
    laps = _chart_laps(_lap_rows(session_key, numbers), names)
    return {
        "driver_number": number,
        "driver": _public_driver(driver),
        "teammate": _public_driver(mate),
        "stints": stints,
        "pits": pits,
        "laps": laps,
        "note": "" if laps else "No lap times for this driver.",
    }


def _analyst_view(
    session_key: int,
    drivers: list[dict[str, Any]],
    names: dict[int, str],
    driver_number: int | None,
) -> dict[str, Any]:
    driver = _pick_driver(drivers, driver_number)
    if driver is None:
        return {
            "driver": None,
            "sectors": [],
            "weather_line": "No weather rows for this session.",
            "telemetry_note": "Car data was not loaded. Location was not loaded.",
            "note": "No drivers for this session.",
        }
    number = int(driver["driver_number"])
    laps = _lap_rows(session_key, [number])
    stints = [row for row in _stint_rows(session_key) if row.get("driver_number") == number]
    weather = _weather_summary(session_key)
    car = _telemetry("openf1_car_data", session_key)
    location = _telemetry("openf1_location", session_key)
    medians = _sector_medians(laps, stints)
    return {
        "driver_number": number,
        "driver": _public_driver(driver),
        "sectors": medians,
        "weather": weather,
        "weather_line": _weather_line(weather),
        "car_data": car,
        "location": location,
        "telemetry_note": _telemetry_note(car, location),
        "note": "" if medians else "No sector times for this driver.",
    }


def _frame(ctx: dict[str, Any], role: str, drivers: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "role": role,
        "label": _roles[role]["label"],
        "brief": _roles[role].get("brief") or "",
        "years": ctx["years"],
        "year": ctx["year"],
        "season_meetings": ctx["season_meetings"],
        "meeting": _public_meeting(ctx["meeting"]),
        "session": _public_session(ctx["session"]),
        "session_note": ctx["session_note"],
        "drivers": [
            {
                "driver_number": row.get("driver_number"),
                "full_name": row.get("full_name"),
                "name_acronym": row.get("name_acronym"),
                "team_name": row.get("team_name"),
            }
            for row in drivers
        ],
    }


def _season_timeline(year: int | None) -> list[dict[str, Any]]:
    return [
        {
            "meeting_key": row.get("meeting_key"),
            "meeting_name": row.get("meeting_name"),
            "date_start": row.get("date_start"),
            "date_end": row.get("date_end"),
            "circuit_short_name": row.get("circuit_short_name"),
            "location": row.get("location"),
            "country_name": row.get("country_name"),
            "is_cancelled": row.get("is_cancelled"),
        }
        for row in stored_meetings()
        if year is None or row.get("year") == year
    ]


def _standings_for(session_key: int, names: dict[int, str]) -> list[dict[str, Any]]:
    rows = []
    for item in _championship_rows(session_key):
        number = item.get("driver_number")
        if number is None:
            continue
        number = int(number)
        rows.append(
            {
                "driver_number": number,
                "full_name": names.get(number) or _lookup_name(number) or f"#{number}",
                "points_current": item.get("points_current") or 0,
            }
        )
    return rows


def board(
    role: str,
    year: int | None,
    meeting_key: int | None,
    driver_number: int | None,
) -> dict[str, Any]:
    if role not in PUBLIC_ROLES:
        raise ValueError(f"Unknown view: {role}")
    ctx = _resolve_weekend(year, meeting_key)
    session = ctx["session"]
    drivers = _session_drivers(int(session["session_key"])) if session and session.get("session_key") is not None else []
    payload = _frame(ctx, role, drivers)
    payload["meetings"] = _season_timeline(ctx["year"])
    page_meeting = (ctx["meeting"] or {}).get("meeting_key")
    _bind_race(payload, ctx["year"], int(page_meeting) if page_meeting is not None else None)
    race = payload.get("race") or {}
    payload["championship"] = race.get("standings") or []
    payload["standings_note"] = race.get("standings_note") or "No championship rows for this race."
    if session is None or session.get("session_key") is None:
        payload["note"] = ctx["session_note"]
        return payload
    session_key = int(session["session_key"])
    names = _names(drivers)
    champ_numbers = {
        int(row["driver_number"])
        for row in _championship_rows(session_key)
        if row.get("driver_number") is not None
    }
    names = _with_known_names(names, champ_numbers)
    if role == "fan":
        payload.update(_fan_view(session_key, drivers, names, ctx["sessions"], session.get("session_type")))
    elif role == "journalist":
        payload.update(_journalist_view(session_key, names))
    elif role == "race_engineer":
        payload.update(_engineer_view(session_key, drivers, names, driver_number))
    else:
        payload.update(_analyst_view(session_key, drivers, names, driver_number))
    return payload


def _driver_rows(drivers: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "driver_number": row.get("driver_number"),
            "full_name": row.get("full_name"),
            "team_name": row.get("team_name"),
        }
        for row in drivers
    ]


def role_facts(role: str, meeting_key: int, driver_number: int | None) -> dict[str, Any]:
    """Bounded rows for one personality. No position or interval streams, and no radio transcripts."""
    if role not in PUBLIC_ROLES:
        raise ValueError(f"Unknown personality: {role}")
    ctx = _resolve_weekend(None, meeting_key)
    meeting = _public_meeting(ctx["meeting"])
    session = _public_session(ctx["session"])
    pack: dict[str, Any] = {
        "meeting": meeting,
        "session": session,
        "session_note": ctx["session_note"],
        "sessions": [_public_session(row) for row in ctx["sessions"]],
    }
    if ctx["session"] is None or ctx["session"].get("session_key") is None:
        return pack
    session_key = int(ctx["session"]["session_key"])
    drivers = _session_drivers(session_key)
    names = _names(drivers)
    champ_numbers = {
        int(row["driver_number"])
        for row in _championship_rows(session_key)
        if row.get("driver_number") is not None
    }
    names = _with_known_names(names, champ_numbers)
    pack["drivers"] = _driver_rows(drivers)
    if role == "fan":
        pack["focus"] = "the field"
        pack.update(
            _fan_view(session_key, drivers, names, ctx["sessions"], ctx["session"].get("session_type"))
        )
        pack["starting_grid"] = _label(
            _race_grid(session_key, ctx["sessions"], ctx["session"].get("session_type")),
            names,
        )
        pack["session_result"] = _label(_result_rows(session_key), names)
        pack["championship_drivers"] = _label(_championship_rows(session_key), names)
        overtakes = _page(
            "openf1_overtakes",
            {
                "select": "date,overtaking_driver_number,overtaken_driver_number,position",
                "session_key": f"eq.{session_key}",
                "order": "date.asc",
            },
            200,
        )
        pack["overtakes"] = _label_overtakes(overtakes, names)
        pack["race_control"] = _race_highlights(session_key)
        pack["team_radio"] = _radio(session_key)
    elif role == "journalist":
        pack["focus"] = "whole session"
        pack.update(_journalist_view(session_key, names))
        pack["starting_grid"] = _label(
            _race_grid(session_key, ctx["sessions"], ctx["session"].get("session_type")),
            names,
        )
        pack["session_result"] = _label(_result_rows(session_key), names)
        pack["championship_drivers"] = _label(_championship_rows(session_key), names)
        pack["championship_teams"] = _rest(
            "openf1_championship_teams",
            {
                "select": "team_name,position_start,position_current,points_start,points_current",
                "session_key": f"eq.{session_key}",
                "order": "position_current.asc",
            },
        )
        overtakes = _page(
            "openf1_overtakes",
            {
                "select": "date,overtaking_driver_number,overtaken_driver_number,position",
                "session_key": f"eq.{session_key}",
                "order": "date.asc",
            },
            200,
        )
        pack["overtakes"] = _label_overtakes(overtakes, names)
        pack["pit"] = _label(_pit_rows(session_key), names)[:80]
        pack["race_control"] = _race_highlights(session_key)
        pack["team_radio"] = _radio(session_key)
    elif role == "race_engineer":
        view = _engineer_view(session_key, drivers, names, driver_number)
        number = view.get("driver_number")
        mate = view.get("teammate") or {}
        numbers = [number] if number is not None else []
        if mate.get("driver_number") is not None:
            numbers.append(int(mate["driver_number"]))
        only = set(numbers)
        pack["focus"] = "one car and teammate"
        pack["driver"] = view.get("driver")
        pack["teammate"] = view.get("teammate")
        pack["laps"] = _lap_rows(session_key, numbers) if numbers else []
        pack["stints"] = view.get("stints")
        pack["pit"] = view.get("pits")
        pack["starting_grid"] = _label(
            _race_grid(session_key, ctx["sessions"], ctx["session"].get("session_type")),
            names,
            only=only,
        )
        pack["session_result"] = _label(_result_rows(session_key), names, only=only)
        pack["weather"] = _weather_summary(session_key)
        pack["team_radio"] = _radio(session_key, int(number) if number is not None else None)
        highlights = _race_highlights(session_key)
        if number is not None:
            highlights = [
                row
                for row in highlights
                if row.get("driver_number") in (None, number) or row.get("flag") or row.get("driver_number") == number
            ]
        pack["race_control"] = highlights
        pack["car_data"] = _telemetry("openf1_car_data", session_key)
    else:
        view = _analyst_view(session_key, drivers, names, driver_number)
        number = view.get("driver_number")
        pack["focus"] = "one car"
        pack["driver"] = view.get("driver")
        pack["laps"] = _lap_rows(session_key, [int(number)]) if number is not None else []
        pack["stints"] = _label(_stint_rows(session_key), names, only={int(number)} if number is not None else set())
        pack["sector_medians"] = view.get("sectors")
        pack["weather"] = view.get("weather")
        pack["pit"] = _label(_pit_rows(session_key), names, only={int(number)} if number is not None else set())
        pack["car_data"] = view.get("car_data")
        pack["location"] = view.get("location")
    return pack


def _role_context(role_id: str) -> dict[str, Any]:
    role = _roles[role_id]
    excluded = set(role.get("excluded") or [])
    entities = []
    for entity in _ontology["entities"]:
        if entity["id"] not in _entity_ids or entity["id"] in excluded:
            continue
        row = {"id": entity["id"], "description": entity["description"], "table": entity["table"]}
        if entity.get("attribute_details"):
            row["attributes"] = _attribute_summary(entity)
        entities.append(row)
    edges = []
    for edge in _ontology["edges"]:
        if role_id not in (edge.get("roles") or []):
            continue
        if edge["from"] not in _entity_ids or edge["to"] not in _entity_ids:
            continue
        edges.append({"from": edge["from"], "to": edge["to"], "verb": edge["verb"]})
    concepts = [
        {
            "id": concept["id"],
            "label": concept["label"],
            "definition": concept["definition"],
            **({"formula": concept["formula"]} if concept.get("formula") else {}),
        }
        for concept in _ontology["concept_registry"]
        if role_id in (concept.get("roles") or [])
    ]
    return {
        "role": {
            "id": role["id"],
            "label": role["label"],
            "core_question": role.get("core_question"),
            "primary_walk": role.get("primary_walk") or [],
            "excluded": role.get("excluded") or [],
        },
        "entities": entities,
        "edges": edges,
        "concepts": concepts,
    }


def _role_system_prompt(role_id: str) -> str:
    role = _roles[role_id]
    concepts = [concept for concept in _ontology["concept_registry"] if role_id in (concept.get("roles") or [])]
    concept_lines = []
    for concept in concepts:
        formula = f" Formula: {concept['formula']}." if concept.get("formula") else ""
        concept_lines.append(f"- {concept['label']}: {concept['definition']}{formula}")
    excluded = ", ".join(role.get("excluded") or []) or "none"
    walk = "; ".join(role.get("primary_walk") or [])
    lines = [
        f"You are the {role['label']}. {role.get('brief') or ''}".rstrip(),
        f"Core question: {role.get('core_question')}",
        f"Primary walk: {walk}.",
        f"Do not base the answer on these types: {excluded}.",
        "Concepts for this role:",
        *(concept_lines or ["- none"]),
        "Answer from the ontology walk and concepts, the stored fact pack, and general F1 knowledge.",
        "Use the fact pack for lap times, gaps, quotes, incidents, and results. Do not invent those.",
        "When the fact pack does not cover the question, you may use general F1 knowledge, and you must say so in that sentence.",
        "Team radio has no transcript, so do not invent quotes.",
        "If car data or location is not loaded, say the table exists and has no rows. "
        f"That also applies to the types built on them: {', '.join(_empty_entity_ids())}.",
        "Do not mention openf1_api_responses or openf1_ingest_jobs.",
        "Reply with one JSON object and no markdown:",
        '{"answer":"...", "entities":["TypeId"], "edges":[{"from":"TypeId","to":"TypeId","verb":"part_of"}]}',
        "entities must be type ids from the ontology. verb must be the verb of an ontology edge.",
        "edges must be copied from the ontology edges. The answer names the types and edges it used.",
    ]
    return "\n".join(lines)


def _system_prompt() -> str:
    return "\n".join(
        [
            "You answer questions about an F1 race-debrief schema and the stored Meeting rows.",
            "The Meeting rows after the ontology are the race weekends in the database.",
            "When asked which races, Grands Prix, or meetings exist, list those rows for the year asked.",
            "Do not say that no data rows were provided. Do not invent a weekend that is not in the rows.",
            "Do not invent lap times, gaps, quotes, incidents, or results that are not in the rows.",
            "Do not mention openf1_api_responses or openf1_ingest_jobs.",
            "Rows join through each edge's on list: from.column = to.column.",
            "If any of these types is part of the answer, say its table exists and has no rows: "
            f"{', '.join(_empty_entity_ids())}.",
            "Reply with one JSON object and no markdown:",
            '{"answer":"...", "entities":["TypeId"], "edges":[{"from":"TypeId","to":"TypeId","verb":"part_of"}]}',
            "entities must be type ids from the ontology. verb must be an id from verb_registry.",
            "edges must be copied from the ontology edges. The answer names the types and edges it used.",
        ]
    )


def _message_text(message: dict[str, Any]) -> str:
    content = message.get("content")
    if isinstance(content, list):
        content = "".join(
            part.get("text", "") if isinstance(part, dict) else str(part) for part in content
        )
    text = str(content or "").strip()
    if text:
        return text
    for key in ("reasoning", "reasoning_content"):
        extra = message.get(key)
        if isinstance(extra, str) and extra.strip():
            return extra.strip()
    details = message.get("reasoning_details")
    if isinstance(details, list):
        chunks = [
            str(part.get("text") or part.get("summary") or "")
            for part in details
            if isinstance(part, dict)
        ]
        joined = "".join(chunks).strip()
        if joined:
            return joined
    return ""


def _chat(system: str, user: str) -> str:
    key = os.environ.get("OPENROUTER_API_KEY", "").strip()
    base = os.environ.get("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1").rstrip("/")
    model = os.environ.get("OPENROUTER_MODEL", "nvidia/nemotron-3.5-super-vl:free").strip()
    if not key:
        raise RuntimeError("Set OPENROUTER_API_KEY in .env")
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "temperature": 0.2,
        "max_tokens": 4000,
    }
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    last_error = "OpenRouter request failed"
    for _attempt in range(3):
        response = httpx.post(f"{base}/chat/completions", headers=headers, json=payload, timeout=120)
        if response.status_code == 429:
            last_error = "OpenRouter rate limit"
            time.sleep(2)
            continue
        body = response.json()
        if response.status_code != 200:
            err = body.get("error", body)
            message = err.get("message") if isinstance(err, dict) else str(err)
            raise RuntimeError(str(message)[:500])
        message = body["choices"][0].get("message") or {}
        finish = body["choices"][0].get("finish_reason")
        content = _message_text(message)
        if not content:
            fields = ",".join(sorted(message))
            raise RuntimeError(f"OpenRouter returned an empty answer (finish_reason={finish}, fields={fields})")
        return content
    raise RuntimeError(last_error)


def _parse_model_json(content: str) -> dict[str, Any]:
    text = _FENCE.sub("", content.strip()).strip()
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        start = text.find("{")
        end = text.rfind("}")
        if start < 0 or end <= start:
            return {"answer": content.strip(), "entities": [], "edges": []}
        try:
            data = json.loads(text[start : end + 1])
        except json.JSONDecodeError:
            return {"answer": content.strip(), "entities": [], "edges": []}
    if not isinstance(data, dict):
        return {"answer": content.strip(), "entities": [], "edges": []}
    return data


def _accepted(data: dict[str, Any]) -> dict[str, Any]:
    answer = str(data.get("answer") or "").strip()
    if not answer:
        raise RuntimeError("OpenRouter returned an empty answer")
    entities: list[str] = []
    seen: set[str] = set()
    for item in data.get("entities") or []:
        name = str(item)
        if name in _entity_ids and name not in seen:
            seen.add(name)
            entities.append(name)
    edges: list[dict[str, str]] = []
    seen_edges: set[tuple[str, str, str]] = set()
    for edge in data.get("edges") or []:
        if not isinstance(edge, dict):
            continue
        triple = (str(edge.get("from")), str(edge.get("to")), str(edge.get("verb")))
        if triple in _edge_keys and triple not in seen_edges:
            seen_edges.add(triple)
            edges.append({"from": triple[0], "to": triple[1], "verb": triple[2]})
    return {"answer": answer, "entities": entities, "edges": edges}


def answer_question(
    question: str,
    personality: str | None = None,
    meeting_key: int | None = None,
    driver_number: int | None = None,
) -> dict[str, Any]:
    if personality is None:
        meetings = stored_meetings()
        user = "Ontology:\n" + json.dumps(_schema_for_prompt(), ensure_ascii=True)
        user += "\n\nStored Meeting rows:\n" + json.dumps(meetings, ensure_ascii=True)
        user += f"\n\nQuestion: {question}"
        content = _chat(_system_prompt(), user)
        return _accepted(_parse_model_json(content))
    if personality not in PUBLIC_ROLES:
        raise ValueError(f"Unknown personality: {personality}")
    user = "Ontology for this role:\n" + json.dumps(_role_context(personality), ensure_ascii=True)
    if meeting_key is None:
        user += "\n\nStored facts: none. No weekend was selected."
    else:
        facts = role_facts(personality, meeting_key, driver_number)
        user += "\n\nStored facts:\n" + json.dumps(facts, ensure_ascii=True, default=str)
    user += f"\n\nQuestion: {question}"
    content = _chat(_role_system_prompt(personality), user)
    return _accepted(_parse_model_json(content))


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args: Any) -> None:
        return

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, payload: dict[str, Any]) -> None:
        self._send(status, json.dumps(payload).encode(), "application/json")

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path not in ("/overview", "/board", "/race", "/news"):
            self._send(404, b"Not found", "text/plain; charset=utf-8")
            return
        params = parse_qs(parsed.query)
        try:
            if parsed.path == "/news":
                self._json(200, news_feed(_news_limit((params.get("limit") or [""])[0].strip() or None)))
                return
            year = _query_int(params, "year")
            meeting = _query_int(params, "meeting_key")
            if parsed.path == "/race":
                if meeting is None:
                    raise ValueError("meeting_key is required")
                self._json(200, race_focus(meeting))
                return
            if parsed.path == "/overview":
                session_type = (params.get("session_type") or [""])[0].strip() or None
                self._json(200, overview(year, meeting, session_type))
                return
            role = (params.get("role") or [""])[0].strip()
            driver = _query_int(params, "driver_number")
            self._json(200, board(role, year, meeting, driver))
        except ValueError as exc:
            self._json(400, {"error": str(exc)})
        except Exception as exc:
            self._json(500, {"error": str(exc)})

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path != "/ask":
            self._send(404, b"Not found", "text/plain; charset=utf-8")
            return
        length = int(self.headers.get("Content-Length", "0") or "0")
        try:
            payload = json.loads(self.rfile.read(length) or b"{}")
            question = str(payload.get("question") or "").strip()
            if not question:
                raise ValueError("Question is required")
            personality = payload.get("personality")
            if personality is not None:
                personality = str(personality).strip() or None
            meeting_key = payload.get("meeting_key")
            meeting_key = None if meeting_key in (None, "") else int(meeting_key)
            driver_number = payload.get("driver_number")
            driver_number = None if driver_number in (None, "") else int(driver_number)
            result = answer_question(question, personality, meeting_key, driver_number)
        except ValueError as exc:
            self._json(400, {"error": str(exc)})
            return
        except Exception as exc:
            self._json(500, {"error": str(exc)})
            return
        self._json(200, result)


_NEWS_URL = "https://grandprixpicks.com/api/v1/news"


def _news_limit(raw: str | None) -> int:
    if not raw:
        return 5
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError("limit must be a number") from exc
    return min(max(value, 1), 20)


def _story_card(item: dict[str, Any]) -> dict[str, Any] | None:
    status = str(item.get("status") or "published")
    if status.lower() == "retracted":
        return None
    source = item.get("source") if isinstance(item.get("source"), dict) else {}
    race = item.get("race") if isinstance(item.get("race"), dict) else {}
    drivers = [
        str(driver["code"])
        for driver in item.get("drivers") or []
        if isinstance(driver, dict) and driver.get("code")
    ]
    return {
        "id": item.get("id"),
        "headline": item.get("headline") or "",
        "body": item.get("body") or "",
        "status": status,
        "topic": item.get("topic") or "",
        "published_at": item.get("publishedAt") or source.get("publishedAt"),
        "race": race.get("name") or "",
        "drivers": drivers,
        "team": item.get("team") or "",
        "source_name": source.get("name") or "",
        "source_url": source.get("url") or item.get("url") or "",
    }


def news_feed(limit: int) -> dict[str, Any]:
    if _demo_mode():
        path = _DEMO_DIR / "news.json"
        if not path.exists():
            raise RuntimeError("DEMO_MODE=1 but demo/news.json is missing. Run scripts/build_demo_snapshot.py")
        stories = json.loads(path.read_text()).get("stories") or []
        return {"stories": stories[:limit], "credit": "Demo stories written from OpenF1 race results."}
    key = os.environ.get("NEWS_API_KEY", "").strip()
    if not key:
        raise RuntimeError("Set NEWS_API_KEY in .env")
    response = httpx.get(
        _NEWS_URL,
        params={"limit": str(limit)},
        headers={"Authorization": f"Bearer {key}", "Accept": "application/json"},
        timeout=30,
        trust_env=False,
    )
    if response.status_code in (401, 403):
        raise RuntimeError("News key was rejected")
    if response.status_code != 200:
        raise RuntimeError(f"News feed failed ({response.status_code})")
    payload = response.json()
    raw = payload.get("data") if isinstance(payload, dict) else payload
    if isinstance(raw, dict):
        raw = raw.get("stories") or raw.get("items") or raw.get("news") or []
    if not isinstance(raw, list):
        raise RuntimeError("News feed did not return a story list")
    return {"stories": [card for item in raw if isinstance(item, dict) and (card := _story_card(item))]}


def main() -> None:
    load_dotenv(ROOT / ".env")
    load_ontology()
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"Ontology questions: http://{HOST}:{PORT}/ask", flush=True)
    print(f"Public board: http://{HOST}:{PORT}/board", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("stopped", flush=True)
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
