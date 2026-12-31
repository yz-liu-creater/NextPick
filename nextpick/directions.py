"""Interpret explicit preference edits. User-defined topics are local to one profile."""

from __future__ import annotations

from dataclasses import dataclass
import re
import unicodedata


@dataclass(frozen=True)
class Edit:
    name: str
    action: str


# These translations improve matching against English titles. A topic does not
# need to appear here to be saved, displayed or scored.
TRANSLATIONS = {
    "模型训练": (
        "model training",
        "training models",
        "llm training",
        "train a model",
        "pretraining",
        "pre-training",
        "fine-tuning",
        "fine tuning",
        "finetuning",
        "post-training",
        "预训练",
        "后训练",
        "模型微调",
        "训练框架",
    ),
    "多模态": (
        "multimodal",
        "multi-modal",
        "multi modal",
        "vision-language",
        "vision language",
        "vlm",
        "vlms",
        "视觉语言",
    ),
    "模型推理": ("model inference", "llm inference", "inference engine", "推理引擎"),
    "强化学习": ("reinforcement learning", "RL"),
    "联邦学习": ("federated learning",),
    "知识蒸馏": ("knowledge distillation", "model distillation"),
    "嵌入式": ("embedded systems", "embedded software", "embedded development"),
    "信息检索": ("information retrieval",),
    "时间序列": ("time series", "time-series"),
    "语音合成": ("text-to-speech", "speech synthesis", "TTS"),
    "语音识别": ("speech recognition", "speech-to-text", "ASR"),
    "向量数据库": ("vector database", "vector databases", "vector store"),
    "推荐系统": ("recommender systems", "recommender system", "recommendation systems"),
    "分布式系统": ("distributed systems",),
    "数据库": ("database", "databases"),
    "编译器": ("compiler", "compilers"),
    "图神经网络": ("graph neural networks", "graph neural network", "GNN"),
    "无障碍": ("accessibility", "a11y"),
}

PREFIX = "kw:"
UNSAFE = re.compile(
    r"@|://|www\.|(?:^|\s)[a-z]:[\\/]|[\\<>]|(?:密钥|密码|授权码|令牌|api[ _-]?key|"
    r"password|access[ _-]?token|bearer\b)|(?:sk-|gh[pousr]_|github_pat_|AIza)[\w-]{8,}|\d{8,}",
    re.I,
)
REFERENCE = re.compile(
    r"(?:第\s*[一二三四五六七八九十\d]+\s*(?:条|个|项)?|这[一类种些个条]|那个|这方面|它们?|上面|前面|刚才|以上|其[他余]|看过|做过|太重|太难|没兴趣)"
)
FILLER = re.compile(
    r"^(?:请你|请|麻烦你|麻烦|我觉得|我感觉|我希望|我想要|我想|希望|建议|我|以后|之后|接下来|今后|最近|目前|现在|能不能|可以|能否|也|再|还是|同时|更|就|想要|想|偏好是|偏好|但是|但|另外|尽量|稍微|适当|一点|要|：|:|\s)+"
)
SUFFIX = re.compile(
    r"(?:(?:这一类|一类|方面|相关|方向|类型|主题|领域|这块|这种)(?:的)?(?:比赛|项目|资源|内容|推荐|工具)?"
    r"|(?<!分)类(?:的(?:比赛|项目|资源|内容|推荐|工具)?|比赛|项目|资源|内容|推荐|工具)"
    r"|的(?:项目|内容|比赛|推荐|工具|仓库|开源库|开源项目)|的?优先级|的?权重|的?频率|的?比例|一点点|一些|一点|就行|谢谢|吧|哦|啊|呢|了|的|即可|为主|\s)+$"
)
UP = (
    r"优先(?:考虑|关注|看|推荐|给我推荐|推送|推|选择|安排|展示)?|重点(?:关注|看|推荐|推|考虑)?|"
    r"多(?:给我)?(?:推荐|推送|推|看|来|关注|安排|发|一些|一点|些|点)|"
    r"提高|提升|调高|增加|加强|加大|上调|加权|偏重|倾向于?|偏向"
)
DOWN = (
    r"降低关注|降低推荐|降低|减小|调低|下调|削减|减少|弱化|降权|"
    r"少(?:给我)?(?:推荐|推送|推|看|来|安排|发|一些|一点|些|点)|不太想看|不太喜欢|没那么感兴趣"
)
EXCLUDE = r"不再推荐|不要再(?:推荐|推送|推)|不要(?:推荐|推送|推)|不再看|不想再?看|不看|别(?:推荐|推送|推)|屏蔽|排除"
NEUTRAL = (
    r"恢复(?:正常|默认|普通)?(?:推荐|优先级)?|取消(?:对|屏蔽|排除|优先|降权|加权)|解除(?:屏蔽|排除)"
)
FRONT = re.compile(
    rf"^(?:(?P<neutral>{NEUTRAL})|(?P<exclude>{EXCLUDE})|(?P<less>{DOWN})|(?P<more>{UP}))"
    r"(?:一下|一点|一些|点|些|一下子|对于|对(?!齐)|有关|关于|给我|给|[:：\s])*"
    r"(?P<topic>.+)$"
)
TAIL = re.compile(
    rf"^(?P<topic>.+?)(?:的)?(?:优先级|权重|频率|比例)?(?:可以|应该|请|尽量|要|再|稍微|适当|更|\s)*"
    rf"(?:(?P<neutral>恢复(?:正常|默认|普通)|回到默认|取消优先|取消屏蔽|取消排除)|"
    rf"(?P<exclude>{EXCLUDE})|(?P<less>{DOWN}|往后放|靠后|低一点|低一些|低些|少一点|少一些|少点|少些|降一点|放低)|"
    rf"(?P<more>{UP}|优先级更?高|往前放|靠前|高一点|高一些|多一点|多一些|多点|多些|优先看))"
    r"(?:为主|一点点|一些|一点|些|点|吧|就行|即可|了|\s)*$"
)
ENGLISH = re.compile(
    r"^(?:(?P<more>more|prioriti[sz]e|prefer|boost)|(?P<less>less|fewer|deprioriti[sz]e|downrank)"
    r"|(?P<exclude>exclude|avoid|hide)|(?P<neutral>reset))\s+(.+)$",
    re.I,
)


