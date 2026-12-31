"""Small, auditable preference updates. No network and no arbitrary commands."""

import re
from copy import deepcopy
from urllib.parse import urlsplit
from .core import matches

TOPICS = {
    "contest": [
        "比赛",
        "竞赛",
        "小赛",
        "赛题",
        "challenge",
        "competition",
        "hackathon",
        "黑客松",
    ],
    "repo": [
        "仓库",
        "开源库",
        "工具",
        "公开库",
        "开源项目",
        "开源",
        "open source",
        "repository",
    ],
    "company": ["大厂", "大公司", "厂商"],
    "finance": ["金融", "财报", "量化", "finance", "financial", "stock", "edgar", "quant"],
    "agent": ["agent", "agents", "智能体", "codex", "mcp", "agentic", "智能代理"],
    "data": [
        "数据",
        "分析",
        "data",
        "tabular",
        "sql",
        "表格",
        "analytics",
        "dataset",
        "datasets",
        "csv",
        "parquet",
    ],
    "vision": ["视觉", "图像", "图片", "视频", "vision", "image", "video", "cv"],
    "nlp": ["文本", "nlp", "自然语言", "自然语言处理", "natural language processing"],
    "llm": [
        "大模型",
        "llm",
        "llms",
        "语言模型",
        "language model",
        "language models",
    ],
    "small": [
        "小赛",
        "小比赛",
        "轻量",
        "简单",
        "周末",
        "一天",
        "小项目",
        "低算力",
        "playground",
        "beginner friendly",
        "lightweight",
        "入门赛",
    ],
    "engineering": [
        "工程",
        "开发",
        "deploy",
        "deployment",
        "cli",
        "运维",
        "debug",
        "infra",
        "日志",
        "engineering",
        "inference",
        "benchmark",
        "推理",
    ],
    "design": ["设计", "design", "svg", "排版", "字体", "typography"],
    "frontend": ["前端", "网页", "react", "vue", "frontend", "javascript", "typescript"],
    "robotics": ["机器人", "robotics", "robot", "robots", "ros2", "具身智能"],
    "audio": ["音频", "语音", "audio", "voice", "speech", "asr", "tts"],
    "search": ["检索", "搜索", "rag", "retrieval", "search"],
    "rec": [
        "推荐系统",
        "推荐算法",
        "recommendation system",
        "recommender",
        "collaborative filtering",
    ],
    "simulation": ["模拟器", "沙盒", "sandbox", "simulator"],
    "systems": ["系统编程", "操作系统", "kernel", "compiler", "编译器", "cuda", "gpu", "内核"],
}
LABELS = dict(
    zip(
        TOPICS,
        [
            "比赛",
            "公开库",
            "大厂",
            "金融",
            "智能体",
            "数据",
            "视觉",
            "NLP",
            "大模型",
            "轻量",
            "工程",
            "设计",
            "前端",
            "机器人",
            "音频",
            "检索",
            "推荐系统",
            "模拟器",
            "系统编程",
        ],
    )
)

PLATFORMS = {
    "github": ("GitHub", "github.com"),
    "kaggle": ("Kaggle", "kaggle.com"),
    "tianchi": ("天池", "tianchi.aliyun.com"),
    "devpost": ("Devpost", "devpost.com"),
    "drivendata": ("DrivenData", "drivendata.org"),
    "datawhale": ("Datawhale", "datawhale.cn"),
    "aicrowd": ("AIcrowd", "aicrowd.com"),
    "codabench": ("Codabench", "codabench.org"),
    "hf": ("Hugging Face", "huggingface.co"),
    "numerai": ("Numerai", "numer.ai"),
    "brain": ("WorldQuant BRAIN", "worldquantbrain.com"),
}
for key, (label, _) in PLATFORMS.items():
    TOPICS[key] = [label.lower()]
    LABELS[key] = label
TOPICS["tianchi"].append("阿里云天池")
TOPICS["hf"].append("hf spaces")


def extract(text):
    return {k for k, words in TOPICS.items() if matches(words, text.lower())}


def targets(text):
    """'少推 Kaggle 比赛' is one platform instruction, not a dislike of all contests."""
    tags = extract(text)
    if tags.intersection(PLATFORMS):
        return tags - {"repo", "contest", "company"}
    return tags


