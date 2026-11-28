"""Race debrief orchestrator.

Four personalities each see only the tables named in debrief_info/personalty.md.
An editor call then combines their answers. The OpenRouter key never leaves this process.
"""

from __future__ import annotations

import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import httpx
from postgrest.exceptions import APIError

PERSONALITIES: tuple[dict[str, str], ...] = (
    {
        "id": "journalist",
        "title": "Journalist",
        "brief": "Story of the weekend for a general reader.",
    },
    {
        "id": "race_engineer",
        "title": "Race engineer",
        "brief": "One car's execution: pace, tyres, stops, and traffic.",
    },
    {
        "id": "technical_analyst",
        "title": "Technical analyst",
        "brief": "Where time was gained or lost, and how the car behaved.",
    },
    {
        "id": "fan",
        "title": "Fan",
        "brief": "What happened to the drivers they follow.",
    },
)

_LAP_COLUMNS = (
    "session_key,driver_number,lap_number,lap_duration,duration_sector_1,"
    "duration_sector_2,duration_sector_3,i1_speed,i2_speed,st_speed,is_pit_out_lap"
)
_EMPTY_TELEMETRY = "Telemetry was not loaded."
_RADIO_NOTE = "Recording URLs only. No transcript was stored, so do not quote the radio."


def run_debrief(
    supabase: Any,
    *,
    meeting_key: int,
    session_key: int,
    driver_number: int,
    question: str,
) -> dict[str, Any]:
    """Ask every personality, then combine their answers into one debrief."""
    context = _load_context(supabase, meeting_key, session_key, driver_number)
    packs = {
        "journalist": _journalist_pack(supabase, context),
        "race_engineer": _engineer_pack(supabase, context),
        "technical_analyst": _analyst_pack(supabase, context),
        "fan": _fan_pack(supabase, context),
    }
    answers = _ask_personalities(question, packs)
    combined = _combine(question, context, answers)
    return {
        "meeting": _public_meeting(context["meeting"]),
        "session": _public_session(context["session"]),
        "driver": _public_driver(context["driver"]),
        "personalities": answers,
        "debrief": combined,
    }


def list_meetings(supabase: Any) -> list[dict[str, Any]]:
    rows = _rows(
        supabase,
        "openf1_meetings",
        "meeting_key,year,meeting_name,location,circuit_short_name,date_start",
        order="date_start",
        desc=True,
        limit=500,
    )
    return rows


def list_sessions(supabase: Any, meeting_key: int) -> list[dict[str, Any]]:
    return _rows(
        supabase,
        "openf1_sessions",
        "session_key,meeting_key,session_name,session_type,date_start",
        filters={"meeting_key": meeting_key},
        order="date_start",
    )


def list_drivers(supabase: Any, session_key: int) -> list[dict[str, Any]]:
    rows = _rows(
        supabase,
        "openf1_drivers",
        "driver_number,full_name,name_acronym,team_name,team_colour",
        filters={"session_key": session_key},
        order="driver_number",
    )
    return rows


def _load_context(supabase: Any, meeting_key: int, session_key: int, driver_number: int) -> dict[str, Any]:
    meeting = _one(
        supabase,
        "openf1_meetings",
        "meeting_key,year,meeting_name,meeting_official_name,country_name,location,circuit_short_name,date_start",
        {"meeting_key": meeting_key},
    )
    if meeting is None:
        raise LookupError(f"No meeting {meeting_key}")
    session = _one(
        supabase,
        "openf1_sessions",
        "session_key,meeting_key,session_name,session_type,date_start,circuit_short_name,country_name",
        {"session_key": session_key},
    )
    if session is None or session.get("meeting_key") != meeting_key:
        raise LookupError(f"Session {session_key} is not part of meeting {meeting_key}")
    sessions = list_sessions(supabase, meeting_key)
    drivers = _rows(
        supabase,
        "openf1_drivers",
        "driver_number,first_name,last_name,full_name,name_acronym,broadcast_name,team_name,team_colour,country_code,headshot_url",
        filters={"session_key": session_key},
        order="driver_number",
    )
    driver = next((row for row in drivers if row.get("driver_number") == driver_number), None)
    if driver is None:
        raise LookupError(f"Driver {driver_number} is not in session {session_key}")
    teammate = next(
        (
            row
            for row in drivers
            if row.get("team_name") == driver.get("team_name") and row.get("driver_number") != driver_number
        ),
        None,
    )
    return {
        "meeting": meeting,
        "session": session,
        "sessions": sessions,
        "drivers": drivers,
        "driver": driver,
        "teammate": teammate,
        "names": {row["driver_number"]: row.get("full_name") or row.get("name_acronym") for row in drivers},
    }


