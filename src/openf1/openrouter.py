"""OpenRouter chat helper shared by the debrief and ontology ask servers."""

from __future__ import annotations

import os
import time
from typing import Any

import httpx


def message_text(message: dict[str, Any]) -> str:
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


def chat(system: str, user: str, *, temperature: float, max_tokens: int) -> str:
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
        "temperature": temperature,
        "max_tokens": max_tokens,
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
        choice = (body.get("choices") or [{}])[0]
        message = choice.get("message") or {}
        content = message_text(message)
        if not content:
            fields = ",".join(sorted(message))
            raise RuntimeError(
                f"OpenRouter returned an empty answer (finish_reason={choice.get('finish_reason')}, fields={fields})"
            )
        return content
    raise RuntimeError(last_error)