def platforms(item):
    hostname = urlsplit(item.get("url", "")).hostname or ""
    named = extract(item.get("source", "")) & PLATFORMS.keys()
    return named | {
        k for k, (_, host) in PLATFORMS.items() if hostname == host or hostname.endswith("." + host)
    }


def content(item):
    detail = item.get("text", "")
    # Hardware a demo explicitly does not need is not its subject.
    detail = re.sub(
        r"\b(?:no|without|does not require|doesn't require)\s+(?:an? |local )?(?:gpu|cuda)\b"
        r"|(?:无需|不需要|不用)\s*(?:本地)?(?:显卡|gpu|cuda)",
        "",
        detail,
        flags=re.I,
    )
    if item.get("source") == "HF Spaces 热榜":
        # Spaces adds this capability tag to unrelated Gradio demos.
        detail = re.sub(r"\bmcp-server\b|\bregion:\S+", "", detail, flags=re.I)
    # The assignment may concern a different topic than the repository as a whole.
    issue = item.get("issue") or {}
    task = item.get("task") if item.get("kind") == "contest" else issue.get("title")
    return " ".join((item["title"], detail, task or "")).lower()


def features(item):
    tags = (extract(content(item)) - {"repo", "contest", "company"} - PLATFORMS.keys()) | platforms(
        item
    )
    if "design" in tags and not re.search(
        r"字体|排版|图标|视觉设计|设计系统|界面设计|\b(?:figma|ui|ux|svg|icon|icons|font|typography|graphic|design system)\b",
        content(item),
    ):
        tags.discard("design")
    # Before reading, tags such as Playground help discovery. Once we have a
    # concrete plan, its cost is better evidence of a lightweight first version.
    hours = item.get("work_hours")
    if isinstance(hours, (list, tuple)) and len(hours) == 2 and all(type(h) is int for h in hours):
        if 0 < hours[0] <= hours[1] <= 6:
            tags.add("small")
        else:
            tags.discard("small")
    tags.add(item["kind"] if item["kind"] in ("company", "contest") else "repo")
    return tags


def respond(message, state, cards, *, profile=None):
    from .signals import record

    before = deepcopy(state)
    answer = _apply(message, state, cards, profile=profile)
    record(profile, before, state)
    return answer


def _apply(message, state, cards, *, profile=None):
    """Apply a reply atomically, so a bad index cannot partly hide another item."""
    from .directions import parse, apply, label, UNSAFE
    from .preferences import combined
    from . import company

    if UNSAFE.search(message):
        return "反馈含有联系方式或凭据信息，未更新偏好。"
    if re.search(
        r"(?:不要|不用|别|不必|无需|不想)(?:再)?(?:降低|提高|提升|减少|调低|调高|优先)", message
    ):
        return "这句我还没读懂，暂不调整。"
    trial = deepcopy(state)
    focus, rest = company.instruction(message, cards)
    if focus is not None:
        answer = _apply(rest, trial, cards, profile=profile) if rest else ""
        if answer.startswith("没找到"):
            return answer
        trial[company.FIELD] = focus
        if trial == state:
            return "大厂新库的偏好保持不变。"
        state.clear()
        state.update(trial)
        return "大厂新库已调整。" if focus else "大厂新库已恢复常规筛选。"
    edits, other = parse(message, reply=True)
    if edits:
        answer = _respond(other, trial, cards, profile) if other else ""
        if answer.startswith("没找到"):
            return answer
        if answer.startswith("这句我还没读懂"):
            trial = deepcopy(state)
            answer = "其余内容未识别。"
        trial.setdefault("hidden", [])
        keys = apply(trial, edits, initial=combined(profile or {}, trial).get("weights"))
        summary = "、".join(label(k, trial) for k in keys)
        if not other and combined(profile or {}, state) == combined(profile or {}, trial):
            return summary + "的偏好保持不变。"
        answer = (answer + " " if answer else "") + "已更新" + summary + "。"
    else:
        answer = _respond(message, trial, cards, profile)
    if not answer.startswith(("没找到", "这句我还没读懂")):
        state.clear()
        state.update(trial)
    return answer


