"""Network input is data only. Fetch feeds from trusted URLs you choose."""

import csv
from pathlib import Path
import json
import re
import subprocess
import sys
import threading
import time
from datetime import date, timedelta
from urllib.parse import urlsplit

import feedparser
from .kaggle_meta import KaggleError
from .transport import get


def safe(url):
    if not isinstance(url, str) or re.search(r"[\s<>\\]", url):
        return False
    try:
        parsed = urlsplit(url)
        return bool(
            parsed.scheme == "https"
            and parsed.hostname
            and not parsed.username
            and not parsed.password
        )
    except ValueError:
        return False


def feed(url, kind):
    if not safe(url):
        raise ValueError("Use HTTPS")
    r = get(url, timeout=(4, 8))
    r.raise_for_status()
    parsed = feedparser.parse(r.content)
    if parsed.bozo and not parsed.entries:
        raise ValueError("Unreadable feed")
    for e in parsed.entries[:25]:
        stamp = e.get("published_parsed") or e.get("updated_parsed")
        if not stamp or not safe(e.get("link", "")):
            continue
        title = " ".join(e.get("title", "").split())
        if kind == "peer" and re.search(r" (starred|followed) ", title):
            continue
        if (
            urlsplit(url).hostname == "github.com"
            and len(urlsplit(url).path.strip("/").split("/")) >= 2
            and kind != "peer"
        ):
            title = url.split("github.com/")[1].split("/")[1] + " · " + title
        yield dict(
            title=title[:160],
            date=str(date(*stamp[:3])),
            url=e.link,
            kind=kind,
            text=re.sub("<[^>]*>", " ", e.get("summary", ""))[:1200],
        )


def github(query, kind, days, owner=True, *, root=None):
    if re.search(r"(?i)(?:^|\s)-?(?:is|visibility):(?:private|internal)|(?:^|\s)-is:public", query):
        return
    suffix = "repositories" if kind == "repo" else "issues"
    since = date.today() - timedelta(days=days)
    rule = (
        f"created:>={since} archived:false stars:>=5"
        if kind == "repo"
        else f'is:issue is:open no:assignee label:"good first issue" updated:>={since}'
    )
    headers = {}
    from .login import github_access

    token = github_access(root, owner)
    if token:
        headers["Authorization"] = "Bearer " + token
    r = get(
        "https://api.github.com/search/" + suffix,
        headers=headers,
        params={
            "q": query + " is:public " + rule,
            "per_page": 15,
            "sort": "stars" if kind == "repo" else "updated",
        },
        timeout=(4, 8),
        allow_redirects=False,
    )
    r.raise_for_status()
    for x in r.json()["items"]:
        if x.get("private") or x.get("visibility", "public") != "public":
            continue
        if x.get("archived") or x.get("disabled") or x.get("fork") or x.get("pull_request"):
            continue
        if kind == "issue" and (
            x.get("assignees") or x.get("state", "open") != "open" or x.get("locked")
        ):
            continue
        link = x.get("html_url", "")
        if not safe(link) or urlsplit(link).hostname != "github.com":
            continue
        yield dict(
            title=x.get("full_name") or x.get("title", ""),
            kind=kind,
            url=link,
            date=(x.get("created_at" if kind == "repo" else "updated_at") or "")[:10],
            stars=x.get("stargazers_count", 0),
            source="GitHub 搜索" if kind == "repo" else "GitHub Issue",
            description=x.get("description") or "",
            language=x.get("language") or "",
            topics=x.get("topics") or [],
            text=" ".join(
                [x.get(k) or "" for k in ("description", "language", "body")]
                + (x.get("topics") or [])
            )[:1500],
        )


