"""Small retry policy for public GETs only. Never retry messages or model calls."""

from __future__ import annotations

import random
import threading
import time
from email.utils import parsedate_to_datetime
from hashlib import sha256
from urllib.parse import urlsplit

import requests

_TRANSIENT = {408, 500, 502, 503, 504}
_cooldown: dict[str, float] = {}
_guard = threading.Lock()
_github = threading.Lock()


class RateLimited(requests.RequestException):
    """Do not expose a URL, API token or server response to the UI."""


def _bucket(url):
    parsed = urlsplit(url)
    if parsed.hostname == "api.github.com":
        return "github-search" if parsed.path.startswith("/search/") else "github-core"
    return parsed.hostname


def _wait_seconds(response):
    delay = response.headers.get("Retry-After")
    if delay:
        try:
            if delay.isdigit():
                return max(1, int(delay))
            return max(1, parsedate_to_datetime(delay).timestamp() - time.time())
        except (AttributeError, TypeError, ValueError, OverflowError):
            pass
    try:
        return max(1, int(response.headers["X-RateLimit-Reset"]) - time.time())
    except (KeyError, TypeError, ValueError, OverflowError):
        return 60


def get(url, **options):
    """Retry one transport failure or transient response, respecting server limits."""
    key = _bucket(url)
    github = key in ("github-search", "github-core")
    if github and (auth := options.get("headers", {}).get("Authorization")):
        # A rate limit on one account must not block another account's token.
        key += "-" + sha256(auth.encode()).hexdigest()
    options.setdefault("timeout", (4, 8))
    for attempt in range(2):
        if attempt:
            time.sleep(random.uniform(0.25, 0.55))
        try:
            if github:
                with _github:
                    response = _request(key, url, options)
            else:
                response = _request(key, url, options)
        except requests.exceptions.SSLError:
            raise
        except (requests.Timeout, requests.ConnectionError):
            if attempt:
                raise
            continue
        if attempt or response.status_code not in _TRANSIENT or response.headers.get("Retry-After"):
            return response
        response.close()


def _request(key, url, options):
    with _guard:
        if _cooldown.get(key, 0) > time.monotonic():
            raise RateLimited()
    response = requests.get(url, **options)
    status = response.status_code
    limited = status == 429 or (
        status in (403, 503)
        and (
            response.headers.get("Retry-After")
            or response.headers.get("X-RateLimit-Remaining") == "0"
        )
    )
    # The response that used the final request is still valid.
    exhausted = (
        response.headers.get("X-RateLimit-Remaining") == "0"
        and urlsplit(url).hostname == "api.github.com"
        and 200 <= status < 300
    )
    if limited or exhausted:
        delay = _wait_seconds(response)
        with _guard:
            _cooldown[key] = max(_cooldown.get(key, 0), time.monotonic() + delay)
    if limited:
        response.close()
        raise RateLimited()
    return response