def _respond(message, state, cards, profile):
    from . import signals
    from .directions import label
    from .preferences import combined

    text = message.strip().lower()[:600].replace("不喜欢", "没兴趣")
    if (
        re.search(r"不用|不必|无需|没必要|不需要", text)
        and re.search(r"必须|固定|安排|占一条", text)
        and not re.search("没兴趣|不想|别推|少推", text)
    ):
        tags = extract(text) - {"repo", "company", "contest"}
        if len(tags) == 1:
            topic = next(iter(tags))
            note = LABELS[topic] + "可以推荐，按相关性选择，不必每期固定安排。"
            state.get("weights", {}).pop(topic, None)
            notes = state.setdefault("notes", [])
            if note not in notes:
                state["notes"] = (notes + [note])[-6:]
            return note
    if text in ("重置偏好", "重置反馈"):
        state.clear()
        return "已清除反馈，恢复初始需求。"
    weights = state.setdefault("weights", {})
    hidden = state.setdefault("hidden", [])
    if text in ("我的偏好", "偏好"):
        return "当前调整：" + (
            "，".join(f"{label(k, state)} {v:+}" for k, v in weights.items() if v) or "暂无"
        )
    from .preferences import update_fields, update_weight

    if update_fields(message.strip()[:600], state):
        return "偏好已更新。"
    changes = {}
    target = None
    seen = False
    for part in re.split(
        r"[，。！？；,;!\n]|但是|不过|改成|(?=多来|少来|多推|少推|更想|别再|不要|别推)", text
    ):
        if not part.strip():
            continue
        m = re.search(r"(?:第|^|#)\s*([一二三四五六七八九1-9])(?:条|个|项)?", part)
        if m:
            key = m[1]
            idx = int(key) - 1 if key.isdigit() else "一二三四五六七八九".index(key)
            target = cards[idx] if idx < len(cards) else None
            if target is None:
                return "没找到这一条，请按最近一份消息的序号回复。"
        tags = targets(part) | signals.subjects(part)
        if not m and tags and not re.search("这个|这条|它|这类", part):
            target = None
        if (
            target is None
            and cards
            and not tags
            and re.search("这个|这条|它|这类|喜欢|看过|不感兴趣|太重|没兴趣|做过", part)
        ):
            target = cards[0]
        if re.search("看过|做过|跳过|已读|隐藏|不再推荐这一条", part):
            if not target:
                return "没找到这一条，请按最近一份消息的序号回复。"
            if target and target["url"] not in hidden:
                hidden.append(target["url"])
            seen = True
            continue
        negative = bool(
            re.search(
                "少推|少来|没兴趣|不感兴趣|不要|不看|不喜欢|别|太多|不想|减少|太重|太难|太复杂|没用|不适合",
                part,
            )
        )
        positive = bool(
            re.search(
                "喜欢|想做|不错|有用|多推|多来|多点|多推点|想看|想要|更想|多一些|多些|有意思|推荐|可以|挺好|适合",
                part,
            )
        )
        if re.search("太重|太难|太复杂", part):
            changes["small"] = 2
            tags = set()
        if not (negative or positive):
            continue
        if not tags and target:
            tags = features(target) - {"repo", "contest", "company", "small"} - PLATFORMS.keys()
            tags.update(signals.subjects(content(target)))
        if target and negative and target["url"] not in hidden:
            hidden.append(target["url"])
            seen = True
        if "小赛" in part or "小比赛" in part:
            tags.update({"small", "contest"})
        for tag in tags:
            if tag == "small" and changes.get(tag) == 2 and negative:
                continue
            changes[tag] = -2 if negative else 2
    if not changes and not seen:
        return "这句我还没读懂，暂不调整。可以说「第二条太重了，多来点金融数据小赛」。"
    initial = combined(profile or {}, state).get("weights", {})
    for tag, delta in changes.items():
        weights.setdefault(tag, initial.get(tag, 0))
        if tag in signals.BY_KEY and tag.startswith("kw:"):
            state.setdefault("names", {})[tag] = signals.BY_KEY[tag].label
        update_weight(state, tag, delta)
    return (
        ("已略过看过的内容。" if seen else "")
        + "下轮调整："
        + (
            "，".join(label(k, state) + (" ↑" if changes[k] > 0 else " ↓") for k in sorted(changes))
            or "其他偏好保持不变"
        )
    )
