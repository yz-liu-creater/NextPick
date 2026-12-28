"""Local profile, fetch, shortlist and save a daily Markdown file."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import date
import json
from pathlib import Path
import sys

from .core import rank, step, terms
from .sources import contests, feed, github, company, devpost, trending, spaces, kaggle


def save(path, data):
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf8")


def setup(path):
    if path.exists():
        raise SystemExit("已有配置，请换一个 --profile 路径或直接编辑")
    p = {"background":input("想用什么作品充实主页？ ")}
    for key, label in [("interests","优先方向（请填 GitHub 常见关键词）"),("skills","已有技能"),
                       ("explore","好奇的领域"),("avoid","排除词"),("peers","想关注的 GitHub 用户")]:
        p[key] = terms(input(label+"，用逗号隔开："))
    p["goal"] = input("目标 tool / contribute / write / compete：").strip() or "tool"
    p["hours"] = int(input("单次投入小时数 [3]：") or "3")
    p["queries"] = terms(input("公开搜索词（仅此字段传给 GitHub 搜索，逗号分隔）："))
    p["feeds"] = {}
    for kind in ["repo"]:
        p["feeds"][kind] = [v.strip() for v in input(kind+" RSS/Atom URLs（逗号分隔，可留空）：").split(",") if v.strip()]
    if not any(p["feeds"].values()) and not p["peers"] and not p["queries"]:
        p["queries"] = ["language:Python"]
    p["at"]="08:00"
    p["kaggle"]=input("已登录 Kaggle CLI？[y/N] ").lower()=="y"
    save(path,p)


def collect(p,csv,root=None):
    from .models import scope
    owner = scope.get() is None
    jobs = [(feed,(url,k)) for k,urls in p.get("feeds",{}).items() for url in urls
            if k in ("repo",)]
    jobs.extend((company,(org,p.get("days",30))) for org in p.get("companies",["bytedance","QwenLM","openai","facebookresearch"]))
    jobs.extend((feed,(f"https://github.com/{name}.atom","peer")) for name in p.get("peers",[]))
    jobs.extend((github,(q,k,p.get("days",30),owner)) for q in p.get("queries",[]) for k in ("issue","repo"))
    from .catalog import connected, PROVIDERS
    jobs.extend((connected,(name,)) for name in PROVIDERS if name not in ("Kaggle","WorldQuant BRAIN"))
    jobs.append((connected,("WorldQuant BRAIN",root)))
    from .login import cli_path
    if owner and p.get("kaggle",True) and cli_path():
        jobs.append((connected,("Kaggle",)))
    if csv:
        jobs.append((contests,(csv,)))

    def read(job):
        fn,args=job
        try:
            return list(fn(*args))
        except Exception as err:
            print(f"Skipped {fn.__name__}: {type(err).__name__}",file=sys.stderr)
            return []
    with ThreadPoolExecutor(6) as pool:
        return [item for batch in pool.map(read,jobs) for item in batch]


def main():
    sys.stdout.reconfigure(encoding="utf8")
    ap=argparse.ArgumentParser()
    ap.add_argument("--profile",type=Path,default=Path.home()/".nextpick"/"profile.json")
    ap.add_argument("--init",action="store_true")
    ap.add_argument("--preview",action="store_true")
    ap.add_argument("--csv")
    args=ap.parse_args()
    path=args.profile
    if args.init:
        return setup(path)
    if not path.exists():
        raise SystemExit("Run with --init first")
    p=json.loads(path.read_text(encoding="utf-8-sig"))
    folder=path.parent/"daily"/path.stem
    log=folder/"history.json"
    history=json.loads(log.read_text(encoding="utf8")) if log.exists() else {}
    today=str(date.today())
    report=folder/(today+".md")
    if report.exists() and not args.preview:
        print(report.read_text(encoding="utf8"))
        return
    items=collect(p,args.csv)
    picks=rank(items,p,history)
    lines=["# NextPick · "+today, ""]
    for x in picks:
        due=" · 截止 "+x["deadline"] if x.get("deadline") else ""
        title=x["title"].replace("[","(").replace("]",")")
        lines.extend([f"## {x['kind']} · {title}{due}", "", "<"+x["url"]+">", "",
                      x["why"], "",step(x["kind"],p.get("hours",3)),""])
        history[x["url"]]=today
    if args.preview:
        save(path.with_suffix(".candidates.local.json"), picks)
    if not picks:
        lines.append("暂时没有匹配的新内容。" if items else "没有可用数据，请检查来源和网络。")
    output="\n".join(lines)
    print(output)
    if not args.preview and picks:
        save(log,history)
        report.write_text(output,encoding="utf8")


if __name__=="__main__":
    main()
