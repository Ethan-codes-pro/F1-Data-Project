"""Turn one OpenF1 JSON object into a row for its typed table."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

INT = "int"
FLOAT = "float"
BOOL = "bool"
TEXT = "text"
TS = "ts"
INTS = "ints"
JSON = "json"


@dataclass(frozen=True)
class TableSpec:
    table: str
    conflict: tuple[str, ...]
    columns: tuple[tuple[str, str], ...]
    blank_if_null: tuple[str, ...] = ()

    @property
    def on_conflict(self) -> str:
        return ",".join(self.conflict)


TABLES: dict[str, TableSpec] = {
    "meetings": TableSpec(
        "openf1_meetings",
        ("meeting_key",),
        (
            ("meeting_key", INT),
            ("year", INT),
            ("meeting_name", TEXT),
            ("meeting_official_name", TEXT),
            ("country_name", TEXT),
            ("country_code", TEXT),
            ("country_key", INT),
            ("country_flag", TEXT),
            ("location", TEXT),
            ("circuit_key", INT),
            ("circuit_short_name", TEXT),
            ("circuit_type", TEXT),
            ("circuit_image", TEXT),
            ("circuit_info_url", TEXT),
            ("date_start", TS),
            ("date_end", TS),
            ("gmt_offset", TEXT),
            ("is_cancelled", BOOL),
        ),
    ),
    "sessions": TableSpec(
        "openf1_sessions",
        ("session_key",),
        (
            ("session_key", INT),
            ("meeting_key", INT),
            ("year", INT),
            ("session_name", TEXT),
            ("session_type", TEXT),
            ("country_name", TEXT),
            ("country_code", TEXT),
            ("country_key", INT),
            ("location", TEXT),
            ("circuit_key", INT),
            ("circuit_short_name", TEXT),
            ("date_start", TS),
            ("date_end", TS),
            ("gmt_offset", TEXT),
            ("is_cancelled", BOOL),
        ),
    ),
    "drivers": TableSpec(
        "openf1_drivers",
        ("session_key", "driver_number"),
        (
            ("session_key", INT),
            ("driver_number", INT),
            ("meeting_key", INT),
            ("first_name", TEXT),
            ("last_name", TEXT),
            ("full_name", TEXT),
            ("name_acronym", TEXT),
            ("broadcast_name", TEXT),
            ("team_name", TEXT),
            ("team_colour", TEXT),
            ("country_code", TEXT),
            ("headshot_url", TEXT),
        ),
    ),
    "championship_drivers": TableSpec(
        "openf1_championship_drivers",
        ("session_key", "driver_number"),
        (
            ("session_key", INT),
            ("driver_number", INT),
            ("meeting_key", INT),
            ("position_start", INT),
            ("position_current", INT),
            ("points_start", FLOAT),
            ("points_current", FLOAT),
        ),
    ),
    "championship_teams": TableSpec(
        "openf1_championship_teams",
        ("session_key", "team_name"),
        (
            ("session_key", INT),
            ("team_name", TEXT),
            ("meeting_key", INT),
            ("position_start", INT),
            ("position_current", INT),
            ("points_start", FLOAT),
            ("points_current", FLOAT),
        ),
    ),
    "laps": TableSpec(
        "openf1_laps",
        ("session_key", "driver_number", "lap_number"),
        (
            ("session_key", INT),
            ("driver_number", INT),
            ("lap_number", INT),
            ("meeting_key", INT),
            ("date_start", TS),
            ("lap_duration", FLOAT),
            ("duration_sector_1", FLOAT),
            ("duration_sector_2", FLOAT),
            ("duration_sector_3", FLOAT),
            ("i1_speed", INT),
            ("i2_speed", INT),
            ("st_speed", INT),
            ("is_pit_out_lap", BOOL),
            ("segments_sector_1", INTS),
            ("segments_sector_2", INTS),
            ("segments_sector_3", INTS),
        ),
    ),
    "stints": TableSpec(
        "openf1_stints",
        ("session_key", "driver_number", "stint_number"),
        (
            ("session_key", INT),
            ("driver_number", INT),
            ("stint_number", INT),
            ("meeting_key", INT),
            ("compound", TEXT),
            ("lap_start", INT),
            ("lap_end", INT),
            ("tyre_age_at_start", INT),
        ),
    ),
    "pit": TableSpec(
        "openf1_pit",
        ("session_key", "driver_number", "date"),
        (
            ("session_key", INT),
            ("driver_number", INT),
            ("date", TS),
            ("meeting_key", INT),
            ("lap_number", INT),
            ("stop_duration", FLOAT),
            ("lane_duration", FLOAT),
            ("pit_duration", FLOAT),
        ),
    ),
    "starting_grid": TableSpec(
        "openf1_starting_grid",
        ("session_key", "position"),
        (
            ("session_key", INT),
            ("position", INT),
            ("meeting_key", INT),
            ("driver_number", INT),
            ("lap_duration", FLOAT),
        ),
    ),
    "session_result": TableSpec(
        "openf1_session_result",
        ("session_key", "driver_number"),
        (
            ("session_key", INT),
            ("driver_number", INT),
            ("meeting_key", INT),
            ("position", INT),
            ("duration", JSON),
            ("gap_to_leader", JSON),
            ("number_of_laps", INT),
            ("dnf", BOOL),
            ("dns", BOOL),
            ("dsq", BOOL),
        ),
    ),
    "position": TableSpec(
        "openf1_position",
        ("session_key", "driver_number", "date"),
        (
            ("session_key", INT),
            ("driver_number", INT),
            ("date", TS),
            ("meeting_key", INT),
            ("position", INT),
        ),
    ),
    "intervals": TableSpec(
        "openf1_intervals",
        ("session_key", "driver_number", "date"),
        (
            ("session_key", INT),
            ("driver_number", INT),
            ("date", TS),
            ("meeting_key", INT),
            ("interval", TEXT),
            ("gap_to_leader", TEXT),
        ),
    ),
    "overtakes": TableSpec(
        "openf1_overtakes",
        ("session_key", "date", "overtaking_driver_number", "overtaken_driver_number"),
        (
            ("session_key", INT),
            ("date", TS),
            ("overtaking_driver_number", INT),
            ("overtaken_driver_number", INT),
            ("meeting_key", INT),
            ("position", INT),
        ),
    ),
    "race_control": TableSpec(
        "openf1_race_control",
        ("session_key", "date", "category", "message"),
        (
            ("session_key", INT),
            ("date", TS),
            ("category", TEXT),
            ("message", TEXT),
            ("meeting_key", INT),
            ("flag", TEXT),
            ("scope", TEXT),
            ("driver_number", INT),
            ("lap_number", INT),
            ("sector", INT),
            ("qualifying_phase", INT),
        ),
        blank_if_null=("category", "message"),
    ),
    "weather": TableSpec(
        "openf1_weather",
        ("session_key", "date"),
        (
            ("session_key", INT),
            ("date", TS),
            ("meeting_key", INT),
            ("air_temperature", FLOAT),
            ("track_temperature", FLOAT),
            ("humidity", FLOAT),
            ("pressure", FLOAT),
            ("rainfall", INT),
            ("wind_direction", INT),
            ("wind_speed", FLOAT),
        ),
    ),
    "team_radio": TableSpec(
        "openf1_team_radio",
        ("session_key", "driver_number", "date"),
        (
            ("session_key", INT),
            ("driver_number", INT),
            ("date", TS),
            ("meeting_key", INT),
            ("recording_url", TEXT),
        ),
    ),
    "car_data": TableSpec(
        "openf1_car_data",
        ("session_key", "driver_number", "date"),
        (
            ("session_key", INT),
            ("driver_number", INT),
            ("date", TS),
            ("meeting_key", INT),
            ("speed", INT),
            ("rpm", INT),
            ("n_gear", INT),
            ("throttle", INT),
            ("brake", INT),
            ("drs", INT),
        ),
    ),
    "location": TableSpec(
        "openf1_location",
        ("session_key", "driver_number", "date"),
        (
            ("session_key", INT),
            ("driver_number", INT),
            ("date", TS),
            ("meeting_key", INT),
            ("x", INT),
            ("y", INT),
            ("z", INT),
        ),
    ),
}


def rows_for_endpoint(endpoint: str, body: list[Any]) -> tuple[TableSpec, list[dict[str, Any]]] | None:
    """Return the target table and deduped rows. Unknown endpoints return None."""
    spec = TABLES.get(endpoint)
    if spec is None:
        return None
    deduped: dict[tuple[Any, ...], dict[str, Any]] = {}
    for item in body:
        if not isinstance(item, dict):
            continue
        row = _row_from_item(spec, item)
        if row is None:
            continue
        deduped[tuple(row[column] for column in spec.conflict)] = row
    return spec, list(deduped.values())


def _row_from_item(spec: TableSpec, item: dict[str, Any]) -> dict[str, Any] | None:
    row: dict[str, Any] = {}
    for column, kind in spec.columns:
        value = _coerce(kind, item.get(column))
        if value is None and column in spec.blank_if_null:
            value = ""
        row[column] = value
    if any(row[column] is None for column in spec.conflict):
        return None
    return row


def _coerce(kind: str, value: Any) -> Any:
    if value is None:
        return None
    if kind == INT:
        if isinstance(value, bool):
            return None
        # Session results use codes such as "RT" where other rows use a number.
        try:
            return int(value)
        except (TypeError, ValueError):
            return None
    if kind == FLOAT:
        if isinstance(value, bool):
            return None
        return float(value)
    if kind == BOOL:
        if isinstance(value, str):
            return value.strip().lower() in {"true", "1", "yes"}
        return bool(value)
    if kind == TEXT:
        return str(value)
    if kind == TS:
        return str(value)
    if kind == INTS:
        if not isinstance(value, list):
            return None
        parsed: list[int] = []
        for item in value:
            if item is None or isinstance(item, bool):
                continue
            try:
                parsed.append(int(item))
            except (TypeError, ValueError):
                continue
        return parsed
    if kind == JSON:
        return value
    raise ValueError(f"Unknown column kind {kind}")
