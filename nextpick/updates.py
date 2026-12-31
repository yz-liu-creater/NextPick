"""Keep one local check result, independently of the last published edition."""

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from hashlib import sha256

from .core import identity
from .snapshots import FRESH


@dataclass
class ManualWindow:
    """Per inbox, never persisted. Each listing still has its own cache expiry."""

    start: datetime
    revision: int = -1
    declined: set[str] = field(default_factory=set)
    retry_after: dict[tuple[str, str], datetime] = field(default_factory=dict)

    def active(self, now):
        return self.start.date() == now.date() and 0 <= (now - self.start).total_seconds() < FRESH

    def candidates(self, items, now, revision):
        if self.revision != revision:
            self.declined.clear()
            self.retry_after.clear()
            self.revision = revision
        self.retry_after = {key: t for key, t in self.retry_after.items() if t > now}
        # A failed Issue lookup must not suppress the repository's own README.
        return [
            x
            for x in items
            if (x["kind"], x["url"]) not in self.retry_after
            and (not self.declined or candidate_key(x) not in self.declined)
        ]

    def remember(self, result, now):
        self.declined.update(result.declined)
        for key in result.unread:
            self.retry_after[key] = now + timedelta(seconds=60)


def candidate_key(item):
    """A retry should look for new material, not ask the editor to change its mind."""
    return sha256(identity(item["url"], project=True).encode()).hexdigest()


def _temporary(row):
    status = row.get("status", "").split(" · ")[0]
    return row.get("failed") and (
        status in {"请求限流", "读取超时", "无法连接", "读取失败", "HTTP 408", "HTTP 429"}
        or status.startswith("HTTP 5")
    )


def check(report, result, count):
    """Only store counts and flags, never raw source errors, URLs, or model output."""
    checks = report.checks if report else []
    return dict(
        listings=count,
        sources_failed=sum(bool(r.get("failed")) for r in checks),
        github_limited=any(
            r.get("failed")
            and r.get("name", "").startswith("GitHub")
            and r.get("status", "").split(" · ")[0] in ("请求限流", "HTTP 429")
            for r in checks
        ),
        screened=result.screened,
        qualified=result.qualified,
        read_errors=result.read_errors,
        editor_declined=bool(result.declined),
        incomplete=bool(report and (result.read_errors or any(_temporary(r) for r in checks))),
        picks=len(result.picks),
    )


def current(state, slot):
    retry = state.get("refresh_retry", {})
    return retry if retry.get("target") == slot.isoformat() else {}


def waiting(state, slot, now):
    return bool(slot and current(state, slot).get("after", "") > now.isoformat())


def cancel(state):
    state.pop("prepared", None)
    if state.pop("refresh_retry", None):
        state.pop("notice", None)


def defer(state, slot, now, draft):
    """One retry at delivery time, then two bounded retries on the same day."""
    check = draft.get("check", {})
    if draft["cards"] or not check.get("incomplete"):
        return False
    previous = current(state, slot)
    tries = previous.get("tries", 0)
    if now < slot:
        after = slot
    elif tries < 2:
        after = now + timedelta(minutes=(5, 15)[tries])
        tries += 1
        if after.date() != slot.date():
            return False
    else:
        return False
    rejected = previous.get("declined", []) if previous.get("revision") == draft["revision"] else []
    state.pop("prepared", None)
    state["refresh_retry"] = dict(
        target=slot.isoformat(),
        after=after.isoformat(),
        tries=tries,
        revision=draft["revision"],
        declined=sorted(set(rejected) | set(draft.get("declined", ()))),
    )
    state["last_check"] = dict(check, target=slot.isoformat(), at=now.isoformat(), status="retry")
    state["notice"] = f"部分来源读取失败，{after:%H:%M} 自动重试。"
    return True


def _empty_reason(check):
    if check.get("github_limited"):
        issue = "GitHub 请求限流"
    elif check.get("sources_failed"):
        issue = f"{check['sources_failed']} 个来源读取失败"
    elif check.get("read_errors"):
        issue = f"{check['read_errors']} 条详情未能核实"
    else:
        issue = ""
    if not check.get("listings") and issue:
        return issue
    reason = "模型未选中新项目" if check.get("editor_declined") else "没有足够合适的新项目"
    return f"{issue}，{reason}" if issue else reason


def record(state, slot, now, check, published):
    if published:
        state["published_at"] = now.isoformat(timespec="minutes")
        state.pop("notice", None)
        status = "published"
    else:
        status = "incomplete" if check.get("incomplete") else "empty"
        reason = _empty_reason(check)
        suffix = "，保留上期推荐。" if state.get("cards") else "。"
        state["notice"] = f"{slot:%H:%M} {reason}{suffix}"
    state["last_check"] = dict(check, target=slot.isoformat(), at=now.isoformat(), status=status)
