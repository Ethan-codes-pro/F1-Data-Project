"""OpenF1 endpoint groups and job priorities."""

CATALOG_ENDPOINTS = ("meetings", "sessions")

# One request per session. Empty responses are cached so race-only endpoints are not retried.
SESSION_ENDPOINTS = (
    "drivers",
    "session_result",
    "starting_grid",
    "stints",
    "pit",
    "laps",
    "position",
    "race_control",
    "weather",
    "team_radio",
    "intervals",
    "overtakes",
    "championship_drivers",
    "championship_teams",
)

TELEMETRY_ENDPOINTS = ("car_data", "location")

PRIORITY_MEETINGS = 10
PRIORITY_SESSIONS = 20
PRIORITY_DRIVERS = 30
PRIORITY_SESSION = 40
PRIORITY_TELEMETRY = 100


def priority_for(endpoint: str) -> int:
    if endpoint == "meetings":
        return PRIORITY_MEETINGS
    if endpoint == "sessions":
        return PRIORITY_SESSIONS
    if endpoint == "drivers":
        return PRIORITY_DRIVERS
    if endpoint in TELEMETRY_ENDPOINTS:
        return PRIORITY_TELEMETRY
    return PRIORITY_SESSION
