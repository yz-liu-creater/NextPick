"""One concise, account-local explanation of the last meaningful change."""

from __future__ import annotations
from .feedback import LABELS


def level(weight):
    if weight >= 4:
        return "重点推荐"
    if weight > 0:
        return "优先"
    if weight <= -4:
        return "尽量少推"
    if weight < 0:
        return "少推"
    return "普通"


def describe(before, after, cards, profile=None):
    from . import company
    from .preferences import tags_of, combined
    from .directions import label as topic_name

    before = combined(profile or {}, before)
    after = combined(profile or {}, after)

    previous, current = before.get("weights", {}), after.get("weights", {})
    notes = []
    if company.enabled(profile or {}, before) != company.enabled(profile or {}, after):
        detail = company.LABEL if company.enabled(profile or {}, after) else "恢复常规筛选"
        notes.append("大厂新库　" + detail)
    old_fields, new_fields = before.get("fields", {}), after.get("fields", {})
    blocked = set()
    for field in ("技能", "探索", "排除", "关注"):
        added = [s for s in new_fields.get(field, []) if s not in old_fields.get(field, [])]
        if added:
            notes.append(field + "新增「" + "、".join(added[:4]) + "」")
            if field == "排除":
                for word in added:
                    blocked.update(tags_of(word))
    changed = []
    for tag in dict.fromkeys([*LABELS, *current, *previous]):
        label = topic_name(tag, after if tag in current else before)
        old, new = previous.get(tag, 0), current.get(tag, 0)
        if old == new or tag in blocked:
            continue
        if level(old) == level(new):
            changed.append(label + "继续" + ("靠前" if new > 0 else "降低频率"))
        else:
            changed.append(f"{label}　{level(old)} → {level(new)}")
    notes.extend(changed)
    newly_hidden = set(after.get("hidden", [])) - set(before.get("hidden", []))
    for item in cards:
        if item.get("url") in newly_hidden:
            notes.append("不再推荐「" + item["title"][:65] + "」")
    for item in after.get("notes", []):
        if item not in before.get("notes", []):
            if "不必每期" in item:
                notes.append(item.split("可以推荐")[0] + "改为按需推荐")
            elif len(item) <= 90:
                notes.append("关注「" + item.strip("。") + "」")
    for entry in old_fields.get("排除", []):
        if entry not in new_fields.get("排除", []):
            notes.append("取消排除「" + entry + "」")
    return "　·　".join(notes)


def library_effect(box, previous, current):
    from .preferences import effective
    from .feedback import extract

    old = effective(box.p, dict(box.state, library=previous))
    new = effective(box.p, dict(box.state, library=current))
    weights = new["feedback"].get("weights", {})
    blocked = extract(" ".join(new["avoid"]))

    def names(first, second):
        changed = set(first["saved_topics"]) - set(second["saved_topics"]) - blocked
        return "、".join(
            [name for k, name in LABELS.items() if k in changed and weights.get(k, 0) >= 0][:2]
        )

    added = names(new, old)
    removed = names(old, new)
    if added:
        return f"同等匹配时，{added}会略微靠前"
    if removed:
        return f"{removed}不再因收藏而靠前"
    return ""


def remember(box, message):
    if message:
        box.state["adjustment"] = message
        box.state["revision"] = box.state.get("revision", 0) + 1
        # A queued email must reflect the current preferences, including an IMAP reply.
        box.state.pop("prepared", None)
    return message


def explain(box, before, cards, fallback, *, reset=False):
    after = box.state.get("feedback", {})
    if before == after:
        return fallback
    if reset:
        return remember(box, "已恢复初始偏好，保留收藏和推荐历史。")
    summary = describe(before, after, cards, box.p)
    if summary:
        if fallback.startswith("其余内容未识别"):
            summary += "　·　其余内容未识别"
        return remember(box, summary)
    return fallback
