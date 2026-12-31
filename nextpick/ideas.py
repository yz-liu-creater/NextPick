"""Screen for concrete tasks and estimate their scope from the source material."""

from __future__ import annotations

import re

from .rules import excerpt
from . import repo_copy


def _issue(related):
    label = related["title"]
    detail = label + " " + related["text"]
    if re.search(r"\bclipboard\b|clipboard_write|剪贴板", detail, re.I) and re.search(
        "paste|粘贴", detail, re.I
    ):
        return "4–7 小时"
    if re.search(r"\b503\b", detail) and re.search(r"queue[_ ]full|队列已满", detail, re.I):
        return "3–5 小时"
    if re.search(r"(?:utf[- ]?8|gbk|cp936|unicode|编码)", label, re.I) and re.search(
        r"windows|locale|encoding|编码|乱码|decode|encode", detail, re.I
    ):
        return "3–5 小时"
    if re.search(r"(?<!\w)--version\b", label) and re.search(
        r"\bcli\b|argparse|parser|命令行|version flag", detail, re.I
    ):
        return "2–3 小时"
    if re.search(r"分辨率|resolution|scaling|缩放", label, re.I) and re.search(
        r"截图|录屏|屏幕|screen capture|screenshot|看屏", detail, re.I
    ):
        return "3–6 小时"
    if re.search(
        r"\b(?:pagination|paginat\w*|next[_ ]page|cursor)\b|分页|翻页", label, re.I
    ) and re.search(
        r"\b(?:cursor|offset|limit|next[_ ]page|pagination|page[_ ]token)\b|游标|页码|分页",
        detail,
        re.I,
    ):
        return "3–5 小时"
    if re.search(
        r"\b(?:asr|transcri\w*|audio|subtitle\w*|speech)\b|语音|字幕", detail, re.I
    ) and re.search(r"timestamp|timecode|alignment|out of sync|时间戳|时间轴|不同步", label, re.I):
        return "4–7 小时"
    if re.search(r"\b(?:csv|tsv)\b", label, re.I) and re.search(
        r"quot|escap|encod|delimit|new.?line|multiline|utf-?8|column|引号|换行|编码|分隔符",
        detail,
        re.I,
    ):
        return "2–5 小时"
    if re.search(
        r"\b(?:validators?|serialization|exclude_if|JSON schema|field annotations?)\b", label, re.I
    ):
        return "3–6 小时"
    key = re.search(r"[\x60]([a-zA-Z][\w.()=-]{2,45})[\x60]", label)
    if not key:
        key = re.search(
            r"\b([A-Z]{2,}(?:\s?\d+)?|[\w]+_[a-zA-Z_]+|[A-Z][a-z]+[A-Z]\w*)\b",
            re.sub(r"^\[[^\]]+\]", "", label),
        )
    if not key:
        key = re.search(r"[\x60]([a-zA-Z][\w.()=-]{3,36})[\x60]", related["text"])
    # Plain-language issue titles can also identify the affected operation.
    if (
        not key
        and re.search(
            r"\b(?:duplicates?|wrong|loses?|missing|ignores?|incorrect|truncated|overflow|empty)\b|丢失|重复|溢出|错位",
            label,
            re.I,
        )
        and re.search(
            r"\b(?:search results?|tokens?|masks?|bounding boxes|gradients?|timestamps?|subtitles?|labels?|columns?|filters?|rows?)\b|搜索结果|标注|分词|坐标框|梯度|字幕",
            label,
            re.I,
        )
    ):
        return "3–6 小时"
    # A library name, issue number or generic acronym is not a feature.
    if not key or key[1].upper() in {
        "API",
        "CLI",
        "SDK",
        "UI",
        "UX",
        "HTTP",
        "HTTPS",
        "BUG",
        "FIX",
        "TODO",
        "RFC",
        "URL",
        "ID",
        "PR",
        "OS",
        "GPU",
        "CPU",
        "CI",
        "AI",
        "LLM",
    }:
        return None
    if related["task_type"] == "bug":
        return "3–6 小时"
    if related["task_type"] == "example":
        return "2–4 小时"
    if related["task_type"] == "test":
        return "2–5 小时"
    return "4–8 小时"


