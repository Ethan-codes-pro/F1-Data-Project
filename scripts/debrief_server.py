"""Local page for the race debrief orchestrator.

Serves http://127.0.0.1:8766. The browser only talks to this process.
Supabase and OpenRouter keys stay here.

Run from the project root:

    python3 scripts/debrief_server.py
"""

from __future__ import annotations

import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
os.chdir(ROOT)

from openf1.debrief import list_drivers, list_meetings, list_sessions, run_debrief  # noqa: E402
from openf1.worker import load_settings  # noqa: E402

HOST = "127.0.0.1"
PORT = 8766

PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Race debrief</title>
  <style>
    :root {
      color-scheme: light;
      --bg: #f4f1ea;
      --ink: #1c1915;
      --muted: #6b645c;
      --line: #ddd6cb;
      --card: #fffcf7;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      background: var(--bg);
      color: var(--ink);
      font: 16px/1.5 "Iowan Old Style", Palatino, Georgia, serif;
    }
    main { max-width: 820px; margin: 0 auto; padding: 40px 24px 72px; }
    h1 { margin: 0 0 8px; font-size: 22px; font-weight: 600; }
    h2 { margin: 28px 0 8px; font-size: 18px; font-weight: 600; }
    .lead { margin: 0 0 24px; color: var(--muted); font-family: ui-sans-serif, system-ui, sans-serif; font-size: 14px; }
    form { display: grid; gap: 12px; }
    label { display: grid; gap: 4px; font-family: ui-sans-serif, system-ui, sans-serif; font-size: 13px; }
    select, textarea, button {
      font: 15px/1.4 ui-sans-serif, system-ui, sans-serif;
      color: var(--ink);
      background: var(--card);
      border: 1px solid var(--line);
      padding: 8px 10px;
    }
    textarea { min-height: 88px; resize: vertical; }
    button { justify-self: start; cursor: pointer; }
    button:disabled { cursor: wait; color: var(--muted); }
    .status { min-height: 1.4em; color: var(--muted); font-family: ui-sans-serif, system-ui, sans-serif; font-size: 13px; }
    .status.error { color: #9a4034; }
    article { white-space: pre-wrap; }
    section { margin-top: 8px; }
    .voices { display: grid; gap: 16px; margin-top: 12px; }
    .voice { background: var(--card); border: 1px solid var(--line); padding: 12px 14px; }
    .voice h3 { margin: 0 0 8px; font-size: 15px; font-family: ui-sans-serif, system-ui, sans-serif; }
  </style>
</head>
<body>
  <main>
    <h1>Race debrief</h1>
    <p class="lead">Four personalities each read only their own tables, then an editor combines them. This can take a minute.</p>
    <form id="form">
      <label>Meeting
        <select id="meeting" name="meeting_key" required></select>
      </label>
      <label>Session
        <select id="session" name="session_key" required></select>
      </label>
      <label>Driver
        <select id="driver" name="driver_number" required></select>
      </label>
      <label>Question
        <textarea id="question" name="question" required>What should we take from this session?</textarea>
      </label>
      <button id="submit" type="submit">Write debrief</button>
    </form>
    <p class="status" id="status"></p>
    <article id="debrief" hidden></article>
    <div class="voices" id="voices" hidden></div>
  </main>
  <script>
    const meetingSelect = document.getElementById("meeting");
    const sessionSelect = document.getElementById("session");
    const driverSelect = document.getElementById("driver");
    const statusEl = document.getElementById("status");
    const debriefEl = document.getElementById("debrief");
    const voicesEl = document.getElementById("voices");
    const submitButton = document.getElementById("submit");

    const titles = {
      journalist: "Journalist",
      race_engineer: "Race engineer",
      technical_analyst: "Technical analyst",
      fan: "Fan"
    };

    function setStatus(text, isError) {
      statusEl.textContent = text || "";
      statusEl.classList.toggle("error", Boolean(isError));
    }

    function fillSelect(select, rows, label) {
      select.replaceChildren();
      rows.forEach((row) => {
        const option = document.createElement("option");
        option.value = row.value;
        option.textContent = label(row);
        select.appendChild(option);
      });
    }

    async function getJson(url) {
      const response = await fetch(url, { cache: "no-store" });
      const body = await response.json();
      if (!response.ok) throw new Error(body.error || ("HTTP " + response.status));
      return body;
    }

    async function loadMeetings() {
      const body = await getJson("/api/meetings");
      fillSelect(meetingSelect, body.meetings, (row) =>
        row.year + " " + row.meeting_name + (row.circuit_short_name ? " · " + row.circuit_short_name : "")
      );
      if (meetingSelect.value) await loadSessions();
    }

    async function loadSessions() {
      const body = await getJson("/api/sessions?meeting_key=" + encodeURIComponent(meetingSelect.value));
      fillSelect(sessionSelect, body.sessions, (row) => row.session_name || row.session_type || row.session_key);
      if (sessionSelect.value) await loadDrivers();
    }

    async function loadDrivers() {
      const body = await getJson("/api/drivers?session_key=" + encodeURIComponent(sessionSelect.value));
      fillSelect(driverSelect, body.drivers, (row) =>
        row.driver_number + " " + (row.full_name || row.name_acronym || "")
      );
    }

    meetingSelect.addEventListener("change", () => loadSessions().catch((err) => setStatus(err.message, true)));
    sessionSelect.addEventListener("change", () => loadDrivers().catch((err) => setStatus(err.message, true)));

    document.getElementById("form").addEventListener("submit", async (event) => {
      event.preventDefault();
      submitButton.disabled = true;
      debriefEl.hidden = true;
      voicesEl.hidden = true;
      setStatus("Writing the debrief…");
      try {
        const response = await fetch("/api/debrief", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            meeting_key: Number(meetingSelect.value),
            session_key: Number(sessionSelect.value),
            driver_number: Number(driverSelect.value),
            question: document.getElementById("question").value
          })
        });
        const body = await response.json();
        if (!response.ok) throw new Error(body.error || ("HTTP " + response.status));
        debriefEl.textContent = body.debrief;
        debriefEl.hidden = false;
        voicesEl.replaceChildren();
        Object.entries(titles).forEach(([id, title]) => {
          const section = document.createElement("section");
          section.className = "voice";
          const heading = document.createElement("h3");
          heading.textContent = title;
          const text = document.createElement("article");
          text.textContent = (body.personalities && body.personalities[id]) || "";
          section.append(heading, text);
          voicesEl.appendChild(section);
        });
        voicesEl.hidden = false;
        setStatus("");
      } catch (err) {
        setStatus(err.message, true);
      } finally {
        submitButton.disabled = false;
      }
    });

    loadMeetings().catch((err) => setStatus(err.message, true));
  </script>
