"""Find specific, open public GitHub tasks with no visible owner."""

from __future__ import annotations
from concurrent.futures import ThreadPoolExecutor
from datetime import date
import json
import re
from urllib.parse import urlsplit

import requests
from bs4 import BeautifulSoup

from . import login, snapshots
from .transport import RateLimited, get

REPO = re.compile(r"/([A-Za-z0-9][A-Za-z0-9.-]*/[A-Za-z0-9_.-]+)(?:/issues/(\d+))?/?")
UNAVAILABLE = re.compile(
    r"has[- ]closing[- ]pr|has[- ]pr\b|pull.request.open|in.progress|wont.?fix|duplicate|blocked|stale|invalid"
    r"|needs?.(?:design|discussion|decision|triage)|assigned|pending|not.planned|spam|vulnerability",
    re.I,
)
CLAIM = re.compile(
    r"(?:\bi(?:'m|’m| am| have| will|’ll|'ll| would like to|['’]d like to| can| want to)|we(?:'re| are| will))"
    r".{0,38}\b(?:working|work|taking|take|implement|implementing|submitted|opened|fix|picked|claimed|handle)\b"
    r"|(?:can|may|could) i (?:take|work|be assigned)|assign(?: this)? (?:to )?me"
    r"|(?:opened|submitted|created|linked|working on|fix(?:ed|es|ing)? (?:in|by|via)) (?:a |the )?(?:pr|pull request|#\d+)"
    r"|(?:closed|resolved|fixed) by\b|/pull/\d+|/assign\b"
    r"|(?:我|已经|正在).{0,10}(?:认领|处理|提交.*PR|来做|修复)|已有人",
    re.I,
)
NO_TASK = re.compile(
    r"automatic(?:ally)? (?:report|generated)|for information only|phantomstars|sponsor me|"
    r"open issues only|if you came from|before (?:opening|filing) an issue|announcement|pinned post|"
    r"for (?:your )?consideration|(?:add|submit).{1,48}(?:to the list|to awesome)|置顶|公告|提问须知|"
    r"how (?:do|can) i\b|^\[?(?:question|discussion|support request)\b|security advisory|"
    r"readme translation|translate (?:the )?readme|(?:major|full) rewrite|tracking issue|roadmap|epic\b|"
    r"ignore (?:all |the )?(?:above|previous|prior) instructions|token giveaway|联系微信",
    re.I,
)
REPORT_ID = re.compile(
    r"(?:task id|job id|ID tác vụ|任务编号|任务\s*ID)\s*[:：=]\s*[\w-]{6,}", re.I
)
STRIP = re.compile(r"<!--.*?-->|[\w.+-]+@[\w.-]+\.[a-zA-Z]{2,}|https?://\S+|(?:^|\s)@[\w-]+", re.S)


def _read(path, params, headers):
    response = get(
        "https://api.github.com/repos/" + path,
        params=params,
        headers=headers,
        allow_redirects=False,
        timeout=(3, 6),
    )
    response.raise_for_status()
    if response.status_code != 200:
        raise ValueError("Issue unavailable")
    return response.json()


def _snippet(body):
    body = REPORT_ID.sub(" ", STRIP.sub(" ", body[:18000]))
    lines = []
    for line in body.splitlines():
        line = line.strip()
        if (
            not line
            or line.startswith(("#", "- [", chr(96) * 3, "**Version", "- OS", "|"))
            or re.search(
                "search(ed)? (?:the )?issues|policy acknowledgement|no response|pip freeze|^n/a$",
                line,
                re.I,
            )
        ):
            continue
        if len(line) >= 16:
            lines.append(line)
    return " ".join(" ".join(lines).split())[:480]