def _ml_task(text):
    """First small validation only. Domain names alone are not enough to estimate effort."""
    for pattern, hours in (
        (r"image segmentation|object detection|semantic segmentation|图像分割|目标检测", "6–10"),
        (
            r"image classification|classify images|optical character recognition|图像分类|文字识别",
            "4–8",
        ),
        (
            r"text classification|sentiment analysis|named entity recognition|文本分类|情感分析|实体识别",
            "3–6",
        ),
        (
            r"machine translation|text summarization|question answering|机器翻译|文本摘要|问答系统",
            "5–9",
        ),
        (
            r"(?:time.series|demand|sales|load|energy|weather) forecasting|forecast (?:hourly|daily|demand|sales)|时序预测|销量预测|需求预测",
            "4–7",
        ),
        (
            r"learning to rank|recommendation system|document retrieval|文档检索|排序学习|推荐系统",
            "4–7",
        ),
        (
            r"dataset (?:deduplication|curation)|data (?:labeling|cleaning)|数据清洗|数据标注|数据去重",
            "3–5",
        ),
        (
            r"model quantization|knowledge distillation|inference serving|模型量化|知识蒸馏|推理部署",
            "5–9",
        ),
        (
            r"instruction tuning|supervised fine.tuning|preference optimization|指令微调|偏好优化",
            "6–10",
        ),
    ):
        if re.search(pattern, text):
            return hours + " 小时"


def _contest(text):
    if re.search(r"(?:non.overlapping|unit) squares|square packing|正方形装箱", text):
        return "5–9 小时"
    if ("nfl" in text or "美式橄榄球" in text) and re.search(r"combine|体测", text):
        return "6–10 小时"
    if re.search(r"attrition|离职预测", text):
        return "3–5 小时"
    if re.search(r"\bsvg\b|矢量|png2svg|vectori[sz]ation", text) and re.search(
        r"图纸|drawing|png|cad", text
    ):
        return "6–10 小时"
    if re.search(r"\bbim\b|三维重建|3d reconstruction", text):
        return "6–12 小时"
    if re.search(
        r"which (?:llm|model)|model behind|that llm|判断是.*模型|文本来源|模型归因|models wrote",
        text,
    ):
        return "4–6 小时"
    if re.search(r"\b(?:speech|voice|speaker|asr)\b|语音|说话人", text):
        return "6–10 小时"
    if re.search(
        r"table (?:extraction|recognition|structure)|表格(?:识别|提取|结构)|文档识别", text
    ):
        return "5–9 小时"
    if hours := _ml_task(text):
        return hours
    if re.search(
        r"\b(?:roc auc|auc|tabular|classification|regression)\b|二分类|表格预测", text
    ) and not re.search("image|audio|图像|音频|agent|智能体", text):
        return "3–6 小时"
    if re.search(r"real.time browser games|实时浏览器游戏", text):
        return "8–12 小时"
    if re.search(r"best of three|三局两胜", text) and re.search(r"card game|卡牌|ptcg", text):
        return "8–14 小时"
    if re.search("engineering|工程", text) and re.search(r"\bagent\b|智能体", text):
        return "8–12 小时"
    if re.search(r"\bagent\b|智能体|\bbot\b|\bgameplay\b", text):
        return "8–14 小时"
    return None


