"""Competition sources. Only verified, time-limited events enter the ranking."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
import json, re, sys, threading
from urllib.parse import urljoin
import requests

AI = "https://www.aicrowd.com"
WQ = "https://www.worldquant.com/brain/iqc/"
BRAIN = "https://platform.worldquantbrain.com"
NAME = "WorldQuant BRAIN"
lock = threading.Lock()


def public(url):
    from .catalog import html

    return html(url)


def event(source, title, url, status, end="", **other):
    return dict(
        source=source,
        title=title,
        url=url,
        kind="contest",
        date=str(date.today()),
        deadline=end,
        status=status,
        catalogue=True,
        text="",
        **other,
    )


def ai_card(card, soon):
    link = card.select_one(".card-title a[href]")
    badge = card.select_one(".badge")
    if not link or not badge or not re.fullmatch(r"/challenges/[\w-]+", link["href"]):
        return
    title = link.get_text(" ", strip=True)
    label = badge.get_text(" ", strip=True)
    text = " ".join(card.stripped_strings)
    if (
        re.search(r"completed|closed|ended", label, re.I)
        or re.search(r"^test\b|#classroom", text + " " + title, re.I)
        or re.match(r"test\b", title, re.I)
    ):
        return
    row = event("AIcrowd", title, AI + link["href"], "预告" if soon else "日期待确认")
    row["text"] = text[:480]
    if soon:
        return row
    try:
        stamp = badge.get("title", "")
        end = datetime.strptime(stamp, "%Y-%m-%d %H:%M:%S UTC").replace(tzinfo=timezone.utc)
    except ValueError:
        return row
    now = datetime.now(timezone.utc)
    if end <= now:
        return
    row.update(deadline=str(end.date()), deadline_full=stamp, phase=True)
    if (end - now).days > 365 or re.search(r"benchmark|post[- ]challenge|practice", label, re.I):
        row["status"] = "长期练习"
        return row
    row["status"] = "规则待核实"
    try:
        page = public(row["url"])
        path = link["href"] + "/challenge_rules"
        if not any(urljoin(AI, a["href"]) == AI + path for a in page.select("a[href]")):
            return row
        rules = public(AI + path)
        lines = [" ".join(p.stripped_strings) for p in rules.select("p,li")]
        hits = [
            s[:350]
            for s in lines
            if re.search("eligib|submi|participant|team size|external data|deadline", s, re.I)
            and len(s) > 35
        ]
        if len(set(hits)) < 2:
            return row
        org = card.select_one('a[href^="/organizers/"]')
        from .rules import individual, entry_details, excerpt

        row.update(individual("\n".join(lines)))
        row.update(entry_details("\n".join(lines), row["deadline"]))
        row["task"] = excerpt(row["text"])
        row.update(
            status="进行中",
            catalogue=False,
            rules=AI + path,
            organizer=org.get_text(strip=True) if org else "",
            evidence="\n".join(hits[:5]),
            verified_on=str(date.today()),
        )
    except requests.RequestException:
        pass
    return row


def crowd():
    def listing(status):
        page = public(AI + "/challenges?status=" + status)
        if not page.select_one('input[name="status"],.card-challenge'):
            raise ValueError("Challenge listing unavailable")
        return [
            x
            for c in page.select(".card-challenge")[:24]
            if (x := ai_card(c, status == "starting_soon"))
        ]

    with ThreadPoolExecutor(2) as pool:
        pending = [pool.submit(listing, s) for s in ("running", "starting_soon")]
        rows = {}
        failures = 0
        for task in pending:
            try:
                for x in task.result():
                    rows.setdefault(x["url"], x)
            except (requests.RequestException, ValueError):
                failures += 1
        if failures == 2:
            raise ValueError("Both listings unavailable")
        if failures:
            for x in rows.values():
                x["partial"] = True
        yield from rows.values()


def iqc():
    page = public(WQ)
    title = page.title.get_text(strip=True).split(" - ")[0]
    row = event(NAME, title, WQ, "规则待核实", organizer="WorldQuant")
    rule = next(
        (
            urljoin(WQ, a["href"])
            for a in page.select("a[href]")
            if "official guidelines" in a.get_text().lower()
        ),
        "",
    )
    if not re.fullmatch(r"https://www\.worldquant\.com/brain/[\w-]+/", rule):
        return row
    row["rules"] = rule
    text = " ".join(" ".join(public(rule).stripped_strings).split())
    d = r"([A-Z][a-z]+ \d{1,2}, \d{4})"
    teams = re.search("Teams can only be formed from " + d + " through " + d, text)
    dates = re.search(r"qualifier level\), " + d + " to " + d, text)
    if not teams or not dates:
        return row
    start, entry, phase, end = [
        datetime.strptime(x, "%B %d, %Y").date() for x in teams.groups() + dates.groups()
    ]
    if not start <= entry <= end or not phase <= end or str(start.year) not in title:
        return row
    today = date.today()
    state = "报名已截止" if today > entry else "预告" if today < start else "可组队"
    excerpts = [
        s[:450]
        for s in re.split(r"(?<=\.) ", text)
        if re.search(
            "team-based competition|building quantitative predictive models|Teams can only be formed",
            s,
        )
    ]
    row.update(
        status=state,
        entry=str(entry),
        deadline=str(end),
        phase=True,
        text="量化 金融 quant finance alpha " + title,
        evidence="\n".join(excerpts[:3]),
        verified_on=str(today),
        catalogue=not (state == "可组队" and len(excerpts) >= 2),
    )
    return row


def brain_rows(records):
    for r in records:
        if not re.fullmatch(r"https://platform\.worldquantbrain\.com/competition/[\w-]+", r["url"]):
            continue
        body = r["body"]
        dates = re.findall(r"\b\d{2}/\d{2}/\d{4}\b", body)
        end = str(datetime.strptime(dates[-1], "%m/%d/%Y").date()) if len(dates) >= 2 else ""
        if re.search("Concluded|已结束", body, re.I) or end and end < str(date.today()):
            state = "已结束"
        elif re.search("Ongoing|长期", body, re.I) and not end:
            state = "长期开放"
        else:
            state = "规则待核实"
        yield event(NAME, r["title"], r["url"], state, end)


def sync(root, login=False):
    """Use a dedicated browser profile. No access to other browsers' cookies."""
    from playwright.sync_api import sync_playwright

    with lock, sync_playwright() as pw:
        root.mkdir(exist_ok=True, parents=True)
        ctx = pw.chromium.launch_persistent_context(
            str((root / "brain-browser").resolve()),
            channel="msedge" if sys.platform == "win32" else None,
            headless=not login,
        )
        try:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.goto(BRAIN + "/competitions", wait_until="domcontentloaded", timeout=25000)
            if login:
                page.wait_for_url(lambda u: u.startswith(BRAIN + "/"), timeout=15000)
                page.locator(
                    'a[href*="/competition/"],input[type="password"],input[type="email"]'
                ).first.wait_for(state="attached", timeout=30000)
            if login and "/sign-" in page.url:
                page.wait_for_url(
                    lambda u: u.startswith(BRAIN + "/") and "/sign-" not in u, timeout=150000
                )
                page.goto(BRAIN + "/competitions", wait_until="domcontentloaded", timeout=25000)
            links = page.locator('a[href*="/competition/"]:visible')
            page.get_by_text(re.compile("End Date|结束日期|结束时间", re.I)).first.wait_for(
                timeout=150000 if login else 13000
            )
            links.first.wait_for(state="visible", timeout=150000 if login else 13000)
            if not page.url.startswith(BRAIN + "/competitions"):
                raise ValueError()
            records = links.evaluate_all("""links=>links.map(a=>{
              let el=a;
              while(el.parentElement && !/Ongoing|Concluded|Participating|\\d{2}\\/\\d{2}\\/\\d{4}/i.test(el.innerText)
                    && el.parentElement.querySelectorAll('a[href*="/competition/"]').length===1)el=el.parentElement;
              return {title:a.innerText.trim(),url:a.href,body:el.innerText}
            })""")
            rows = list(brain_rows(records))
            if not rows:
                raise ValueError()
            for x in rows:
                if x["status"] != "规则待核实" or not x["deadline"]:
                    continue
                try:
                    page.goto(x["url"], wait_until="domcontentloaded", timeout=16000)
                    page.get_by_role(
                        "button", name=re.compile("^(Guidelines|Rules|规则|比赛规则)$", re.I)
                    ).first.click(timeout=6000)
                    section = page.locator("p,li").filter(
                        has_text=re.compile(
                            "eligibility|submission|participants must|参赛资格|提交要求", re.I
                        )
                    )
                    section.first.wait_for(state="visible", timeout=7000)
                    evidence = " ".join(
                        t[:300] for t in section.all_inner_texts() if 35 < len(t) < 2000
                    )[:1200]
                    if (
                        len(evidence) > 100
                        and re.search("eligib|参赛资格", evidence, re.I)
                        and re.search("submi|提交", evidence, re.I)
                    ):
                        x.update(
                            catalogue=False,
                            status="限时比赛",
                            text="量化 金融 quant finance alpha " + x["title"],
                            organizer="WorldQuant",
                            phase=True,
                            rules=x["url"],
                            verified_on=str(date.today()),
                            evidence=evidence,
                        )
                except Exception:
                    continue
            tmp = root / "brain.tmp"
            tmp.write_text(
                json.dumps(dict(rows=rows, day=str(date.today())), ensure_ascii=False), "utf8"
            )
            tmp.replace(root / "brain.json")
        finally:
            ctx.close()


