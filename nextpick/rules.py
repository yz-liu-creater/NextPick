"""Extract dated, attributable entry and solo-participation facts from public rules."""

from __future__ import annotations

from datetime import date
import re
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

MONTHS = (
    "january february march april may june july august september october november december".split()
)
DAY = re.compile(
    r"(?P<y>20\d\d)[./年-](?P<m>\d{1,2})[./月-](?P<d>\d{1,2})日?"
    r"|(?P<month>Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\.?"
    r"\s+(?P<english>\d{1,2})(?:st|nd|rd|th)?,?\s+(?P<year>20\d\d)",
    re.I,
)
ENTRY = re.compile(
    r"entry deadline|registration (?:ends?|closes?|deadline)|deadline (?:to register|for registration)|register by"
    r"|报名(?:与初赛|及初赛|和初赛|组队|及组队)?截止|截止报名|报名结束|报名时间截止",
    re.I,
)
SAME = re.compile(
    r"same as (?:the )?final submission deadline|与(?:最终)?提交截止(?:时间)?(?:一致|相同)", re.I
)
NOT_SOLO = re.compile(
    r"teams? (?:must (?:consist of|have)|of|require) (?:at least )?(?:[2-9]|two|three|four)\b"
    r"|minimum (?:of |team size(?: of| is|:)? )?(?:[2-9]|two|three) (?:team )?(?:members|participants)"
    r"|(?:individual|solo) (?:entries|submissions|participation|participants) (?:are |is )?not (?:allowed|permitted|accepted)"
    r"|(?:no|do not accept) (?:individual|solo) (?:entries|submissions|participants)|(?:must|only) (?:enter|compete|participate) (?:in|as) (?:a )?teams?"
    r"|minimum team size\s*(?:of|is|:)?\s*(?:[2-9]\d*|1\d+|two|three)\b"
    r"|(?:must|required to|have to) (?:form|join|be (?:in|part of)) (?:a )?team\b"
    r"|(?:solo|individual) (?:entries|submissions|participation|entrants?).{0,20}\bnot (?:allowed|accepted|permitted|eligible)\b"
    r"|(?:teams only|team entries only|only team submissions|no solo participation)\b"
    r"|(?:单人|个人)(?:报名|参赛|提交)?(?:者|选手)?(?:不予|不被|不得|不允许|不可|无法|须组队|必须组队|需加入队伍)"
    r"|(?:每支?队伍|每队|团队)(?:须|必须|至少|应)?(?:由|包含|有)?\s*(?:[2-9]\d*|1\d+|两|二|三|四)\s*(?:名|位|人)"
    r"|(?:仅限团队|必须组队|禁止(?:个人|单人)|不(?:接受|允许|支持)(?:个人|单人)|至少\s*(?:[2-9]\d*|1\d+|两|二|三)\s*人|每队\s*[2-9]\s*[-~～至—])",
    re.I,
)
SOLO_ONLY = re.compile(
    r"不允许多人组队|仅限个人参赛|仅限单人参赛|不允许组队|individual entries only|teams are not allowed",
    re.I,
)
SOLO = re.compile(
    r"(?:个人(?:均可|可|可以)?(?:报名参赛|参赛|单独报名)|单人(?:参赛|报名)|支持个人报名|个人开发者均可报名)"
    r"|each registered individual or team|(?:participate|compete|enter)(?: either)? (?:individually|as an individual|alone)"
    r"|(?:individuals?|individual entries) (?:and|or) teams?\b|solo (?:entry|entries|participants|competitors) (?:are )?(?:allowed|welcome|permitted)\b"
    r"|(?:eligible )?individuals (?:may|can) (?:enter|compete|participate) (?:alone|individually|on their own)\b"
    r"|(?:enter|compete|participate) solo|minimum team size\s*(?:of|is|:)?\s*(?:1|one)\b",
    re.I,
)
TEAM_RANGE = re.compile(
    r"(?:队伍人数为|队伍由|队人数为|每队|团队人数(?:为|限制为)?|队员人数|teams? of|team size(?: is)?)\s*[:：]?\s*(\d+)\s*(?:[-~～至—–]|to)\s*(\d+)\s*(?:人|members?)?",
    re.I,
)


def plain(raw):
    if not raw:
        return ""
    if re.search(r"</?(?:p|h\d|li|br|strong|span|div|a|img|table|script|style)\b", raw, re.I):
        raw = BeautifulSoup(raw, "html.parser").get_text(" ")
    raw = re.sub(r"!\[[^\]]*?\]\(.*?\)|\$\{[^}]*\}", " ", raw)
    raw = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", raw)
    return re.sub(r"[\t ]+", " ", re.sub(r"[\*#]+", "", raw)).strip()