def contests(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            link = row.get("url") or row.get("ref", "")
            if re.fullmatch("[a-zA-Z0-9_-]+", link):
                link = "https://www.kaggle.com/competitions/" + link
            if safe(link) and re.match(r"^\d{4}-\d{2}-\d{2}", row.get("deadline") or ""):
                try:
                    deadline = str(date.fromisoformat(row["deadline"][:10]))
                except ValueError:
                    continue
                yield dict(
                    title=row.get("title") or link,
                    url=link,
                    kind="contest",
                    date=str(date.today()),
                    deadline=deadline,
                    text=row.get("tags") or "",
                    entry=(row.get("entry") or "")[:10],
                    task=(row.get("task") or "")[:350],
                    eligibility=(row.get("eligibility") or "")[:180],
                    solo=(row.get("solo") or "").lower() in ("true", "yes", "1", "是"),
                    source="手动导入",
                    evidence=(row.get("evidence") or "")[:1500],
                    rules=row["rules"] if safe(row.get("rules")) else "",
                )


def company(org, days, *, root=None, owner=False):
    if not re.fullmatch(r"[A-Za-z0-9_-]+", org):
        return
    from .login import github_access

    token = github_access(root, owner)
    r = get(
        f"https://api.github.com/orgs/{org}/repos",
        headers={"Authorization": "Bearer " + token} if token else {},
        params={"sort": "created", "type": "public", "per_page": 15},
        timeout=(4, 8),
        allow_redirects=False,
    )
    r.raise_for_status()
    yield from _company_rows(r.json(), [org], days)


def company_search(orgs, days, *, root=None, owner=False):
    """Use one public repository search when organization listings are unavailable."""
    from .login import github_access

    names = [name for name in orgs if re.fullmatch(r"[A-Za-z0-9_-]{1,39}", name)][:5]
    if not names:
        return
    query = " ".join("org:" + org for org in names)
    cutoff = str(date.today() - timedelta(days=days))
    token = github_access(root, owner)
    response = get(
        "https://api.github.com/search/repositories",
        params={
            "q": query + f" created:>={cutoff} archived:false fork:false is:public stars:>=5",
            "per_page": 50,
            "sort": "stars",
        },
        headers={"Authorization": "Bearer " + token} if token else {},
        timeout=(4, 8),
        allow_redirects=False,
    )
    response.raise_for_status()
    rows = response.json()
    if rows.get("incomplete_results") and not rows.get("items"):
        raise TimeoutError("Incomplete repository list")
    yield from _company_rows(rows["items"], names, days)


def _company_rows(rows, orgs, days):
    if not isinstance(rows, list):
        raise ValueError("Unknown repository format")
    allowed = {org.casefold() for org in orgs}
    cutoff = str(date.today() - timedelta(days=days))
    for x in rows:
        if (
            not isinstance(x, dict)
            or x.get("fork")
            or x.get("archived")
            or x.get("disabled")
            or x.get("private")
            or type(x.get("stargazers_count")) is not int
            or x["stargazers_count"] < 5
            or not isinstance(x.get("created_at"), str)
            or not cutoff <= x["created_at"][:10] <= str(date.today())
        ):
            continue
        name = x.get("full_name") or ""
        if (
            not isinstance(name, str)
            or not re.fullmatch(r"[A-Za-z0-9_-]+/[A-Za-z0-9_.-]+", name)
            or name.split("/")[0].casefold() not in allowed
            or name.split("/")[1] in (".", "..")
            or x.get("visibility", "public") != "public"
            or str(x.get("html_url") or "").lower() != "https://github.com/" + name.lower()
        ):
            continue
        yield dict(
            title=x["full_name"],
            url=x["html_url"],
            kind="company",
            date=x["created_at"][:10],
            stars=x["stargazers_count"],
            description=x.get("description") or "",
            language=x.get("language") or "",
            topics=x.get("topics") or [],
            pushed=(x.get("pushed_at") or "")[:10],
            text=" ".join(
                [x.get("description") or "", x.get("language") or "", *x.get("topics", [])]
            ),
        )


def trending():
    from bs4 import BeautifulSoup

    r = get("https://github.com/trending/python?since=weekly", timeout=(4, 8))
    r.raise_for_status()
    cards = BeautifulSoup(r.content, "html.parser").select("article.Box-row")
    if not cards:
        raise ValueError("Trending list missing")
    for row in cards:
        a = row.select_one("h2 a")
        if not a:
            continue
        name = a.get("href", "").strip("/")
        if not re.fullmatch(r"[\w.-]+/[\w.-]+", name):
            continue
        yield dict(
            kind="repo",
            title=name,
            url="https://github.com/" + name,
            description=row.p.get_text(strip=True) if row.p else "",
            text="Python " + (row.p.get_text(strip=True) if row.p else ""),
            date=str(date.today()),
            source="GitHub 周榜",
            language="Python",
        )


def spaces():
    r = get("https://huggingface.co/api/spaces?sort=trendingScore&limit=25", timeout=(4, 8))
    r.raise_for_status()
    for x in r.json():
        if x.get("id") and not x.get("private") and (x.get("trendingScore") or 0) > 0:
            yield dict(
                kind="repo",
                title=x["id"],
                url="https://huggingface.co/spaces/" + x["id"],
                date=str(date.today()),
                source="HF Spaces 热榜",
                text=" ".join(
                    tag
                    for tag in (x.get("tags") or [])
                    if not tag.startswith(("region:", "mcp-server"))
                )
                + " "
                + x["id"].replace("-", " "),
            )


def devpost():
    from datetime import datetime

    r = get("https://devpost.com/api/hackathons?status[]=open", timeout=(4, 8))
    r.raise_for_status()
    for x in r.json()["hackathons"]:
        if (
            x.get("invite_only")
            or x.get("open_state") != "open"
            or (x.get("displayed_location") or {}).get("location") != "Online"
        ):
            continue
        try:
            date_text = x["submission_period_dates"].split(" - ")[-1]
            deadline = str(datetime.strptime(date_text, "%b %d, %Y").date())
        except (ValueError, KeyError, AttributeError):
            continue
        if x.get("title") and safe(x.get("url")):
            yield dict(
                kind="contest",
                title=x["title"],
                url=x["url"],
                date=str(date.today()),
                deadline=deadline,
                source="Devpost",
                organizer=x.get("organization_name"),
                participants=int(re.sub("[^0-9]", "", str(x.get("registrations_count"))) or 0),
                text=" ".join(t["name"] for t in (x.get("themes") or []) if t.get("name")),
            )


_KAGGLE_BUDGET = 22
_kaggle_slots = threading.BoundedSemaphore(2)


def kaggle_csv(*, timeout=8):
    from .login import kaggle_command

    result = subprocess.run(
        [*kaggle_command(), "competitions", "list", "--csv", "--sort-by", "recentlyCreated"],
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        capture_output=True,
        encoding="utf8",
        stdin=subprocess.DEVNULL,
        timeout=timeout,
        check=True,
    )
    lines = result.stdout.splitlines()
    start = next(
        (
            i
            for i, line in enumerate(lines)
            if "deadline" in line and ("ref" in line or "title" in line)
        ),
        None,
    )
    if start is None:
        raise KaggleError("format")
    for row in csv.DictReader(lines[start:]):
        link = row.get("ref") or row.get("url", "")
        if "://" not in link:
            link = "https://www.kaggle.com/competitions/" + link
        if safe(link) and re.match(r"^\d{4}-\d{2}-\d{2}", row.get("deadline") or ""):
            yield dict(
                kind="contest",
                title=row.get("title") or link.rsplit("/", 1)[-1].replace("-", " "),
                url=link,
                source="Kaggle",
                deadline=row["deadline"][:10],
                date=str(date.today()),
                participants=int(re.sub(r"[^0-9]", "", row.get("teamCount") or "") or 0),
                text="Kaggle " + (row.get("category") or ""),
            )


def _marker(output, key):
    if isinstance(output, bytes):
        output = output.decode("utf8", errors="replace")
    for line in reversed((output or "").splitlines()):
        if line.startswith(key):
            return line[len(key) :]
    return ""


def kaggle_sdk(*args):
    """One budget for startup, authentication, transport retries and response parsing."""
    if args and (len(args) != 1 or not re.fullmatch(r"[\w-]+", args[0])):
        raise ValueError("Invalid competition name")
    started = time.monotonic()
    if not _kaggle_slots.acquire(timeout=_KAGGLE_BUDGET):
        raise KaggleError("pages_timeout" if args else "list_timeout")
    try:
        remaining = _KAGGLE_BUDGET - (time.monotonic() - started)
        if remaining < 1:
            raise KaggleError("pages_timeout" if args else "list_timeout")
        result = subprocess.run(
            [sys.executable, str(Path(__file__).with_name("kaggle_meta.py")), *args],
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            encoding="utf8",
            errors="replace",
            stdin=subprocess.DEVNULL,
            timeout=remaining,
            capture_output=True,
            check=True,
        )
    except subprocess.TimeoutExpired as exc:
        stage = _marker(exc.stdout, "NEXT_STAGE=")
        raise KaggleError(
            {"auth": "auth_timeout", "pages": "pages_timeout", "list": "list_timeout"}.get(
                stage, "startup"
            )
        ) from None
    except subprocess.CalledProcessError as exc:
        code = _marker(exc.stdout, "NEXT_ERROR=")
        raise KaggleError(code) from None
    finally:
        _kaggle_slots.release()
    raw = _marker(result.stdout, "NEXT_DATA=")
    if not raw:
        raise KaggleError("format")
    try:
        data = json.loads(raw)
    except ValueError:
        raise KaggleError("format") from None
    if not isinstance(data, dict if args else list):
        raise KaggleError("format")
    return data


def kaggle():
    started = time.monotonic()
    try:
        yield from kaggle_sdk()
    except KaggleError as exc:
        # The CLI uses the same service. Do not wait for a second request when the
        # network, permissions or service are the reason the SDK call failed.
        remaining = _KAGGLE_BUDGET - (time.monotonic() - started)
        if exc.code not in ("format", "missing") or remaining < 2:
            raise
        from .login import cli_path

        if exc.code == "missing" and (not cli_path() or cli_path() == sys.executable):
            raise
        yield from kaggle_csv(timeout=min(8, remaining))