def _journalist_pack(supabase: Any, context: dict[str, Any]) -> dict[str, Any]:
    session_key = context["session"]["session_key"]
    names = context["names"]
    return {
        "focus": "whole session",
        "meeting": _public_meeting(context["meeting"]),
        "sessions": context["sessions"],
        "drivers": [_public_driver(row) for row in context["drivers"]],
        "starting_grid": _label_drivers(
            _rows(
                supabase,
                "openf1_starting_grid",
                "position,driver_number,lap_duration",
                filters={"session_key": session_key},
                order="position",
            ),
            names,
        ),
        "session_result": _label_drivers(
            _rows(
                supabase,
                "openf1_session_result",
                "driver_number,position,duration,gap_to_leader,number_of_laps,dnf,dns,dsq",
                filters={"session_key": session_key},
                order="position",
            ),
            names,
        ),
        "championship_drivers": _label_drivers(
            _rows(
                supabase,
                "openf1_championship_drivers",
                "driver_number,position_start,position_current,points_start,points_current",
                filters={"session_key": session_key},
                order="position_current",
            ),
            names,
        ),
        "championship_teams": _rows(
            supabase,
            "openf1_championship_teams",
            "team_name,position_start,position_current,points_start,points_current",
            filters={"session_key": session_key},
            order="position_current",
        ),
        "overtakes": _label_overtakes(
            _rows(
                supabase,
                "openf1_overtakes",
                "date,overtaking_driver_number,overtaken_driver_number,position",
                filters={"session_key": session_key},
                order="date",
                limit=200,
            ),
            names,
        ),
        "race_control": _race_control(supabase, session_key),
        "pit": _label_drivers(
            _rows(
                supabase,
                "openf1_pit",
                "driver_number,lap_number,stop_duration,pit_duration",
                filters={"session_key": session_key},
                order="lap_number",
                limit=200,
            ),
            names,
        ),
        "weather": _weather_summary(supabase, session_key),
        "team_radio": {
            "clips": _count(supabase, "openf1_team_radio", session_key=session_key),
            "note": _RADIO_NOTE,
        },
    }


def _engineer_pack(supabase: Any, context: dict[str, Any]) -> dict[str, Any]:
    session_key = context["session"]["session_key"]
    driver = context["driver"]
    number = driver["driver_number"]
    teammate = context["teammate"]
    numbers = [number] + ([teammate["driver_number"]] if teammate else [])
    names = context["names"]
    return {
        "focus": "one car and teammate",
        "meeting": _public_meeting(context["meeting"]),
        "session": _public_session(context["session"]),
        "driver": _public_driver(driver),
        "teammate": _public_driver(teammate) if teammate else None,
        "laps": _laps_for(supabase, session_key=session_key, driver_numbers=numbers),
        "stints": _label_drivers(
            _rows(
                supabase,
                "openf1_stints",
                "driver_number,stint_number,compound,lap_start,lap_end,tyre_age_at_start",
                filters={"session_key": session_key},
                order="stint_number",
            ),
            names,
            only=set(numbers),
        ),
        "pit": _label_drivers(
            _rows(
                supabase,
                "openf1_pit",
                "driver_number,lap_number,stop_duration,lane_duration,pit_duration",
                filters={"session_key": session_key},
                order="lap_number",
            ),
            names,
            only=set(numbers),
        ),
        "starting_grid": _label_drivers(
            _rows(
                supabase,
                "openf1_starting_grid",
                "position,driver_number,lap_duration",
                filters={"session_key": session_key},
                order="position",
            ),
            names,
            only=set(numbers),
        ),
        "session_result": _label_drivers(
            _rows(
                supabase,
                "openf1_session_result",
                "driver_number,position,duration,gap_to_leader,number_of_laps,dnf,dns,dsq",
                filters={"session_key": session_key},
            ),
            names,
            only=set(numbers),
        ),
        "intervals": _edge_samples(
            supabase,
            "openf1_intervals",
            "date,driver_number,interval,gap_to_leader",
            {"session_key": session_key, "driver_number": number},
        ),
        "position": _edge_samples(
            supabase,
            "openf1_position",
            "date,driver_number,position",
            {"session_key": session_key, "driver_number": number},
        ),
        "race_control": _race_control(supabase, session_key, driver_number=number, flags_only_extra=True),
        "weather": _weather_summary(supabase, session_key),
        "team_radio": {
            "clips": _count(supabase, "openf1_team_radio", session_key=session_key, driver_number=number),
            "note": _RADIO_NOTE,
        },
        "car_data": _telemetry_status(supabase, "openf1_car_data", session_key),
    }


