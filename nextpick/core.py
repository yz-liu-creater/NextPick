"""Transparent matching and a small, varied daily shortlist."""
import re
from datetime import date, timedelta


def terms(raw):
    if isinstance(raw, list):
        return [s.strip().lower() for s in raw if s.strip()]
    return [s.strip().lower() for s in re.split("[,，、;；]", raw) if s.strip()]


def matches(raw, text):
    def match(word):
        if word.isascii():
            return re.search(r"(?<![a-z0-9])" + re.escape(word) + r"(?![a-z0-9])", text)
        return word in text
    return [w for w in terms(raw) if match(w)]


def rank(items, p, history, today=None, limit=3, pool=False):
    today = today or date.today()
    from .feedback import features,extract,LABELS
    prefs=p.get("feedback",{})
    wanted=extract(" ".join(p.get("interests",[]))+" "+p.get("background",""))-extract(" ".join(p.get("avoid",[])))
    candidates = []
    for item in items:
        url, kind = item["url"], item["kind"]
        if url in prefs.get("hidden",[]):
            continue
        if history.get(url, "") >= str(today - timedelta(days=14)):
            continue
        if item.get("entry") and item["entry"]<str(today):
            continue
        if re.search(r"\bcourse\b|课程|教程",item["title"],re.I):
            continue
        deadline = item.get("deadline")
        if deadline and deadline <= max(str(today), p.get("available_after", "")):
            continue
        age = (today - date.fromisoformat(item["date"])).days
        if age < 0 or (not deadline and age > p.get("days", 30)):
            continue
        text = (item["title"] + " " + item.get("text", "")).lower()
        if matches(p.get("avoid", []), text) or features(item) & extract(" ".join(p.get("avoid",[]))):
            continue
        reasons, score = [], 0
        for name, weight in [("interests", 5), ("explore", 4), ("skills", 2)]:
            hits = matches(p.get(name, []), text)
            if hits:
                reasons.append(name + " · " + ", ".join(hits[:2]))
                score += weight
        topics=features(item)
        common=topics & wanted
        if common:
            score+=min(len(common)*3,7)
            reasons.append("匹配 · "+"、".join(LABELS[k] for k in sorted(common)))
        adjust=sum(prefs.get("weights",{}).get(k,0) for k in topics)
        if adjust:
            reasons.append("反馈 "+format(adjust,"+d"))
            score+=adjust
        if score<=0 or (not common and not matches(p.get("interests",[])+p.get("explore",[]),text) and adjust<=0):
            continue
        if kind == "peer" and not reasons:
            continue
        if kind == "peer":
            reasons.append("following · public update")
            score += 3
        if not reasons or (len(reasons)==1 and reasons[0].startswith("skills")):
            continue
        goal = p.get("goal", "tool")
        if kind == {"contribute":"issue", "write":"peer", "tool":"repo",
                    "compete":"contest"}.get(goal):
            reasons.append("goal · " + goal)
            score += 3
        if item.get("source") in ("GitHub 周榜","HF Spaces 热榜"):
            score+=2
        if item.get("stars",0) >= 100:
            score += 2
            reasons.append(str(item["stars"])+" stars")
        family = kind if kind in ("company","contest") else "repo"
        score += 2 if age <= 3 else int(age <= 10)
        niche=kind=="peer" or item.get("niche",False)
        if niche:
            if not common and adjust<=0:
                continue
            score-=4
        if item.get("source")=="Kaggle":
            score+=3
        if score>0:
            candidates.append(dict(item, niche=niche, family=family, why=" / ".join(reasons), score=score))
    out = []
    ordered=sorted(candidates,key=lambda x:(x["score"],x["date"]),reverse=True)
    from .evidence import topic
    used=set()
    first,rest=[],[]
    for x in ordered:
        key=topic(x)
        (rest if key in used else first).append(x)
        used.add(key)
    for x in first+rest:
        if pool:
            if sum(y["family"]==x["family"] for y in out)<5 and not any(y["url"]==x["url"] for y in out):
                out.append(dict(x))
            continue
        if x["niche"] and any(y["niche"] for y in out):
            continue
        if any(y["family"] == x["family"] or y["url"] == x["url"] for y in out):
            continue
        out.append(dict(x))
        if len(out) == limit:
            break
    return out if pool else complete(out,first+rest,limit)


def complete(picks,pool,limit=3):
    """Prefer one per category. Backfill only from unseen, eligible items."""
    from .evidence import topic
    out=list(picks)
    for varied in (True,False):
        for x in pool:
            if len(out)>=limit:
                return out
            if x["kind"]=="contest" and not x.get("evidence"):
                continue
            if any(y["url"]==x["url"] or (x.get("niche") and y.get("niche")) or
                   (varied and topic(x)==topic(y)) for y in out):
                continue
            out.append(dict(x))
    return out


def step(kind, hours):
    small = {
        "repo":"Try one example on your own input",
        "issue":"Check ownership and reproduce the issue locally",
        "company":"Check the official example against your workflow",

        "peer":"Read the change and note one reusable idea",
        "contest":"Verify eligibility and entry cutoff, then inspect the metric",
    }
    extra = {"repo":"package a reusable command", "issue":"write a regression test",
             "company":"measure one practical improvement",
             "peer":"prototype a related workflow", "contest":"build a validation baseline"}
    return small[kind] + (". " if hours < 3 else ", then " + extra[kind] + ". ")
