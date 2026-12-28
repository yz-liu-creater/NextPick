"""Public catalogues and optional signed-in connectors."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,date,timezone
from functools import partial
import json,re,time
from urllib.parse import urljoin
import requests
from bs4 import BeautifulSoup
from . import sources
from .login import SITES


def html(url):
    r=requests.get(url,timeout=10)
    r.raise_for_status()
    return BeautifulSoup(r.content,'html.parser',from_encoding='utf8')


def contest(name,title,url,deadline,text,**data):
    return dict(title=title,kind="contest",source=name,url=url,deadline=deadline,
                text=text[:600],date=str(date.today()),**data)


def driven():
    url="https://www.drivendata.org/competitions/"
    for card in html(url).select(".active-comp"):
        a=card.select_one("h3 a,h2 a")
        info=" ".join(card.stripped_strings)
        found=re.search(r"Until ([A-Za-z]{3}) (\d{1,2}), (\d{4})",info)
        if not (a and a.get("href") and found):
            continue
        month="Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split().index(found[1])+1
        end=str(date(int(found[3]),month,int(found[2])))
        yield contest("DrivenData",a.get_text(strip=True),urljoin(url,a["href"]),end,info)


from .competitions import crowd,worldquant,NAME


DATAWHALE_PAGE="https://github.com/orgs/datawhalechina/repositories?type=all&sort=updated"


def _dw_rows(records,channel):
    if not isinstance(records,list):
        raise ValueError("Invalid repository listing")
    for x in records:
        if not isinstance(x,dict):
            continue
        name=x.get("name","")
        if not isinstance(name,str) or not re.fullmatch(r"[a-zA-Z0-9_.-]+",name) or name in (".",".."):
            continue
        if x.get("fork") or x.get("archived") or x.get("isFork") or x.get("isArchived") or x.get("private"):
            continue
        if x.get("type","Public").lower()!="public":
            continue
        updated=x.get("lastUpdated") or {}
        if not isinstance(updated,dict) or updated.get("hasBeenPushedTo") is False:
            continue
        stamp=x.get("pushed_at") or updated.get("timestamp")
        try:
            day=str(date.fromisoformat(stamp[:10]))
        except (TypeError,ValueError):
            continue
        title="datawhalechina/"+name
        yield dict(source="Datawhale",title=title,date=day,kind="repo",
                   url="https://github.com/"+title,text=x.get("description") or name,channel=channel)


class DatawhaleError(Exception):
    pass


def datawhale():
    reason="GitHub API 暂不可用"
    try:
        r=requests.get("https://api.github.com/orgs/datawhalechina/repos?sort=pushed&per_page=30",timeout=(4,7))
        if r.status_code==429 or (r.status_code==403 and r.headers.get("X-RateLimit-Remaining")=="0"):
            reason="GitHub API 限流"
        r.raise_for_status()
        rows=list(_dw_rows(r.json(),"GitHub API"))
        if rows:
            yield from rows
            return
    except (requests.RequestException,ValueError):
        pass
    try:
        page=html(DATAWHALE_PAGE)
        tag=page.select_one('script[data-target="react-app.embeddedData"]')
        if tag:
            records=json.loads(tag.get_text())["payload"]["orgReposPageRoute"]["repositories"]
            rows=list(_dw_rows(records,reason+"，已切换到公开网页"))
            if rows:
                yield from rows
                return
    except (requests.RequestException,ValueError,KeyError,TypeError):
        pass
    raise DatawhaleError(reason+"，备用网页也未能读取")


def codabench():
    url='https://www.codabench.org/api/competitions/'
    r=requests.get(url,params={"page_size":20},timeout=10)
    r.raise_for_status()
    def details(x):
        try:
            d=requests.get(url+str(int(x['id']))+'/',timeout=7).json()
            now=datetime.now(timezone.utc)
            ends=[p['end'] for p in d["phases"] if p.get('start') and p.get('end') and
                  datetime.fromisoformat(p['start'].replace('Z','+00:00'))<=now<datetime.fromisoformat(p['end'].replace('Z','+00:00'))]
            if not d.get('published') or not ends:return
            desc=BeautifulSoup(d.get("description") or "","html.parser").get_text(" ",strip=True)
            terms=BeautifulSoup(d.get('terms') or "","html.parser").get_text(' ',strip=True)
            page="https://www.codabench.org/competitions/"+str(x['id'])+"/"
            return contest("Codabench",x["title"],page,min(ends)[:10],desc,organizer=x.get("owner_display_name"),
                           evidence=(desc[:700]+" "+terms[:700]) if terms else "",phase=True)
        except (KeyError,ValueError,TypeError,requests.RequestException):
            return
    with ThreadPoolExecutor(3) as workers:
        for item in workers.map(details,r.json()["results"][:6]):
            if item:yield item


def numerai():
    r=requests.post("https://api-tournament.numer.ai/",json={"query":"{ rounds(limit: 1) { number openTime closeTime } }"},timeout=10)
    r.raise_for_status()
    for x in r.json()["data"]["rounds"]:
        if datetime.now(timezone.utc)<datetime.fromisoformat(x["closeTime"].replace("Z","+00:00")):
            yield contest("Numerai","Numerai · 第 "+str(x['number'])+" 轮","https://numer.ai/tournament",
                          x["closeTime"][:10],"quant finance data prediction 金融预测",deadline_full=x["closeTime"],phase=True)


def tianchi():
    # The public event list is rendered client-side. No personal cookies are used.
    from playwright.sync_api import sync_playwright
    import sys
    with sync_playwright() as pw:
        browser=pw.chromium.launch(headless=True,channel="msedge" if sys.platform=="win32" else None)
        try:
            page=browser.new_page()
            page.goto("https://tianchi.aliyun.com/competition",wait_until="domcontentloaded",timeout=25000)
            page.wait_for_function("""()=>Array.from(document.querySelectorAll("a[href*='/entrance/']")).some(a=>a.innerText.includes("比赛时间"))""",timeout=15000)
            rows=page.locator("a[href*='/entrance/']").evaluate_all("xs=>xs.map(a=>[a.href,a.innerText])")
        finally:
            browser.close()
    for url,body in rows:
        if not re.fullmatch(r"https://tianchi.aliyun.com/competition/entrance/[0-9]+",url):
            continue
        m=re.search(r"比赛时间[：:]\s*[0-9.]+\s*~\s*(\d{4}\.\d{2}\.\d{2})",body)
        if not m or "立即报名" not in body:
            continue
        lines=[s.strip() for s in body.splitlines() if s.strip()]
        title=re.sub(r"^(AI大模型赛|数据算法赛|工程开发赛|日常学习赛)","",lines[0])
        yield contest("天池",title,url,m[1].replace(".","-"),lines[1],evidence=lines[1],
                      eligibility="官网显示可报名，具体条件与报名截止请查看赛题页。",phase=True)


PROVIDERS={"Kaggle":sources.kaggle,"GitHub":sources.trending,"Hugging Face":sources.spaces,
           "Devpost":sources.devpost,"阿里云天池":tianchi,"Datawhale":datawhale,
           "DrivenData":driven,"AIcrowd":crowd,"Codabench":codabench,"Numerai":numerai,"WorldQuant BRAIN":worldquant}
cache={}


def check(name,refresh=False,root=None):
    key=(name,str(root)) if name==NAME else name
    if not refresh and time.monotonic()-cache.get(key,(0,))[0]<300 and name in cache:
        return cache[key][1]
    try:
        rows=list(worldquant(root,refresh) if name==NAME and root else PROVIDERS[name]())
        eligible=[x for x in rows if not x.get("catalogue") and
                  (not x.get('deadline') or x['deadline']>=str(date.today())) and
                  (not x.get('entry') or x['entry']>=str(date.today())) and
                  not re.search('course|课程|教程',x['title'],re.I)]
        status="已读取 "+str(len(rows))+" 条"
        if not rows:
            status="未读到可用条目"

        if name=="阿里云天池" and not rows:status="列表需网页加载"
        result=dict(name=name,ok=bool(eligible),status=status,entries=eligible,
                    samples=[{"name":v["title"],"url":v["url"]} for v in (eligible or rows)[:3]])
        if name=="Datawhale" and rows:
            result["status"]=status+" · "+rows[0].get("channel","公开仓库")
        if name in (NAME,"AIcrowd"):
            from collections import Counter
            counts=Counter(x["status"] for x in rows)
            status=" · ".join(f"{v} {k}" for k,v in counts.items()) or "暂无赛事"
            if any(x.get("partial") for x in rows):status+=" · 部分来源失败"
            if any(x.get("expired") for x in rows):status+=" · 同步失败，请重新登录"
            samples=[]
            for item in sorted(rows,key=lambda x:(x["catalogue"],x["status"] in ("长期练习","已结束"))):
                info=item["status"]+" · "+item["title"]
                if item.get("entry"):info+=" · 组队截止 "+item["entry"]
                elif item.get("deadline") and item["status"]!="长期练习":info+=" · "+item["deadline"]
                samples.append(dict(name=info,url=item["url"]))
                if item.get("rules") or item.get("iqc_rules"):
                    samples.append(dict(name="IQC 官方规则" if name==NAME else "官方规则",url=item.get("rules") or item["iqc_rules"]))
            days=[x["snapshot"] for x in rows if x.get("snapshot")]
            if days:status+=" · "+max(days)
            result.update(samples=samples,status=status,ok=True)
    except Exception as e:
        result=dict(name=name,ok=False,status="读取失败，可重试",entries=[],samples=[])
        if isinstance(e,DatawhaleError):result["status"]=str(e)
        if name=="阿里云天池" and isinstance(e,ImportError):
            result["status"]="缺少网页读取扩展"
        if name=="Kaggle" and "Authentication required" in str(getattr(e,'stderr',''))+str(getattr(e,"stdout","")):
            result["status"]="需授权"
    if result["ok"] or (name!="Datawhale" and result["status"]!="读取失败，可重试"):
        cache[key]=(time.monotonic(),result)
    return result


def scan(refresh=False):
    def one(name):
        v=check(name,refresh)
        return {k:v[k] for k in ("name","status","ok","samples")}
    with ThreadPoolExecutor(7) as workers:
        return list(workers.map(one,PROVIDERS))


def connected(name,root=None):
    for x in check(name,root=root)["entries"]:
        if x["kind"]!="contest" or x.get("deadline"):
            yield x