def _analyst_pack(supabase: Any, context: dict[str, Any]) -> dict[str, Any]:
    meeting_key = context["meeting"]["meeting_key"]
    session_key = context["session"]["session_key"]
    number = context["driver"]["driver_number"]
    session_names = {row["session_key"]: row.get("session_name") for row in context["sessions"]}
    laps = _rows(
        supabase,
        "openf1_laps",
        _LAP_COLUMNS,
        filters={"meeting_key": meeting_key, "driver_number": number},
        order="lap_number",
        limit=1000,
    )
    for row in laps:
        row["session_name"] = session_names.get(row.get("session_key"))
    stints = _rows(
        supabase,
        "openf1_stints",
        "session_key,driver_number,stint_number,compound,lap_start,lap_end,tyre_age_at_start",
        filters={"meeting_key": meeting_key, "driver_number": number},
        order="stint_number",
        limit=200,
    )
    for row in stints:
        row["session_name"] = session_names.get(row.get("session_key"))
    return {
        "focus": "one car across the weekend",
        "meeting": _public_meeting(context["meeting"]),
        "sessions": context["sessions"],
        "driver": _public_driver(context["driver"]),
        "laps": laps,
        "best_lap_by_session": _best_laps(laps),
        "stints": stints,
        "starting_grid": _label_drivers(
            _rows(
                supabase,
                "openf1_starting_grid",
                "position,driver_number,lap_duration",
                filters={"session_key": session_key},
                order="position",
            ),
            context["names"],
            only={number},
        ),
        "weather_by_session": [
            {"session_name": row.get("session_name"), **_weather_summary(supabase, row["session_key"])}
            for row in context["sessions"]
        ],
        "pit": _label_drivers(
            _rows(
                supabase,
                "openf1_pit",
                "driver_number,lap_number,stop_duration,pit_duration",
                filters={"session_key": session_key, "driver_number": number},
                order="lap_number",
            ),
            context["names"],
        ),
        "intervals": _edge_samples(
            supabase,
            "openf1_intervals",
            "date,interval,gap_to_leader",
            {"session_key": session_key, "driver_number": number},
        ),
        "car_data": _telemetry_status(supabase, "openf1_car_data", session_key),
        "location": _telemetry_status(supabase, "openf1_location", session_key),
    }


def _fan_pack(supabase: Any, context: dict[str, Any]) -> dict[str, Any]:
    session_key = context["session"]["session_key"]
    number = context["driver"]["driver_number"]
    names = context["names"]
    overtakes = _rows(
        supabase,
        "openf1_overtakes",
        "date,overtaking_driver_number,overtaken_driver_number,position",
        filters={"session_key": session_key},
        order="date",
        limit=300,
    )
    involved = [
        row
        for row in overtakes
        if row.get("overtaking_driver_number") == number or row.get("overtaken_driver_number") == number
    ]
    return {
        "focus": "one driver",
        "driver": _public_driver(context["driver"]),
        "meeting": _public_meeting(context["meeting"]),
        "sessions": context["sessions"],
        "starting_grid": _label_drivers(
            _rows(
                supabase,
                "openf1_starting_grid",
                "position,driver_number,lap_duration",
                filters={"session_key": session_key},
                order="position",
            ),
            names,
        ),
        "session_result": _label_drivers(
            _rows(
                supabase,
                "openf1_session_result",
                "driver_number,position,duration,gap_to_leader,number_of_laps,dnf,dns,dsq",
                filters={"session_key": session_key},
                order="position",
            ),
            names,
        ),
        "overtakes": _label_overtakes(involved, names),
        "team_radio": {
            "clips": _count(supabase, "openf1_team_radio", session_key=session_key, driver_number=number),
            "note": _RADIO_NOTE,
        },
        "race_control": _race_control(supabase, session_key, driver_number=number),
        "championship_drivers": _label_drivers(
            _rows(
                supabase,
                "openf1_championship_drivers",
                "driver_number,position_start,position_current,points_start,points_current",
                filters={"session_key": session_key},
                order="position_current",
            ),
            names,
        ),
        "championship_teams": _rows(
            supabase,
            "openf1_championship_teams",
            "team_name,position_start,position_current,points_start,points_current",
            filters={"session_key": session_key},
            order="position_current",
        ),
    }


