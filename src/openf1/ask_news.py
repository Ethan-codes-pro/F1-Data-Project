"""Grand Prix Picks news feed for the ontology dashboard."""

from __future__ import annotations

import json
import os
from typing import Any

import httpx

from openf1.ask_store import _demo_mode, demo_dir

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
        path = demo_dir() / "news.json"
        if not path.exists():
            raise RuntimeError(f"DEMO_MODE=1 but {path} is missing. Provide demo/news.json or set DEMO_DIR.")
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
