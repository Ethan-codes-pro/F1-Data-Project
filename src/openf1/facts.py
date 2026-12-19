"""Shared race-fact helpers for the debrief orchestrator and ontology board.

Both surfaces used to keep their own copies of driver labels, public row
shapes, weather summaries, and telemetry notes. Keep those rules here so
the two readers stay aligned.
"""

from __future__ import annotations

from typing import Any

PUBLIC_ROLES = ("fan", "journalist", "race_engineer", "technical_analyst")
CAR_ROLES = ("race_engineer", "technical_analyst")
RADIO_NOTE = "Recording URLs only. No transcript was stored, so do not quote the radio."
EMPTY_TELEMETRY = "Telemetry was not loaded."


def display_name(row: dict[str, Any]) -> str:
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


def names_from_drivers(drivers: list[dict[str, Any]]) -> dict[int, str]:
    named: dict[int, str] = {}
    for row in drivers:
        number = row.get("driver_number")
        if number is None:
            continue
        named[int(number)] = display_name(row)
    return named


def public_meeting(meeting: dict[str, Any] | None) -> dict[str, Any] | None:
    if meeting is None:
        return None
    return {
        "meeting_key": meeting.get("meeting_key"),
        "year": meeting.get("year"),
        "meeting_name": meeting.get("meeting_name"),
        "meeting_official_name": meeting.get("meeting_official_name"),
        "country_name": meeting.get("country_name"),
        "location": meeting.get("location"),
        "circuit_short_name": meeting.get("circuit_short_name"),
        "date_start": meeting.get("date_start"),
        "date_end": meeting.get("date_end"),
        "is_cancelled": meeting.get("is_cancelled"),
    }


def public_session(session: dict[str, Any] | None) -> dict[str, Any] | None:
    if session is None:
        return None
    return {
        "session_key": session.get("session_key"),
        "meeting_key": session.get("meeting_key"),
        "session_name": session.get("session_name"),
        "session_type": session.get("session_type"),
        "date_start": session.get("date_start"),
    }


def public_driver(driver: dict[str, Any] | None) -> dict[str, Any] | None:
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


def label_drivers(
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
        item = dict(row)
        if number is not None:
            item["driver_name"] = names.get(int(number), f"#{number}")
        labeled.append(item)
    return labeled


def label_overtakes(rows: list[dict[str, Any]], names: dict[int, str]) -> list[dict[str, Any]]:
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


def pick_driver(drivers: list[dict[str, Any]], driver_number: int | None) -> dict[str, Any] | None:
    if driver_number is not None:
        found = next((row for row in drivers if row.get("driver_number") == driver_number), None)
        if found is None:
            raise ValueError(f"Driver {driver_number} is not in this session")
        return found
    return drivers[0] if drivers else None


def teammate(drivers: list[dict[str, Any]], driver: dict[str, Any] | None) -> dict[str, Any] | None:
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


def result_status(result: dict[str, Any]) -> str | None:
    if result.get("dsq"):
        return "DSQ"
    if result.get("dns"):
        return "DNS"
    if result.get("dnf"):
        return "DNF"
    return None


def points_gained(row: dict[str, Any]) -> float | None:
    current = row.get("points_current")
    start = row.get("points_start")
    if isinstance(current, (int, float)) and isinstance(start, (int, float)):
        return current - start
    return None


def median(values: list[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return round(ordered[mid], 3)
    return round((ordered[mid - 1] + ordered[mid]) / 2, 3)


def summarize_weather(rows: list[dict[str, Any]]) -> dict[str, Any]:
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


def weather_line(summary: dict[str, Any]) -> str:
    if not summary or not summary.get("rows"):
        return "No weather rows for this session."
    parts = []
    if "air_temperature_min" in summary:
        parts.append(f"Air {summary['air_temperature_min']:.0f}–{summary['air_temperature_max']:.0f}°C")
    if "track_temperature_min" in summary:
        parts.append(f"track {summary['track_temperature_min']:.0f}–{summary['track_temperature_max']:.0f}°C")
    parts.append("Rain" if summary.get("rainfall") else "No rain")
    return ", ".join(parts)


def telemetry_status(count: int) -> dict[str, Any]:
    if count == 0:
        return {"loaded": False, "rows": 0, "note": EMPTY_TELEMETRY}
    return {"loaded": True, "rows": count}


def telemetry_note(car: dict[str, Any], location: dict[str, Any]) -> str:
    parts = []
    for label, status in (("Car data", car), ("Location", location)):
        if status.get("loaded"):
            parts.append(f"{label} has {status['rows']} rows.")
        else:
            parts.append(f"{label} was not loaded.")
    return " ".join(parts)
