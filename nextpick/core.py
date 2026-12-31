"""Local matching, deduplication and diversity. Crowd size is never a ranking signal."""

from __future__ import annotations

from collections import Counter
from datetime import date, timedelta
import re
from urllib.parse import parse_qsl, urlencode, urlsplit

from .balance import FAMILIES, category

BROAD = FAMILIES | {"small"}
GOALS = {"contribute": "issue", "write": "peer", "tool": "repo", "compete": "contest"}
SKIP = re.compile(
    r"\b(courses?|tutorials?|classroom|post[- ]challenge|online course|courseware)\b"
    r"|课程|教程|网课|日常学习赛|赛后评测|打卡学习|组队学习",
    re.I,
)


STUDY = re.compile(
    r"\b(?:study notes|online courses?|course materials?|lecture notes|study group|your first course)\b"
    r"|(?:开源|系列|视频|入门|中文|实践|免费)教程|(?:开源|系统|视频|免费)课程|组队学习|学习笔记|算法笔记"
    r"|从[零0](?:基础)?开始(?:学习|构建|设计)|在线阅读\s*[/：]|按方向学习",
    re.I,
)


def study_material(item):
    if SKIP.search(item["title"]):
        return True
    if re.search(
        r"(?:^|/)awesome[-_]|[-_/]awesome[-_]|training.playbook|[-_/]study.notes",
        item["title"],
        re.I,
    ):
        return True
    if item["kind"] in ("company", "repo"):
        text = item.get("text", "")
        if STUDY.search(text) or STUDY.search(item.get("evidence", "")[:520]):
            return True
        if item.get("source") == "Datawhale":
            return bool(
                re.search(
                    r"📚|《.+》|from scratch|(?<!\w)course\b|教程|知识体系|系统搭建|本书|本课程|第[一二三1-9]章",
                    text + " " + item.get("evidence", "")[:500],
                    re.I,
                )
            )
    return False


def terms(raw):
    if isinstance(raw, str):
        raw = re.split("[,，、;；]", raw)
    return [s.strip().lower() for s in raw or [] if isinstance(s, str) and s.strip()]


def matches(raw, text):
    def match(word):
        if word.isascii():
            return re.search(r"(?<![a-z0-9])" + re.escape(word) + r"(?![a-z0-9])", text)
        return word in text

    return [w for w in terms(raw) if match(w)]


def identity(url, *, project=False):
    """Merge aliases without dropping meaningful query parameters on other sites."""
    u = urlsplit(url)
    host = (u.hostname or "").removeprefix("www.").lower()
    path = u.path.rstrip("/")
    parts = path.strip("/").split("/")
    if host == "github.com" and len(parts) >= 2:
        parts = [part.lower() for part in parts]
        if project or (
            len(parts) > 2 and parts[2] == "tree" and parts[3:] in (["main"], ["master"])
        ):
            parts = parts[:2]
        parts[1] = parts[1].removesuffix(".git")
        return host + "/" + "/".join(parts)
    if host == "kaggle.com" and len(parts) >= 2 and parts[0] in ("c", "competitions"):
        return host + "/" + parts[1].lower()
    if host.endswith(".devpost.com") and path in ("", "/rules", "/details"):
        return host
    if (
        host == "tianchi.aliyun.com"
        and len(parts) >= 3
        and parts[:2] == ["competition", "entrance"]
    ):
        return host + "/" + parts[2]
    if (
        host
        in (
            "drivendata.org",
            "platform.k12-ai-infrastructure.org",
            "competitions.mozilladatacollective.com",
        )
        and len(parts) >= 2
        and parts[0] == "competitions"
    ):
        return host + "/" + parts[1]
    query = [
        (k, v)
        for k, v in parse_qsl(u.query, keep_blank_values=True)
        if not k.lower().startswith("utm_") and k.lower() not in ("fbclid", "gclid")
    ]
    return host + path + ("?" + urlencode(sorted(query)) if query else "")


def _reason(kind, matched, specific, feedback, starred, settings=None):
    from .feedback import LABELS, PLATFORMS
    from .directions import label as topic_name

    labels = [LABELS[t] for t in LABELS if t in matched and t not in BROAD and t not in PLATFORMS]
    if not labels:
        labels = list(dict.fromkeys(specific))[:2]
    if feedback:
        return "你最近想多看" + "、".join(topic_name(t, settings) for t in sorted(feedback)) + "。"
    if starred:
        return "和你收藏过的" + "、".join(LABELS[t] for t in LABELS if t in starred) + "项目相关。"
    sources = [LABELS[t] for t in PLATFORMS if t in matched]
    if labels:
        return (
            "你关注的" + "和".join(labels[:2]) + "在这里都用得上。"
            if len(labels) > 1
            else "和你关注的" + labels[0] + "有关。"
        )
    if sources:
        return "来自你关注的" + sources[0] + "。"
    return ""


