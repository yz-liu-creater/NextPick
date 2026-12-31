"""Per-account, seven-day distribution of published recommendations."""

from collections import Counter
from datetime import timedelta


FAMILIES = {"contest", "repo", "company"}


def category(item):
    kind = item.get("kind", item.get("family"))
    return kind if kind in FAMILIES else "repo"


def _legacy(state):
    """Only recover dated cards. A GitHub URL alone cannot identify a company release."""
    history = state.get("history", {})
    groups = [state.get("cards", [])]
    groups.extend(t.get("cards", []) for t in state.get("mail", {}).get("threads", []))
    days, seen = {}, set()
    for cards in groups:
        for item in cards:
            url = item.get("url")
            day = history.get(url)
            if day and url not in seen and item.get("kind"):
                days.setdefault(day, Counter())[category(item)] += 1
                seen.add(url)
    return days


def _window(state, today):
    days = state.get("family_counts")
    if days is None:
        days = _legacy(state)
    start = str(today - timedelta(days=6))
    return {day: row for day, row in days.items() if start <= day <= str(today)}


def totals(state, today):
    counts = Counter()
    for row in _window(state, today).values():
        counts.update(row)
    return counts


def record(state, today, cards):
    if not cards:
        return
    days = _window(state, today)
    row = Counter(days.get(str(today), {}))
    row.update(category(item) for item in cards)
    days[str(today)] = dict(row)
    state["family_counts"] = days