def safe_name(value):
    """Accept short subjects, never message fragments containing contact or credential data."""
    if not isinstance(value, str) or UNSAFE.search(value):
        return ""
    name = " ".join(unicodedata.normalize("NFKC", value).split()).strip("「」『』\"'“”《》 ：:。")
    if (
        not 1 <= len(name) <= 40
        or not re.search(r"[\u4e00-\u9fffA-Za-z]", name)
        or not re.fullmatch(r"[\w .+#()&'/-]+", name)
        or UNSAFE.search(name)
    ):
        return ""
    return name


def _subject(raw):
    name = re.sub(
        r"^(?:把|将|对(?!齐)|关于|有关|以|偏好(?!对齐)|有关于|推荐(?!系统|算法)|考虑|关注|看|推送|做|涉及|新的|[:：\s])+",
        "",
        raw.strip(),
    )
    name = re.sub(r"(?:的)?(?:优先级|权重|推荐频率|推荐比例)(?:调|设|改|放)?(?:为|到)?$", "", name)
    name = SUFFIX.sub("", name)
    if name not in ("开源项目", "大厂新项目", "大厂开源项目", "小项目", "开源库", "公开库"):
        name = re.sub(r"(?<=\w)\s*(?:项目|内容|相关仓库|相关开源库)$", "", name)
        name = SUFFIX.sub("", name)
    if (
        REFERENCE.search(name)
        or re.search(
            r"优先|权重|推荐频率|降低|提高|不推|不要|不喜欢|不想|不看|多推|少推|想要|希望|不必|必须|能不能|可以|我想|刚刚|其他不变|应该|没那么|别再",
            name,
        )
        or name
        in (
            "它",
            "这个",
            "这一条",
            "一下",
            "点",
            "一点",
            "一些",
            "更多",
            "更少",
            "普通",
            "推荐",
            "内容",
            "项目",
            "这",
            "主要",
            "为主",
            "一点点",
        )
    ):
        return ""
    return safe_name(name)


