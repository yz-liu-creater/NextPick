"""Derive one compact view from a local profile and its current preferences."""
import re
from .feedback import TOPICS, LABELS, extract

NAMES={"python":"Python","c++":"C++","sql":"SQL","llm":"大模型","ocr":"OCR",
       "ai":"AI","finance":"金融","financial":"金融","speech":"语音","open source":"开源",
       "data engineering":"数据工程","agent":"智能体","agentic":"智能体","simulator":"模拟器",
       "sandbox":"沙盒","codex":"Codex","mcp":"MCP","rag":"RAG","github":"GitHub",
       "kaggle":"Kaggle","react":"React","vue":"Vue","rust":"Rust","javascript":"JavaScript",
       "java":"Java","golang":"Go","typescript":"TypeScript","svg":"SVG","nlp":"自然语言处理"}
ALIASES={k:LABELS[t] for t,words in TOPICS.items() for k in words if k.isascii()}
ALIASES.update(NAMES)
PREFIX=re.compile(r"^(?:我(?:是|的)?|希望|想要|想看|想做|想学|想|多看看|看看|多看|想找|希望能|能得到|能看到|最好是能在|最好是|研究|找|有趣的|更|主要|平时|比较|对|喜欢|关注|感兴趣的|擅长|熟悉|掌握|会用|会|学习|探索|尝试|了解|接触|多推|多来点|少推|推荐|一些|一点|用|做|看|不想要|不想看|不要|不看|排除|避免|不喜欢|别推|不要再|只看|偏好|方向是|[:： ])+")
CUES={"排除":r"不要|不看|不想|不喜欢|排除|避免|别推|不感兴趣",
      "探索":r"想学|想试|探索|尝试|好奇|想了解|想接触|希望学习",
      "技能":r"擅长|熟悉|掌握|会用|^(?:我)?会|技能|技术栈|精通|基础是",
      "关注":r"关注|喜欢|想做|想看|感兴趣|希望|偏好|多推|推荐|主要|想找|更想"}


def split(text):
    """Retain short domain phrases, excluding fillers and generated search synonyms."""
    out={k:[] for k in CUES}
    group="关注"
    for part in re.split(r"[，,；;。\n！!、]|(?=但不|不想看|不要|不看|想学|想尝试|想做|想看)",text):
        part=part.strip().lstrip("但")
        if re.fullmatch(r"(?:我(?:是|在读)?)?.{0,16}(?:学生|博士生|本科生|研究生|工程师|专业|大[一二三四])",part):
            continue
        if not part:
            continue
        group=next((k for k,v in CUES.items() if re.search(v,part)),group)
        part=re.split(r"充实(?:我的|个人)?主页|丰富(?:我的|个人)?主页|用于求职|写进简历|放到主页",part)[0]
        part=re.sub(r"^(技能|技术栈|基础是|精通|感兴趣|想找|好奇|想试试|想尝试)[：: ]*","",part)
        part=re.sub(r"(感兴趣|相关的项目|方面的内容|相关的内容|相关内容|方向的项目|项目推荐|为主|就行|的)$","",part)
        for raw in re.split(r"以及|还有|和|与|及|/|\s+and\s+",part):
            word=PREFIX.sub("",raw.strip()).strip()
            word=re.sub(r"做点|做个|做一些"," ",word)
            word=re.sub(r"^(?:能|可以)?在?([一二三四五六七八九0-9]+[天周月])内完成$",r"\1内可完成",word)
            if not word or word in ("项目","内容","方向","东西","工具类","学习","可以","同时"):
                continue
            if word in ("准备实习","找实习","找工作","找实习项目","实习","求职","个人主页","主页"):
                continue
            if len(word)>15 and word.lower() not in NAMES:
                tags=extract(word)
                if tags:
                    out[group].extend(LABELS[t] for t in TOPICS if t in tags)
                    continue
            out[group].append(ALIASES.get(word.lower(),word[:24]))
    return out


def terms(values):
    return [NAMES.get(x.lower(),x) for x in values if x]


def tags_of(word):
    return extract(word)|{t for t,label in LABELS.items() if label==word}


