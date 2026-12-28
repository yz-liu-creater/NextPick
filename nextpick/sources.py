"""Network input is data only. Fetch feeds from trusted URLs you choose."""
import csv
import os
import re
from datetime import date, timedelta
from urllib.parse import urlsplit

import feedparser
import requests


def safe(url):
    return (urlsplit(url).scheme == "https" and bool(urlsplit(url).hostname)
            and not any(c in url for c in "\r\n <>"))


def feed(url, kind):
    if not safe(url):
        raise ValueError("Use HTTPS")
    r = requests.get(url, timeout=12)
    r.raise_for_status()
    parsed = feedparser.parse(r.content)
    if parsed.bozo and not parsed.entries:
        raise ValueError("Unreadable feed")
    for e in parsed.entries[:25]:
        stamp = e.get("published_parsed") or e.get("updated_parsed")
        if not stamp or not safe(e.get("link", "")):
            continue
        title = " ".join(e.get("title","").split())
        if kind == "peer" and re.search(r" (starred|followed) ", title):
            continue
        if "github.com/" in url and kind != "peer":
            title = url.split("github.com/")[1].split("/")[1] + " · " + title
        yield dict(title=title[:160], date=str(date(*stamp[:3])), url=e.link, kind=kind,
                   text=re.sub("<[^>]*>", " ", e.get("summary", ""))[:1200])


def github(query, kind, days, owner=True):
    if re.search(r"(?i)(?:^|\s)-?(?:is|visibility):(?:private|internal)|(?:^|\s)-is:public",query):
        return
    suffix = "repositories" if kind == "repo" else "issues"
    since = date.today() - timedelta(days=days)
    rule = (f"created:>={since} archived:false stars:>=5" if kind == "repo"
            else f'is:issue is:open no:assignee label:"good first issue" updated:>={since}')
    headers = {}
    from .login import github_token
    token=github_token() if owner else None
    if token:
        headers["Authorization"] = "Bearer " + token
    r = requests.get("https://api.github.com/search/" + suffix, headers=headers,
                     params={"q":query+" is:public "+rule, "per_page":15,
                             "sort":"stars" if kind=="repo" else "updated"}, timeout=12,allow_redirects=False)
    r.raise_for_status()
    for x in r.json()["items"]:
        if x.get("private") or x.get("visibility","public")!="public":
            continue
        yield dict(title=x.get("full_name") or x["title"], kind=kind, url=x["html_url"],
                   date=x["created_at" if kind=="repo" else "updated_at"][:10],
                   text=" ".join([x.get(k) or "" for k in ("description","body","language")])[:1500])


def contests(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            link = row.get("url") or row.get("ref","")
            if re.fullmatch("[a-zA-Z0-9_-]+", link):
                link = "https://www.kaggle.com/competitions/" + link
            if safe(link) and re.match(r"^\d{4}-\d{2}-\d{2}",row.get("deadline") or ""):
                deadline = str(date.fromisoformat(row["deadline"][:10]))
                yield dict(title=row.get("title") or link, url=link, kind="contest",
                           date=str(date.today()), deadline=deadline, text=row.get("tags",""))
def company(org, days):
    r = requests.get(f"https://api.github.com/orgs/{org}/repos",
                     params={"sort":"created","per_page":6},timeout=10)
    r.raise_for_status()
    for x in r.json():
        if x["fork"] or x["archived"] or x["stargazers_count"] < 5:
            continue
        yield dict(title=x["full_name"], url=x["html_url"], kind="company",
                   date=x["created_at"][:10], stars=x["stargazers_count"],
                   text=" ".join([x.get("description") or "",x.get("language") or "",
                                  *x.get("topics",[])]))

def trending():
    from bs4 import BeautifulSoup
    r=requests.get("https://github.com/trending/python?since=weekly",timeout=12)
    r.raise_for_status()
    for row in BeautifulSoup(r.content,"html.parser").select("article.Box-row"):
        a=row.select_one("h2 a")
        if not a:
            continue
        name=a["href"].strip("/")
        yield dict(kind="repo",title=name,url="https://github.com/"+name,
                   text="Python "+(row.p.get_text(strip=True) if row.p else ""),
                   date=str(date.today()),source="GitHub 周榜")


def spaces():
    r=requests.get("https://huggingface.co/api/spaces?sort=trendingScore&limit=25",timeout=12)
    r.raise_for_status()
    for x in r.json():
        if not x.get("private") and x.get("trendingScore",0)>0:
            yield dict(kind="repo",title=x["id"],url="https://huggingface.co/spaces/"+x["id"],
                       date=str(date.today()),source="HF Spaces 热榜",
                       text=" ".join(x.get("tags",[]))+" "+x["id"].replace("-"," "))


def devpost():
    from datetime import datetime
    r=requests.get("https://devpost.com/api/hackathons?status[]=open",timeout=12)
    r.raise_for_status()
    for x in r.json()["hackathons"]:
        if x.get("invite_only") or x.get("open_state")!="open" or x["displayed_location"]["location"]!="Online":
            continue
        try:
            date_text=x["submission_period_dates"].split(" - ")[-1]
            deadline=str(datetime.strptime(date_text,"%b %d, %Y").date())
        except ValueError:
            continue
        if safe(x["url"]):
            yield dict(kind="contest",title=x["title"],url=x["url"],date=str(date.today()),
                       deadline=deadline,source="Devpost",organizer=x.get("organization_name"),participants=x.get("registrations_count",0),
                       text=" ".join(t["name"] for t in x["themes"]))


def kaggle_csv():
    import subprocess
    from .login import cli_path,kaggle_command
    result=subprocess.run([*kaggle_command(),"competitions","list","--csv","--sort-by","recentlyCreated"],creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0),capture_output=True,
                          encoding="utf8",timeout=35,check=True)
    lines=result.stdout.splitlines()
    start=next((i for i,line in enumerate(lines) if "deadline" in line and ("ref" in line or "title" in line)),len(lines))
    for row in csv.DictReader(lines[start:]):
        link=row.get("ref") or row.get("url","")
        if "://" not in link:
            link="https://www.kaggle.com/competitions/"+link
        if safe(link) and re.match(r"^\d{4}-\d{2}-\d{2}",row.get("deadline") or ""):
            yield dict(kind="contest",title=row.get("title") or link.rsplit("/",1)[-1].replace("-"," "),url=link,source="Kaggle",
                       deadline=row["deadline"][:10],date=str(date.today()),
                       participants=int((row.get("teamCount") or "0").replace(",","")),text="Kaggle "+row.get("category",""))


def kaggle_sdk(*args):
    import subprocess,sys,json
    from pathlib import Path
    result=subprocess.run([sys.executable,str(Path(__file__).with_name('kaggle_meta.py')),*args],creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0),
        encoding="utf8",errors="replace",timeout=35,capture_output=True,check=True)
    for line in result.stdout.splitlines():
        if line.startswith("NEXT_DATA="):
            return json.loads(line[10:])
    raise ValueError("No SDK response")


def kaggle():
    import subprocess
    try:
        yield from kaggle_sdk()
    except (subprocess.SubprocessError,ValueError):
        yield from kaggle_csv()