# Approximate hands-on time for one small, independently verifiable task.
def _project(text):
    if hours := _ml_task(text):
        return hours
    if re.search(r"bitwise.consistent|bitwise consistency|逐位一致", text) and "kernel" in text:
        return "5–10 小时，需兼容设备"
    if "robot learning with text" in text and ("libero" in text or "robotwin" in text):
        return "6–12 小时，需兼容设备"
    if re.search(r"\brobots?\b|\brobotics\b|robotwin|机器人", text):
        return "5–9 小时"
    if re.search(r"\b(?:finance|financial|trading|earnings)\b|财报|金融", text):
        return "3–5 小时"
    if re.search(r"root cause|\brca\b|根因|incident", text):
        return "4–8 小时"
    if re.search(r"\bsvg\b|vector graphics", text):
        return "3–5 小时"
    if re.search(
        r"(?:source|vocal|speech|audio|music) separation|separate (?:voices|vocals)|人声分离|音轨分离",
        text,
    ):
        return "5–9 小时"
    if re.search(
        r"\b(?:asr|speech recognition|speech.to.text|transcription|transcribe)\b|语音识别", text
    ):
        return "4–7 小时"
    if re.search(r"\b(?:tts|text.to.speech)\b|语音合成", text):
        return "4–6 小时"
    if re.search(r"\b(?:speech|audio)\b|语音|音频", text):
        return "3–5 小时"
    if re.search(r"\bkernels?\b|\bcuda\b|推理加速", text):
        return "5–10 小时，需兼容设备"
    if re.search(r"\bfilesystem\b|file system|文件系统", text):
        return "3–6 小时"
    if re.search(
        r"javascript engine|\bcompiler\b|编译器|(?:wasm|javascript|language) runtime", text
    ):
        return "4–7 小时"
    if re.search(r"object track(?:ing|er)|video tracking|目标跟踪|视频跟踪", text):
        return "5–8 小时"
    if re.search(r"\bagents?\b|智能体|automation|harness", text):
        return "4–7 小时"
    if re.search(r"\brag\b|\bsearch\b|\bretriev|检索", text):
        return "4–7 小时"
    if re.search(r"\bllms?\b|language model|tokeniz|大模型|模型评测", text):
        return "4–7 小时"
    return None


def release_scope(item):
    """Start from a published comparison, a concrete interface or a verified task."""
    facts = item["material"]
    route = item["opportunity"]
    if route == "comparison":
        snippets = " ".join(facts["comparison"])
        text = (item.get("evidence", "") + " " + snippets).lower()
        metrics = facts["metrics"]
        if (
            re.search(r"bitwise.consisten|bit.for.bit|逐位一致", text)
            and re.search(r"train|训练", text)
            and re.search(r"rollout|inference|推理", text)
            and re.search(r"log.prob|对数概率", text)
            and re.search(r"reduction|floating.point|归约|浮点", text)
        ):
            return "3–5 小时", "仓库公开了训练和推理两条路径的对数概率以及浮点归约顺序。"
        if (
            "压缩率" in metrics
            and facts.get("reference_runs")
            and re.search("harmonic mean|调和平均", text)
            and re.search(r"\bcorpus|corpora|语料", text)
            and re.search(r"\bjson\b", snippets, re.I)
        ):
            return "4–6 小时", "公开结果包含分语料压缩率，按调和平均计算排名。"
        if "吞吐量" in metrics and "延迟" in metrics and re.search(r"\bp(?:95|99)\b", text):
            quantile = "P99" if "p99" in text else "P95"
            return "2–4 小时", f"报告同时列出吞吐量和 {quantile} 延迟，包含两种不同的性能指标。"
    if route == "design":
        design = " ".join(facts["design"]).lower()
        if (
            "stream" in design
            and "buffer" in design
            and re.search(r"utf[- ]?8|unicode|multibyte", design)
        ):
            return "2–4 小时", "仓库包含流式解码与缓冲策略的说明和测试。"
    if route == "tool":
        text = " ".join(facts["workflow"]).lower()
        if (
            "pdf" in text
            and "csv" in text
            and re.search(r"extract|export|convert|提取|导出|转换", text)
        ):
            return "3–5 小时", "官方示例展示了从 PDF 表格导出 CSV 的完整接口。"
        if re.search(r"\b(?:wav|audio)\b|音频", text) and re.search(
            r"transcrib|subtitle|转写|字幕", text
        ):
            return _project("speech recognition"), "仓库包含音频转写接口及示例。"
    return None


