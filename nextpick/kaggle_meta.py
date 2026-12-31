"""Read competition metadata via the official SDK in an isolated process."""

from datetime import date
import json
import sys
import time

import requests


# No SDK exception text, request URLs or credential-bearing output cross this boundary.
MESSAGES = {
    "auth": "需授权",
    "denied": "访问受限",
    "limit": "请求限流",
    "tls": "加密连接失败",
    "connect": "连接超时",
    "read": "读取超时",
    "auth_timeout": "授权请求超时",
    "startup": "组件启动超时",
    "list_timeout": "比赛列表超时",
    "pages_timeout": "规则页超时",
    "network": "无法连接",
    "server": "服务暂不可用",
    "missing": "缺少读取扩展",
    "format": "数据格式变化",
    "failed": "读取失败",
}


class KaggleError(Exception):
    def __init__(self, code):
        self.code = code if code in MESSAGES else "failed"
        super().__init__(MESSAGES[self.code])


def failure(exc):
    if isinstance(exc, requests.exceptions.SSLError):
        return "tls"
    if isinstance(exc, requests.ConnectTimeout):
        return "connect"
    if isinstance(exc, (requests.Timeout, TimeoutError)):
        return "read"
    if isinstance(exc, (requests.ConnectionError, requests.exceptions.ChunkedEncodingError)):
        return "network"
    status = getattr(getattr(exc, "response", None), "status_code", None)
    if status in (401, 403, 429):
        return {401: "auth", 403: "denied", 429: "limit"}[status]
    if status in (408, 500, 502, 503, 504):
        return "server"
    if isinstance(exc, ImportError):
        return "missing"
    if isinstance(exc, (ValueError, TypeError, AttributeError, KeyError)):
        return "format"
    return "failed"


def _read(operation):
    """Retry only the two read-only competition operations, never OAuth or a write."""
    for attempt in range(2):
        try:
            return operation()
        except Exception as exc:
            code = failure(exc)
            headers = getattr(getattr(exc, "response", None), "headers", {})
            if (
                attempt
                or code not in {"network", "connect", "read", "server"}
                or "Retry-After" in headers
            ):
                raise KaggleError(code) from None
            time.sleep(0.35)


def pages(api, slug):
    docs = {x.name.lower(): str(x.content or "") for x in api.competition_list_pages(slug)}
    keys = [
        ("description", 370),
        ("timeline", 360),
        ("rules", 420),
        ("evaluation", 230),
        ("code requirements", 120),
    ]
    sections = {
        k: docs[k][:2400]
        for k in ("description", "abstract", "evaluation", "timeline")
        if docs.get(k)
    }
    sections["rules"] = (docs.get("rules", "") + "\n" + docs.get("foundational-rules", ""))[:110000]
    sections["submission"] = (
        docs.get("submission requirements")
        or docs.get("how to submit to this competition")
        or docs.get("code requirements")
        or ""
    )[:1700]
    return {
        "evidence": "\n".join(k + ": " + docs[k][:n] for k, n in keys if docs.get(k)),
        "sections": sections,
        "rules_read": bool(docs.get("rules")),
    }


def listing(api):
    for x in api.competitions_list(sort_by="recentlyCreated", page_size=40).competitions:

        def field(name):
            return getattr(x, name, None) or ""

        url = str(x.ref)
        if not url.startswith("https://www.kaggle.com/competitions/") or not x.deadline:
            continue
        entrant = str(field("new_entrant_deadline"))
        row = dict(
            title=x.title,
            url=url,
            kind="contest",
            source="Kaggle",
            date=str(date.today()),
            deadline=str(x.deadline)[:10],
            deadline_full=str(x.deadline)[:16] + " UTC",
            entry=entrant[:10],
            entry_full=entrant[:16] + " UTC" if len(entrant) >= 16 else "",
            description=str(field("description")),
            metric=str(field("evaluation_metric")),
            organizer=field("organization_name") or field("host_name"),
            participants=field("team_count") or 0,
            team_limit=field("max_team_size"),
            text=" ".join(
                str(v or "")
                for v in (
                    "Kaggle",
                    field("category"),
                    field("description"),
                    field("evaluation_metric"),
                )
            ),
        )
        yield row


def _worker(slug):
    """Run only inside the dedicated Kaggle process. The SDK omits network deadlines
    and its package initializer can swallow an OAuth error before the list call.
    """
    send = requests.Session.send
    auth_failure = None
    authenticating = True

    def bounded(session, request, **options):
        nonlocal auth_failure
        if options.get("timeout") is None:
            options["timeout"] = (3.5, 6)
        try:
            response = send(session, request, **options)
        except requests.RequestException as exc:
            if authenticating:
                auth_failure = failure(exc)
                if auth_failure in ("read", "connect"):
                    auth_failure = "auth_timeout"
            raise
        if authenticating and response.status_code >= 400:
            auth_failure = failure(requests.HTTPError(response=response))
        return response

    # This affects neither other NextPick requests nor the browser login flow.
    requests.Session.send = bounded
    try:
        print("NEXT_STAGE=auth", flush=True)
        from kaggle import api

        if auth_failure:
            raise KaggleError(auth_failure)
        if not getattr(api, "_authenticated", False):
            try:
                api.authenticate()
            except SystemExit:
                raise KaggleError(auth_failure or "auth") from None
        authenticating = False
        print("NEXT_STAGE=" + ("pages" if slug else "list"), flush=True)
        return _read(lambda: pages(api, slug) if slug else list(listing(api)))
    finally:
        requests.Session.send = send


if __name__ == "__main__":
    try:
        data = _worker(sys.argv[1] if len(sys.argv) > 1 else None)
        print("NEXT_DATA=" + json.dumps(data, ensure_ascii=True))
    except (Exception, SystemExit) as exc:
        code = (
            exc.code
            if isinstance(exc, KaggleError)
            else "auth"
            if isinstance(exc, SystemExit)
            else failure(exc)
        )
        print("NEXT_ERROR=" + code, flush=True)
        sys.exit(1)