def calendar_day(value):
    m = DAY.search(value)
    if not m:
        return ""
    try:
        if m["y"]:
            return str(date(int(m["y"]), int(m["m"]), int(m["d"])))
        month = next(i for i, name in enumerate(MONTHS, 1) if name.startswith(m["month"].lower()))
        return str(date(int(m["year"]), month, int(m["english"])))
    except (ValueError, StopIteration):
        return ""


def _clock_on(line, day):
    """Retain an explicitly printed time, never assume midnight or a time zone."""
    clocks = list(
        re.finditer(
            r"(?<![\d:+\-])([01]?\d|2[0-3])[:：]([0-5]\d)(?::[0-5]\d)?"
            r"(?:\s*(am|pm)\b)?(?:\s*(UTC(?:[+-]\d{1,2}(?::\d\d)?)?|GMT|PST|PDT|EST|EDT|北京时间))?",
            line,
            re.I,
        )
    )
    if len(clocks) != 1:
        return ""
    clock = clocks[0]
    hour = int(clock[1])
    if clock[3]:
        if not 1 <= hour <= 12:
            return ""
        hour = hour % 12 + (12 if clock[3].lower() == "pm" else 0)
    zone = clock[4] or ("北京时间" if "北京时间" in line else "")
    return f"{day} {hour:02d}:{clock[2]} {zone.upper()}".strip()


def entry_details(text, deadline):
    """Use only a date explicitly tied to registration. Do not repurpose the final deadline."""
    candidates = []
    lines = [s.strip() for s in plain(text).splitlines() if s.strip()]
    for i, line in enumerate(lines):
        line = line.strip()
        marker = ENTRY.search(line)
        if not marker or len(line) > 440 or "报名剩" in line:
            continue
        if re.search(
            r"early[- ]bird|optional registration|提前报名|早鸟|补报名|候补|报名延期公告|待定|待公布|另行通知|\btbd\b",
            line,
            re.I,
        ):
            continue
        if (
            not DAY.search(line)
            and i + 1 < len(lines)
            and DAY.match(lines[i + 1])
            and len(lines[i + 1]) <= 42
        ):
            # Some public timelines put a short label and its date in adjacent cells.
            if not line[marker.end() :].strip(" :：-。.") and not SAME.search(line):
                line += " " + lines[i + 1]
        if SAME.search(line) and deadline:
            candidates.append((deadline, "赛程明确写明报名和提交同时截止", ""))
            continue
        dates = list(DAY.finditer(line))
        if len(dates) != 1 or re.search(
            r"team merger deadline|结果公布|决赛截止|final submission deadline|最终提交截止",
            line,
            re.I,
        ):
            continue
        day = calendar_day(dates[0].group())
        if day:
            candidates.append((day, "官方赛程", _clock_on(line, day)))
    if not candidates:
        return {}
    day, basis, clock = min(candidates)
    if deadline and day > deadline:
        return {}
    result = dict(entry=day, entry_basis=basis)
    if clock:
        result["entry_full"] = clock
    return result


def individual(text):
    """A maximum size by itself says nothing about the minimum team size."""
    body = " ".join(plain(text).split())
    ranges = TEAM_RANGE.findall(body)
    if NOT_SOLO.search(body) or any(int(n) > 1 for n, _ in ranges):
        return {"solo": False, "eligibility": "规则要求组队"}
    if SOLO_ONLY.search(body):
        eligibility = "仅限单人参赛"
        fields = dict(team_limit=1)
    elif ranges and int(ranges[0][0]) == 1:
        cap = int(ranges[0][1])
        if not 1 <= cap <= 100:
            return {}
        fields = dict(team_limit=cap)
        eligibility = f"允许单人参赛，每队 1 至 {cap} 人" if cap > 1 else "仅限单人参赛"
    elif SOLO.search(body):
        fields = {}
        eligibility = "规则允许以个人身份参赛"
    elif re.search(r"individual account.{0,60}you may make submissions", body, re.I) and re.search(
        r"multiple individuals may collaborate as a team", body, re.I
    ):
        fields = {}
        eligibility = "可用个人账号提交，组队为可选项"
    else:
        return {}
    if re.search(r"实名认证", body):
        eligibility += "，需实名认证"
    if re.search(
        r"(?:仅限|须为|必须是)(?:全日制)?在校(?:大学生|学生)|open only to (?:current |enrolled )?students|students only\b",
        body,
        re.I,
    ):
        eligibility += "，仅限在校学生"
    if re.search(
        r"allows individuals under the age of 18.{0,100}(?:guardian|parental).{0,110}ineligible.{0,60}prize",
        body,
        re.I,
    ):
        eligibility += "，未满 18 岁须经监护人同意且不能获奖"
    elif re.search(r"older of 18 years old or the age of majority", body, re.I):
        eligibility += "，原则上须年满 18 岁且达到当地成年年龄"
    elif m := re.search(
        r"(?<!未)(?:须|需|必须)?年满\s*(\d{1,2})\s*(?:周)?岁"
        r"|\bat least (\d{1,2}) years (?:old|of age)|\b(\d{1,2}) years (?:old|of age) or older",
        body,
        re.I,
    ):
        eligibility += "，须年满 " + next(t for t in m.groups() if t) + " 岁"
    elif re.search(r"age of majority|years of age|age 18|年满\s*18", body, re.I):
        eligibility += "，有年龄限制"
    if re.search(r"legal resident|residents? of|residing in|居住地限制", body, re.I):
        eligibility += "，部分地区受限"
    return dict(solo=True, eligibility=eligibility, **fields)