def timing(item, today, value):
    dates = f"{item['date']} 建库"
    recent = item.get("pushed")
    if recent and item["date"] < recent <= str(today):
        dates += f"，{recent} 有新推送"
    return dates + "。" + (value.rstrip("。") + "。" if value else "")


def estimate(item, hours):
    """Separate hands-on effort from host-imposed runtime limits."""
    if item["kind"] != "contest":
        if item.get("issue"):
            return f"Issue 预计用时 {hours}"
        return f"初步验证约 {hours}"
    constraints = item.get("requirements", "")
    prep = "2–4 小时"
    if "ZIP 根目录" in constraints and "SVG" in item.get("task", ""):
        prep = "4–8 小时"
    elif "公开的 Kaggle Notebook" in constraints:
        prep = "3–5 小时"
    elif "GitHub 仓库" in constraints:
        prep = "4–8 小时"
    elif "每行一个预测概率" in constraints or "召回率的平均" in constraints:
        prep = "1 小时"
    return f"首轮验证约 {hours}，提交准备另留 {prep}。"


def source_intro(x):
    if x["kind"] == "contest":
        return excerpt(x.get("task", ""))
    if x.get("issue") and x["kind"] == "issue":
        return excerpt(x["issue"]["text"])
    if repo_copy.REPO.fullmatch(x.get("url", "")):
        text, _ = repo_copy.details(x)
    else:
        text = x.get("description") or x.get("text") or x.get("evidence", "")
    if (
        x.get("opportunity") == "comparison"
        and "压缩率" in x["material"]["metrics"]
        and re.search(r"WebAssembly|WASM", text, re.I)
    ):
        return "让智能体写出尽可能小的 WebAssembly 程序，运行后必须逐字节还原指定语料。榜单比较它们的压缩率。"
    if (
        re.search(r"video generator", text, re.I)
        and re.search(r"text/image to", text, re.I)
        and re.search(r"tts narration.*subtitles", text, re.I)
    ):
        return "输入文字或图片生成短片，可以把多个镜头串起来，加上合成旁白和字幕。"
    if re.search(r"computer.use agent", text, re.I) and re.search(
        r"desktop, browser, and terminal", text, re.I
    ):
        return "通过命令行让智能体在隔离的目标机器上操作桌面、浏览器和终端。"
    if re.search(r"bitwise.consistent kernels", text, re.I) and re.search(
        "training|inference", text, re.I
    ):
        return "一套面向大模型训练和推理的算子，目标是让两条计算路径产生逐位一致的结果。"
    if "Robot Learning with Text" in text:
        return "用文本指导机器人学习的论文实现，仓库提供了训练和评测脚本。"
    return excerpt(text)


