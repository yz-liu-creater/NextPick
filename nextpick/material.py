"""Evidence behind a potential article or project, taken from the upstream repository."""

from __future__ import annotations

import re
from urllib.parse import urlsplit

PAPER = re.compile(
    r"(?:official |reference |pytorch |source )?(?:code(?:base)?|implementation|repository|repo|release)"
    r"\s+(?:of|for|accompan(?:ies|ying)|to reproduce)\s+(?:(?:our|the|this|a)\s+)?(?:[\w -]{0,30}\bpaper\b|[\"“])"
    r"|(?:companion|supplementary) (?:code|materials?|repository) (?:for|to) (?:our|the|this) (?:work|paper)"
    r"|reproduc(?:e|ing|tion of) (?:the |our )?paper(?:['’]s)?(?: results)?\b"
    r"|论文(?:的)?(?:官方实现|配套|复现|代码)|(?:本文|论文).{0,18}开源实现",
    re.I,
)
TEST = re.compile(r"(?:^|/)(?:tests?|conformance|integration_tests|spec|testdata)(?:/|$)", re.I)
REPORT = re.compile(r"(?:^|/)(?:benchmarks?|experiments?|reports?|results?)(?:/|[_.-]|$)", re.I)
EXAMPLE = re.compile(r"(?:^|/)(?:examples?|samples?|recipes|quickstart)(?:/|[_.-]|$)", re.I)
METRICS = {
    "吞吐量": r"throughput|tokens?/s\b|requests?/s\b|吞吐",
    "延迟": r"latency|p(?:50|95|99)\b|延迟",
    "内存占用": r"(?:peak |less |lower |reduce[ds]? |gpu )memory|memory (?:usage|footprint|consumption)|显存|内存占用",
    "压缩率": r"compression ratio|压缩率",
    "准确率": r"\baccuracy\b|准确率",
    "运行时间": r"wall[- ]clock|elapsed time|execution time|run time|运行时间",
    "误差": r"numerical error|maximum error|bitwise[- ]consisten|数值误差",
}
COMPARE = re.compile(
    r"\bbaselines?\b|\bvs\.?(?:\s|$)|versus|compared? (?:to|with)|reference (?:runs?|results?)|"
    r"relative to|compares? (?:them )?with|(?:over|than|against) (?:the )?(?:native|default|previous|standard)|"
    r"\b(?:native|default)\b.{0,30}\d+(?:\.\d+)?[%×]|对照组|对比|相比|基线",
    re.I,
)
RESULT = re.compile(
    r"\b\d+(?:\.\d+)?\s*(?:ms\b|s\b|%|×|x\b|tokens?/s|[gmk]i?b\b|qps\b)|(?<![\w.])\d+\.\d+(?![\w.])",
    re.I,
)
INTERFACE = re.compile(
    r"\b(?:sdk|cli|api|command.line|python (?:library|package)|mcp server|plugin|extension|bindings?)\b|命令行|插件|接口|工具包",
    re.I,
)
ACTION = re.compile(
    r"\b(?:export|convert|extract|parse|validate|inspect|transform|index|format|generate|transcribe|import|query|save|render|sync|search|embed|summarize|translate|retrieve|classify|detect|compress|analyze|compare|read|write)(?:s|ed|ing)?\b"
    r"|导入|导出|提取|生成|转换|校验|索引|渲染|同步|转写|检索|翻译|分类|识别|解析|压缩|读取|写入",
    re.I,
)
FORMAT = re.compile(
    r"\b(?:pdf|csv|jsonl?|xml|markdown|svg|parquet|wav|html|xlsx|logs?|transcripts?|subtitles?|screenshots?|captions?|reports?|tsv|mp3|png|jpe?g|documents?|embeddings?|vectors?|images?|traces?|audio|datasets?|tokens?|sessions?|sqlite|dataframes?|tables?|archives?|recorded actions)\b"
    r"|表格|文档|字幕|音频|文字稿|日志|报表|图像|向量|数据集|图片|会话|数据库",
    re.I,
)
SAMPLE_CALL = re.compile(
    r"""\b\w+\s*\(\s*["'][^"'\n]{2,100}["']\s*\)\s*\.\s*\w+\s*\("""
    r"|"
    r"""\b(?:load_dataset|read_(?:csv|json|parquet)|(?:\w+\.)?(?:search|query|retrieve|embed|encode|transcribe|predict|extract|translate|classify|summarize|convert|parse|generate|analyze))\s*\(\s*(?:\w+\s*=\s*)?[\[\s]*["'][^"'\n]{2,160}["']""",
    re.I,
)
HEAVY = re.compile(
    r"\b(?:[a-h]\d{2,3} (?:gpus?|cluster)|multi[- ]gpu|[2-9]\d*[\s×x]+(?:gpus?|[abh]\d00)|"
    r"(?:requires?|need(?:s)?|mandatory).{0,42}(?:gpu|cuda|api[ _-]?key|paid|proprietary|internal access)|"
    r"(?:private|internal|proprietary|gated) (?:data|model|server|credentials)|distributed training|"
    r"(?:full|pre)train(?:ing)? (?:from scratch|a model))\b|必须.{0,12}(?:显卡|付费|私有)|多机多卡|集群训练",
    re.I,
)
SMALL = re.compile(
    r"good first issue|good-first-issue|first.timers.only|beginner.friendly|unit tests?|test coverage|"
    r"regression test|documentation|docs?\b|--(?:help|version)|typo|readme|example|测试用例|文档|示例",
    re.I,
)


