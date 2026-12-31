"""Last successful listings, stored per account. Never write error bodies or query strings."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import threading
import time
from urllib.parse import urlsplit

import requests

from .transport import RateLimited
from .kaggle_meta import KaggleError

FRESH = 300
MAX_AGE = 24 * 3600
# Keep one prior daily listing through the next run, allowing a little scheduling drift.
KAGGLE_LIST = "provider:Kaggle"
KAGGLE_LIST_AGE = 30 * 3600
_FOLDER = "source-cache-v1"
_guard = threading.Lock()
_locks = {}


@dataclass
class Batch:
    rows: list[dict]
    stamp: float
    error: str = ""
    stale: bool = False
    invalid: int = 0

    @property
    def available(self):
        return bool(self.rows) or not self.error


class _Readers:
    def __init__(self):
        self.lock = threading.Lock()
        self.count = 0
        self.writes = 0
        self.last_error = None


@contextmanager
def _single(key):
    # Serialise only identical reads. Concurrent refreshes share the same result.
    with _guard:
        group = _locks.setdefault(key, _Readers())
        group.count += 1
        prior = group.writes
    try:
        with group.lock:
            yield group, group.writes != prior
    finally:
        with _guard:
            group.count -= 1
            if not group.count:
                del _locks[key]


def _path(root, name):
    return Path(root) / _FOLDER / (hashlib.sha256(name.encode()).hexdigest() + ".json")


def purge(root):
    folder = Path(root) / _FOLDER
    if not folder.exists():
        return
    if folder.resolve() != Path(root).resolve() / _FOLDER:
        raise OSError("Invalid source cache directory")
    for path in folder.iterdir():
        if re.fullmatch(r"[0-9a-f]{64}\.json(?:\.[\w-]+\.tmp)?", path.name):
            path.unlink(missing_ok=True)
    if not any(folder.iterdir()):
        folder.rmdir()


def prune(root):
    """Keep the public page cache bounded as different repositories appear each day."""
    if not root:
        return
    folder = Path(root) / _FOLDER
    try:
        if not folder.is_dir() or folder.resolve() != Path(root).resolve() / _FOLDER:
            return
        now = time.time()
        kaggle = _path(root, KAGGLE_LIST)
        files = sorted(
            (
                (p.stat().st_mtime, p)
                for p in folder.iterdir()
                if re.fullmatch(r"[0-9a-f]{64}\.json(?:\.[\w-]+\.tmp)?", p.name)
            ),
            reverse=True,
        )
        for i, (stamp, path) in enumerate(files):
            lifetime = KAGGLE_LIST_AGE if path == kaggle else MAX_AGE
            if now - stamp >= lifetime or (i >= 256 and path.suffix == ".json" and path != kaggle):
                path.unlink(missing_ok=True)
    except OSError:
        pass


def _read(path, now, max_age=MAX_AGE):
    try:
        if path.stat().st_size > 4_000_000:
            return
        data = json.loads(path.read_text(encoding="utf8"))
        stamp = float(data["stamp"])
        if not 0 <= now - stamp < max_age:
            return
        rows = data["rows"]
        if isinstance(rows, list) and all(valid(row) for row in rows):
            return Batch(rows, stamp)
    except (OSError, KeyError, TypeError, ValueError, OverflowError):
        return


def _save(path, batch):
    tmp = None
    try:
        path.parent.mkdir(exist_ok=True, parents=True)
        with tempfile.NamedTemporaryFile(
            dir=path.parent,
            prefix=path.name + ".",
            suffix=".tmp",
            delete=False,
            mode="w",
            encoding="utf8",
        ) as f:
            tmp = Path(f.name)
            json.dump(dict(stamp=batch.stamp, rows=batch.rows), f, ensure_ascii=False)
        os.replace(tmp, path)
        return True
    except (OSError, TypeError, ValueError):
        if tmp:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass  # Read-only installs can still use live data.
        return False


def valid(item):
    try:
        if (
            not isinstance(item, dict)
            or item.get("private")
            or item.get("visibility", "public") != "public"
        ):
            return False
        url = urlsplit(item["url"])
        if (
            url.scheme != "https"
            or not url.hostname
            or url.username
            or url.password
            or re.search(r"[\s<>\\]", item["url"])
        ):
            return False
        if item.get("kind") not in ("contest", "repo", "company", "issue", "peer"):
            return False
        if not isinstance(item.get("title"), str) or not item["title"].strip():
            return False
        for key in (
            "text",
            "source",
            "evidence",
            "rules",
            "entry",
            "deadline",
            "reference",
            "requirements",
            "entry_full",
            "deadline_full",
            "description",
            "task",
            "eligibility",
            "pushed",
        ):
            if key in item and not isinstance(item[key], str):
                return False
        for key in ("rules", "reference"):
            if item.get(key):
                link = urlsplit(item[key])
                if (
                    link.scheme != "https"
                    or not link.hostname
                    or link.username
                    or link.password
                    or re.search(r"[\s<>\\]", item[key])
                ):
                    return False
        for key in ("stars", "participants"):
            if item.get(key) is not None and type(item[key]) is not int:
                return False
        date.fromisoformat(item["date"])
        for key in ("deadline", "entry", "pushed"):
            if item.get(key):
                date.fromisoformat(item[key])
        return True
    except (AttributeError, KeyError, ValueError, TypeError):
        return False


def problem(exc):
    """Short, safe diagnostic. Do not include credentials, raw errors or request URLs."""
    if isinstance(exc, KaggleError):
        return str(exc)
    if isinstance(exc, RateLimited):
        return "请求限流"
    if type(exc).__name__ == "DatawhaleError":
        return str(exc)
    if (
        isinstance(exc, (requests.Timeout, TimeoutError, subprocess.TimeoutExpired))
        or type(exc).__name__ == "TimeoutError"
    ):
        return "读取超时"
    if isinstance(exc, requests.exceptions.SSLError):
        return "加密连接失败"
    if isinstance(exc, requests.ConnectionError):
        return "无法连接"
    if isinstance(exc, requests.HTTPError) and exc.response is not None:
        code = exc.response.status_code
        return {401: "需授权", 403: "访问受限", 429: "请求限流"}.get(code, f"HTTP {code}")
    if isinstance(exc, (ImportError, FileNotFoundError)):
        return "缺少读取扩展"
    if isinstance(exc, subprocess.CalledProcessError):
        detail = str(exc.stderr) + str(exc.stdout)
        if any(
            s in detail.lower()
            for s in ("authenticat", "401", "credentials", "login", "kaggle.json")
        ):
            return "需授权"
    if isinstance(exc, (ValueError, KeyError, TypeError, AttributeError)):
        return "数据格式变化"
    return "读取失败"


def load(root, name, read, *, refresh=False, ttl=FRESH, max_age=MAX_AGE, validate=valid):
    """Never fall back after a successful empty response or an authorization failure."""
    path = _path(root, name) if root else None
    with _single((path, name)) as (group, refreshed_while_waiting):
        if refreshed_while_waiting and group.last_error is not None:
            return group.last_error

        def failed(batch):
            # A scheduled read and an open settings tab can hit the same outage.
            # Share only in-flight failures. A later manual refresh must reach Kaggle.
            if name == KAGGLE_LIST:
                with _guard:
                    group.last_error = batch
                    group.writes += 1
            return batch

        now = time.time()
        old = (
            _read(path, now, KAGGLE_LIST_AGE if name == KAGGLE_LIST else MAX_AGE) if path else None
        )
        # On Windows two sequential requests can have the same wall-clock time.
        # A forced refresh is satisfied only by a write made while it was queued.
        if old and now - old.stamp < ttl and (not refresh or refreshed_while_waiting):
            return old
        rows = []
        invalid = 0
        try:
            for item in read():
                if validate(item):
                    rows.append(item)
                else:
                    invalid += 1
            if not rows and invalid:
                raise ValueError("No valid rows")
        except Exception as exc:
            reason = problem(exc)
            if reason in ("需授权", "缺少读取扩展") or (
                reason == "访问受限" and (name == KAGGLE_LIST or isinstance(exc, KaggleError))
            ):
                # An explicit refresh may discover a revoked login even during the
                # short fresh period. Retiring the file also covers process restarts.
                if path:
                    try:
                        path.unlink(missing_ok=True)
                    except OSError:
                        pass
                return failed(Batch([], now, reason, invalid=invalid))
            if rows:
                return failed(Batch(rows, now, reason, invalid=invalid))
            if name == KAGGLE_LIST and reason not in (
                "读取超时",
                "连接超时",
                "比赛列表超时",
                "组件启动超时",
                "授权请求超时",
                "无法连接",
                "服务暂不可用",
                "请求限流",
                "HTTP 502",
                "HTTP 503",
                "HTTP 504",
            ):
                return failed(Batch([], now, reason, invalid=invalid))
            if old and old.rows and now - old.stamp < max_age:
                return failed(Batch(old.rows, old.stamp, reason, True))
            return failed(Batch([], now, reason, invalid=invalid))
        batch = Batch(rows, time.time(), invalid=invalid)
        if path and _save(path, batch):
            with _guard:
                group.writes += 1
                group.last_error = None
        return batch


def entries(batch, today=None):
    """Re-evaluate dates even for a five-minute-old result crossing midnight."""
    today = today or date.today()
    for item in batch.rows:
        if item.get("catalogue"):
            continue
        if item["kind"] == "contest":
            if not item.get("deadline") or item["deadline"] <= str(today):
                continue
            if item.get("entry") and (
                item["entry"] <= str(today) or item["entry"] > item["deadline"]
            ):
                continue
        if batch.stale:
            # Do not send a task that may already have been claimed or a near-deadline event.
            if item["kind"] == "issue":
                continue
            if item.get("source") == "Kaggle" and not item.get("entry"):
                continue
            if (
                item["kind"] == "contest"
                and (date.fromisoformat(item.get("entry") or item["deadline"]) - today).days < 2
            ):
                continue
            yield dict(item, cached_on=datetime.fromtimestamp(batch.stamp).strftime("%m-%d %H:%M"))
        else:
            yield dict(item)