</body>
</html>
"""


class Handler(BaseHTTPRequestHandler):
    supabase: Any = None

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
        self._send(status, json.dumps(payload, default=str).encode(), "application/json")

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        params = parse_qs(parsed.query)
        try:
            if parsed.path == "/":
                self._send(200, PAGE.encode(), "text/html; charset=utf-8")
                return
            if parsed.path == "/api/meetings":
                rows = list_meetings(self.supabase)
                self._json(200, {"meetings": [_option(row, "meeting_key") for row in rows]})
                return
            if parsed.path == "/api/sessions":
                meeting_key = _required_int(params, "meeting_key")
                rows = list_sessions(self.supabase, meeting_key)
                self._json(200, {"sessions": [_option(row, "session_key") for row in rows]})
                return
            if parsed.path == "/api/drivers":
                session_key = _required_int(params, "session_key")
                rows = list_drivers(self.supabase, session_key)
                self._json(200, {"drivers": [_option(row, "driver_number") for row in rows]})
                return
        except (LookupError, ValueError) as exc:
            self._json(400, {"error": str(exc)})
            return
        except Exception as exc:
            self._json(500, {"error": str(exc)})
            return
        self._send(404, b"Not found", "text/plain; charset=utf-8")

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path != "/api/debrief":
            self._send(404, b"Not found", "text/plain; charset=utf-8")
            return
        length = int(self.headers.get("Content-Length", "0"))
        try:
            payload = json.loads(self.rfile.read(length) or b"{}")
            question = str(payload.get("question") or "").strip()
            if not question:
                raise ValueError("Question is required")
            result = run_debrief(
                self.supabase,
                meeting_key=int(payload["meeting_key"]),
                session_key=int(payload["session_key"]),
                driver_number=int(payload["driver_number"]),
                question=question,
            )
        except KeyError as exc:
            self._json(400, {"error": f"Missing {exc.args[0]}"})
            return
        except (LookupError, ValueError) as exc:
            self._json(400, {"error": str(exc)})
            return
        except Exception as exc:
            self._json(500, {"error": str(exc)})
            return
        self._json(200, result)


def _required_int(params: dict[str, list[str]], name: str) -> int:
    raw = (params.get(name) or [""])[0]
    if raw == "":
        raise ValueError(f"Missing {name}")
    return int(raw)


def _option(row: dict[str, Any], key: str) -> dict[str, Any]:
    return {"value": row.get(key), **row}


def main() -> None:
    from supabase import create_client

    settings = load_settings()
    Handler.supabase = create_client(settings.supabase_url, settings.supabase_key)
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"Race debrief: http://{HOST}:{PORT}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("stopped", flush=True)
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