def worldquant(root=None, refresh=False):
    rows = []
    failed = False
    if root:
        path = root / "brain.json"
        try:
            data = json.loads(path.read_text("utf8")) if path.exists() else {}
            if (
                not isinstance(data, dict)
                or "day" not in data
                or not isinstance(data.get("rows"), list)
            ):
                data = {}
        except (OSError, ValueError):
            data = {}
        if (root / "brain-browser").exists() and (refresh or data.get("day") != str(date.today())):
            try:
                sync(root)
                data = json.loads(path.read_text("utf8"))
            except Exception:
                failed = True
        rows = [
            x
            for x in data.get("rows", [])
            if isinstance(x, dict)
            and x.get("url")
            and x.get("title")
            and "status" in x
            and "catalogue" in x
        ]
        for x in rows:
            x["snapshot"] = data["day"]
            x["expired"] = failed
            if failed or data["day"] != str(date.today()):
                x["catalogue"] = True
    try:
        item = iqc()
        if item["status"] != "报名已截止" or not any(item["title"] in x["title"] for x in rows):
            rows.insert(0, item)
        elif rows:
            rows[0]["iqc_rules"] = item["rules"]
    except (ValueError, AttributeError, requests.RequestException):
        if not rows:
            raise
        rows[0]["partial"] = True
    yield from rows
