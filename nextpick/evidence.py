"""Read public evidence on known hosts. Links are derived locally, never from model output."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
import re
import subprocess
import sys
import threading
from urllib.parse import urlsplit

from bs4 import BeautifulSoup
import requests

from . import snapshots, rules, material
from .kaggle_meta import KaggleError
from .transport import get

DRIVEN_HOSTS = {
    "www.drivendata.org",
    "drivendata.org",
    "platform.k12-ai-infrastructure.org",
    "competitions.mozilladatacollective.com",
}
BLOCKED = re.compile("just a moment|captcha|access denied|sign in|verify you are human", re.I)
PUBLIC_FIELDS = (
    "material",
    "evidence",
    "rules",
    "rules_read",
    "reference",
    "verified_on",
    "eligibility",
    "team_limit",
    "participants",
    "entry",
    "entry_basis",
    "entry_full",
    "solo",
    "task",
    "evaluation",
    "submission",
    "requirements",
    "deadline",
    "deadline_full",
    "phase",
)
_tianchi_lock = threading.Lock()


def _download(url, limit=2_500_000):
    with get(url, timeout=(4, 9), stream=True, allow_redirects=False) as response:
        if response.status_code != 200:
            response.raise_for_status()
            return b""
        data = bytearray()
        for chunk in response.iter_content(32768):
            data.extend(chunk)
            if len(data) >= limit:
                break
        return bytes(data[:limit])


def read(url):
    data = _download(url)
    if data:
        return BeautifulSoup(data, "html.parser", from_encoding="utf-8")


def excerpt(root):
    if not root:
        return ""
    lines = [" ".join(node.stripped_strings) for node in root.select("p,li,h2,h3,pre")]
    return _pick(lines)


def _pick(lines):
    lines = list(dict.fromkeys(line[:370] for line in lines if len(line) > 22))
    chosen = lines[:3] + [
        line
        for line in lines[3:]
        if re.search(
            r"example|install|quick start|dataset|benchmark|require|eligib|entrant|submission|演示|使用|示例|依赖|安装",
            line,
            re.I,
        )
    ]
    return "\n".join(dict.fromkeys(chosen + lines))[:1550]


def _markdown(url, *, facts=None):
    body = _download(url, 180000).decode("utf-8", "replace")
    body = re.sub(r"\A---\s*\n.*?\n---\s*\n", "", body, flags=re.S)
    if facts is not None:
        repo = "/".join(urlsplit(url).path.strip("/").split("/")[:2])
        facts.update(material.from_text(body, repo))
    body = re.sub(r"!\[.*?\]\(.*?\)|<[^>]+>", " ", body)
    body = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", body)
    return _pick([line.strip() for line in body.splitlines()])


def rule_text(page):
    if page.title and BLOCKED.search(page.title.get_text()):
        return ""
    chunks = [" ".join(n.stripped_strings) for n in page.select("p,li,h2,h3,h4,h5")]
    hits = []
    for pattern in (
        "what to (build|create)|must (create|build)|project requirements|evaluation metric",
        "submission period|entry deadline|submission deadline|number of submissions",
        "eligible individuals|age of majority|residents of|team size|each registered individual|open to all natural persons",
        "publicly accessible|must submit|demo video|external data|submission requirements|winning solutions must",
    ):
        for i, line in enumerate(chunks):
            if re.search(pattern, line, re.I):
                hits.append(
                    (
                        line
                        + " "
                        + (chunks[i + 1] if len(line) < 50 and i + 1 < len(chunks) else "")
                    )[:380]
                )
                break
    return "\n".join(dict.fromkeys(hits)) if len(set(hits)) >= 2 else ""


def tianchi_rules(body):
    """Select concrete constraints from the official detail page, not the list teaser."""
    lines = [s.strip() for s in body.splitlines() if len(s.strip()) >= 9]
    selected = []
    for pattern in (
        r"组队|单人参赛|个人参赛|团队人数",
        r"均可报名|面向.*开放|参赛者须",
        r"提交截止|报名截止|提交次数",
        r"指定基础大模型|模型.*(?:限定|仅能|只能|必须)|只允许|强制使用",
        r"提交.*(?:文件|格式|要求|必须)|文件格式要求|评测指标",
        r"实名|禁止|不得",
    ):
        for line in lines:
            if re.search(pattern, line):
                selected.append(line[:270])
                break
    if len(set(selected)) < 2 or not re.search(
        r"参赛规则|参赛须知|组队规则|参赛要求|赛制介绍|赛事规则", body
    ):
        return {}
    result = dict(evidence="\n".join(dict.fromkeys(selected)), rules_read=True)
    result.update(rules.individual(body))
    result.update(rules.entry_details(body, None))
    requirements = []
    if re.search(r"提交格式[：:].{0,150}(?:单个|一个)\s*zip\s*压缩包根目录", body, re.I):
        requirements.append("初赛结果放在同一 ZIP 根目录下")
    if re.search("不得人工翻模|不得人工描图|不得手工修改", body):
        requirements.append("结果须自动生成，不能手工修改")
    quota = re.search(r"每支队伍每天最多提交\s*(\d+)\s*次", body)
    if quota:
        requirements.append(f"每队每天最多提交 {quota[1]} 次")
    if requirements:
        result["requirements"] = "，".join(requirements)
    first = next(
        (s for s in body.splitlines() if "报名与初赛截止" in s or "报名及初赛截止" in s), ""
    )
    if first and rules.calendar_day(first):
        result.update(deadline=rules.calendar_day(first), phase=True)
        if result.get("entry_full") and result["entry"] == result["deadline"]:
            result["deadline_full"] = result["entry_full"]
    count = re.search(r"团队数\s*([\d,]+)", body)
    if count:
        result["participants"] = int(count[1].replace(",", "") or "0")
    return result


class TianchiReader:
    """Reuse one clean browser for the shortlisted Tianchi pages of a single run."""

    def __init__(self):
        self.browser = None
        self.runtime = None

    def close(self):
        try:
            if self.browser:
                self.browser.close()
        finally:
            if self.runtime:
                self.runtime.stop()

    def get(self, url):
        if self.browser is None:
            from playwright.sync_api import sync_playwright

            self.runtime = sync_playwright().start()
            self.browser = self.runtime.chromium.launch(
                headless=True, channel="msedge" if sys.platform == "win32" else None, timeout=15000
            )
        page = self.browser.new_page()
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=18000)
            page.wait_for_function(
                """()=>/参赛规则|参赛须知|组队规则|参赛要求|赛制介绍|赛事规则/.test(document.body.innerText)""",
                timeout=9500,
            )
            if page.url.split("?", 1)[0].rstrip("/") != url.rstrip("/"):
                return {}
            return tianchi_rules(page.locator("body").inner_text(timeout=2000)[:60000])
        finally:
            page.close()


def _competition(x, u, allow_kaggle, tianchi):
    if u.hostname and re.fullmatch(r"[a-z0-9-]+\.devpost\.com", u.hostname):
        link = "https://" + u.hostname + "/rules"
    elif u.hostname in ("www.kaggle.com", "kaggle.com") and re.fullmatch(
        r"/(competitions|c)/[\w-]+(?:/overview)?(?:/rules)?/?", u.path
    ):
        slug = u.path.split("/")[2]
        link = f"https://www.kaggle.com/competitions/{slug}/rules"
        x["rules"] = link
        if allow_kaggle and x.get("source") == "Kaggle":
            from .sources import kaggle_sdk

            try:
                docs = kaggle_sdk(slug)
                if docs.get("rules_read") and docs.get("evidence"):
                    x.update(evidence=docs["evidence"][:1550], rules_read=True)
                    x.update(rules.kaggle_facts(x, docs))
                    return
            except KaggleError as exc:
                # No second wait for a script-rendered rules page or fallback after a lost grant.
                x["kaggle_error"] = exc.code
                return
            except (subprocess.SubprocessError, ValueError, OSError):
                pass
    elif u.hostname in DRIVEN_HOSTS and x.get("source") == "DrivenData":
        match = re.fullmatch(r"(/competitions/\d+/[\w-]+)(?:/page/\d+)?/?", u.path)
        if not match:
            return
        link = "https://" + u.hostname + match[1] + "/rules/"
    elif u.hostname == "numer.ai" and u.path == "/tournament" and x.get("source") == "Numerai":
        link = "https://docs.numer.ai/numerai-tournament/submissions"
        page = read(link)
        if page and not (page.title and BLOCKED.search(page.title.get_text())):
            rows = [" ".join(p.stripped_strings) for p in page.select("main p,main li")]
            prediction = next((s for s in rows if "predictions must be between" in s.lower()), "")
            closing = next((s for s in rows if re.search(r"^close:.*cutoff", s, re.I)), "")
            if prediction and closing:
                x.update(
                    rules=link, evidence=prediction[:520] + "\n" + closing[:300], rules_read=True
                )
        return
    elif (
        u.hostname == "tianchi.aliyun.com"
        and tianchi
        and re.fullmatch(r"/competition/entrance/\d+", u.path)
        and x.get("source") == "天池"
    ):
        link = "https://tianchi.aliyun.com" + u.path
        x["rules"] = link
        x.update(tianchi.get(link))
        text = x.get("text", "").removeprefix(x["title"]).lstrip("。：: -")
        if "SVG" in x["title"] and "工程图纸PNG" in text and "可编辑" in text:
            text = "输入工程图纸 PNG 和配套说明，自动识别线条、文字和工程图元，输出可编辑、可检索的 SVG 图纸。"
        x["task"] = rules.excerpt(text)
        return
    else:
        return
    x["rules"] = link
    page = read(link)
    if page:
        text = rule_text(page)
        if text:
            x.update(evidence=text, rules_read=True)
            full = page.get_text("\n", strip=True)
            x.update(rules.individual(full))
            x.update(rules.entry_details(full, x.get("deadline")))
            x["task"] = rules.excerpt(text if x.get("source") == "Devpost" else x.get("text", ""))


def enrich(item, *, allow_kaggle=False, tianchi=None):
    x = dict(item)
    if x.get("evidence") and x.get("evidence_kind") != "overview":
        return x
    try:
        u = urlsplit(x["url"])
        if u.scheme != "https" or u.username or u.password or u.port:
            return x
        if x.get("kind") == "contest":
            _competition(x, u, allow_kaggle, tianchi)
            if x.get("rules_read"):
                x.update(verified_on=str(date.today()), evidence_kind="rules")
        elif u.hostname in ("github.com", "huggingface.co"):
            parts = u.path.strip("/").split("/")
            if u.hostname == "huggingface.co":
                if len(parts) != 3 or parts.pop(0) != "spaces":
                    return x
            if len(parts) < 2 or not all(
                re.fullmatch(r"[\w.-]+", v) and v not in (".", "..") for v in parts[:2]
            ):
                return x
            repo = "/".join(parts[:2])
            if u.hostname == "github.com":
                link = "https://github.com/" + repo
                page = read(link)
                if page and page.title and BLOCKED.search(page.title.get_text()):
                    return x
                text = excerpt(page.select_one("article")) if page else ""
                inspect_repo = x.get("kind") in ("company", "repo")
                if inspect_repo and page:
                    x["material"] = material.from_page(page, repo)
                if not text:
                    raw = "https://raw.githubusercontent.com/" + repo + "/HEAD/README.md"
                    if inspect_repo:
                        text = _markdown(raw, facts=x.setdefault("material", {}))
                    else:
                        text = _markdown(raw)
                link += "#readme"
            else:
                link = "https://huggingface.co/spaces/" + repo + "/blob/main/README.md"
                text = _markdown("https://huggingface.co/spaces/" + repo + "/raw/main/README.md")
            if text:
                x.update(evidence=text, reference=link)
    except (requests.RequestException, ValueError):
        pass
    return x


def _checked(item, *, root, allow_kaggle, tianchi=None):
    repo = item["kind"] in ("company", "repo") and urlsplit(item["url"]).hostname == "github.com"
    if item.get("evidence") and item.get("evidence_kind") != "overview":
        if repo and "material" not in item:
            name = "/".join(urlsplit(item["url"]).path.strip("/").split("/")[:2])
            return dict(
                item,
                material=material.from_text(item["evidence"], name),
                reference=f"https://github.com/{name}#readme",
            )
        return item
    key = ("repo-doc-v2:" if repo else "doc-v5:") + ":".join(
        str(v or "")
        for v in (
            item["kind"],
            item["url"],
            item.get("deadline"),
            item.get("entry"),
            str(allow_kaggle),
        )
    )
    result = dict(item)

    def fetch():
        data = enrich(item, allow_kaggle=allow_kaggle, tianchi=tianchi)
        if data.get("kaggle_error"):
            raise KaggleError(data["kaggle_error"])
        # Cache only public excerpts, never ranking, notes, feedback or the user profile.
        if data.get("rules"):
            result["rules"] = data["rules"]
        if not data.get("evidence") or data.get("evidence_kind") == "overview":
            raise ValueError("Evidence unavailable")
        row = {k: data[k] for k in PUBLIC_FIELDS if k in data and data[k] is not None}
        yield dict(
            row, url=item["url"], date=str(date.today()), title=item["title"], kind=item["kind"]
        )

    # Do not combine yesterday's competition listing with stale rules.
    stale_kaggle = item.get("source") == "Kaggle" and item.get("cached_on")
    batch = snapshots.load(
        root, key, fetch, ttl=6 * 3600, max_age=0 if stale_kaggle else snapshots.MAX_AGE
    )
    if batch.rows:
        if batch.stale and item["kind"] == "contest":
            row = batch.rows[0]
            cutoff = min(
                (
                    d
                    for d in (
                        item.get("entry"),
                        item.get("deadline"),
                        row.get("entry"),
                        row.get("deadline"),
                    )
                    if d
                ),
                default="",
            )
            if not cutoff or (date.fromisoformat(cutoff) - date.today()).days < 2:
                return result
        result.update({k: batch.rows[0][k] for k in PUBLIC_FIELDS if k in batch.rows[0]})
        if result.get("rules_read"):
            result["evidence_kind"] = "rules"
        if batch.stale:
            result["cached_on"] = datetime.fromtimestamp(batch.stamp).strftime("%m-%d %H:%M")
    elif batch.error:
        result["unverified"] = True
    return result


def _tianchi(items, root):
    with _tianchi_lock:
        reader = TianchiReader()
        try:
            return [_checked(x, root=root, allow_kaggle=False, tianchi=reader) for x in items]
        finally:
            try:
                reader.close()
            except Exception:
                pass  # A closing browser should not discard other providers' results.


def prepare(items, notes=None, *, root=None, allow_kaggle=False):
    if not items:
        return []
    jobs, selected = [], []
    with ThreadPoolExecutor(6) as workers:
        for x in items:
            if x.get("source") == "天池":
                selected.append(x)
            else:
                jobs.append(workers.submit(_checked, x, root=root, allow_kaggle=allow_kaggle))
        if selected:
            other = workers.submit(_tianchi, selected, root)
        result = [job.result() for job in jobs]
        if selected:
            result.extend(other.result())
    for x in result:
        note = (notes or {}).get(x["url"], {})
        if (
            note
            and x.get("deadline") == note.get("deadline")
            and x.get("rules") == note.get("rules")
            and not x.get("evidence")
            and note.get("evidence")
        ):
            for k in ("organizer", "deadline_full", "eligibility", "evidence", "verified_on"):
                if note.get(k):
                    x[k] = note[k]
            x.pop("unverified", None)
            x["evidence_kind"] = "note"
    return result


def topic(x):
    from .feedback import LABELS, features, extract

    title = extract(x["title"])
    tags = features(x) if "kind" in x else title
    priority = (
        "finance",
        "audio",
        "vision",
        "robotics",
        "rec",
        "search",
        "agent",
        "nlp",
        "llm",
        "frontend",
        "systems",
        "design",
        "data",
        "engineering",
    )
    for group in (title, tags):
        for tag in priority:
            if tag in group:
                return LABELS[tag]
    return x["title"]