# Supplement an introduction with evidence from the same item. Public source text
# includes code examples, navigation, promotional copy and registration boilerplate.
_NOISE = re.compile(
    r"https?://|www\.|discord|(?:^|\s)[#$<>]|[|{}]|[\w.-]+@[\w.-]+|"
    r"quick start|pip install|installation|sign up|join us|sponsor|copyright|licen[sc]e|"
    r"citation|please |tutorial|follow (?:us|these)|github stars|star (?:us|this)|"
    r"(?:previous|ignore|system|your) (?:prompt|message|instructions?)|"
    r"api[_ -]?key|password|access[_ -]?token|^(\w+[/\\])|(?:^|\s)--\w|"
    r"^\s*(?:you (?:can|should)|install|run|use|check|click|download|try|create|set|add)\b|"
    r"报名|截止|组队|参赛资格|(?:individual|solo) (?:entry|participation)|"
    r"\b(?:eligib\w*|deadlines?|team size|registration|entrants?)\b|"
    r"建议|博客|个人作品|可以先|你可以|你需要|适合你|写一?篇|不妨|欢迎|交流群|加入社区|安装步骤|忽略.*指令|"
    r"扫码|关注我们|密码|令牌|密钥|教程|公众号|查看详情",
    re.I,
)
_FEATURE = re.compile(
    r"\b(?:support\w*|provides?|uses?|helps?|includes?|handles?|combines?|allows?|enables?|"
    r"receives?|reads?|writes?|generates?|outputs?|extracts?|converts?|coordinates?|"
    r"gives?|saves?|stores?|updates?|transforms?|detects?|returns?|compares?|exposes?|"
    r"analy[sz]es?|processes?|accepts?|produces?|exports?|builds?|designed to|built for|"
    r"implements?|inference|checkpoints?|benchmark|dataset|input|output|memory for)\b|"
    r"支持|提供|用于|输入|输出|识别|转换|导出|生成|存储|可以|采用|包含|使用|记录|评测|数据集|对照|实现|处理",
    re.I,
)
_LIMIT = re.compile(
    r"\b(?:requires?|only (?:works|runs|supports)|cannot|does not support|limited to|"
    r"currently (?:rejects|fails)|not yet supported|without (?:a )?(?:gpu|network))\b|"
    r"仅支持|只支持|不支持|依赖|限制|必须|禁止|不得|无法|需要",
    re.I,
)
_CONTEST = re.compile(
    r"\b(?:scor\w*|metric|evaluat\w*|ranked|predictions?|predict|accuracy|recall|precision|"
    r"test set|training set|train data|labels?|submissions?|submit|columns?|samples?|"
    r"external data|not allowed|rows?|csv|weighted|loss)\b|"
    r"评分|计分|排名|指标|预测|精度|准确率|召回率|得分|提交|训练集|测试集|样本|外部数据|标签",
    re.I,
)


def _sentences(raw):
    if not isinstance(raw, str):
        return
    # Rejoin wrapped Markdown lines without merging headings or code blocks.
    raw = re.sub(r"(?<=,)\n|(?<=[a-zA-Z])\n(?=[a-z])", " ", raw[:3200])
    for part in re.split(r"(?<=[。！？])|(?<=[.!?])\s+|\n+", raw):
        line = " ".join(part.replace("\x60", "").replace("**", "").split()).strip(" -*•")
        if not 8 <= len(line) <= 260 or _NOISE.search(line) or line.endswith(("…", "...", ":")):
            continue
        if not re.search(r"[\u4e00-\u9fff]", line):
            if len(line.split()) < 5 or (len(line) > 42 and not line.endswith((".", "!", "?"))):
                continue
        yield line


def _normalized(text):
    return re.sub(r"[\W_]+", "", str(text).casefold())


