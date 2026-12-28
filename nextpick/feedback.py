"""Small, auditable preference updates. No network and no arbitrary commands."""
import re
from .core import matches

TOPICS={
    "contest":["比赛","竞赛","小赛","赛题","kaggle","devpost","challenge"],
    "repo":["仓库","开源库","工具","公开库","开源项目","github"],
    "company":["大厂","大公司","厂商"],
    "finance":["金融","财报","量化","finance","financial","stock","edgar","quant"],
    "agent":["agent","智能体","codex","coding","mcp","agentic"],
    "data":["数据","分析","data","tabular","sql","表格"],
    "vision":["视觉","图像","图片","视频","vision","image","video"],
    "nlp":["文本","大模型","llm","nlp","语言模型","language model"],
    "small":["小赛","小比赛","轻量","简单","周末","一天","小项目","低算力","playground"],
    "engineering":["工程","开发","deploy","cli","运维","debug","infra","日志"],
    "design":["设计","design","svg","排版","字体","typography"],
    "frontend":["前端","网页","react","vue","frontend","javascript","typescript"],
    "robotics":["机器人","robotics","robot","ros2"],
    "audio":["音频","语音","audio","voice","speech"],
    "search":["检索","搜索","rag","retrieval","search"],
}
LABELS=dict(zip(TOPICS,["比赛","公开库","大厂","金融","智能体","数据","视觉","大模型","轻量","工程","设计","前端","机器人","音频","检索"]))


def extract(text):
    return {k for k,words in TOPICS.items() if matches(words,text.lower())}


def features(item):
    text=item["title"]+" "+item.get("text","")+" "+item.get("source","")
    tags=extract(text)-{"repo","contest","company"}
    tags.add(item["kind"] if item["kind"] in ("company","contest") else "repo")
    return tags


def respond(message, state, cards):
    text=message.strip().lower()[:600].replace("不喜欢","没兴趣")
    if re.search(r"不用|不必|无需|没必要|不需要",text) and re.search(r"必须|固定|安排|占一条",text) and not re.search("没兴趣|不想|别推|少推",text):
        tags=extract(text)-{"repo","company","contest"}
        if len(tags)==1:
            topic=next(iter(tags))
            note=LABELS[topic]+"可以推荐，按相关性选择，不必每期固定安排。"
            state.get("weights",{}).pop(topic,None)
            notes=state.setdefault("notes",[])
            if note not in notes:
                state["notes"]=(notes+[note])[-6:]
            return note
    if text in ("重置偏好","重置反馈"):
        state.clear()
        return "已清除反馈，恢复初始需求。"
    weights=state.setdefault("weights",{})
    hidden=state.setdefault("hidden",[])
    if text in ("我的偏好","偏好"):
        return "当前调整："+("，".join(f"{LABELS[k]} {v:+}" for k,v in weights.items() if v) or "暂无")
    from .preferences import update_fields, update_weight
    if update_fields(message.strip()[:600],state):
        return "偏好已更新。"
    changes={}
    target=None
    seen=False
    for part in re.split(r"[，。！？；,;!\n]|但是|不过|改成|(?=多来|少来|多推|少推|更想|别再|不要|别推)",text):
        if not part.strip():
            continue
        m=re.search(r"(?:第|^|#)\s*([一二三四五六七八九1-9])(?:条|个|项)?",part)
        if m:
            key=m[1]
            idx=int(key)-1 if key.isdigit() else "一二三四五六七八九".index(key)
            target=cards[idx] if idx<len(cards) else None
            if target is None:
                return "没找到这一条，请按最近一份消息的序号回复。"
        if target is None and cards and re.search("这个|这条|它|这类|喜欢|看过|不感兴趣|太重|没兴趣|做过",part):
            target=cards[0]
        tags=extract(part)
        if "看过" in part or "做过" in part:
            if target and target["url"] not in hidden:
                hidden.append(target["url"])
            seen=True
            continue
        negative=bool(re.search("少推|少来|没兴趣|不感兴趣|不要|不喜欢|别|太多|不想|减少|太重|太难|太复杂|没用|不适合",part))
        positive=bool(re.search("喜欢|想做|不错|有用|多推|多来|多点|多推点|想看|想要|更想|多一些|多些|有意思|推荐|可以|挺好|适合",part))
        if re.search("太重|太难|太复杂",part):
            changes["small"]=2
            tags=set()
        if not (negative or positive):
            continue
        if not tags and target:
            tags=features(target)
        if target and negative and target["url"] not in hidden:
            hidden.append(target["url"])
        if "小赛" in part or "小比赛" in part:
            tags.update({"small","contest"})
        for tag in tags:
            if tag=="small" and changes.get(tag)==2 and negative:
                continue
            changes[tag]=-2 if negative else 2
    if not changes and not seen:
        return "这句我还没读懂，暂不调整。可以说「第二条太重了，多来点金融数据小赛」。"
    for tag,delta in changes.items():
        update_weight(state,tag,delta)
    return ("已略过看过的内容。" if seen else "")+"下轮调整："+("，".join(
        LABELS[k]+(" ↑" if changes[k]>0 else " ↓") for k in sorted(changes)) or "其他偏好保持不变")