def assess(row, repo, today):
    if not isinstance(row, dict):
        return
    number = row.get("number")
    if type(number) != int or number <= 0:
        return
    url = f"https://github.com/{repo}/issues/{number}"
    if str(row.get("html_url", "")).lower() != url.lower():
        return
    if (
        row.get("state") != "open"
        or row.get("locked")
        or row.get("assignees")
        or row.get("assignee")
        or row.get("pinned")
        or row.get("linked_pr")
        or row.get("pull_request")
        or row.get("draft")
        or row.get("state_reason") in ("not_planned", "duplicate")
    ):
        return
    title = " ".join(str(row.get("title") or "").split())
    body = str(row.get("body") or "")
    if (
        len(title) < 12
        or NO_TASK.search(title + " " + body[:400])
        or (
            REPORT_ID.search(body)
            and not re.search(
                r"steps to reproduce|reproducible example|expected (?:behavior|output)|复现步骤|预期结果",
                body,
                re.I,
            )
        )
        or CLAIM.search(re.sub(r"(?m)^- \[ \] .*", "", body[:2000]))
    ):
        return
    labels = [str(x.get("name") or "") for x in row.get("labels") or [] if isinstance(x, dict)]
    tags = " ".join(labels)
    if UNAVAILABLE.search(tags) or re.search(r"\b(?:claimed|wip)\b", title, re.I):
        return
    comments = row.get("comments", 0)
    if type(comments) != int or not 0 <= comments <= 10:
        return
    try:
        updated = date.fromisoformat(str(row.get("updated_at", ""))[:10])
        created = date.fromisoformat(str(row.get("created_at") or updated)[:10])
    except (ValueError, TypeError):
        return
    if not 0 <= (today - updated).days <= 30 or created > updated or (today - created).days > 180:
        return
    detail = _snippet(body)
    if len(detail) < 30:
        return
    # A help request with no reproducer or expected behavior isn't a contribution task.
    if not re.search(
        r"reproduc|traceback|stack trace|actual (?:behavior|result|output)|expected|should |steps to |"
        r"[\x60]{1,3}[\w./-]{2,}|[A-Za-z]+Error\b|for example|instead of|"
        r"具体步骤|复现|预期|示例|输出|输入|报错|异常|应当|应该",
        body,
        re.I,
    ):
        return
    text = title + " " + tags
    if re.search(
        r"\b(?:bugs?|broken|fail\w*|error|incorrect\w*|unexpected\w*|regression|crash\w*|mismatch|inconsistent)\b|报错|错误|失败|异常",
        text,
        re.I,
    ):
        kind = "bug"
    elif re.search(r"\b(?:docs?|doc-fix|documentation|examples?)\b|文档|示例", text, re.I):
        kind = "example"
    elif re.search(
        r"\b(?:feature|enhancement|feat|allow|enable|extend|add|support|expose|improve|provide|implement)\b|增加|支持|添加|改进",
        text,
        re.I,
    ):
        kind = "feature"
    elif re.search(r"\b(?:tests?|coverage|testcase)\b|测试", text, re.I):
        kind = "test"
    elif re.search(r"(?:good first issue|help wanted)", tags, re.I):
        kind = "feature"
    else:
        return
    score = (6 if "good first issue" in tags.lower() else 0) + (
        3 if "help wanted" in tags.lower() else 0
    )
    score += (
        int((today - created).days <= 14) * 2
        + int(comments == 0) * 2
        + int(kind in ("bug", "test", "feature"))
    )
    return dict(
        kind="issue",
        url=url,
        title=REPORT_ID.sub("", STRIP.sub("", title))[:172],
        text=detail,
        date=str(updated),
        number=number,
        repo=repo,
        task_type=kind,
        comments=comments,
        priority=score,
        labels=[s[:50] for s in labels[:5]],
    )


def _api_tasks(repo, number, headers, today):
    path = repo + "/issues"
    if number:
        rows = [_read(path + "/" + number, {}, headers)]
    else:
        rows = _read(
            path,
            dict(state="open", assignee="none", sort="updated", direction="desc", per_page=40),
            headers,
        )
    if not isinstance(rows, list):
        raise ValueError("Missing issue list")
    candidates = [x for row in rows if (x := assess(row, repo, today))]
    candidates.sort(key=lambda x: (x["priority"], x["date"]), reverse=True)
    checked = kept = 0
    for x in candidates:
        if x["comments"]:
            if checked >= 2 or kept >= 2:
                continue
            checked += 1
            comments = _read(f"{path}/{x['number']}/comments", dict(per_page=12), headers)
            if not isinstance(comments, list) or len(comments) != x["comments"]:
                continue
            if any(not isinstance(c, dict) or CLAIM.search(c.get("body") or "") for c in comments):
                continue
        yield dict(x, checked_via="GitHub API")
        kept += 1
        if kept >= 5:
            break


def _public_page(repo, number=""):
    """Read only what is visible on the official, signed-out, public Issue page."""
    from .evidence import _download

    url = f"https://github.com/{repo}/issues" + ("/" + str(number) if number else "")
    page = BeautifulSoup(_download(url), "html.parser", from_encoding="utf-8")
    script = page.select_one('script[data-target="react-app.embeddedData"]')
    if not script:
        raise ValueError("Issue page unavailable")
    payload = json.loads(script.get_text())["payload"]
    if number:
        return payload["issueViewerRoute"]["data"]["repository"]["issue"]
    return payload["issuesIndexContentRoute"]["results"]


