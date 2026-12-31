"""The preference chart and ranking share the same signed feedback weights."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass

from . import directions


@dataclass(frozen=True)
class Tag:
    id: str
    label: str
    key: str
    words: tuple[str, ...] = ()


# Existing topics keep their ids. Narrower subjects use the same kw: keys as
# free-text replies, so an edit by email changes the same score.
GROUPS = {
    "项目类型": (
        Tag("engineering", "工程", "engineering", ("工程实践", "工程项目")),
        Tag(
            "research",
            "学术",
            "kw:学术",
            ("学术研究", "研究型", "论文", "research", "academic", "paper"),
        ),
        Tag("repo", "开源项目", "repo"),
        Tag("company", "大厂新库", "company", ("大厂新项目",)),
        Tag("contest", "在线竞赛", "contest", ("线上竞赛",)),
        Tag("small", "轻量项目", "small", ("低门槛",)),
    ),
    "技术方向": (
        Tag("nlp", "NLP", "nlp", ("自然语言", "natural language processing")),
        Tag("cv", "CV", "vision", ("计算机视觉", "computer vision")),
        Tag("llm", "大模型", "llm"),
        Tag("multimodal", "多模态", "kw:多模态"),
        Tag("audio", "语音与音频", "audio"),
        Tag("agent", "智能体", "agent", ("AI Agent",)),
        Tag("rag", "RAG", "kw:rag", ("检索增强生成", "retrieval augmented generation")),
        Tag("search", "信息检索", "search", ("information retrieval",)),
        Tag("rec", "推荐系统", "rec"),
        Tag("robotics", "机器人", "robotics"),
        Tag("ocr", "OCR", "kw:ocr", ("文字识别", "光学字符识别")),
    ),
    "大模型阶段": (
        Tag(
            "dataset",
            "数据准备",
            "kw:数据准备",
            ("数据清洗", "数据标注", "data curation", "data preparation", "data cleaning"),
        ),
        Tag("training", "模型训练", "kw:模型训练"),
        Tag("pretrain", "预训练", "kw:预训练", ("pretraining", "pre-training", "pretrain")),
        Tag(
            "sft",
            "微调",
            "kw:微调",
            ("SFT", "LoRA", "模型微调", "finetune", "fine-tuning", "fine tuning", "finetuning"),
        ),
        Tag("posttrain", "后训练", "kw:后训练", ("post-training", "post training", "posttraining")),
        Tag("alignment", "对齐", "kw:对齐", ("偏好对齐", "模型对齐", "alignment", "RLHF", "DPO")),
        Tag("rl", "强化学习", "kw:强化学习", ("RL", "GRPO", "PPO")),
        Tag("distill", "蒸馏", "kw:知识蒸馏", ("模型蒸馏", "distillation")),
        Tag(
            "eval",
            "模型评测",
            "kw:模型评测",
            ("评测", "评估", "benchmark", "evaluation", "evals", "eval"),
        ),
        Tag(
            "inference",
            "推理部署",
            "kw:模型推理",
            ("推理", "部署", "inference", "serving", "deployment", "vLLM"),
        ),
        Tag(
            "compression",
            "量化压缩",
            "kw:模型量化",
            ("模型压缩", "quantization", "model compression", "int4", "int8"),
        ),
    ),
    "软件开发": (
        Tag("frontend", "前端", "frontend"),
        Tag("backend", "后端", "kw:后端", ("backend", "back-end", "后端开发", "microservices")),
        Tag("systems", "系统编程", "systems"),
        Tag("mobile", "移动开发", "kw:移动开发", ("移动端", "iOS", "Android", "Flutter")),
        Tag("data", "数据分析", "data"),
        Tag("database", "数据库", "kw:数据库"),
        Tag("infra", "云原生", "kw:云原生", ("cloud native", "kubernetes", "docker")),
        Tag("embedded", "嵌入式", "kw:嵌入式"),
        Tag("design", "设计", "design"),
        Tag("simulation", "沙盒与模拟器", "simulation"),
    ),
    "应用领域": (
        Tag("finance", "金融", "finance"),
        Tag("education", "教育", "kw:教育", ("education", "edtech")),
        Tag("health", "医疗", "kw:医疗", ("医疗健康", "healthcare", "medical", "clinical")),
        Tag(
            "climate",
            "环境与能源",
            "kw:环境与能源",
            ("环境", "气候", "能源", "climate", "renewable energy"),
        ),
        Tag("games", "游戏", "kw:游戏", ("game", "gaming", "games")),
        Tag("science", "科学计算", "kw:科学计算", ("scientific computing", "numerical computing")),
        Tag("geo", "地理空间", "kw:地理空间", ("遥感", "GIS", "remote sensing", "geospatial")),
        Tag("commerce", "电商", "kw:电商", ("ecommerce", "e-commerce", "retail")),
    ),
    "语言与平台": (
        Tag("python", "Python", "kw:python"),
        Tag("cpp", "C++", "kw:c++"),
        Tag("rust", "Rust", "kw:rust"),
        Tag("typescript", "TypeScript", "kw:typescript"),
        Tag("java", "Java", "kw:java"),
        Tag("golang", "Go", "kw:golang", ("Golang",)),
        Tag("sql", "SQL", "kw:sql"),
        Tag("mcp", "MCP", "kw:mcp"),
        Tag("codex", "Codex", "kw:codex"),
        Tag("github", "GitHub", "github"),
        Tag("kaggle", "Kaggle", "kaggle"),
        Tag("tianchi", "天池", "tianchi"),
        Tag("hf", "Hugging Face", "hf"),
    ),
}
TAGS = {tag.id: tag for group in GROUPS.values() for tag in group}
BY_KEY = {tag.key: tag for tag in TAGS.values()}
ALIASES = {word.casefold(): tag.key for tag in TAGS.values() for word in (tag.label, *tag.words)}


def validate(changes):
    if not isinstance(changes, dict) or any(
        key not in TAGS or type(value) is not int or value not in (-1, 0, 1)
        for key, value in changes.items()
    ):
        raise ValueError("请选择有效的偏好标签。")
    return any(changes.values())


def subjects(text):
    """Recognize narrow subjects in an existing description or a referenced card."""
    from .core import matches

    text = text.lower()
    return {
        key
        for key in BY_KEY
        if key.startswith("kw:") and matches(directions.keywords(key, {}), text)
    }


def initialize(p, changes):
    """Write registration choices to the reset baseline, not to mutable feedback."""
    validate(changes)
    if not p.get("interests"):
        p["interests"] = ["个人主页作品"]
    initial = p.setdefault("initial_weights", {})
    for ident, sign in changes.items():
        if sign:
            initial[TAGS[ident].key] = 2 * sign


def _scores(p, feedback):
    from .preferences import combined, exclusions, profile_fields
    from .feedback import extract, LABELS

    f = combined(p, feedback)
    fields = profile_fields(p, f)

    scores, labels = {}, {}
    for field in ("技能", "探索", "关注"):
        for value in fields[field]:
            keys = set(directions.keys(value))
            if not keys.intersection(BY_KEY):
                found = extract(value) | subjects(value)
                if found:
                    keys = found
                elif value != "个人主页作品" and len(value) <= 14:
                    labels.update(dict.fromkeys(keys, value))
            scores.update(dict.fromkeys(keys, 1))
    scores.update(f.get("weights", {}))
    for word in exclusions([*p.get("avoid", []), *fields["排除"]], f):
        keys = directions.keys(word)
        labels.update(dict.fromkeys(keys, word))
        scores.update(dict.fromkeys(keys, -6))
    values = {tag.id: max(-6, min(6, scores.get(tag.key, 0))) for tag in TAGS.values()}
    extra = {}
    for key, score in scores.items():
        if (
            not score
            or key in BY_KEY
            or not (key in labels or key in LABELS or key in f.get("weights", {}))
        ):
            continue
        name = directions.safe_name(labels.get(key) or directions.label(key, f))
        if name and name.casefold() not in ALIASES:
            extra[name.casefold()] = name
            values["custom:" + name.casefold()] = max(-6, min(6, score))
    return values, extra


def chart(profile=None, feedback=None):
    p = profile or {}
    f = feedback if feedback is not None else p.get("feedback", {})
    scores, extra = _scores(p, f)
    delta = f.get("score_delta", {})
    return {
        "custom": [
            dict(label=name, score=scores["custom:" + key], delta=delta.get("custom:" + key, 0))
            for key, name in extra.items()
        ],
        "groups": [
            dict(
                name=name,
                items=[
                    dict(id=t.id, label=t.label, score=scores[t.id], delta=delta.get(t.id, 0))
                    for t in tags
                ],
            )
            for name, tags in GROUPS.items()
        ],
    }


def record(profile, before, after):
    """Record the last actual movement, never infer trends from repeated page views."""
    if before == after or not after:
        return
    old, _ = _scores(profile or {}, before)
    new, _ = _scores(profile or {}, after)
    delta = {k: v - old.get(k, 0) for k, v in new.items() if v != old.get(k, 0)}
    if delta:
        after["score_delta"] = delta


def select(feedback, changes, profile=None):
    """Set absolute signs. Repeating the same selection must not amplify its weight."""
    from .preferences import combined

    validate(changes)
    old = deepcopy(feedback)
    current = combined(profile or {}, old).get("weights", {})
    for ident, sign in changes.items():
        tag = TAGS[ident]
        key = tag.key
        fields = feedback.get("fields", {})
        if "排除" in fields:
            fields["排除"] = [name for name in fields["排除"] if key not in directions.keys(name)]
        value = current.get(key, 0)
        if value * sign > 0:
            continue
        feedback.setdefault("weights", {})[key] = sign * 2
        if key.startswith("kw:"):
            feedback.setdefault("names", {})[key] = tag.label
        if feedback.get("notes"):
            feedback["notes"] = [
                note
                for note in feedback["notes"]
                if not ("不必每期" in note and key in directions.keys(note.split("可以推荐")[0]))
            ]
    record(profile, old, feedback)
    return feedback != old