def paper(text):
    # Citing other work is common in production software. Look for the purpose of this repo.
    return bool(
        PAPER.search(text)
        or (
            re.search(r"\barxiv\b|论文链接", text[:1200], re.I)
            and re.search(r"(?:citation|bibtex|cite (?:this|our)|引用)", text, re.I)
            and re.search(
                r"pre[- ]?trained|checkpoints?|reproduc|our (?:model|method|paper)|evaluation results|abstract\b",
                text,
                re.I,
            )
        )
    )


def upstream_link(href, repo):
    """Only keep a file or directory documented on the same upstream GitHub repository."""
    if not isinstance(href, str):
        return ""
    try:
        url = urlsplit(href)
    except ValueError:
        return ""
    if url.query or (url.scheme and url.scheme != "https") or url.netloc not in ("", "github.com"):
        return ""
    if not re.fullmatch(r"/[\w.-]+/[\w.-]+/(?:blob|tree)/[\w.-]+/[\w./+-]+", url.path):
        return ""
    if not url.path.casefold().startswith("/" + repo.casefold() + "/") or any(
        part in (".", "..", "") for part in url.path[1:].split("/")
    ):
        return ""
    return "https://github.com" + url.path


def angle(facts):
    """Match concrete material, independently of any open task."""
    if facts.get("paper"):
        return ""
    if facts.get("comparison") and facts.get("metrics"):
        return "comparison"
    if facts.get("workflow"):
        return "tool"
    if facts.get("design"):
        return "design"
    return ""


def from_text(body, repo=None):
    """Use the README itself, never search tags or the listing description."""
    if paper(body):
        return {"paper": True}
    lines = [line.strip()[:850] for line in body.splitlines() if line.strip()][:400]
    blocks = re.findall(r"(?ms)^\x60{3}[^\n]*\n(.+?)^\x60{3}", body)
    commands = [" ".join(b.split())[:1200] for b in blocks[:15]]
    links = {}
    if repo:
        for href in re.findall(r"(?<!!)\[[^]\n]*\]\(([^)\s]+)\)", body):
            if "://" not in href and not href.startswith("/"):
                href = f"/{repo}/blob/HEAD/" + href.removeprefix("./")
            link = upstream_link(href, repo)
            if link:
                path = link.split("/", 7)[-1]
                for key, pattern in (("report", REPORT), ("example", EXAMPLE), ("test", TEST)):
                    if pattern.search(path):
                        links.setdefault(key, link)
    return analyze(lines, links, commands)


def from_page(page, repo):
    """Keep small, useful facts from beyond the first few README paragraphs."""
    article = page.select_one("article") if page else None
    if not article:
        return {}
    lines = list(
        dict.fromkeys(
            " ".join(n.get_text(" ", strip=True).split())[:850]
            for n in article.select("h1,h2,h3,p,li,tr,pre")
        )
    )[:400]
    summary = "\n".join(lines)
    preprint = any(
        re.search(r"arxiv\.org/|openreview\.net/|aclanthology\.org/", a["href"], re.I)
        for a in article.select("a[href]")[:20]
    )
    if paper(summary) or (
        preprint
        and re.search(r"citation|bibtex|cite (?:this|our)", summary, re.I)
        and re.search(
            r"\b(?:our paper|training|checkpoints?|pretrained|weights|reproduction|preprint)\b",
            summary,
            re.I,
        )
    ):
        return {"paper": True}
    links = {}
    for node in article.select("a[href]"):
        url = upstream_link(node["href"], repo)
        if not url or re.search(r"\.(?:jpg|jpeg|gif|svg|png|webp|mp4)$", url, re.I):
            continue
        path = url.split("/", 7)[-1]
        for key, pattern in (("report", REPORT), ("example", EXAMPLE), ("test", TEST)):
            if pattern.search(path):
                if key == "example" and re.search(
                    r"(?:verify|compare|check|validat)[^/]*\.(?:py|ts|rs|sh|go)$", path, re.I
                ):
                    links[key] = url
                else:
                    links.setdefault(key, url)
    for a in page.select('a[href*="/tree/"]'):
        url = upstream_link(a["href"], repo)
        if not url:
            continue
        path = url.split("/", 7)[-1]
        if "/" not in path and REPORT.fullmatch(path):
            links.setdefault("report", url)
        if TEST.fullmatch(path):
            links.setdefault("test", url)
    commands = [
        " ".join(pre.get_text(" ", strip=True).split())[:1200] for pre in article.select("pre")[:15]
    ]
    return analyze(lines, links, commands)