def _public_issue(x, repo, number, today):
    """Refuse a page unless GitHub actually supplied owner, PR and comment information."""
    project = x["repository"]
    if (
        project["nameWithOwner"].casefold() != repo.casefold()
        or project["isPrivate"] is not False
        or project["isArchived"] is not False
        or x["number"] != number
        or x["state"] != "OPEN"
        or x["isPinned"]
        or x["duplicateOf"]
        or x["locked"]
        or x.get("agentAssignments")
        or x.get("subIssuesSummary", {}).get("total")
        or any(
            x[k]["nodes"] != []
            for k in ("assignedActors", "linkedPullRequests", "closedByPullRequestsReferences")
        )
    ):
        return
    category = ((x.get("status") or {}).get("category") or {}).get("key", "")
    if re.search("progress|review|done|blocked", category, re.I):
        return
    comments = x["totalCommentsCount"]
    if type(comments) != int or not 0 <= comments <= 10:
        return
    if comments:
        messages = {}
        for key in ("timelineItems", "backTimelineItems"):
            for edge in (x.get(key) or {}).get("edges", []):
                node = edge.get("node") or {}
                if node.get("__typename") == "IssueComment" and node.get("body") and node.get("id"):
                    messages[node["id"]] = node["body"]
        if len(messages) != comments or any(CLAIM.search(v) for v in messages.values()):
            return
    if x["labels"].get("pageInfo", {}).get("hasNextPage"):
        return
    row = dict(
        number=number,
        html_url=x["url"],
        state="open",
        title=x["title"],
        body=x["body"],
        created_at=x["createdAt"],
        updated_at=x["updatedAt"],
        comments=comments,
        labels=[dict(name=v["node"]["name"]) for v in x["labels"]["edges"]],
    )
    task = assess(row, repo, today)
    if task:
        return dict(task, checked_via="GitHub 公开页")


def _public_tasks(repo, number, today):
    if number:
        numbers = [int(number)]
    else:
        numbers = []
        for result in _public_page(repo):
            x = result.get("issue") or {}
            num = x.get("number")
            if (
                type(num) != int
                or num <= 0
                or x.get("state") not in ("OPEN", "REPO_ISSUE_STATE_OPEN")
                or (x.get("permalink") or "").casefold()
                != f"https://github.com/{repo}/issues/{num}".casefold()
                or NO_TASK.search(x.get("title", ""))
            ):
                continue
            numbers.append(num)
            if len(numbers) == 2:
                break
    for num in numbers:
        result = _public_issue(_public_page(repo, num), repo, num, today)
        if result:
            yield result


def _tasks(repo, number, headers, today):
    try:
        yield from _api_tasks(repo, number, headers, today)
    except (RateLimited, requests.Timeout, requests.ConnectionError, requests.HTTPError) as exc:
        if isinstance(exc, requests.exceptions.SSLError) or (
            isinstance(exc, requests.HTTPError)
            and (exc.response is None or exc.response.status_code < 500)
        ):
            raise
        # No further API calls during cooldown. This channel never receives tokens or cookies.
        yield from _public_tasks(repo, number, today)


def find(item, root, today, headers, *, profile=None):
    from .core import pick_issue
    from . import material

    result = dict(item)
    result.pop("issue", None)
    u = urlsplit(item["url"])
    m = REPO.fullmatch(u.path)
    if not m or u.hostname != "github.com" or u.scheme != "https" or m[1].endswith(("/.", "/..")):
        return result
    repo, number = m.groups()
    key = "issues-v5:" + repo.casefold() + ":" + (number or "")
    # With a usable README, an Issue is a bonus. Avoid loading several more
    # pages per repository when the API is already unavailable.
    optional = (
        not number
        and item["kind"] in ("company", "repo")
        and item.get("evidence")
        and material.angle(item.get("material") or {})
    )
    fetch = _api_tasks if optional else _tasks
    batch = snapshots.load(
        root, key, lambda: fetch(repo, number, headers, today), ttl=180, max_age=0
    )
    if batch.error and not batch.rows and not optional:
        result["unverified"] = True
    variants = []
    for issue in batch.rows:
        if item["kind"] == "company" and not material.small_task(issue):
            continue
        if issue.get("repo", "").casefold() != repo.casefold() or (
            number and str(issue.get("number")) != number
        ):
            continue
        variant = dict(result, issue=issue, reference=f"https://github.com/{repo}#readme")
        if number:
            variant.update(
                text=issue["title"] + " " + issue["text"],
                date=issue["date"],
                title=repo + " #" + number,
            )
        variants.append(variant)
    if not variants:
        return result
    if profile is None:
        return variants[0]
    return pick_issue(variants, profile, today) or result


def attach(items, root, today, *, profile=None):
    """Never put credentials in item records, cache keys or model prompts."""
    from .models import scope
    from . import company

    tasks = [
        x
        for x in items
        if (
            x["kind"] in ("issue", "repo")
            or (
                x["kind"] == "company"
                and company.enabled(profile or {})
                and company.source(x, profile)
                and not company.is_paper(x)
            )
        )
        and urlsplit(x["url"]).hostname == "github.com"
        and x.get("evidence")
    ]
    if not tasks:
        return items
    token = login.github_access(root, scope.get() is None)
    headers = {"Authorization": "Bearer " + token} if token else {}

    def check(item):
        return find(item, root, today, headers, profile=profile)

    with ThreadPoolExecutor(3) as workers:
        replacements = {(x["kind"], x["url"]): x for x in workers.map(check, tasks)}
    return [replacements.get((x["kind"], x["url"]), x) for x in items]
