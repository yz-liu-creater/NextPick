"""Gather public candidates. Fail independently and expose a small, non-personal report."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import partial
import json

from . import catalog, login, models, snapshots, sources

# These are fixed public queries, not a serialization of anyone's profile.
ORGANIZATIONS = ("bytedance", "QwenLM", "openai", "facebookresearch", "NVIDIA")


@dataclass
class Result:
    items: list[dict]
    checks: list[dict]

    @property
    def unavailable(self):
        return not self.items and any(row["failed"] for row in self.checks)


def _provider(name, root, refresh):
    result = catalog.check(name, refresh=refresh, root=root)
    return result["entries"], {
        key: result[key] for key in ("name", "count", "status", "failed", "stale")
    }


def _extra(name, key, read, root, refresh):
    batch = snapshots.load(root, key, read, refresh=refresh)
    items = list(snapshots.entries(batch))
    status = batch.error or f"已读取 {len(items)} 条"
    if batch.stale:
        status += " · 已用缓存"
    return items, dict(
        name=name, count=len(items), status=status, failed=bool(batch.error), stale=batch.stale
    )


def _read(job):
    name, read = job
    try:
        return read()
    except Exception as exc:
        return [], dict(name=name, count=0, status=snapshots.problem(exc), failed=True, stale=False)


def discover(profile, csv=None, root=None, *, refresh=False, public=False):
    """public avoids login-only providers, local feeds and tokens (diagnostic mode)."""
    owner = not public and models.scope.get() is None
    snapshots.prune(root)
    days = profile.get("days", 30)
    jobs = []
    for name in catalog.PROVIDERS:
        if name == "Kaggle" and not (owner and profile.get("kaggle", True) and login.cli_path()):
            continue
        # Never open a user's signed-in browser in a public diagnostic.
        store = None if public and name == catalog.NAME else root
        jobs.append((name, partial(_provider, name, store, refresh)))

    def extra(name, fn, *args, cache=True):
        key = json.dumps([name, args], ensure_ascii=False, default=str)
        jobs.append(
            (name, partial(_extra, name, key, partial(fn, *args), root if cache else None, refresh))
        )

    # Locally registered accounts have empty lists. Keep their free text on this device.
    automatic = (
        profile.get("goal") in ("", "portfolio")
        and not profile.get("queries")
        and not profile.get("companies")
    )
    companies = ORGANIZATIONS if automatic else profile.get("companies", ORGANIZATIONS)
    queries = ["language:Python"] if automatic else profile.get("queries", [])
    account_root = None if public else root
    for org in dict.fromkeys(companies):
        extra("GitHub 组织", partial(sources.company, root=account_root, owner=owner), org, days)
    for q in dict.fromkeys(queries):
        for kind in ("repo", "issue"):
            extra(
                "GitHub 搜索" if kind == "repo" else "GitHub Issue",
                partial(sources.github, root=account_root),
                q,
                kind,
                days,
                owner,
            )
    if not public:
        for url in profile.get("feeds", {}).get("repo", []):
            extra("订阅", sources.feed, url, "repo", cache=False)
        for name in profile.get("peers", []):
            extra("公开动态", sources.feed, f"https://github.com/{name}.atom", "peer", cache=False)
        if csv:
            extra("本地 CSV", sources.contests, csv, cache=False)

    items, checks = [], []
    with ThreadPoolExecutor(max_workers=6) as pool:
        for batch, status in pool.map(_read, jobs):
            items.extend(batch)
            checks.append(status)
    # Search and individual organization listings have independent availability.
    # Recover the missing groups together. Never retry a rejected login this way.
    org_checks = [row for row in checks if row["name"] == "GitHub 组织"]
    failed = [
        org
        for org, check in zip(dict.fromkeys(companies), org_checks)
        if check["failed"]
        and check["status"].split(" · ")[0]
        in ("请求限流", "读取超时", "HTTP 502", "HTTP 503", "HTTP 504", "数据格式变化")
    ]
    if failed:
        label = "GitHub 新仓库搜索"
        key = json.dumps([label, failed[:5], days])
        read = partial(sources.company_search, failed[:5], days, root=account_root, owner=owner)
        extra_items, check = _read((label, partial(_extra, label, key, read, root, refresh)))
        checks.append(check)
        if extra_items:
            fresh = {x["url"].casefold() for x in extra_items}
            items = [
                x for x in items if x.get("kind") != "company" or x["url"].casefold() not in fresh
            ]
            items.extend(extra_items)
    return Result(items, checks)