def analyze(lines, links, commands):
    """A comparison needs an observable outcome. A tool needs a real input or output."""
    text = "\n".join(lines)
    facts = {"links": links}
    comparison = [line for line in lines if COMPARE.search(line)]
    numbers = [
        line
        for line in lines
        if RESULT.search(line) and not line.startswith(("pip ", "uv ", "npm "))
    ]
    data = any(
        re.search(
            r"(?:reference runs?\b|reference results?\b|published results?\b|sample results?\b|原始结果)",
            line,
            re.I,
        )
        for line in lines
    )
    metrics = [name for name, regex in METRICS.items() if re.search(regex, text, re.I)]
    table = any(
        re.search(r"\b(?:baseline|standard|reference|native|default)\b.*\d", line, re.I)
        for line in numbers
    )
    if (
        comparison
        and metrics
        and (
            ("report" in links and (numbers or data))
            or (table and len(numbers) >= 2)
            or any(len(RESULT.findall(line)) >= 2 for line in comparison)
        )
    ):
        facts.update(
            metrics=metrics[:3],
            comparison=list(
                dict.fromkeys(
                    line[:420]
                    for line in comparison[:2]
                    + numbers[:2]
                    + [
                        line
                        for line in lines
                        if re.search(r"reference runs?\b|reference results?\b|原始结果", line, re.I)
                    ][:1]
                )
            ),
            reference_runs=data,
        )

    # An installer, a launch command or "try our demo" doesn't specify a useful project.
    def workflow(line):
        # Merely importing json, setting a variable or installing a package is not a tool.
        line = re.sub(r"(?i)\b(?:import\s+[\w.]+|export\s+\w+\s*=\s*\S+)", "", line)
        return ACTION.search(line) and FORMAT.search(line)

    calls = [line[:280] for line in lines if SAMPLE_CALL.search(line)]
    examples = [cmd[:280] for cmd in commands if workflow(cmd)]
    use_cases = [line[:220] for line in lines if workflow(line)]
    # Accept a documented input-to-output contract even without a separate example file.
    conversions = [
        line
        for line in use_cases
        if len({v.casefold() for v in FORMAT.findall(line)}) >= 2
        and re.search(
            r"\b(?:into|to|as|outputs?|writes?|returns?)\b|->|→|导出|转为|转换为|输出", line, re.I
        )
    ]
    has_interface = INTERFACE.search(text)
    if not HEAVY.search(text) and (
        (has_interface and (examples or conversions or ("example" in links and use_cases)))
        or (calls and (has_interface or FORMAT.search(text) or "load_dataset" in calls[0]))
    ):
        facts["workflow"] = list(
            dict.fromkeys(examples[:1] + conversions[:1] + calls[:1] + use_cases[:2])
        )
    if "/blob/" in links.get("test", ""):
        tradeoffs = [
            v[:260]
            for v in lines
            if re.search(
                r"\b(?:trade[- ]?off|instead of|unlike|independently|round[- ]?trip|at the cost of)\b|取舍|不同于",
                v,
                re.I,
            )
            and not re.search("warrant|licen[cs]e|disclaim", v, re.I)
        ]
        if tradeoffs:
            facts["design"] = tradeoffs[:3]
    return facts


def small_task(issue):
    if not issue or not issue.get("checked_via"):
        return False
    summary = " ".join(
        (issue.get("title", ""), issue.get("text", ""), " ".join(issue.get("labels", [])))
    )
    return bool(
        SMALL.search(summary)
        and not HEAVY.search(summary)
        and not re.search(
            r"\blicen[cs](?:e|ing)\b|verify evals on|papers with code|request.{0,22}weights|roadmap|epic\b|许可证|授权问题",
            summary,
            re.I,
        )
    )