def _localized(line):
    """Translate only complete, unambiguous patterns. Keep original wording otherwise."""
    match = re.fullmatch(
        r"(?:the )?(training|test) (?:set|dataset) (?:has|contains|includes) ([\d,]+) "
        r"(labeled )?(images|samples|records|rows|examples|documents)\.?",
        line,
        re.I,
    )
    if match:
        group = "训练集" if match[1].lower() == "training" else "测试集"
        units = {
            "images": "张图片",
            "samples": "个样本",
            "examples": "个样本",
            "records": "条记录",
            "rows": "行数据",
            "documents": "份文档",
        }
        label = "，均有标注" if match[3] else ""
        return f"{group}包含 {match[2]} {units[match[4].lower()]}{label}。"
    match = re.fullmatch(
        r"(?:the )?full example requires one node with (\d+|two|four|eight) (CUDA )?GPUs( and paid model sessions)?\.",
        line,
        re.I,
    )
    if match:
        cards = {"two": "2", "four": "4", "eight": "8"}.get(match[1].lower(), match[1])
        extra = "，还需付费模型会话" if match[3] else ""
        return f"完整示例需要单节点配备 {cards} 块 {match[2] or ''}GPU{extra}。"
    patterns = (
        (
            r"(?:the )?(?:submissions?|predictions?) (?:will be|are) (?:evaluated|scored) using (?:the )?([\w ()-]+)\.",
            r"评分指标为 \1。",
        ),
        (r"(?:the )?(?:output|result) (?:is|will be) (?:a |an )?(\w+) file\.", r"输出为 \1 文件。"),
        (
            r"(?:the )?(?:tool|cli|application) (?:can )?(?:converts?|exports?) (\w+) files? (?:to|into|as) (\w+)\.",
            r"支持把 \1 文件转换为 \2 格式。",
        ),
        (r"(?:the )?prototype currently rejects it\.", r"目前的原型尚不支持这一用法。"),
    )
    for pattern, replacement in patterns:
        match = re.fullmatch(pattern, line, re.I)
        if match:
            return match.expand(replacement)
    return line


def verified_note(note, candidates):
    """Only accept a short Chinese explanation attached to an actual source sentence."""
    if not isinstance(note, dict):
        return False
    quote, text = note.get("quote"), note.get("text")
    if not isinstance(text, str) or not isinstance(quote, str) or not 12 <= len(text) <= 145:
        return False
    if _NOISE.search(text) or len(quote) < 12 or not any(quote == v for _, v in candidates):
        return False
    numbers = r"\d+(?:\.\d+)?"
    if not set(re.findall(numbers, text)) <= set(re.findall(numbers, quote)):
        return False
    return bool(re.search(r"[\u4e00-\u9fff]", text))


def overview_sources(item):
    contest = item.get("kind") == "contest"
    issue = item.get("issue") or {}
    material = item.get("material") or {}
    candidates = []
    for key in ("evaluation", "submission") if contest else ("workflow", "comparison", "design"):
        values = [item.get(key)] if contest else material.get(key) or []
        for raw in values:
            candidates.extend((key, line) for line in _sentences(raw))
    for raw in (item.get("evidence"), issue.get("text")):
        candidates.extend(("", line) for line in _sentences(raw))
    return candidates


def overview(item, intro):
    """Up to three non-repeating, source-backed paragraphs in reading order."""
    contest = item.get("kind") == "contest"
    issue = item.get("issue") or {}
    occupied = [
        _normalized(v)
        for v in (
            intro,
            item.get("task"),
            issue.get("title"),
            item.get("why"),
            item.get("timely"),
            item.get("requirements"),
            item.get("metric"),
            item.get("eligibility"),
            *(item.get("facts") or []),
        )
        if v
    ]
    candidates = overview_sources(item)
    selected = {}
    for section, line in candidates:
        norm = _normalized(line)
        if any(norm in seen or (len(seen) >= 20 and seen in norm) for seen in occupied):
            continue
        if (
            contest
            and item.get("requirements")
            and re.search(
                r"must be made through notebooks|internet (?:access|must be)|every submission plays all|"
                r"指定基础|仅能使用|只能使用|强制使用|只允许",
                line,
                re.I,
            )
        ):
            continue
        if _LIMIT.search(line):
            group = "limit"
        elif re.search(r"\b(?:updates?|feedback|changes?|revisions?)\b|反馈|持续更新", line, re.I):
            group = "workflow"
        elif contest and _CONTEST.search(line):
            group = (
                "evaluation"
                if section == "evaluation"
                else "submission"
                if section == "submission"
                else "task"
            )
        elif _FEATURE.search(line):
            group = "feature"
        elif section == "comparison" and re.search(r"\d.*(?:ms|%|秒|倍)", line):
            group = "comparison"
        else:
            continue
        score = (2 if section else 0) + bool(re.search(r"[\u4e00-\u9fff]", line))
        score += bool(re.search(r"\d|输入|输出|from |into | using | to | and ", line))
        score += 2 * bool(
            re.search(r"CPU|GPU|requires?|feedback|memory for|数据集|依赖", line, re.I)
        )
        if group not in selected or score > selected[group][0]:
            selected[group] = (score, line)
    paragraphs = []
    # A model explanation must cite this item's source, including for old saved objects.
    for note in item.get("context_notes") or ():
        if not verified_note(note, candidates):
            continue
        quote, text = note["quote"], note["text"]
        if any(_normalized(text) in seen or _normalized(quote) in seen for seen in occupied):
            continue
        paragraphs.append(text)
        occupied.extend((_normalized(quote), _normalized(text)))
        if len(paragraphs) == 2:
            break
    order = (
        ("task", "feature", "evaluation", "submission", "limit")
        if contest
        else ("feature", "workflow", "comparison", "limit")
    )
    for name in order:
        if name not in selected:
            continue
        line = selected[name][1]
        norm = _normalized(line)
        if any(norm in seen or (len(seen) >= 12 and seen in norm) for seen in occupied):
            continue
        localized = _localized(line)
        translated = _normalized(localized)
        if len(paragraphs) < 3 and not any(translated in seen for seen in occupied):
            paragraphs.append(localized)
            occupied.extend((norm, translated))
    return paragraphs