def _clause(part, *, reply):
    if UNSAFE.search(part) or REFERENCE.search(part):
        return []
    raw = re.sub(
        r"^(?:请)?(?:把|将)?(?:我?的?|个人)?(?:推荐)?偏好(?:改为|调整为|改成|更新为|是|[：:])",
        "",
        part.strip(),
    )
    raw = re.sub(
        r"^(?:我)?(?:更想看到?|更喜欢|更倾向于|更希望看到?|想多看看|想多看)", "优先看", raw
    )
    raw = re.sub(
        r"^(?:我)?(?:以后|后面|之后|接下来|今后|后续|希望)?(?:不要|别|不想看)(?:那么多|这么多|太多|老是|总是)(?:推荐|推送|推|看)?",
        "少推",
        raw,
    )
    raw = re.sub(r"^(?:后面|后续)(?=多|少|优先|降低|排除|不看)", "", raw)
    if reply:
        raw = re.sub(
            r"^(?:我)?(?:希望|想要|想)?(?:更?关注|喜欢|想看到?|推荐一些|特别是|更多的?(?!关注|推荐))",
            "优先看",
            raw,
        )
        raw = re.sub(
            r"^不要(?!再|推|推荐|降低|提高|减少|只|那么多|总|太|过|老|每|一直)", "不看", raw
        )
    raw = FILLER.sub("", raw)
    raw = re.sub(r"^先(?=多推|少推|多看|少看|调高|调低|提高|降低|增加|减少)", "", raw)
    raw = re.sub(
        r"(下降|减少|降低|调低|提高|提升|增加|调高)(?:推荐)?(?:优先级|权重|频率)$", r"\1", raw
    )
    raw = re.sub(
        r"^(?:优先级(?:是|为|最高的是)|更?多(?:地|的)(?:关注|推荐|看到?|了解))", "优先看", raw
    )
    raw = re.sub(r"^(?:不要那么多|不想看那么多|更少(?:地|的)?(?:关注|推荐|看到?))", "少推", raw)
    if re.search(r"不必|不用|无需|不需要|不要只|不是|不一定|不能|暂不|没必要|请勿", raw):
        return []
    # Read a trailing '优先/降低' before the topic is stripped of its qualifiers.
    match = TAIL.fullmatch(raw) or FRONT.fullmatch(raw) or ENGLISH.fullmatch(raw)
    if not match:
        return []
    action = next(k for k in ("more", "less", "exclude", "neutral") if match[k])
    topic = match[5] if match.re is ENGLISH else match["topic"]
    words = re.split(r"、|以及|还有|和|与|及|\s+and\s+", topic)
    names = [_subject(w) for w in words]
    if not all(names):
        return []
    return [Edit(n, action) for n in names]


def parse(text, *, reply=False):
    """Return independently directed topics and any clauses for the existing reply parser."""
    edits, rest = [], []
    if not isinstance(text, str):
        return edits, ""
    parts = re.split(
        r"[，,；;。！!？?\n]|(?:而且|但是|不过|同时|然后|并且|并|再|但|而|、|和|\s+|(?<=项目)|(?<=内容))(?=(?:多推|少推|增加|提高|降低|减少|提升|调高|调低|优先看|不看|排除))",
        text[:600],
    )
    for part in parts:
        if not part.strip():
            continue
        explicit = _clause(part, reply=reply)
        if explicit:
            edits.extend(explicit)
        elif not re.fullmatch(
            r"(?:谢谢|麻烦了|其他不变|其余不变|其他保持不变|谢谢你|好的|我(?:感兴趣的方向|的偏好)变了)",
            part.strip(),
        ):
            rest.append(part.strip())
    return edits, "，".join(rest)


def keys(name):
    """Map only a whole known subject to a built-in, preserving narrower phrases."""
    from .feedback import LABELS, PLATFORMS, TOPICS, targets
    from .signals import ALIASES

    lower = name.casefold()
    if lower in ALIASES:
        return [ALIASES[lower]]
    for chinese, aliases in TRANSLATIONS.items():
        if lower == aliases[0].casefold():
            name, lower = chinese, chinese.casefold()
            break
    for key, label in LABELS.items():
        if label.casefold() == lower:
            return [key]
    if name.endswith(("小比赛", "小赛")):
        return sorted(targets(name) | {"small", "contest"})
    for key, (label, _) in PLATFORMS.items():
        if re.fullmatch(re.escape(label) + r"\s*(?:上的|的)?(?:比赛|竞赛|项目|仓库)?", name, re.I):
            return [key]
    if name in ("开源项目", "开源库", "公开库", "开源", "仓库"):
        return ["repo"]
    if name in TRANSLATIONS:
        return [PREFIX + lower]
    for key, words in TOPICS.items():
        if lower in words and lower not in {
            "mcp",
            "codex",
            "rag",
            "sql",
            "cuda",
            "gpu",
            "svg",
            "rust",
            "vue",
            "react",
            "typescript",
            "javascript",
            "tts",
            "asr",
        }:
            return [key]
    return [PREFIX + lower]


