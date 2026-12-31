"""One screening and selection path for the desktop inbox and command-line reports."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
import json
from pathlib import Path
from urllib.parse import urlsplit

from . import evidence, models, issues, rules, ideas, company, material
from .balance import FAMILIES, category
from .core import rank, complete, identity
from .preferences import combined
from .updates import candidate_key


@dataclass
class Selection:
    picks: list[dict]
    mode: str
    screened: int
    rejected: int
    read_errors: int
    qualified: int = 0
    declined: tuple[str, ...] = ()
    unread: tuple[tuple[str, str], ...] = ()


def _notes(profile_path):
    if not profile_path:
        return {}
    path = Path(profile_path).parent / "rule-notes.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        return (
            {k: v for k, v in data.items() if isinstance(v, dict)} if isinstance(data, dict) else {}
        )
    except (OSError, ValueError):
        return {}


def verified(x, today, profile=None):
    if x["kind"] == "contest":
        return rules.confirmed(x, today)
    if (
        x["kind"] == "company"
        and company.enabled(profile or {})
        and not company.opportunity(x, profile)
    ):
        return False
    if x["kind"] == "issue" and not x.get("issue", {}).get("checked_via"):
        return False
    if x["kind"] == "repo" and urlsplit(x["url"]).hostname == "github.com":
        if "/issues/" in urlsplit(x["url"]).path and not x.get("issue"):
            return False
        if company.is_paper(x) or any(x.get(k) for k in ("archived", "disabled", "fork")):
            return False
        if not x.get("issue", {}).get("checked_via") and not material.angle(
            x.get("material") or {}
        ):
            return False
    if x["kind"] == "company" or (
        x["kind"] in ("repo", "issue")
        and urlsplit(x["url"]).hostname in ("github.com", "huggingface.co")
    ):
        return bool(x.get("evidence", "").strip())
    return True


def shortlist(
    items,
    profile,
    history,
    today=None,
    *,
    root=None,
    profile_path=None,
    use_model=False,
    counts=None,
):
    today = today or date.today()
    # Never give a category a catch-up advantage when the user asked to see it less.
    weights = combined(profile, profile.get("feedback", {})).get("weights", {})
    loads = {name: (counts or {}).get(name, 0) for name in FAMILIES}
    highest = max(loads.values())
    for name in loads:
        if weights.get(name, 0) < 0:
            loads[name] = highest + 1
    items = list(items)
    focused = company.enabled(profile)
    if focused:
        # A listing can also arrive via Trending or issue search. Give the same
        # repository one review so a paper cannot re-enter under another label.
        upstream = {
            identity(x["url"], project=True)
            for x in items
            if x.get("kind") == "company" and company.source(x, profile)
        }
        items = [
            x
            for x in items
            if (
                (company.source(x, profile) and not company.is_paper(x))
                if x.get("kind") == "company"
                else identity(x.get("url", ""), project=True) not in upstream
            )
        ]
    pool = rank(items, profile, history, today, pool=True)
    options = dict(
        root=root, allow_kaggle=models.scope.get() is None and profile.get("kaggle", True)
    )
    notes = _notes(profile_path)

    def review(batch):
        inspected = evidence.prepare(batch, notes, **options)
        inspected = issues.attach(inspected, root, today, profile=profile)
        # Re-score after reading. Only verified candidates can reach either editor.
        ready = [x for x in inspected if verified(x, today, profile)]
        for x in ready:
            if focused and x["kind"] == "company":
                x["opportunity"] = company.opportunity(x, profile)
            elif x["kind"] in ("repo", "company") and urlsplit(x["url"]).hostname == "github.com":
                if angle := material.angle(x.get("material") or {}):
                    x["opportunity"] = angle
        plans = [idea for x in ready if (idea := ideas.design(x, today, allow_draft=use_model))]
        ranked = rank(plans, profile, history, today, pool=True)
        checked = [x for x in ranked if x["score"] >= 7]
        return inspected, checked

    inspected, checked = review(pool)
    # If a category is behind, look for a second viable option before choosing.
    # This pass never bypasses verification or the score threshold.
    seen = {identity(x["url"], project=True) for x in inspected}
    # A dead Issue can win the initial URL deduplication. Only retry the repository
    # if it also appeared independently, never promote the stale Issue itself.
    failed_issues = {
        identity(x["url"], project=True)
        for x in inspected
        if x["kind"] == "issue" and not x.get("issue")
    }
    more = []
    for name in sorted({x["family"] for x in inspected}):
        usable = sum(x["family"] == name and not x.get("_draft") for x in checked)
        want_two = loads[name] < highest or (focused and name == "company")
        if usable >= (2 if want_two else 1):
            continue
        remaining = [
            x
            for x in items
            if x.get("url")
            and category(x) == name
            and (
                identity(x["url"], project=True) not in seen
                or (x["kind"] == "repo" and identity(x["url"], project=True) in failed_issues)
            )
        ]
        more.extend(rank(remaining, profile, history, today, pool=True)[:3])
    if more:
        extra, additional = review(more)
        inspected.extend(extra)
        checked.extend(additional)
        checked.sort(key=lambda x: x["score"], reverse=True)
    local = [x for x in checked if not x.get("_draft")]
    mode = "本地规则"
    selected = None
    if use_model and checked:
        try:
            cfg = models.config()
            if cfg["mode"] != "local":
                # Convey priorities through ordering alone. Keep the account's history local.
                first = complete([], checked, counts=loads)
                order = first + [x for x in checked if x not in first]
                selected = models.select(order, profile, cfg, today=today)
                mode = "API 模型"
        except Exception:
            mode = "模型暂不可用，本次使用本地规则"
    # An editor's short list or deliberate empty list is a decision, not a failed request.
    picks = complete(
        [], local if selected is None else selected, counts=loads, editorial=selected is not None
    )
    unread = tuple((x["kind"], x["url"]) for x in inspected if x.get("unverified"))
    return Selection(
        picks,
        mode,
        len(inspected),
        len(inspected) - len(local if selected is None else checked),
        len(unread),
        len(checked),
        tuple(candidate_key(x) for x in checked) if selected == [] else (),
        unread,
    )
