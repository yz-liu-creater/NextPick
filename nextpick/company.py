"""Account-specific preference for upstream releases with verifiable engineering evidence."""

from __future__ import annotations

import re
from urllib.parse import urlsplit

from . import material

FIELD = "company_projects"
LABEL = "有实用接口、对照数据或明确任务，跳过论文配套库"
SCOPE = re.compile(
    r"大厂(?:的)?(?:新库|新项目|开源库|开源项目|项目|仓库|开源)?|(?<!更)新(?:的)?(?:开源)?库(?!存)"
)
GOAL = re.compile(
    r"有点说法|有说法|博客选题|(?:[能可]|适合|值得|方便|拿来|用来|要么|最好|只看).{0,6}"
    r"(?:写.{0,6}(?:博客|文章|技术分析)|做.{0,6}(?:小?项目|工具|作品))|"
    r"能.{0,6}(?:参与|评测|评价|实测)|低门槛|"
    r"(?:(?:别|不要|排除|不看|跳过|不是|少推).{0,14}论文|论文.{0,6}(?:配套|复现|代码).{0,3}(?:就算了|不推|不要))"
)
RESET = re.compile(r"恢复(?:普通|默认|常规)|取消(?:筛选|限制)|不限制|也看论文配套")


def instruction(text, cards=()):
    """Separate a constraint on company projects from ordinary interests in the same reply."""
    original = text
    if cards and all(x.get("kind") == "company" for x in cards):
        text = re.sub(r"这(?:个|类|种|些)(?:仓)?库", "大厂新库", text)
    if not SCOPE.search(text):
        return None, text
    clauses = re.split(r"[，,；;。！!\n]", text[:600])
    other, active, scope = [], None, False
    for clause in (part.strip() for part in clauses if part.strip()):
        subject = SCOPE.search(clause)
        if subject:
            scope = not re.search(
                r"(?:不看|不想看|别推|排除|少推|不要)(?:任何|所有|再推)?$",
                clause[: subject.start()],
            )
        elif re.search(r"比赛|竞赛|小赛|网课|课程|kaggle|天池", clause, re.I):
            scope = False
        if scope and (RESET.search(clause) or GOAL.search(SCOPE.sub("", clause))):
            if (
                not subject
                and other
                and re.fullmatch(r"(?:关于|对于)?大厂(?:开源项目|项目|新库)", other[-1])
            ):
                other.pop()
            active = not RESET.search(clause)
        else:
            if not subject:
                scope = False
            other.append(clause)
    return (active, "，".join(other)) if active is not None else (None, original)


def enabled(profile, feedback=None):
    f = feedback if feedback is not None else profile.get("feedback", {})
    if FIELD in f:
        return f[FIELD] is True
    return profile.get(FIELD) is True


def initial(text):
    active, other = instruction(text)
    if active is None:
        return text
    if "大厂" in other:
        return other
    return "，".join(filter(None, (other, "喜欢大厂新库")))


def source(item, profile):
    """A company listing must actually be an upstream repository from a selected organization."""
    from .discovery import ORGANIZATIONS

    repo = item.get("title", "")
    if (
        not isinstance(repo, str)
        or not re.fullmatch(r"[A-Za-z0-9][\w.-]*/[\w.-]+", repo)
        or repo.split("/")[1] in (".", "..")
        or any(item.get(k) for k in ("fork", "archived", "disabled", "private"))
        or item.get("visibility", "public") != "public"
    ):
        return False
    orgs = profile.get("companies") or ORGANIZATIONS
    return (
        repo.split("/")[0].casefold() in {v.casefold() for v in orgs}
        and (item.get("url") or "").rstrip("/").casefold()
        == ("https://github.com/" + repo).casefold()
    )


def is_paper(item):
    facts = item.get("material") or {}
    return bool(
        facts.get("paper")
        or material.paper(
            "\n".join(str(item.get(k) or "") for k in ("description", "text", "evidence"))
        )
    )


def opportunity(item, profile):
    """Choose one supported angle before ranking or calling an editor. A label alone never qualifies."""
    if not source(item, profile) or is_paper(item):
        return ""
    return material.angle(item.get("material") or {}) or (
        "issue" if material.small_task(item.get("issue")) else ""
    )


def links(item):
    if not item.get("opportunity"):
        return []
    repo = "/".join(urlsplit(item["url"]).path.strip("/").split("/")[:2])
    refs = item.get("material", {}).get("links", {})
    names = {"comparison": ("report", "example"), "design": ("test",), "tool": ("example",)}
    captions = {"report": "对照数据", "example": "官方示例", "test": "测试用例"}
    return [
        (captions[key], url)
        for key in names.get(item["opportunity"], ())
        if (url := material.upstream_link(refs.get(key), repo))
    ]


def evidence_for_editor(item):
    """Pass only the relevant upstream statements, never credentials or local state."""
    facts = item.get("material", {})
    fields = {
        "comparison": ("comparison", "metrics", "reference_runs"),
        "tool": ("workflow",),
        "design": ("design",),
    }
    return {k: facts[k] for k in fields.get(item.get("opportunity"), ()) if k in facts}


def corroborated(item, text):
    """Check an unfamiliar release against published measurements, formats or test cases."""
    route = item["opportunity"]
    facts = item.get("material", {})
    if route == "comparison":
        return any(
            m in text or re.search(material.METRICS[m], text, re.I)
            for m in facts.get("metrics", ())
            if m in material.METRICS
        )
    if route == "tool":
        formats = {
            m[0].casefold() for line in facts["workflow"] for m in material.FORMAT.finditer(line)
        }
        if formats & {m[0].casefold() for m in material.FORMAT.finditer(text)}:
            return True
        calls = [
            m[0].split("(")[0].strip().casefold()
            for line in facts["workflow"]
            for m in material.SAMPLE_CALL.finditer(line)
        ]
        return any(name in text.casefold() for name in calls)
    if route == "issue":
        issue = item["issue"]
        source = issue["title"] + " " + issue["text"]
    else:
        source = " ".join(facts["design"])
        if not re.search(r"测试|用例|断言", text):
            return False
    words = set(re.findall(r"[a-z][\w.-]{2,}|[\u4e00-\u9fff]{2,}", source.lower()))
    words.difference_update(
        "and for the this that with not use can test tests example from add instead when".split()
    )
    return any(w in text.lower() for w in words)