def _ask_personalities(question: str, packs: dict[str, dict[str, Any]]) -> dict[str, str]:
    by_id = {item["id"]: item for item in PERSONALITIES}

    def ask(personality_id: str) -> tuple[str, str]:
        personality = by_id[personality_id]
        system = (
            f"You are the {personality['title']}. {personality['brief']} "
            "Use only the JSON facts. If a list is empty, or a note says telemetry was not loaded, say so. "
            "Team radio has no transcript, so do not invent quotes. Do not invent lap times, gaps, or incidents."
        )
        user = f"Question: {question}\n\nFacts:\n{_dump(packs[personality_id])}"
        return personality_id, _chat(system, user)

    answers: dict[str, str] = {}
    with ThreadPoolExecutor(max_workers=4) as pool:
        for personality_id, text in pool.map(ask, [item["id"] for item in PERSONALITIES]):
            answers[personality_id] = text
    return answers


def _combine(question: str, context: dict[str, Any], answers: dict[str, str]) -> str:
    sections = "\n\n".join(
        f"## {item['title']}\n{answers.get(item['id'], '')}" for item in PERSONALITIES
    )
    system = (
        "You are the debrief editor. Combine the four personality answers into one debrief. "
        "Start with a short lead, then one section each for Journalist, Race engineer, Technical analyst, and Fan. "
        "Do not add facts that none of them stated."
    )
    user = (
        f"Question: {question}\n"
        f"Meeting: {_public_meeting(context['meeting'])}\n"
        f"Session: {_public_session(context['session'])}\n"
        f"Driver: {_public_driver(context['driver'])}\n\n"
        f"{sections}"
    )
    return _chat(system, user)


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
        "temperature": 0.3,
        "max_tokens": 1200,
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
        content = body["choices"][0]["message"].get("content")
        if not content:
            raise RuntimeError("OpenRouter returned an empty answer")
        return str(content).strip()
    raise RuntimeError(last_error)


def _execute(query: Any) -> Any:
    """Retry while PostgREST reloads its schema cache after the database wakes."""
    last: Exception | None = None
    for attempt in range(6):
        try:
            return query.execute()
        except APIError as exc:
            last = exc
            payload = exc.args[0] if exc.args else {}
            code = payload.get("code") if isinstance(payload, dict) else None
            if code != "PGRST002" or attempt == 5:
                raise
            time.sleep(3)
    raise last or RuntimeError("Supabase request failed")


