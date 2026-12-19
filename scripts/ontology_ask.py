"""Answer questions about the F1 ontology through OpenRouter.

The admin page posts to /ask. The public page reads GET /board and posts a role to /ask.
The key stays in .env and is never sent to the browser.
Meeting rows are read from Supabase so questions can name the stored race weekends.

Run from anywhere:

    python3 scripts/ontology_ask.py
"""

from __future__ import annotations

import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from openf1.ask_answer import answer_question, load_ontology  # noqa: E402
from openf1.ask_board import board, overview, race_focus  # noqa: E402
from openf1.ask_news import _news_limit, news_feed  # noqa: E402
from openf1.ask_store import _query_int  # noqa: E402

HOST = "127.0.0.1"
PORT = 8767
_MAX_BODY = 32_000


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
        if length > _MAX_BODY:
            self._json(413, {"error": "Question is too large"})
            return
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