def _eligible(item, today, profile):
    if not item.get("title") or not item.get("url") or item.get("catalogue"):
        return False
    if item.get("private") or item.get("visibility", "public") != "public":
        return False
    if item.get("kind") == "issue" and (
        item.get("assignees") or item.get("state", "open") != "open" or item.get("locked")
    ):
        return False
    if study_material(item):
        return False
    deadline = item.get("deadline")
    try:
        cutoff = max(str(today), profile.get("available_after") or "")
        if item.get("entry") and str(date.fromisoformat(item["entry"])) < cutoff:
            return False
        if deadline and str(date.fromisoformat(deadline)) <= cutoff:
            return False
        age = (today - date.fromisoformat(item["date"])).days
    except (KeyError, ValueError, TypeError):
        return False
    return age >= 0 and (deadline or age <= profile.get("days", 30))


def _candidates(items, p, history, today):
    from .feedback import extract, features, content, PLATFORMS
    from . import directions
    from .preferences import combined

    feedback = combined(p, p.get("feedback", {}))
    weights = feedback.get("weights", {})
    avoid, focus, explore = (terms(p.get(k)) for k in ("avoid", "interests", "explore"))
    # A later neutral/negative edit must also retire old search synonyms. Otherwise
    # e.g. yesterday's "vision" alias could outscore today's explicit NLP choice.
    lowered = {key for key, score in weights.items() if score <= 0}

    def active(term):
        return term != "个人主页作品" and not (
            lowered and (set(directions.keys(term)) | extract(term)) & lowered
        )

    had_focus = bool(focus or explore)
    focus, explore = [v for v in focus if active(v)], [v for v in explore if active(v)]
    if had_focus and not focus and not explore and not any(v > 0 for v in weights.values()):
        focus = ["大厂", "比赛", "开源项目"]
    blocked = set().union(*(directions.keys(term) for term in avoid))
    wanted = extract(" ".join(focus)) - blocked
    curious = extract(" ".join(explore)) - blocked
    recent = str(today - timedelta(days=14))
    hidden = {identity(link) for link in feedback.get("hidden", [])}
    hidden.update(identity(link, project=True) for link, day in history.items() if day >= recent)
    saved = set(p.get("saved_topics", []))
    recent_topics = Counter(p.get("recent_topics", []))
    recent_sources = Counter(p.get("recent_sources", []))
    from .evidence import topic

    for item in items:
        if (
            not _eligible(item, today, p)
            or identity(item["url"]) in hidden
            or identity(item["url"], project=True) in hidden
            or (item.get("issue") and identity(item["issue"]["url"]) in hidden)
        ):
            continue
        kind = item["kind"]
        text = content(item)
        topics = features(item) | directions.matching(item, feedback, blocked)
        if matches(avoid, text) or topics & blocked:
            continue
        common, new = topics & wanted, topics & curious
        hits, experimental = matches(focus, text), matches(explore, text)
        specific = [
            word
            for word in hits + experimental
            if not extract(word) & (BROAD | PLATFORMS.keys())
            and (not extract(word) or extract(word) & topics)
        ]
        positive = {t for t in topics if weights.get(t, 0) > 0}
        if not (specific or common or new or positive):
            continue
        if (wanted | curious) - BROAD and not ((common | new | positive) - BROAD or specific):
            if not ((common | positive) & FAMILIES) or (
                common & FAMILIES == {"repo"} and "repo" not in positive
            ):
                continue
        # Explicit feedback can override cold-start ranking. Skills alone never qualify a result.
        adjust = sum(weights.get(t, 0) for t in topics)
        # A platform is a preference, not an extra subject and an exact keyword at once.
        score = min(len(common - BROAD - PLATFORMS.keys()) * 4, 9) + min(
            len(new - BROAD - PLATFORMS.keys()) * 3, 5
        )
        score += 3 if common & PLATFORMS.keys() else 2 if new & PLATFORMS.keys() else 0
        score += 3 if common & FAMILIES else 0
        if "small" in common:
            score += 6 if kind == "contest" else 3
        if specific:
            score += 5 if hits else 3
        elif (hits or experimental) and not (common | new) & PLATFORMS.keys():
            score += 2
        score += 2 if matches(p.get("skills", []), text) else 0
        if kind == GOALS.get(p.get("goal")):
            score += 3
        standalone = item.get("opportunity") in ("tool", "comparison", "design")
        if (
            p.get("goal") == "portfolio"
            and not standalone
            and (item.get("issue") or item.get("task"))
        ):
            score += 2
        score += max(-12, min(12, adjust * 2))
        if positive and not (common or new or hits or experimental):
            score += 3
        if kind in ("company", "repo") and item.get("opportunity"):
            score += 3
        if score <= 0 and not positive:
            continue
        starred = {t for t in topics & saved if t not in BROAD and weights.get(t, 0) >= 0}
        if starred:
            score += 1
        if kind == "peer":
            score += 2
        if item.get("source") in ("GitHub 周榜", "HF Spaces 热榜", "Kaggle"):
            score += 1
        if kind == "contest" and item.get("entry"):
            days_left = (date.fromisoformat(item["entry"]) - today).days
            score += 2 if days_left >= 4 else int(days_left >= 2)
        if standalone and item.get("issue"):
            # An extra contribution route should not outweigh the project's subject.
            score += 2
        elif item.get("issue"):
            score += min(6, 2 + item["issue"].get("priority", 0) // 2)
            assignment = item["issue"]["title"].lower()
            if extract(assignment) & (wanted | curious | positive) - BROAD - PLATFORMS.keys():
                score += 3
            elif matches(specific, assignment):
                score += 2
        if (
            kind == "company"
            and item.get("pushed")
            and item["date"] <= item["pushed"] <= str(today)
        ):
            score += 2 if (today - date.fromisoformat(item["pushed"])).days <= 7 else 0
        if kind != "contest" and (item.get("stars") or 0) >= 100:
            score += 1
        if item.get("evidence") and item.get("evidence_kind") != "overview":
            score += 2
        age = (today - date.fromisoformat(item["date"])).days
        score += 2 if age <= 3 else int(age <= 10)
        if item.get("cached_on"):
            score -= 2
        if item.get("source"):
            score -= min(3, recent_sources[item["source"]])
        score -= min(3, recent_topics[topic(item)])
        niche = (
            kind == "peer"
            or bool(item.get("niche"))
            or item.get("source") in ("Numerai", "WorldQuant BRAIN", "Codabench", "AIcrowd")
        )
        if niche:
            if not (common or new or specific or positive):
                continue
            score -= 3
        if score > 0:
            why = item.get("why") or _reason(
                kind, common | new, specific, positive, starred, feedback
            )
            yield dict(item, niche=niche, family=category(item), why=why, score=score)


def _choose(candidates, limit, *, screen=False, picks=(), counts=None, editorial=False):
    """Screen by relevance. Balance only the final, independently qualified choices."""
    from .evidence import topic

    out, seen = [], set()
    families, sources, subjects = Counter(), Counter(), Counter()

    def keys(x):
        return (
            category(x),
            x.get("source") or urlsplit(x["url"]).hostname,
            topic(x),
        )

    def add(x):
        project = identity(x["url"], project=True)
        if project in seen or (not screen and x.get("niche") and any(y.get("niche") for y in out)):
            return False
        if not screen and x.get("task") and any(x["task"] == y.get("task") for y in out):
            return False
        if editorial and x.get("topic") and any(x["topic"] == y.get("topic") for y in out):
            return False
        family, source, subject = keys(x)
        seen.add(project)
        families[family] += 1
        sources[source] += 1
        subjects[subject] += 1
        out.append(dict(x))
        return True

    for x in picks:
        if len(out) < limit:
            add(x)
    remaining = [(x, keys(x)) for x in candidates]
    while len(out) < limit and remaining:

        def value(pair):
            x, (family, source, subject) = pair
            if screen:
                if families[family] >= 6:
                    return float("-inf")
                penalty = min(2, sources[source]) * 5 + min(2, subjects[subject]) * 3
                return x.get("score", 0) - penalty
            penalty = families[family] * 5 + sources[source] * 2 + subjects[subject] * 6
            score = 0 if editorial else x.get("score", 0) - penalty
            # A card in this edition counts immediately for the next slot.
            # With equal totals, keep the editor's order or use local relevance.
            used = counts.get(family, 0) + families[family] if counts is not None else 0
            return -used, score

        best = max(remaining, key=value)
        if screen and value(best) == float("-inf"):
            break
        remaining.remove(best)
        add(best[0])
    return out


def rank(items, p, history, today=None, limit=3, pool=False):
    candidates = _candidates(items, p, history, today or date.today())
    ordered = sorted(candidates, key=lambda x: (x["score"], x["date"]), reverse=True)
    return _choose(ordered, 18 if pool else limit, screen=pool)


def pick_issue(variants, profile, today):
    """Choose the best matching assignment before collapsing URLs to one project."""
    from .ideas import design

    eligible = sorted(
        _candidates(variants, profile, {}, today),
        key=lambda x: x["score"],
        reverse=True,
    )
    # Prefer an assignment whose scope can already be verified locally.
    return next((x for x in eligible if design(x, today)), eligible[0] if eligible else None)


def complete(picks, pool, limit=3, *, counts=None, editorial=False):
    """Choose from approved candidates, preserving explicitly pinned items."""

    def eligible(x):
        return x.get("kind") != "contest" or (
            x.get("evidence") and x.get("evidence_kind") != "overview"
        )

    return _choose(
        [x for x in pool if eligible(x)],
        limit,
        picks=[x for x in picks if eligible(x)],
        counts=counts,
        editorial=editorial,
    )