def _rows(
    supabase: Any,
    table: str,
    columns: str,
    *,
    filters: dict[str, Any] | None = None,
    order: str | None = None,
    desc: bool = False,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    query = supabase.table(table).select(columns)
    for key, value in (filters or {}).items():
        query = query.eq(key, value)
    if order:
        query = query.order(order, desc=desc)
    if limit:
        query = query.limit(limit)
    return _execute(query).data or []


def _one(supabase: Any, table: str, columns: str, filters: dict[str, Any]) -> dict[str, Any] | None:
    rows = _rows(supabase, table, columns, filters=filters, limit=1)
    return rows[0] if rows else None


def _count(supabase: Any, table: str, **filters: Any) -> int:
    query = supabase.table(table).select("session_key", count="exact")
    for key, value in filters.items():
        query = query.eq(key, value)
    result = _execute(query.limit(1))
    return int(result.count or 0)


def _telemetry_status(supabase: Any, table: str, session_key: int) -> dict[str, Any]:
    count = _count(supabase, table, session_key=session_key)
    if count == 0:
        return {"loaded": False, "note": _EMPTY_TELEMETRY}
    return {"loaded": True, "rows": count}


def _weather_summary(supabase: Any, session_key: int) -> dict[str, Any]:
    rows = _rows(
        supabase,
        "openf1_weather",
        "air_temperature,track_temperature,humidity,rainfall,wind_speed,wind_direction",
        filters={"session_key": session_key},
        limit=1000,
    )
    if not rows:
        return {"rows": 0}
    summary: dict[str, Any] = {"rows": len(rows)}
    for key in ("air_temperature", "track_temperature", "humidity", "wind_speed"):
        values = [row[key] for row in rows if isinstance(row.get(key), (int, float))]
        if values:
            summary[f"{key}_min"] = min(values)
            summary[f"{key}_max"] = max(values)
    summary["rainfall"] = any(row.get("rainfall") not in (None, 0) for row in rows)
    return summary


def _edge_samples(supabase: Any, table: str, columns: str, filters: dict[str, Any]) -> dict[str, Any]:
    query = supabase.table(table).select(columns, count="exact")
    for key, value in filters.items():
        query = query.eq(key, value)
    counted = _execute(query.order("date").limit(1))
    total = int(counted.count or 0)
    if total == 0:
        return {"count": 0, "samples": []}
    samples = list(counted.data or [])
    if total > 2:
        middle = supabase.table(table).select(columns)
        for key, value in filters.items():
            middle = middle.eq(key, value)
        mid_rows = _execute(middle.order("date").range(total // 2, total // 2)).data or []
        samples.extend(mid_rows)
    if total > 1:
        last = supabase.table(table).select(columns)
        for key, value in filters.items():
            last = last.eq(key, value)
        last_rows = _execute(last.order("date", desc=True).limit(1)).data or []
        samples.extend(last_rows)
    return {"count": total, "samples": samples}


def _laps_for(supabase: Any, *, session_key: int, driver_numbers: list[int]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for number in driver_numbers:
        rows.extend(
            _rows(
                supabase,
                "openf1_laps",
                _LAP_COLUMNS,
                filters={"session_key": session_key, "driver_number": number},
                order="lap_number",
                limit=200,
            )
        )
    return rows


def _race_control(
    supabase: Any,
    session_key: int,
    *,
    driver_number: int | None = None,
    flags_only_extra: bool = False,
) -> dict[str, Any]:
    columns = "date,category,message,flag,scope,driver_number,lap_number"
    if driver_number is None:
        rows = _rows(
            supabase,
            "openf1_race_control",
            columns,
            filters={"session_key": session_key},
            order="date",
            limit=120,
        )
        return {"count": _count(supabase, "openf1_race_control", session_key=session_key), "messages": rows}

    named = _rows(
        supabase,
        "openf1_race_control",
        columns,
        filters={"session_key": session_key, "driver_number": driver_number},
        order="date",
        limit=80,
    )
    messages = list(named)
    if flags_only_extra:
        flags = _rows(
            supabase,
            "openf1_race_control",
            columns,
            filters={"session_key": session_key},
            order="date",
            limit=200,
        )
        seen = {(row.get("date"), row.get("message")) for row in messages}
        for row in flags:
            if not row.get("flag"):
                continue
            key = (row.get("date"), row.get("message"))
            if key not in seen:
                messages.append(row)
                seen.add(key)
    return {"count": len(messages), "messages": messages}


def _best_laps(laps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    best: dict[int, dict[str, Any]] = {}
    for row in laps:
        if row.get("is_pit_out_lap"):
            continue
        duration = row.get("lap_duration")
        if not isinstance(duration, (int, float)):
            continue
        session_key = row.get("session_key")
        current = best.get(session_key)
        if current is None or duration < current["lap_duration"]:
            best[session_key] = {
                "session_key": session_key,
                "session_name": row.get("session_name"),
                "lap_number": row.get("lap_number"),
                "lap_duration": duration,
            }
    return list(best.values())


def _label_drivers(
    rows: list[dict[str, Any]],
    names: dict[int, str],
    *,
    only: set[int] | None = None,
) -> list[dict[str, Any]]:
    labeled = []
    for row in rows:
        number = row.get("driver_number")
        if only is not None and number not in only:
            continue
        labeled.append({**row, "driver_name": names.get(number)})
    return labeled


def _label_overtakes(rows: list[dict[str, Any]], names: dict[int, str]) -> list[dict[str, Any]]:
    labeled = []
    for row in rows:
        labeled.append(
            {
                **row,
                "overtaking_driver": names.get(row.get("overtaking_driver_number")),
                "overtaken_driver": names.get(row.get("overtaken_driver_number")),
            }
        )
    return labeled


def _public_meeting(meeting: dict[str, Any]) -> dict[str, Any]:
    return {
        "meeting_key": meeting.get("meeting_key"),
        "year": meeting.get("year"),
        "meeting_name": meeting.get("meeting_name"),
        "location": meeting.get("location"),
        "circuit_short_name": meeting.get("circuit_short_name"),
        "date_start": meeting.get("date_start"),
    }


def _public_session(session: dict[str, Any]) -> dict[str, Any]:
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
        "team_colour": driver.get("team_colour"),
        "headshot_url": driver.get("headshot_url"),
    }


def _dump(payload: dict[str, Any]) -> str:
    return json.dumps(payload, default=str, separators=(",", ":"))
