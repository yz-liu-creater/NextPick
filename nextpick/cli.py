"""Local profile, fetch, shortlist and save a daily Markdown file."""

import argparse
from datetime import date
import json
from pathlib import Path
import sys

from . import balance
from .core import terms
from .discovery import discover
from .recommend import shortlist


def save(path, data):
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf8")


def setup(path):
    if path.exists():
        raise SystemExit("已有配置，请换一个 --profile 路径或直接编辑")
    p = {"background": input("想用什么作品充实主页？ ")}
    for key, label in [
        ("interests", "优先方向（请填 GitHub 常见关键词）"),
        ("skills", "已有技能"),
        ("explore", "好奇的领域"),
        ("avoid", "排除词"),
        ("peers", "想关注的 GitHub 用户"),
    ]:
        p[key] = terms(input(label + "，用逗号隔开："))
    p["goal"] = "portfolio"
    p["hours"] = int(input("单次投入小时数 [3]：") or "3")
    p["queries"] = terms(input("公开搜索词（仅此字段传给 GitHub 搜索，逗号分隔）："))
    p["feeds"] = {}
    for kind in ["repo"]:
        p["feeds"][kind] = [
            v.strip()
            for v in input(kind + " RSS/Atom URLs（逗号分隔，可留空）：").split(",")
            if v.strip()
        ]
    if not any(p["feeds"].values()) and not p["peers"] and not p["queries"]:
        p["queries"] = ["language:Python"]
    p["at"] = "08:00"
    p["kaggle"] = input("已登录 Kaggle CLI？[y/N] ").lower() == "y"
    save(path, p)


def collect(p, csv=None, root=None):
    """Compatibility for local scripts expecting a flat list."""
    return discover(p, csv, root).items


def _markdown(picks, today):
    from .inbox import card

    lines = ["# NextPick · " + today, ""]
    for i, pick in enumerate(picks):
        x = card(pick, i)
        lines.extend(
            [
                "## " + x["title"],
                "",
                " · ".join(f"[{label}](<{url}>)" for label, url in x["links"]),
                "",
            ]
        )
        lines.extend("- " + f for f in x["facts"])
        for text in (
            x["intro"],
            *x.get("overview", []),
            x["task"],
            x["timely"],
            x["why"],
        ):
            if text:
                lines.extend(["", text])
        lines.append("")
    return "\n".join(lines)


def _check():
    result = discover({"queries": ["language:Python"]}, public=True, refresh=True)
    for row in result.checks:
        print(f"{row['name']}\t{row['status']}")
    print(f"共 {len(result.items)} 条候选，比赛还需核对截止时间和规则。")
    if result.unavailable:
        raise SystemExit(1)


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf8")
    ap = argparse.ArgumentParser(description="从公开仓库和比赛中选几条适合你的题目。")
    ap.add_argument(
        "--profile", type=Path, default=Path.home() / ".nextpick" / "profile.json", help="偏好文件"
    )
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--init", action="store_true", help="创建个人偏好")
    mode.add_argument("--preview", action="store_true", help="只预览，不记入历史")
    mode.add_argument(
        "--check-sources", action="store_true", help="只检查公开数据源，不读取个人配置和登录态"
    )
    ap.add_argument("--csv", help="补充赛事 CSV")
    ap.add_argument("--refresh", action="store_true", help="重新读取列表，失败时仍可使用近期缓存")
    ap.add_argument("--model", action="store_true", help="允许使用已配置的模型整理候选")
    args = ap.parse_args()
    if args.check_sources:
        return _check()
    path = args.profile
    if args.init:
        return setup(path)
    if not path.exists():
        raise SystemExit("还没有偏好文件，请先运行 nextpick --init。")
    p = json.loads(path.read_text(encoding="utf-8-sig"))
    folder = path.parent / "daily" / path.stem
    log = folder / "history.json"
    history = json.loads(log.read_text(encoding="utf8")) if log.exists() else {}
    day = date.today()
    today = str(day)
    report = folder / (today + ".md")
    if report.exists() and not args.preview:
        print(report.read_text(encoding="utf8"))
        return
    result = discover(p, args.csv or p.get("csv"), folder, refresh=args.refresh)
    if result.unavailable:
        raise SystemExit("数据源暂不可用。可以运行 nextpick --check-sources 查看公开来源。")
    stats = folder / "family-counts.json"
    state = json.loads(stats.read_text(encoding="utf8")) if stats.exists() else {}
    selection = shortlist(
        result.items,
        p,
        history,
        day,
        root=folder,
        profile_path=path,
        use_model=args.model,
        counts=balance.totals(state, day),
    )
    if not selection.picks:
        print(
            "暂无通过筛选的新内容。"
            if not selection.read_errors
            else "暂时没有新匹配，部分详情未能读取。"
        )
        return
    output = _markdown(selection.picks, today)
    print(output)
    if not args.preview:
        history.update({x["url"]: today for x in selection.picks})
        save(log, history)
        report.write_text(output, encoding="utf8")
        balance.record(state, day, selection.picks)
        save(stats, state)


if __name__ == "__main__":
    main()