def excerpt(text, length=280):
    clean = " ".join(plain(text).split())
    if len(clean) <= length:
        return clean
    part = clean[:length]
    boundary = max(part.rfind("。"), part.rfind(". "), part.rfind("！"), part.rfind("? "))
    return part[: boundary + 1] if boundary >= 40 else part.rstrip() + "…"


def kaggle_task(raw):
    """Keep the actual problem in view even when an abstract opens with a welcome message."""
    text = " ".join(plain(raw).split())
    goal = re.search(r"\b(?:your goal|your task|objective):\s+(.+)", text, re.I)
    if goal:
        text = goal[1]
    if re.search(r"one offline agent that plays real.time browser games", text, re.I):
        return "编写一个能在离线环境里玩多种实时浏览器游戏的智能体。游戏不会等模型思考，需要在画面持续变化时做出决策。"
    if re.search(r"10 hz combine sensor tracking data", text, re.I) and re.search(
        r"regular-season NFL", text, re.I
    ):
        return "用每秒 10 次采样的 NFL 体测轨迹，找出能解释球员常规赛表现的信号，并说明教练可以如何使用。"
    if re.search(r"predict\w* employee attrition", text, re.I):
        return "根据员工资料预测每个人的离职概率。"
    n = re.search(r"identify which among (\d+) (?:leading )?models wrote each", text, re.I)
    if n:
        return f"给定一段未标注来源的回答，从 {n[1]} 个候选模型中判断是哪一个写的。"
    if re.search(r"non-overlapping unit squares", text, re.I) and "axis-aligned" in text.lower():
        count = re.search(r"across ([\d,]+) puzzles", text, re.I)
        n = f"对 {count[1]} 道题，分别" if count else ""
        return (
            n
            + "把指定数量的单位正方形放进一个边与坐标轴平行的大正方形。小方块不能重叠，外框边长越小越好。"
        )
    if (
        re.search(r"AI Training Agent", text, re.I)
        and re.search(r"best of three", text, re.I)
        and "TCG" in text
    ):
        return "为卡牌对战编写决策智能体，让它在三局两胜的赛制下自动选择行动。"
    if re.search(r"open.source autonomous agent harness", text, re.I):
        n = re.search(r"one of (\d+) .{0,40}foundation models", text, re.I)
        if n and "engineering" in text.lower():
            return f"编写并开源一个能独立完成工程题的智能体框架，从指定的 {n[1]} 个基础模型中选用一个。"
    instruction = re.search(
        r"\b(?:you(?:'ll| will| must| need to| are asked to)|your (?:goal|task) is to|participants (?:must|will))\s+(?:build|design|predict|identify|classify|submit|create|implement|develop|train|detect|solve)\b",
        text,
        re.I,
    )
    return excerpt(text[instruction.start() :] if instruction else text)


