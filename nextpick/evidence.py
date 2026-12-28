"""Fetch only public evidence on known hosts. Never let remote text set links."""
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit
import re
import requests
from bs4 import BeautifulSoup


def read(url):
    with requests.get(url,timeout=(8,12),stream=True,allow_redirects=False) as r:
        if r.status_code!=200:
            return None
        buf=bytearray()
        for chunk in r.iter_content(32768):
            buf.extend(chunk)
            if len(buf)>2500000:
                break
    return BeautifulSoup(bytes(buf),"html.parser",from_encoding="utf-8")


def excerpt(root):
    if not root:
        return ""
    lines=[" ".join(node.stripped_strings) for node in root.select("p,li,h2,h3,pre")]
    lines=list(dict.fromkeys(l[:370] for l in lines if len(l)>22))
    chosen=lines[:3]+[l for l in lines[3:] if re.search(
        r"example|install|quick start|dataset|benchmark|require|eligib|entrant|submission|演示|使用|示例|依赖|安装",l,re.I)]
    return "\n".join(dict.fromkeys(chosen+lines))[:1550]


def enrich(item):
    x=dict(item)
    u=urlsplit(x["url"])
    try:
        if u.hostname=="github.com":
            parts=u.path.strip("/").split("/")
            if len(parts)<2 or not all(re.fullmatch(r"[\w.-]+",v) and v not in (".","..") for v in parts[:2]):
                return x
            link="https://github.com/"+"/".join(parts[:2])
            page=read(link)
            if page:
                text=excerpt(page.select_one("article"))
                if text:
                    x.update(evidence=text,reference=link+"#readme")
        elif x.get("kind")=="contest":
            if u.hostname and re.fullmatch(r"[a-z0-9-]+\.devpost\.com",u.hostname):
                link="https://"+u.hostname+"/rules"
            elif u.hostname in ("www.kaggle.com","kaggle.com") and re.fullmatch(r"/(competitions|c)/[\w-]+/?",u.path):
                link="https://www.kaggle.com"+u.path.rstrip("/")+"/rules"
                x["rules"]=link
                from .sources import kaggle_sdk
                import subprocess
                try:
                    docs=kaggle_sdk(u.path.rstrip("/").split("/")[-1])
                    if docs.get("rules_read"):
                        x.update(docs)
                        return x
                except (subprocess.SubprocessError,ValueError,OSError):
                    pass
            else:
                return x
            x["rules"]=link
            page=read(link)
            if page:
                text=rule_text(page)
                if text:
                    x["evidence"]=text
    except (requests.RequestException,ValueError):
        pass
    return x


def rule_text(page):
    if page.title and re.search("just a moment|captcha|access denied|sign in",page.title.get_text(),re.I):
        return ""
    chunks=[" ".join(n.stripped_strings) for n in page.select("p,li,h3,h4,h5")]
    hits=[]
    for pattern in ("what to (build|create)|must (create|build)|project requirements|evaluation metric",
                    "submission period|entry deadline|submission deadline",
                    "eligible individuals|age of majority|residents of|team size",
                    "publicly accessible|must submit|demo video|external data|submission requirements"):
        for i,line in enumerate(chunks):
            if re.search(pattern,line,re.I):
                hits.append((line+" "+(chunks[i+1] if len(line)<50 and i+1<len(chunks) else ""))[:380])
                break
    return "\n".join(dict.fromkeys(hits)) if len(set(hits))>=2 else ""


def prepare(items,notes=None):
    with ThreadPoolExecutor(6) as workers:
        result=list(workers.map(enrich,items))
    for x in result:
        note=(notes or {}).get(x["url"],{})
        if (note and x.get("deadline")==note.get("deadline") and x.get("rules")==note.get("rules")
                and not x.get("evidence")):
            for k in ("organizer","deadline_full","eligibility","evidence","verified_on"):
                if note.get(k):
                    x[k]=note[k]
    return result


def topic(x):
    t=(x["title"]+" "+x.get("text","")).lower()
    for k,words in [("金融数据","trading financial quant finance"),("图像与设计","svg tracker image video"),
                    ("语音","voice speech"),("系统","kernel gpu"),("智能体","agent codex mcp")]:
        if any(w in t for w in words.split()):
            return k
    return x["title"]
