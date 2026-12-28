"""A single local inbox shared by preview, timer and Weixin."""
import asyncio
import json
import os
import re
from datetime import datetime, timedelta
from pathlib import Path
import argparse
import threading

from . import models, evidence
from .cli import collect, save
from .core import rank, complete
from .feedback import respond, features


def describe(x):
    if x.get("plan"):
        return x["plan"]
    if x["kind"]=="contest":
        return "先核对报名和个人资格，公开验证方法和错误案例，遵守赛题分享规则。"
    if x["kind"]=="issue":
        return "先确认无人认领，做一个最小复现，附修复前后的测试。"
    tags=features(x)
    for t,s in [("finance","对照一份财报的原表核验数字，做带出处的差异报告。"),
                ("agent","挑一个重复任务，记录十次运行成功率、耗时与失败原因。"),
                ("vision","用一组自己的图片测失败场景，整理可复现样例。"),
                ("nlp","选一批真实文本，和简单基线对比准确率与开销。")]:
        if t in tags:
            return s
    return "先跑通官方样例，再用自己的输入制作可复现的对比报告。"


def card(x,i):
    contest=x["kind"]=="contest"
    label={"contest":"在线竞赛","company":"大厂新库","issue":"开源任务","peer":"同学动态"}.get(x["kind"],"公开项目")
    facts=[]
    links=[("比赛主页" if contest else "项目主页",x["url"])]
    if contest:
        if x.get("rules"):
            links.append(("官方规则",x["rules"]))
        if x.get("organizer"):
            facts.append("主办方："+x["organizer"])
        facts.append("平台："+x.get("source","外部导入"))
        if x.get("entry"):
            facts.append("报名截止："+x["entry"])
        if x.get("team_limit"):
            facts.append("每队最多 "+str(x["team_limit"])+" 人")
        facts.append(("阶段截止：" if x.get("phase") else "提交截止：")+(x.get("deadline_full") or x.get("deadline","待核实")))
        if x.get("participants"):
            unit="支队伍" if x.get("source")=="Kaggle" else "人"
            facts.append(f"报名规模：约 {x['participants']:,} {unit}")
        facts.append(x.get("eligibility","个人资格与地区限制请核对官方规则"))
        if not x.get("evidence") or x.get("source")=="天池":
            facts.append("赛题简介已读取，完整规则需在官网核对。")
    else:
        if x.get("reference"):
            links.append(("README",x["reference"]))
        facts.append((x.get("source","GitHub")+" · 采集于 " if x.get("source") else
                      "建库日期：" if x["kind"]=="company" else "来源日期：")+x["date"])
        if x.get("stars"):
            facts.append(f"GitHub 星标：{x['stars']:,}")
    why=x.get("why","")
    if " · " in why and not x.get("intro"):
        from .feedback import LABELS
        keys="、".join(LABELS[k] for k in sorted(features(x)) if k not in ("company","repo","contest"))
        why="与你关注的"+(keys or label)+"相关，可以从公开示例判断是否值得深入。"
    intro=x.get("intro")
    if not intro:
        raw=" ".join((x.get("text") or x.get("evidence") or "").split())
        sentences=re.split(r"(?<=[。！？])|(?<=[.!?])\s+",raw)
        intro=""
        for sentence in sentences:
            if len(intro)+len(sentence)>350:
                break
            intro=(intro+" "+sentence).strip()
        if not intro:
            intro=raw[:290].rsplit(" ",1)[0]+"…"
    angle=x.get("angle","先体验")
    plan=x.get("plan") or (describe(x) if contest or x["kind"]=="issue" else
            "选一个你自己常用的场景，跟着 README 跑一次官方示例。把最意外的限制和实际结果写成初探即可。")
    blog=x.get("blog") or (x["title"]+" 初探：实际用起来，和预期有什么差别？")
    return dict(title="①②③"[i]+" "+label+"｜"+x["title"],links=links,facts=facts,
                checked=x.get("verified_on"),intro=intro,why=why,angle=angle,plan=plan,time=x.get("time",""),blog=blog.strip("《》"))


