"""Local page for OpenF1 ingest completion.

Serves a diagram on http://127.0.0.1:8765. The browser only talks to this
process. The Supabase service role key stays here.

Run from the project root:

    python3 scripts/ingest_progress.py
"""

from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
os.chdir(ROOT)

from openf1.worker import load_settings  # noqa: E402

HOST = "127.0.0.1"
PORT = 8765
_STATUSES = ("completed", "failed", "running", "pending")

PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>OpenF1 ingest progress</title>
  <style>
    :root {
      color-scheme: light;
      --bg: #f4f1ea;
      --ink: #1c1915;
      --muted: #6b645c;
      --line: #ddd6cb;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      min-height: 100vh;
      background: var(--bg);
      color: var(--ink);
      font: 16px/1.45 "Iowan Old Style", Palatino, "Palatino Linotype", Georgia, serif;
    }
    main {
      max-width: 720px;
      margin: 0 auto;
      padding: 48px 24px 64px;
    }
    h1 {
      margin: 0 0 8px;
      font-size: 22px;
      font-weight: 600;
      letter-spacing: -0.01em;
    }
    .lead {
      margin: 0 0 28px;
      color: var(--muted);
      font-family: ui-sans-serif, system-ui, sans-serif;
      font-size: 14px;
    }
    .pct {
      margin: 0;
      font-size: 72px;
      line-height: 0.95;
      font-weight: 600;
      letter-spacing: -0.03em;
    }
    .fraction {
      margin: 10px 0 28px;
      font-family: ui-sans-serif, system-ui, sans-serif;
      font-size: 15px;
      color: var(--muted);
    }
    .bar {
      display: flex;
      width: 100%;
      height: 28px;
      background: var(--pending);
      overflow: hidden;
    }
    .seg { height: 100%; }
    .seg.completed { background: #2f6f4e; }
    .seg.failed { background: #9a4034; }
    .seg.running { background: #c47b2b; }
    .seg.pending { background: #c8c0b4; }
    .legend {
      display: flex;
      flex-wrap: wrap;
      gap: 16px 24px;
      margin: 14px 0 0;
      padding: 0;
      list-style: none;
      font-family: ui-sans-serif, system-ui, sans-serif;
      font-size: 13px;
    }
    .legend li { display: flex; align-items: center; gap: 8px; }
    .swatch { width: 10px; height: 10px; }
    .swatch.completed { background: #2f6f4e; }
    .swatch.failed { background: #9a4034; }
    .swatch.running { background: #c47b2b; }
    .swatch.pending { background: #c8c0b4; }
    .caption {
      margin: 28px 0 0;
      color: var(--muted);
      font-family: ui-sans-serif, system-ui, sans-serif;
      font-size: 13px;
    }
    .error { color: #9a4034; }
  </style>
</head>
<body>
  <main>
    <h1>OpenF1 ingest jobs completed</h1>
    <p class="lead">Share of queued jobs marked completed. Failed jobs are counted apart from completed.</p>
    <p class="pct" id="pct">—</p>
    <p class="fraction" id="fraction">Loading job counts…</p>
    <div class="bar" id="bar" role="img" aria-label="Ingest jobs by status"></div>
    <ul class="legend" id="legend"></ul>
    <p class="caption" id="caption"></p>
  </main>
  <script>
    const ORDER = ["completed", "failed", "running", "pending"];
    const LABELS = {
      completed: "Completed",
      failed: "Failed",
      running: "Running",
      pending: "Pending"
    };

    function formatCount(value) {
      return Number(value || 0).toLocaleString("en-US");
    }

    function ageText(seconds) {
      if (seconds == null) return "No saved response yet.";
      const rounded = Math.max(0, Math.round(seconds));
      if (rounded < 60) return rounded + " seconds ago";
      const minutes = Math.round(rounded / 60);
      if (minutes < 60) return minutes + " minutes ago";
      const hours = Math.floor(minutes / 60);
      const rem = minutes % 60;
      return hours + " hours " + rem + " minutes ago";
    }

    function render(data) {
      const total = data.total || 0;
      const pct = total ? data.pct_completed : 0;
      document.getElementById("pct").textContent = pct.toFixed(1) + "%";
      const completed = (data.counts && data.counts.completed) || 0;
      document.getElementById("fraction").textContent =
        formatCount(completed) + " of " + formatCount(total) + " jobs completed";

      const bar = document.getElementById("bar");
      bar.replaceChildren();
      ORDER.forEach((status) => {
        const count = (data.counts && data.counts[status]) || 0;
        if (!total || !count) return;
        const seg = document.createElement("div");
        seg.className = "seg " + status;
        seg.style.width = (100 * count / total) + "%";
        seg.title = LABELS[status] + ": " + formatCount(count);
        bar.appendChild(seg);
      });

      const legend = document.getElementById("legend");
      legend.replaceChildren();
      ORDER.forEach((status) => {
        const count = (data.counts && data.counts[status]) || 0;
        const item = document.createElement("li");
        const swatch = document.createElement("span");
        swatch.className = "swatch " + status;
        const text = document.createElement("span");
        text.textContent = LABELS[status] + " " + formatCount(count);
        item.append(swatch, text);
        legend.appendChild(item);
      });

      const endpoint = data.latest_endpoint ? data.latest_endpoint + ", " : "";
      document.getElementById("caption").textContent =
        "Last save: " + endpoint + ageText(data.seconds_since_last_save) +
        ". Source: openf1_ingest_jobs · refreshes every 5 seconds.";
      document.getElementById("caption").classList.remove("error");
    }

    async function refresh() {
      try {
        const response = await fetch("/status", { cache: "no-store" });
        if (!response.ok) throw new Error("HTTP " + response.status);
        render(await response.json());
      } catch (err) {
        const caption = document.getElementById("caption");
        caption.textContent = "Could not refresh job counts. " + err.message;
        caption.classList.add("error");
      }
    }

    refresh();
    setInterval(refresh, 5000);
  </script>
</body>
</html>
"""


def _counts(rows: list[dict[str, Any]]) -> dict[str, int]:
    counts = {status: 0 for status in _STATUSES}
    for row in rows:
        status = str(row.get("status") or "")
        counts[status] = int(row.get("job_count") or 0)
    return counts


def status_payload(supabase: Any) -> dict[str, Any]:
    rows = supabase.rpc("openf1_job_status_counts", {}).execute().data or []
    counts = _counts(rows)
    total = sum(counts.values())
    completed = counts.get("completed", 0)
    recent = (
        supabase.table("openf1_api_responses")
        .select("endpoint,fetched_at")
        .order("fetched_at", desc=True)
        .limit(1)
        .execute()
        .data
        or []
    )
    seconds_since_last_save = None
    latest_endpoint = None
    latest_fetched_at = None
    if recent:
        latest_endpoint = recent[0].get("endpoint")
        latest_fetched_at = recent[0].get("fetched_at")
        fetched = datetime.fromisoformat(str(latest_fetched_at).replace("Z", "+00:00"))
        seconds_since_last_save = round((datetime.now(timezone.utc) - fetched).total_seconds(), 1)
    return {
        "counts": counts,
        "total": total,
        "pct_completed": round(100 * completed / total, 1) if total else 0.0,
        "seconds_since_last_save": seconds_since_last_save,
        "latest_endpoint": latest_endpoint,
        "latest_fetched_at": latest_fetched_at,
    }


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

    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path == "/":
            self._send(200, PAGE.encode(), "text/html; charset=utf-8")
            return
        if path == "/status":
            try:
                payload = status_payload(self.supabase)
            except Exception as exc:
                body = json.dumps({"error": str(exc)}).encode()
                self._send(500, body, "application/json")
                return
            self._send(200, json.dumps(payload).encode(), "application/json")
            return
        self._send(404, b"Not found", "text/plain; charset=utf-8")


def main() -> None:
    from supabase import create_client

    settings = load_settings()
    Handler.supabase = create_client(settings.supabase_url, settings.supabase_key)
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"OpenF1 ingest progress: http://{HOST}:{PORT}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("stopped", flush=True)
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