def rows(p,feedback=None):
    f=feedback if feedback is not None else p.get("feedback",{})
    fields=split(p.get("background",""))
    def add(field,values):
        for v in terms(values):
            if not any(v.casefold()==x.casefold() for x in fields[field]):
                fields[field].append(v)
    for k,name in (("skills","技能"),("explore","探索"),("avoid","排除")):
        if k!="avoid" or not fields[name]:
            add(name,p.get(k,[]))
    if not any(fields.values()) and not p.get("background"):
        add("关注",p.get("interests",[]))
    elif p.get("goal"):
        known=set().union(*(tags_of(v) for v in fields["关注"]))
        add("关注",[v for v in p.get("interests",[]) if (v.lower() in NAMES and
            (not tags_of(v)&known or v.lower() in ("rag","mcp","codex","kaggle")))])
    if p.get("background") and not p.get("goal"):
        for tech in re.findall(r"(?i)\b(?:python|typescript|javascript|react|vue|rust|java|sql|go|figma)\b",p["background"]):
            if re.search(r"(?:擅长|熟悉|会用|掌握|我会|精通)\s*"+re.escape(tech),p["background"],re.I):
                add("技能",[tech])
    for name,values in f.get("fields",{}).items():
        if name in fields:
            add(name,values)
    weights=f.get("weights",{})
    optional=set()
    for note in f.get("notes",[]):
        if "不必每期" in note:
            optional.update(tags_of(note.split("可以推荐")[0]))
        else:
            details=split(note)
            for name,values in details.items():
                add(name,values)
    focus=list(dict.fromkeys(fields["关注"]))
    for t in TOPICS:
        if (t in optional or weights.get(t,0)!=0) and not any(t in tags_of(v) for v in focus):
            focus.append(LABELS[t])
    avoid=fields["排除"]
    active={t for t,w in weights.items() if w>0}
    avoid=[v for v in avoid if not tags_of(v)&active]
    blocked=set().union(*(tags_of(v) for v in avoid))
    labels=[]
    for v in focus:
        tags=tags_of(v)
        if (tags & (blocked-active)) or v in avoid:
            continue
        score=sum(weights.get(t,0) for t in tags)
        mark="按需" if tags & optional else "优先" if score>0 else "少推" if score<0 else ""
        labels.append((score,v+("（"+mark+"）" if mark else "")))
    fields["关注"]=[name for _,name in sorted(labels,key=lambda x:-max(0,x[0]))]
    fields["排除"]=avoid
    goal=p.get("background","")
    result={}
    if "主页" in goal:
        result["目标"]="积累个人主页作品"
    elif "实习" in goal or "求职" in goal or "简历" in goal:
        result["目标"]="准备实习作品" if "实习" in goal else "积累求职作品"
    if not fields["关注"] and not any(fields.values()) and not result:
        fields["关注"]=[goal[:24]] if goal else []
    for k in ("关注","技能","探索","排除"):
        values=list(dict.fromkeys(fields[k]))
        if k=="探索":
            values=[v for v in values if v not in avoid and v not in fields["技能"]]
        if values:
            shown=values[:8]
            for v in values[8:]:
                if "（" in v:
                    i=next((j for j in reversed(range(len(shown))) if "（" not in shown[j]),None)
                    if i is not None:
                        shown[i]=v
            result[k]="、".join(shown)
    return result


def summary(p,feedback=None):
    data=rows(p,feedback)
    return "\n".join(k+"　"+v for k,v in data.items())


def update_weight(state,topic,delta):
    weights=state.setdefault("weights",{})
    old=weights.get(topic,0)
    weights[topic]=max(-6,min(6,(old if old*delta>0 else 0)+delta))
    if delta>0 and state.get("fields",{}).get("排除"):
        state["fields"]["排除"]=[v for v in state["fields"]["排除"] if topic not in tags_of(v)]
    if state.get("notes"):
        state["notes"]=[n for n in state["notes"] if not (topic in tags_of(n.split("可以推荐")[0]))]

def update_fields(text,state):
    """Recognize explicit changes outside the built-in topic vocabulary."""
    if not re.search(r"擅长|我会|掌握|熟悉|想探索|想学|想试试|想尝试|想了解|探索一下|多推|多来点|不看|排除|不要再推",text):
        return False
    if re.search(r"第[一二三123]|这[个类条]|[看做]过|太重|太难|少推|少来",text):
        return False
    parsed=split(text)
    if not any(parsed.values()):
        return False
    if not any(parsed[k] for k in ("技能","探索","排除")) and extract(text):
        return False
    fields=state.setdefault("fields",{})
    for field,values in parsed.items():
        for v in values:
            if len(v)>20 or "@" in v or "://" in v:
                continue
            for key in list(fields):
                if key!="技能" and field!="技能":
                    fields[key]=[x for x in fields[key] if x.casefold()!=v.casefold()]
            fields[field]=list(dict.fromkeys([v]+fields.get(field,[])))[:8]
            if field in ("关注","排除"):
                for t in tags_of(v):
                    update_weight(state,t,2 if field=="关注" else -2)
    return True


def effective(p,state):
    f=state.get("feedback",{})
    active={t for t,w in f.get("weights",{}).items() if w>0}
    fields=f.get("fields",{})
    additions=fields.get("关注",[])+fields.get("探索",[])
    avoid=[v for v in p.get("avoid",[]) if not tags_of(v)&active and v not in additions]
    return dict(p,feedback=f,avoid=avoid+fields.get("排除",[]),
                interests=p.get("interests",[])+fields.get("关注",[]),
                explore=p.get("explore",[])+fields.get("探索",[]),
                skills=p.get("skills",[])+fields.get("技能",[]))
