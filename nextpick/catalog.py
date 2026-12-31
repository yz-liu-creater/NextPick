"""Public catalogues and optional signed-in connectors."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, date, timezone
import json, re, time
from urllib.parse import urljoin
import requests
from bs4 import BeautifulSoup
from . import sources, snapshots
from . import rules
from .transport import get, RateLimited
from .competitions import crowd, worldquant, NAME


def html(url):
    r = get(url)
    r.raise_for_status()
    return BeautifulSoup(r.content, "html.parser", from_encoding="utf8")


def contest(name, title, url, deadline, text, **data):
    return dict(
        title=title,
        kind="contest",
        source=name,
        url=url,
        deadline=deadline,
        text=text[:600],
        date=str(date.today()),
        **data,
    )


def driven():
    url = "https://www.drivendata.org/competitions/"
    for card in html(url).select(".active-comp"):
        a = card.select_one("h3 a,h2 a")
        info = " ".join(card.stripped_strings)
        found = re.search(r"Until ([A-Za-z]{3}) (\d{1,2}), (\d{4})", info)
        if not (a and a.get("href") and found):
            continue
        month = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split().index(found[1]) + 1
        end = str(date(int(found[3]), month, int(found[2])))
        yield contest("DrivenData", a.get_text(strip=True), urljoin(url, a["href"]), end, info)


DATAWHALE_PAGE = "https://github.com/orgs/datawhalechina/repositories?type=all&sort=updated"


def _dw_rows(records, channel):
    if not isinstance(records, list):
        raise ValueError("Invalid repository listing")
    for x in records:
        if not isinstance(x, dict):
            continue
        name = x.get("name", "")
        if (
            not isinstance(name, str)
            or not re.fullmatch(r"[a-zA-Z0-9_.-]+", name)
            or name in (".", "..")
        ):
            continue
        if (
            x.get("fork")
            or x.get("archived")
            or x.get("isFork")
            or x.get("isArchived")
            or x.get("private")
        ):
            continue
        if x.get("type", "Public").lower() != "public":
            continue
        updated = x.get("lastUpdated") or {}
        if not isinstance(updated, dict) or updated.get("hasBeenPushedTo") is False:
            continue
        stamp = x.get("pushed_at") or updated.get("timestamp")
        try:
            day = str(date.fromisoformat(stamp[:10]))
        except (TypeError, ValueError):
            continue
        title = "datawhalechina/" + name
        yield dict(
            source="Datawhale",
            title=title,
            date=day,
            kind="repo",
            url="https://github.com/" + title,
            text=x.get("description") or name,
            channel=channel,
        )


class DatawhaleError(Exception):
    pass


def datawhale():
    reason = "GitHub API 暂不可用"
    try:
        r = get(
            "https://api.github.com/orgs/datawhalechina/repos?sort=pushed&per_page=30",
            timeout=(4, 7),
        )
        if r.status_code == 429 or (
            r.status_code == 403 and r.headers.get("X-RateLimit-Remaining") == "0"
        ):
            reason = "GitHub API 限流"
        r.raise_for_status()
        rows = list(_dw_rows(r.json(), "GitHub API"))
        if rows:
            yield from rows
            return
    except RateLimited:
        reason = "GitHub API 限流"
    except (requests.RequestException, ValueError):
        pass
    try:
        page = html(DATAWHALE_PAGE)
        tag = page.select_one('script[data-target="react-app.embeddedData"]')
        if tag:
            records = json.loads(tag.get_text())["payload"]["orgReposPageRoute"]["repositories"]
            rows = list(_dw_rows(records, reason + "，已切换到公开网页"))
            if rows:
                yield from rows
                return
    except (requests.RequestException, ValueError, KeyError, TypeError):
        pass
    raise DatawhaleError(reason + "，备用网页也未能读取")


def codabench():
    url = "https://www.codabench.org/api/competitions/"
    r = get(url, params={"page_size": 20})
    r.raise_for_status()

    def details(x):
        try:
            response = get(url + str(int(x["id"])) + "/", timeout=(4, 7))
            response.raise_for_status()
            d = response.json()
            now = datetime.now(timezone.utc)
            ends = [
                p["end"]
                for p in d["phases"]
                if p.get("start")
                and p.get("end")
                and datetime.fromisoformat(p["start"].replace("Z", "+00:00"))
                <= now
                < datetime.fromisoformat(p["end"].replace("Z", "+00:00"))
            ]
            if not d.get("published") or not ends:
                return
            desc = BeautifulSoup(d.get("description") or "", "html.parser").get_text(
                " ", strip=True
            )
            terms = BeautifulSoup(d.get("terms") or "", "html.parser").get_text(" ", strip=True)
            page = "https://www.codabench.org/competitions/" + str(x["id"]) + "/"
            return contest(
                "Codabench",
                x["title"],
                page,
                min(ends)[:10],
                desc,
                organizer=x.get("owner_display_name"),
                rules=page,
                task=rules.excerpt(desc),
                **rules.individual(terms),
                **rules.entry_details(terms, min(ends)[:10]),
                evidence=(desc[:700] + " " + terms[:700]) if terms else "",
                phase=True,
            )
        except (KeyError, ValueError, TypeError, requests.RequestException) as exc:
            return exc

    failures = []
    with ThreadPoolExecutor(3) as workers:
        for item in workers.map(details, r.json()["results"][:6]):
            if isinstance(item, Exception):
                failures.append(item)
            elif item:
                yield item
    if failures:
        raise failures[0]


def numerai():
    r = requests.post(
        "https://api-tournament.numer.ai/",
        json={"query": "{ rounds(limit: 1) { number openTime closeTime } }"},
        timeout=10,
    )
    r.raise_for_status()
    for x in r.json()["data"]["rounds"]:
        if datetime.now(timezone.utc) < datetime.fromisoformat(
            x["closeTime"].replace("Z", "+00:00")
        ):
            yield contest(
                "Numerai",
                "Numerai · 第 " + str(x["number"]) + " 轮",
                "https://numer.ai/tournament",
                x["closeTime"][:10],
                "quant finance data prediction 金融预测",
                deadline_full=x["closeTime"],
                phase=True,
            )


def tianchi():
    # The public event list is rendered client-side. No personal cookies are used.
    from playwright.sync_api import sync_playwright
    import sys

    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            headless=True, channel="msedge" if sys.platform == "win32" else None
        )
        try:
            page = browser.new_page()
            page.goto(
                "https://tianchi.aliyun.com/competition",
                wait_until="domcontentloaded",
                timeout=25000,
            )
            page.wait_for_function(
                """()=>Array.from(document.querySelectorAll("a[href*='/entrance/']")).some(a=>a.innerText.includes("比赛时间"))""",
                timeout=15000,
            )
            rows = page.locator("a[href*='/entrance/']").evaluate_all(
                "xs=>xs.map(a=>[a.href,a.innerText])"
            )
        finally:
            browser.close()
    for url, body in rows:
        if not re.fullmatch(r"https://tianchi.aliyun.com/competition/entrance/[0-9]+", url):
            continue
        m = re.search(r"比赛时间[：:]\s*[0-9.]+\s*~\s*(\d{4}\.\d{2}\.\d{2})", body)
        if not m or "立即报名" not in body or "赛后评测" in body or "日常学习赛" in body:
            continue
        lines = [s.strip() for s in body.splitlines() if s.strip()]
        if len(lines) < 2:
            continue
        title = re.sub(r"^(AI大模型赛|数据算法赛|工程开发赛|日常学习赛)", "", lines[0])
        try:
            end = str(datetime.strptime(m[1], "%Y.%m.%d").date())
        except ValueError:
            continue
        yield contest(
            "天池",
            title,
            url,
            end,
            lines[1],
            evidence=lines[1],
            evidence_kind="overview",
            eligibility="官网显示可报名，具体条件与报名截止请查看赛题页。",
            phase=True,
        )


PROVIDERS = {
    "Kaggle": sources.kaggle,
    "GitHub": sources.trending,
    "Hugging Face": sources.spaces,
    "Devpost": sources.devpost,
    "阿里云天池": tianchi,
    "Datawhale": datawhale,
    "DrivenData": driven,
    "AIcrowd": crowd,
    "Codabench": codabench,
    "Numerai": numerai,
    "WorldQuant BRAIN": worldquant,
}
cache = {}


def _listing(name, root, refresh):
    if name == NAME and root:
        return worldquant(root, refresh)
    return PROVIDERS[name]()


def _summary(name, batch):
    from .core import study_material

    rows = batch.rows
    eligible = [x for x in snapshots.entries(batch) if not study_material(x)]
    status = f"已读取 {len(rows)} 条"
    if name == "Datawhale" and rows:
        status += " · " + rows[0].get("channel", "公开仓库")
    examples = eligible if name == "Kaggle" and batch.stale else (eligible or rows)
    samples = [{"name": v["title"], "url": v["url"]} for v in examples[:3]]
    if name in (NAME, "AIcrowd") and rows:
        if any(x.get("partial") for x in rows):
            status += " · 部分来源失败"
        if any(x.get("expired") for x in rows):
            status += " · 同步失败，请重新登录"
        samples = []
        for item in sorted(
            rows, key=lambda x: (x["catalogue"], x["status"] in ("长期练习", "已结束"))
        ):
            info = item["status"] + " · " + item["title"]
            if item.get("entry"):
                info += " · 组队截止 " + item["entry"]
            elif item.get("deadline") and item["status"] != "长期练习":
                info += " · " + item["deadline"]
            samples.append(dict(name=info, url=item["url"]))
            if item.get("rules") or item.get("iqc_rules"):
                samples.append(
                    dict(
                        name="IQC 官方规则" if item.get("iqc_rules") else "官方规则",
                        url=item.get("rules") or item["iqc_rules"],
                    )
                )
    if batch.stale:
        stamp = datetime.fromtimestamp(batch.stamp).strftime("%m-%d %H:%M")
        status = f"{batch.error} · 缓存 {stamp}"
        if name == "Kaggle":
            status += f" · 初筛 {len(eligible)} 场"
    elif batch.error:
        status = ("部分结果 · " if rows else "") + batch.error
    elif batch.invalid:
        status += f" · 跳过 {batch.invalid} 条"
    return dict(
        name=name,
        ok=batch.available,
        status=status,
        entries=eligible,
        samples=samples,
        stale=batch.stale,
        failed=bool(batch.error),
        count=len(eligible),
    )


def check(name, refresh=False, root=None):
    key = (name, str(root)) if root else name
    cached = cache.get(key)
    if not refresh and cached:
        stamp, batch = cached
        if time.monotonic() - stamp < (45 if batch.error else snapshots.FRESH):
            return _summary(name, batch)
    # The BRAIN connector already has a dedicated, login-aware snapshot.
    storage = None if name == NAME else root
    batch = snapshots.load(
        storage,
        "provider:" + name,
        lambda: _listing(name, root, refresh),
        refresh=refresh,
        max_age=snapshots.KAGGLE_LIST_AGE if name == "Kaggle" else snapshots.MAX_AGE,
    )
    cache[key] = time.monotonic(), batch
    return _summary(name, batch)


def scan(refresh=False):
    def one(name):
        v = check(name, refresh)
        return {k: v[k] for k in ("name", "status", "ok", "samples")}

    with ThreadPoolExecutor(7) as workers:
        return list(workers.map(one, PROVIDERS))


def connected(name, root=None):
    for x in check(name, root=root)["entries"]:
        if x["kind"] != "contest" or x.get("deadline"):
            yield x