def message(cards,day):
    lines=["NextPick  /  "+day]
    for i,x in enumerate(cards):
        c=card(x,i)
        lines.extend(["",c["title"],*[label+" "+url for label,url in c["links"]],
                      *["• "+f for f in c["facts"]],"",c["intro"],"","为什么推荐给你",c["why"],
                      "",c["angle"]+(" · "+c["time"] if c["time"] else ""),c["plan"],
                      "","📝 博客选题：《"+c["blog"]+"》"])
    if not cards:
        lines+=["暂无新匹配。请检查来源或调整兴趣。"]
    return "\n".join(lines)


class Inbox:
    def __init__(self,profile):
        self.profile=Path(profile)
        self.root=self.profile.parent/("daily/"+self.profile.stem)
        self.file=self.root/"inbox.json"
        self.state=json.loads(self.file.read_text(encoding="utf8")) if self.file.exists() else {}
        self.p=json.loads(self.profile.read_text(encoding="utf-8-sig"))
        self.lock=threading.RLock()
        self.refreshing=threading.Lock()
        self.mail_lock=threading.RLock()
        self.ticking=threading.Lock()
        self.sync_lock=threading.Lock()
        from .mail import migrate
        migrate(self)

    def persist(self):
        tmp=self.file.with_suffix(".tmp")
        save(tmp,self.state)
        tmp.replace(self.file)

    def reply(self,text):
        with self.lock:
            if not self.state.get("started") and not self.p.get("interests"):
                self.p.update(background=text,interests=[s for s in re.split(r"[,，、。\s]+",text) if s],queries=["language:Python"])
                notice=""
                try:
                    cfg=models.config()
                    if cfg["mode"]!="local":
                        self.p.update(models.profile(text,cfg))
                except Exception:
                    notice="模型不可用，已用本地规则。"
                save(self.profile,self.p)
                self.state["started"]=True
                self.persist()
                return notice+"已保存你的偏好。"
            state=self.state.setdefault("feedback",{})
            cards=self.state.get("cards",[])
            from .preferences import summary
            if text.strip() in ("我的偏好","偏好"):
                return summary(self.p,state)
            try:
                cfg=models.config()
                if cfg["mode"]=="local" or text.strip() in ("重置反馈","重置偏好") or re.search("不必|无需|不用|没必要|我会|熟悉|擅长|想探索|想学|想尝试|想了解",text):
                    answer=respond(text,state,cards)
                else:
                    answer=models.feedback(text,state,cards,cfg)
            except Exception:
                answer=respond(text,state,cards)
            self.persist()
            return answer

    def refresh(self, items=None, now=None, *, prepare=False):
        if not self.refreshing.acquire(False):
            return "正在取数，请稍等。"
        try:
            today=(now or datetime.now()).date()
            if items is None:
                items=collect(self.p,self.p.get("csv"),self.root)
            with self.lock:
                history=self.state.setdefault("history",{})
                from .preferences import effective
                profile=effective(self.p,self.state)
                notes=self.profile.parent/"rule-notes.json"
                verified=json.loads(notes.read_text(encoding="utf-8-sig")) if notes.exists() else {}
                pool=rank(items,profile,history,today,pool=True)
                pool=evidence.prepare(pool,verified)
                pool=[x for x in pool if x["kind"]!="contest" or x.get("evidence")]
                picks=rank(pool,profile,history,today)
                mode="本地规则"
                try:
                    cfg=models.config()
                    if cfg["mode"]!="local" and picks:
                        picks=complete(models.select(pool,profile,cfg),picks+pool)
                        mode="账号模型" if cfg["mode"]=="account" else "API 模型"
                except Exception:
                    mode="模型暂不可用，本次使用本地规则"
                txt=message(picks,str(today))+"\n\n"+mode
                if prepare:
                    return dict(target=now.isoformat(),cards=picks,brief=txt)
                self.publish(today,picks,txt)
                self.persist()
                return txt
        finally:
            self.refreshing.release()

    def publish(self,today,picks,txt):
        if picks:
            self.root.mkdir(parents=True,exist_ok=True)
            (self.root/str(today)).with_suffix(".txt").write_text(txt,encoding="utf8")
            for x in picks:
                self.state.setdefault("history",{})[x["url"]]=str(today)
            self.state.update(cards=picks,brief=txt)

    def target(self,now):
        """Return the next actionable local slot, including tomorrow's early mail."""
        from .mail import schedule, selected
        if not self.p.get("interests"):
            return None
        for day in (now,now+timedelta(days=1)):
            mailing=selected(self,day)
            if self.state.get("last")==str(day.date()):
                key=str(day.date())+"T"+schedule(self)["at"]
                if not mailing or self.state.get("mail",{}).get("extra_slot")!=key:
                    continue
            if not mailing and day.date()!=now.date():
                continue
            at=schedule(self)["at"] if mailing else self.p.get("at","08:00")
            slot=datetime.combine(day.date(),datetime.strptime(at,"%H:%M").time())
            if now>=slot or (mailing and now>=slot-timedelta(minutes=5)):
                return slot
        return None

    def due(self,now):
        slot=self.target(now)
        return slot is not None and (now>=slot or
            self.state.get("prepared",{}).get("target")!=slot.isoformat())

    def tick(self,now=None,items=None):
        from .mail import daily, selected
        if not self.ticking.acquire(False):
            return
        try:
            clock=now or datetime.now()
            slot=self.target(clock)
            if slot is None:
                return
            draft=self.state.get("prepared",{})
            if draft.get("target")!=slot.isoformat():
                draft=self.refresh(items,slot,prepare=True)
                if not isinstance(draft,dict):
                    return
            elif clock<slot:
                return
            with self.mail_lock,self.lock:
                # A slow model may finish after the slot, or settings may have changed.
                clock=now or datetime.now()
                if self.target(clock)!=slot:
                    return
                if clock<slot:
                    self.state["prepared"]=draft
                    self.persist()
                    return
                self.publish(slot.date(),draft["cards"],draft["brief"])
                self.state.pop("prepared",None)
                self.state["last"]=str(slot.date())
                if selected(self,clock):
                    daily(self,clock,draft["brief"])
                self.persist()
                return draft["brief"]
        finally:
            self.ticking.release()

    def handle(self,text):
        if not self.p.get("interests"):
            result=self.reply(text)
            return self.tick() or self.refresh()
        if text.strip() in ["今天","今日","今日推荐"]:
            return self.state.get("brief") or self.refresh()
        return self.reply(text)