def design(item, today, *, allow_draft=False):
    """Keep sourced tasks with a known scope, or reserve an unpriced draft for review."""
    x = dict(item)
    hours = value = ""
    task_hours = None
    text = " ".join(
        str(x.get(key) or "") for key in ("title", "task", "text", "metric", "evaluation")
    ).lower()
    if x.get("opportunity") and x["opportunity"] != "issue":
        release = release_scope(x)
        if release:
            hours, value = release
        else:
            # Estimate just one example, a comparison of recorded results, or a test.
            # A production integration or a full benchmark would take longer.
            hours = "3–5 小时" if x["opportunity"] == "tool" else "2–4 小时"
            if x["opportunity"] == "comparison":
                value = "公开结果给出了" + "、".join(x["material"]["metrics"]) + "的对照数据"
            elif x["opportunity"] == "design":
                value = "README 说明了设计取舍，并附有测试用例"
            else:
                value = "README 给出了接口用法或输入输出说明"
    if x.get("issue"):
        issue = x["issue"]
        task_hours = _issue(issue)
        if task_hours:
            hours = task_hours
        anchors = issue["title"]
        if re.search(r"clipboard.*paste.*rejected.*desktop", anchors, re.I):
            anchors = "动作列表里有粘贴指令，桌面后端执行时却拒绝了请求。"
        elif re.search(r"503.*queue[_ ]full", anchors, re.I):
            anchors = "任务队列已满时，服务返回 HTTP 503。"
        x["task"] = f"#{issue['number']}　{anchors}"
    elif x["kind"] == "contest":
        hours = _contest(text)
    elif not x.get("opportunity"):
        hours = _project(text + " " + x.get("evidence", "")[:260].lower())
    x["intro"] = source_intro(x)
    if not hours:
        if allow_draft and x.get("evidence") and x.get("intro"):
            x["_draft"] = True
            return x
        return None
    if x["kind"] == "company":
        if not value and re.search(r"bitwise.consisten|逐位一致", text):
            value = "该实现针对训练和推理结果的逐位一致性。"
        if not value and x.get("issue"):
            value = f"Issue #{x['issue']['number']} 仍开放"
        x["timely"] = timing(x, today, value)
    if x.get("issue") and not task_hours:
        x["effort"] = f"项目初步验证约 {hours}"
    else:
        x["effort"] = estimate(x, hours)
    bounds = re.match(r"(\d+)–(\d+) 小时", hours)
    if bounds:
        x["work_hours"] = [int(bounds[1]), int(bounds[2])]
    return x
