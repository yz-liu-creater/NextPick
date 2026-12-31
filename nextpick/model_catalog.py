"""Public model discovery. Only IDs and dates, never credentials or endpoint overrides."""

from datetime import date, datetime, timezone
import re
import threading
import time
import requests
from . import providers
from .model_seed import SNAPSHOT

URL = "https://models.dev/experimental/v2.0/api.json?type=chat"
NATIVE = {"alibaba-cn": "qwen", "volcengine": "doubao", "minimax-cn": "minimax"}
cache = SNAPSHOT
lock = threading.Lock()
last = None


def extract(data):
    result = {}
    for name in {s[3] for s in providers.SERVICES if s[3]}:
        found = {}
        for key, m in data.get(name, {}).get("models", {}).items():
            if not re.fullmatch(r"[\w./:+-]{1,120}", key, re.ASCII) or not providers.allowed(key):
                continue
            if m.get("type") != "chat" or m.get("status") in ("deprecated", "retired"):
                continue
            if "text" not in m.get("modalities", {}).get("output", []):
                continue
            if "chat-completions" not in m.get("api", {}):
                continue
            if any(
                s in key.lower()
                for s in (
                    "healthcare",
                    "safeguard",
                    "tts",
                    "audio",
                    "realtime",
                    "-legal",
                    "-image",
                    "-video",
                    "-vision-exp",
                    "-search",
                    "-transcribe",
                    "-codex",
                )
            ):
                continue
            if not key.lower().startswith(NATIVE.get(name, "")):
                continue
            try:
                day = date.fromisoformat(m.get("release_date", ""))
            except (ValueError, TypeError):
                continue
            if day <= date.today():
                found[key] = day.isoformat()
        if found:
            result[name] = dict(sorted(found.items(), key=lambda row: row[1], reverse=True)[:60])
    return result


def refresh():
    global last, cache
    if not lock.acquire(False):
        return cache
    try:
        if last is None or time.monotonic() - last > 21600:
            with requests.Session() as session:
                session.trust_env = False
                with session.get(
                    URL, timeout=(4, 12), allow_redirects=False, stream=True
                ) as response:
                    if response.status_code != 200:
                        return cache
                    data = bytearray()
                    for chunk in response.iter_content(131072):
                        data.extend(chunk)
                        if len(data) > 24000000:
                            return cache
            import json

            fresh = extract(json.loads(data))
            if fresh:
                cache = {**cache, **fresh}
                last = time.monotonic()
    except (requests.RequestException, ValueError, AttributeError, TypeError):
        pass
    finally:
        lock.release()
    return cache


def rank(rows, base, ids):
    source = next((s[3] for s in providers.SERVICES if s[1] == base), "")
    days = cache.get(source, {}).copy()
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("created"), (int, float)):
            continue
        try:
            stamp = datetime.fromtimestamp(row["created"], timezone.utc)
        except (OSError, ValueError, OverflowError):
            continue
        if stamp.year >= 2020:
            if isinstance(row.get("id"), str):
                days.setdefault(row["id"], stamp.date().isoformat())
    return sorted(ids, key=lambda name: days.get(name, ""), reverse=True)