async def weixin(box):
    from weixin_channel import WeixinClient,WeixinBot
    owner=os.environ["NEXTPICK_OWNER"]
    if not owner.strip():
        raise ValueError("Missing owner")
    client=WeixinClient.from_default_store()
    if not client.session:
        raise RuntimeError("Run weixin-channel login first")
    bot=WeixinBot(client,allow_from={owner})
    context=None

    @bot.on_text
    async def on_text(msg):
        nonlocal context
        if msg.sender_id!=owner or msg.group_id:
            return
        context=msg.context_token
        result=await asyncio.to_thread(box.handle,msg.text)
        await msg.reply_text(result)

    async def timer():
        while True:
            if context:
                result=await asyncio.to_thread(box.tick)
                if result:
                    try:
                        await client.send_text(to_user_id=owner,text=result,context_token=context)
                    except Exception:
                        print("微信发送未确认，请直接回复「今天」获取本地简报。")
            await asyncio.sleep(30)
    await asyncio.gather(bot.run_forever(),timer())


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--profile",type=Path,default=Path.home()/".nextpick"/"profile.json")
    ap.add_argument("--open",action="store_true")
    ap.add_argument("--settings",action="store_true")
    ap.add_argument("--wechat",action="store_true")
    ap.add_argument("--port",type=int,default=8741)
    args=ap.parse_args()
    if not args.profile.exists():
        save(args.profile,{"at":"08:00","interests":[]})
    box=Inbox(args.profile)
    if args.wechat:
        asyncio.run(weixin(box))
    else:
        from .web import serve
        serve(box,args.port,"settings" if args.settings else args.open)


if __name__=="__main__":
    main()