def submission_requirements(sections):
    """Only mention formats and constraints that are explicit in the published sections."""
    body = plain(" ".join(sections.get(k, "") for k in ("submission", "evaluation", "timeline")))
    details = []
    if re.search(r"must be made through Notebooks", body, re.I):
        details.append("通过 Kaggle Notebook 提交")
    if re.search(r"internet access disabled|internet must be disabled", body, re.I):
        details.append("运行时须关闭网络")
    limits = re.findall(r"(CPU|GPU) Notebook\s*(?:<=|≤)\s*(\d+)\s*hours?", body, re.I)
    if limits:
        caps = {device.upper(): n for device, n in limits}
        if len(caps) == 2 and caps["CPU"] == caps["GPU"]:
            details.append(f"CPU 或 GPU 运行均限 {caps['CPU']} 小时")
        else:
            details.extend(f"{device} 运行限 {n} 小时" for device, n in caps.items())
    games = re.search(r"every submission plays all (\d+) games", body, re.I)
    if games:
        details.append(f"每次提交评测全部 {games[1]} 款游戏")
    if all(t in body for t in (".tar.gz", "main.py", "deck.csv")) and "top level" in body:
        details.append("提交 .tar.gz 压缩包，根目录放 main.py，包内须含 deck.csv")
    if re.search(r"public kaggle notebook", body, re.I) and re.search(r"attached", body, re.I):
        details.append("分析报告需附公开的 Kaggle Notebook")
    if re.search(r"(no more than|up to|not to exceed) 2,?000 words", body, re.I):
        details.append("报告不超过 2,000 词")
    if "fewer than 10 tables or figures" in body:
        details.append("图表少于 10 个")
    if re.search(r"\bid,\s*attrition\b", body, re.I):
        details.append("提交 id 和 attrition 两列，每行一个预测概率")
    if "balanced accuracy" in body.lower() and re.search(r"per-class recall", body, re.I):
        details.append("按各类别召回率的平均值计分")
    if re.search(r"all Kaggle Writeups and committed GitHub repositories", body, re.I):
        details.append("同时提交 Kaggle 报告和 GitHub 仓库")
    return "，".join(details)


def kaggle_facts(item, docs):
    """The SDK supplies two distinct cutoffs. A schedule page may add an earlier one."""
    sections = docs.get("sections", {})
    timeline = sections.get("timeline", "")
    rules = sections.get("rules", "")
    task = kaggle_task(
        sections.get("abstract") or sections.get("description") or item.get("description", "")
    )
    result = individual(rules)
    entry = entry_details(timeline, item.get("deadline"))
    if entry and (not item.get("entry") or entry["entry"] < item["entry"]):
        result.update(entry)
        result.setdefault("entry_full", "")
    elif item.get("entry"):
        result["entry_basis"] = "Kaggle 报名字段"
        if (
            entry.get("entry") == item["entry"]
            and not item.get("entry_full")
            and entry.get("entry_full")
        ):
            result["entry_full"] = entry["entry_full"]
    effective_day = result.get("entry") or item.get("entry")
    if (
        effective_day
        and not result.get("entry_full")
        and (effective_day != item.get("entry") or not item.get("entry_full"))
        and re.search(r"all deadlines are at 11:59 pm utc", timeline, re.I)
    ):
        result["entry_full"] = effective_day + " 23:59 UTC"
    if task:
        result["task"] = task
    requirements = submission_requirements(sections)
    if requirements:
        result["requirements"] = requirements
    if sections.get("evaluation"):
        result["evaluation"] = excerpt(sections["evaluation"], 235)
    if sections.get("submission"):
        result["submission"] = excerpt(sections["submission"], 180)
    return result


def confirmed(item, today):
    """Only promote sign-ups with a verifiable route for an individual."""
    if (
        item.get("solo") is not True
        or item.get("evidence_kind") == "overview"
        or not all(
            isinstance(item.get(k), str) and item[k].strip()
            for k in ("eligibility", "entry", "deadline", "rules", "task", "evidence")
        )
    ):
        return False
    try:
        url = urlsplit(item["rules"])
        if (
            url.scheme != "https"
            or not url.hostname
            or url.username
            or url.password
            or re.search(r"[\s<>\\]", item["rules"])
        ):
            return False
        if any(
            item.get(k + "_full") and not item[k + "_full"].startswith(item[k])
            for k in ("entry", "deadline")
        ):
            return False
        if NOT_SOLO.search(item["eligibility"]) or re.search(
            "待核实|不明确|未确定|待确认|必须组队|规则要求组队", item["eligibility"]
        ):
            return False
        if re.fullmatch(
            r"[:：\s]*(?:任务待定|待公布|待定|(?:详见|参见|请查看)(?:比赛)?(?:官网|规则|详情)|TBD|TBA|to be announced|see (?:official )?rules)[.。!！\s]*",
            item["task"],
            re.I,
        ):
            return False
        entry = date.fromisoformat(item["entry"])
        end = date.fromisoformat(item["deadline"])
        return today < entry <= end
    except (TypeError, ValueError, AttributeError):
        return False