def label(key, data=None):
    from .feedback import LABELS

    return LABELS.get(key) or (data or {}).get("names", {}).get(key) or key.removeprefix(PREFIX)


def keywords(key, data):
    from .signals import BY_KEY

    name = key.removeprefix(PREFIX)
    tag = BY_KEY.get(key)
    words = [tag.label, *tag.words] if tag else []
    return [name, *words, *TRANSLATIONS.get(name, ()), *data.get("aliases", {}).get(key, ())]


def matching(item, data, blocked=()):
    """Apply the same keywords to list entries and to subsequently verified evidence."""
    from .core import matches
    from .feedback import content

    ids = {k for k, v in data.get("weights", {}).items() if k.startswith(PREFIX) and v}
    ids.update(k for k in blocked if k.startswith(PREFIX))
    if not ids:
        return set()
    evidence = " ".join(
        [
            content(item),
            str(item.get("evidence") or "")[:800],
            str((item.get("issue") or {}).get("text") or "")[:250],
        ]
    )
    text = " ".join(evidence.casefold().split())
    return {k for k in ids if matches(keywords(k, data), text)}


def apply(state, edits, *, preserve=(), initial=None):
    """Use the last direction for a topic in a reply. Do not count a paraphrase twice."""
    from .preferences import update_weight

    pending = {}
    for edit in edits:
        for key in keys(edit.name):
            if key not in preserve:
                pending[key] = edit
    for key, edit in pending.items():
        if key.startswith(PREFIX):
            state.setdefault("names", {}).setdefault(key, edit.name)
        fields = state.get("fields", {})
        if "排除" in fields:
            fields["排除"] = [v for v in fields["排除"] if key not in keys(v)]
        if edit.action == "exclude":
            fields = state.setdefault("fields", {})
            fields["排除"] = list(dict.fromkeys([edit.name] + fields.get("排除", [])))
            state.setdefault("weights", {})[key] = 0
        elif edit.action == "neutral":
            state.setdefault("weights", {})[key] = 0
        else:
            if initial and key in initial:
                state.setdefault("weights", {}).setdefault(key, initial[key])
            update_weight(state, key, 2 if edit.action == "more" else -2)
        if state.get("notes"):
            state["notes"] = [
                n
                for n in state["notes"]
                if not ("不必每期" in n and key in keys(n.split("可以推荐")[0]))
            ]
    return list(pending)


def normalized(saved):
    """Provide the same interpretation to old accounts, model output and direct readers."""
    from copy import deepcopy

    keep, recovered, removed = [], [], []
    for note in saved.get("notes", []):
        edits, rest = parse(note)
        if edits and "不必每期" not in note:
            recovered.extend(edits)
            removed.append(note)
            if rest:
                keep.append(rest)
        else:
            keep.append(note)
    if not recovered:
        return saved, []
    trial = deepcopy(saved)
    trial["notes"] = keep
    # Explicit, already structured choices take precedence over an old note.
    apply(trial, recovered, preserve=set(saved.get("weights", {})))
    return trial, removed


def migrate(box):
    """Recover unambiguous directions from old free-text notes once, within the account."""
    from .changes import describe, remember

    saved = box.state.get("feedback", {})
    trial, removed = normalized(saved)
    if not removed:
        return
    before = dict(saved, notes=trial.get("notes", []))
    change = describe(before, trial, [], box.p)
    box.state["feedback"] = trial
    last = box.state.get("adjustment", "")
    if not last or any(n.strip("。") in last for n in removed):
        last = change or "已整理偏好，保留后来的调整。"
    remember(box, last)
    if any(n.strip("。") in box.state.get("answer", "") for n in removed):
        box.state["answer"] = last
    box.persist()
