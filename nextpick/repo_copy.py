"""Keep GitHub search metadata out of reader-facing text, including older saved cards."""

import re
from .rules import excerpt

REPO = re.compile(r"^https://github\.com/[\w.-]+/[\w.-]+/?$", re.I)
URL = re.compile(r"(?:https?://|www\.|discord\.gg/|discord\.com/invite/)[^\s，。；！？<>]+", re.I)
LANG = r"Python|JavaScript|TypeScript|Rust|Go|Java|C\+\+|C#|C|Swift|Kotlin|Jupyter Notebook|Shell|Ruby|Dart|Lua|PHP|HTML|CUDA|Scala|Julia|R|CMake|Zig|Vue|CSS|Objective-C|Elixir|Haskell|TeX|Clojure|Perl|Matlab|MATLAB"
TAIL = re.compile(r"(?:^|\s)(?P<lang>" + LANG + r")(?P<tags>(?:\s+[a-z0-9][a-z0-9-]*)*)\s*$")


def legacy(raw):
    # Older GitHub search results concatenated description, language, an empty body and topics.
    m = TAIL.search(raw)
    if m:
        tags = m["tags"]
        head = raw[: m.start()].strip()
        if (
            not head
            or tags.startswith("  ")
            or URL.search(head)
            or (
                len(tags.split()) >= 2
                and "-" in tags
                and head.endswith((".", "。", "!", "！", "?", "？"))
            )
        ):
            return head, m["lang"]
    return raw, ""


def clean(text):
    text = re.sub(r"\[([^\]]+)\]\(https?://[^)]+\)", r"\1", text)
    text = URL.sub(" ", text)
    text = re.sub(
        r"(?i)(?:\b(?:join (?:our )?)?discord(?: server)?|交流群|加入社区)\s*[:：]?\s*$", "", text
    )
    return " ".join(text.split()).strip(" ·|•—-:：")


def details(x):
    if "description" in x:
        text, language = x.get("description") or "", x.get("language", "")
    else:
        text, language = legacy(x.get("text") or x.get("intro") or "")
    intro = clean(text)
    # A substantive README sentence is more useful than a slogan or invite.
    if len(intro) < 48 and not re.search(r"[\u4e00-\u9fff]{10}", intro):
        for line in (x.get("evidence") or "").splitlines():
            line = clean(line)
            if len(line) >= 46 and re.search(
                r"\b(?:helps?|enables?|allows?|provides?|supports?|lets?|builds?|converts?|generates?|creates?|turns?|uses?|implements?|designed to)\b|用于|支持|可以|能够",
                line,
                re.I,
            ):
                intro = excerpt(line, 240)
                break
    return intro, language


def display(c, source=None):
    links = c.get("links") or []
    if (
        not links
        or not isinstance(links[0], (list, tuple))
        or len(links[0]) != 2
        or not REPO.fullmatch(str(links[0][1]))
    ):
        return c
    raw = str(c.get("intro") or "")
    text, language = legacy(raw)
    if source:
        summary, detected = details(source)
        language = detected or language
        if not raw or raw == source.get("text") or text != raw or URL.search(raw):
            text = summary or text
    facts = [f.removeprefix("未指派 · ") for f in c.get("facts") or []]
    if language and not any(f.startswith("主要语言：") for f in facts):
        facts.append("主要语言：" + language)
    task = re.sub(r"^#(\d+)[\s　]+", r"Issue #\1 · ", c.get("task") or "")
    return dict(c, intro=clean(text), facts=facts, task=task)


def saved(entries, cards):
    current = {x.get("url"): x for x in cards}
    result = []
    for entry in entries:
        links = entry.get("links") or []
        source = (
            current.get(str(links[0][1]))
            if links and isinstance(links[0], (list, tuple)) and len(links[0]) == 2
            else None
        )
        result.append(display(entry, source))
    return result
