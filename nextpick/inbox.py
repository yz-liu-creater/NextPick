"""One account's inbox, shared by the desktop view and delivery channels."""

import asyncio
import json
import os
import re
from datetime import datetime, timedelta
from pathlib import Path
import argparse
import threading

from . import balance, models, signals, updates
from .cli import save
from .discovery import discover
from .recommend import shortlist
from .feedback import respond, features
from .changes import explain
from copy import deepcopy


def public_fields(x, original=None):
    """Old digests and bookmarks may contain additional editorial text."""
    fields = (
        "title",
        "links",
        "facts",
        "task",
        "timely",
        "checked",
        "intro",
        "overview",
        "why",
    )
    item = {key: x[key] for key in fields if key in x}
    if "overview" in item and not (
        isinstance(item["overview"], list)
        and all(isinstance(text, str) for text in item["overview"])
    ):
        del item["overview"]
    if any(key in (original or x) for key in ("work", "blog", "plan", "angle", "details")):
        item["why"] = ""
        item["timely"] = (item.get("timely") or "").split("。")[0]
    return item


def bookmarks(entries, cards):
    from .repo_copy import saved

    current = {x.get("url"): x for x in cards}
    result = []
    for entry in saved(entries, cards):
        item = public_fields(entry)
        links = entry.get("links") or []
        if not item.get("overview") and links and len(links[0]) == 2:
            source = current.get(links[0][1])
            if source:
                add_context(item, source)
        result.append(item)
    return result


def add_context(item, source):
    from .ideas import overview

    paragraphs = overview(source, item.get("intro", ""))
    if paragraphs:
        item["overview"] = paragraphs
    return item


def card(x, i):
    contest = x["kind"] == "contest"
    label = {
        "contest": "在线竞赛",
        "company": "大厂新库",
        "issue": "开源任务",
        "peer": "同学动态",
    }.get(x["kind"], "公开项目")
    facts = []
    label_link = (
        "比赛主页与规则"
        if contest and x.get("rules") == x["url"]
        else "比赛主页"
        if contest
        else "项目主页"
    )
    links = [(label_link, x["url"])]
    issue = x.get("issue", {})
    if x.get("cached_on"):
        facts.append("缓存于 " + x["cached_on"])
    if contest:
        if x.get("rules") and x["rules"] != x["url"]:
            links.append(("提交说明" if x.get("source") == "Numerai" else "官方规则", x["rules"]))
        if x.get("organizer"):
            facts.append("主办方：" + x["organizer"])
        facts.append("平台：" + x.get("source", "外部导入"))
        entry = x.get("entry_full") or x.get("entry")
        final = x.get("deadline_full") or x.get("deadline", "待核实")
        if entry:
            if entry == final:
                facts.append(("报名与初赛截止：" if x.get("phase") else "报名与提交截止：") + entry)
            else:
                facts.append("报名截止：" + entry)
        if final != entry:
            facts.append(("阶段截止：" if x.get("phase") else "提交截止：") + final)
        if x.get("team_limit") and not re.search("仅限单人|每队", x.get("eligibility", "")):
            facts.append("每队最多 " + str(x["team_limit"]) + " 人")
        if x.get("participants"):
            unit = "支队伍" if x.get("source") in ("Kaggle", "天池") else "人"
            facts.append(f"报名规模：约 {x['participants']:,} {unit}")
        facts.append("个人参赛：" + x.get("eligibility", "个人资格与地区限制请核对官方规则"))
        if (
            x.get("metric")
            and x["metric"] != x["title"]
            and not re.match(r"^(?:cabt_|custom|other|unknown)", str(x["metric"]), re.I)
        ):
            facts.append("评测：" + str(x["metric"])[:95])
        if x.get("requirements"):
            facts.append("提交要求：" + x["requirements"])
        if x.get("source") == "天池" and x.get("rules_read"):
            restriction = next(
                (
                    line
                    for line in x["evidence"].splitlines()
                    if re.search("指定基础|仅能使用|只能使用|强制使用|只允许", line)
                ),
                "",
            )
            if restriction:
                facts.append(re.split("[。！？]", restriction)[0][:160])
        if not x.get("evidence") or x.get("evidence_kind") == "overview":
            facts.append("赛题简介已读取，完整规则需在官网核对。")
    else:
        if issue:
            task_link = (f"Issue #{issue['number']}", issue["url"])
            if x["url"] == issue["url"]:
                links[0] = task_link
            else:
                links.append(task_link)
            facts.append("更新于 " + issue["date"])
        if x.get("reference"):
            links.append(("README", x["reference"]))
        if x.get("opportunity"):
            from .company import links as material_links

            links.extend(material_links(x))
        if x["kind"] == "company" and x.get("timely"):
            facts.append("GitHub · 新仓库")
        elif x.get("source") == "GitHub 搜索":
            facts.append("GitHub 搜索 · 建库于 " + x["date"])
        elif not issue or x["kind"] != "issue":
            facts.append(
                (
                    x.get("source", "GitHub") + " · 采集于 "
                    if x.get("source")
                    else "建库日期："
                    if x["kind"] == "company"
                    else "来源日期："
                )
                + x["date"]
            )
        if x.get("stars"):
            facts.append(f"GitHub 星标：{x['stars']:,}")
    why = x.get("why", "")
    if " · " in why and not x.get("intro"):
        from .feedback import LABELS

        keys = "、".join(
            LABELS[k] for k in sorted(features(x)) if k not in ("company", "repo", "contest")
        )
        why = "与你关注的" + (keys or label) + "相关。"
    from . import repo_copy

    intro = x.get("intro")
    if not intro and repo_copy.REPO.fullmatch(x["url"]):
        from .ideas import source_intro

        intro = source_intro(x)
    elif not intro:
        raw = " ".join((x.get("text") or x.get("evidence") or "").split())
        sentences = re.split(r"(?<=[。！？])|(?<=[.!?])\s+", raw)
        intro = ""
        for sentence in sentences:
            if len(intro) + len(sentence) > 350:
                break
            intro = (intro + " " + sentence).strip()
        if not intro:
            intro = raw[:290].rsplit(" ", 1)[0] + "…"
    result = dict(
        title="①②③"[i] + " " + label + "｜" + x["title"],
        links=links,
        facts=facts,
        task=x.get("task", "") if issue else "",
        timely=x.get("timely", ""),
        checked=x.get("verified_on"),
        intro=intro,
        why=why,
    )
    return add_context(repo_copy.display(public_fields(result, x), x), x)


def message(cards, day, formatter=card):
    lines = ["NextPick  /  " + day]
    for i, x in enumerate(cards):
        c = formatter(x, i)
        lines.extend(
            [
                "",
                c["title"],
                *[label + " " + url for label, url in c["links"]],
                *["• " + f for f in c["facts"]],
                "",
                c["intro"],
                *c.get("overview", []),
                *[t for t in (c["task"], c["timely"], c["why"]) if t],
                "",
                *[t for t in (c.get("effort"), *c.get("details", [])) if t],
            ]
        )
    if not cards:
        lines += ["暂无新匹配。请检查来源或调整兴趣。"]
    return "\n".join(lines)


class Inbox:
    card = staticmethod(card)
    bookmarks = staticmethod(bookmarks)

    def __init__(self, profile):
        self.profile = Path(profile)
        self.root = self.profile.parent / ("daily/" + self.profile.stem)
        self.file = self.root / "inbox.json"
        self.state = json.loads(self.file.read_text(encoding="utf8")) if self.file.exists() else {}
        self.p = json.loads(self.profile.read_text(encoding="utf-8-sig"))
        self.lock = threading.RLock()
        self.refreshing = threading.Lock()
        self._manual_window = None
        self.mail_lock = threading.RLock()
        self.ticking = threading.Lock()
        self.sync_lock = threading.Lock()
        from .mail import migrate
        from . import directions

        migrate(self)
        directions.migrate(self)

    def persist(self):
        tmp = self.file.with_suffix(".tmp")
        save(tmp, self.state)
        tmp.replace(self.file)

    def reset_manual_window(self):
        with self.lock:
            self._manual_window = None

    def record_source(self, result):
        """Keep the last manual check across page changes, without changing a past digest."""
        fields = ("name", "count", "status", "failed", "stale")
        if not all(k in result for k in fields):
            return
        summary = {k: result[k] for k in fields}
        with self.lock:
            checks = self.state.setdefault("sources", [])
            for i, row in enumerate(checks):
                if row["name"] == summary["name"]:
                    if row == summary:
                        return
                    checks[i] = summary
                    break
            else:
                checks.append(summary)
            self.persist()

    def select_preferences(self, picks):
        from .changes import remember

        with self.lock:
            trial = deepcopy(self.state.get("feedback", {}))
            if not signals.select(trial, picks, self.p):
                return
            self.state["feedback"] = trial
            names = "、".join(signals.TAGS[k].label for k in picks)
            remember(self, "已调整" + names)
            self.persist()

    def reply(self, text):
        with self.lock:
            if not self.state.get("started") and not self.p.get("interests"):
                from .accounts import preferences

                initial = preferences(text)
                for key in (
                    "background",
                    "interests",
                    "avoid",
                    "skills",
                    "explore",
                    "initial_weights",
                    "company_projects",
                    "goal",
                ):
                    self.p[key] = initial[key]
                self.p.setdefault("queries", ["language:Python"])
                notice = ""
                try:
                    cfg = models.config()
                    if (
                        cfg["mode"] != "local"
                        and not initial["initial_weights"]
                        and not initial["company_projects"]
                    ):
                        self.p.update(models.profile(text, cfg))
                except Exception:
                    notice = "模型不可用，已用本地规则。"
                save(self.profile, self.p)
                self.state["started"] = True
                self.persist()
                return notice + "已保存你的偏好。"
            state = self.state.setdefault("feedback", {})
            cards = self.state.get("cards", [])
            from .preferences import summary

            if text.strip() in ("我的偏好", "偏好"):
                return summary(self.p, state)
            before = deepcopy(state)
            answer = respond(text, state, cards, profile=self.p)
            # Simple instructions must mean exactly the same in email and on the desktop.
            if answer.startswith("这句我还没读懂"):
                trial = deepcopy(state)
                try:
                    cfg = models.config()
                    if cfg["mode"] != "local":
                        answer = models.feedback(text, trial, cards, cfg, profile=self.p)
                        signals.record(self.p, before, trial)
                        state.clear()
                        state.update(trial)
                except Exception:
                    pass
            answer = explain(
                self, before, cards, answer, reset=text.strip() in ("重置反馈", "重置偏好")
            )
            self.persist()
            return answer

    def request_refresh(self, using):
        """Reserve one run before acknowledging a click, then enter this account on the worker."""
        if not self.refreshing.acquire(False):
            return False

        def run():
            try:
                with using() as current:
                    if current is self:
                        self._generate(manual=True)
            except Exception:
                with self.lock:
                    self.state["notice"] = "重新推荐失败，请稍后重试。"
            finally:
                self.refreshing.release()

        try:
            threading.Thread(target=run, daemon=True).start()
        except RuntimeError:
            self.refreshing.release()
            return False
        return True

    def refresh(self, items=None, now=None, *, prepare=False):
        if not self.refreshing.acquire(False):
            return "正在取数，请稍等。"
        try:
            return self._generate(items, now, prepare=prepare)
        finally:
            self.refreshing.release()

    def _generate(self, items=None, now=None, *, prepare=False, manual=False):
        from .preferences import effective

        target = now or datetime.now()
        today = target.date()
        edition = self.state.get("edition")
        report = None
        window = None
        if items is None:
            force = False
            if manual:
                with self.lock:
                    window = self._manual_window if self.state.get("last_check") else None
                    if not window or not window.active(target):
                        force = True
                        window = updates.ManualWindow(target)
                        self._manual_window = window
            report = discover(self.p, self.p.get("csv"), self.root, refresh=force)
            items = report.items
        items = list(items)
        count = len(items)
        with self.lock:
            history = dict(self.state.get("history", {}))
            if manual:
                # A prepared email keeps its original cards and delivery time.
                for group in (
                    self.state.get("cards", []),
                    self.state.get("prepared", {}).get("cards", []),
                ):
                    history.update({c["url"]: str(today) for c in group if c.get("url")})
            profile = deepcopy(effective(self.p, self.state))
            counts = balance.totals(self.state, today)
            revision = self.state.get("revision", 0)
            if window:
                items = window.candidates(items, target, revision)
            retry = updates.current(self.state, target) if prepare else {}
            if retry.get("revision") == revision and retry.get("declined"):
                skipped = set(retry["declined"])
                items = [
                    x for x in items if x.get("url") and updates.candidate_key(x) not in skipped
                ]
            if report:
                self.state["sources"] = report.checks
        result = shortlist(
            items,
            profile,
            history,
            today,
            root=self.root,
            profile_path=self.profile,
            use_model=True,
            counts=counts,
        )
        picks = result.picks
        with self.lock:
            if revision != self.state.get("revision", 0):
                if manual:
                    self.state["notice"] = "偏好已更改，请重新推荐。"
                return "偏好刚刚更新，本次结果已丢弃。"
            if manual and edition != self.state.get("edition"):
                return "已收到更新的定时推荐。"
            if window and self._manual_window is window:
                if count:
                    window.remember(result, now or datetime.now())
                else:
                    self._manual_window = None
            check = updates.check(report, result, count)
            txt = message(picks, str(today), self.card) + "\n\n" + result.mode
            if prepare:
                return dict(
                    target=target.isoformat(),
                    cards=picks,
                    brief=txt,
                    revision=revision,
                    check=check,
                    declined=result.declined,
                )
            self.publish(target, now or datetime.now(), picks, txt, check)
            self.persist()
            return txt if picks else self.state["notice"]

    def publish(self, slot, now, picks, txt, check):
        today = slot.date()
        updates.record(self.state, slot, now, check, bool(picks))
        if not picks:
            return
        from .evidence import topic

        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / str(today)).with_suffix(".txt").write_text(txt, encoding="utf8")
        balance.record(self.state, today, picks)
        for x in picks:
            self.state.setdefault("history", {})[x["url"]] = str(today)
        recent = self.state.get("recent", [])
        record = dict(
            topics=[topic(x) for x in picks if topic(x) != x["title"]],
            sources=[x["source"] for x in picks if x.get("source")],
        )
        self.state["recent"] = (recent + [record])[-2:]
        self.state.update(cards=picks, brief=txt, brief_day=str(today), edition=now.isoformat())

    def target(self, now):
        """Return the next actionable local slot, including tomorrow's early mail."""
        from .mail import schedule, selected

        if not self.p.get("interests"):
            return None
        for day in (now, now + timedelta(days=1)):
            mailing = selected(self, day)
            if self.state.get("last") == str(day.date()):
                key = str(day.date()) + "T" + schedule(self)["at"]
                if not mailing or self.state.get("mail", {}).get("extra_slot") != key:
                    continue
            if not mailing and day.date() != now.date():
                continue
            at = schedule(self)["at"] if mailing else self.p.get("at", "08:00")
            slot = datetime.combine(day.date(), datetime.strptime(at, "%H:%M").time())
            if now >= slot or (mailing and now >= slot - timedelta(minutes=5)):
                return slot
        return None

    def due(self, now):
        slot = self.target(now)
        if self.refreshing.locked() and not self.state.get("prepared"):
            return False
        if updates.waiting(self.state, slot, now):
            return False
        return slot is not None and (
            now >= slot or self.state.get("prepared", {}).get("target") != slot.isoformat()
        )

    def tick(self, now=None, items=None):
        from .mail import daily, selected

        if not self.ticking.acquire(False):
            return
        try:
            clock = now or datetime.now()
            slot = self.target(clock)
            if slot is None or updates.waiting(self.state, slot, clock):
                return
            draft = self.state.get("prepared", {})
            if draft.get("target") != slot.isoformat():
                draft = self.refresh(items, slot, prepare=True)
                if not isinstance(draft, dict):
                    return
            elif clock < slot:
                return
            with self.mail_lock, self.lock:
                # A slow model may finish after the slot, or settings may have changed.
                clock = now or datetime.now()
                if self.target(clock) != slot or draft.get("revision", 0) != self.state.get(
                    "revision", 0
                ):
                    return
                if updates.defer(self.state, slot, clock, draft):
                    self.persist()
                    return
                updates.cancel(self.state)
                if clock < slot:
                    self.state["prepared"] = draft
                    self.persist()
                    return
                self.publish(slot, clock, draft["cards"], draft["brief"], draft.get("check", {}))
                self.state["last"] = str(slot.date())
                if selected(self, clock) and draft["cards"]:
                    daily(self, clock, draft["brief"])
                elif not draft["cards"]:
                    self.state.get("mail", {}).pop("extra_slot", None)
                self.persist()
                return draft["brief"] if draft["cards"] else self.state["notice"]
        finally:
            self.ticking.release()

    def handle(self, text):
        if not self.p.get("interests"):
            self.reply(text)
            return self.tick() or self.refresh()
        if text.strip() in ["今天", "今日", "今日推荐"]:
            previous = self.state.get("brief", "")
            if previous and self.state.get("brief_day", previous.splitlines()[0][-10:]) == str(
                datetime.now().date()
            ):
                if self.state.get("cards"):
                    return message(
                        self.state["cards"],
                        self.state.get("brief_day", str(datetime.now().date())),
                        self.card,
                    )
                return previous
            return self.refresh()
        return self.reply(text)


async def weixin(box):
    from weixin_channel import WeixinClient, WeixinBot

    owner = os.environ["NEXTPICK_OWNER"]
    if not owner.strip():
        raise ValueError("Missing owner")
    client = WeixinClient.from_default_store()
    if not client.session:
        raise RuntimeError("Run weixin-channel login first")
    bot = WeixinBot(client, allow_from={owner})
    context = None

    @bot.on_text
    async def on_text(msg):
        nonlocal context
        if msg.sender_id != owner or msg.group_id:
            return
        context = msg.context_token
        result = await asyncio.to_thread(box.handle, msg.text)
        await msg.reply_text(result)

    async def timer():
        while True:
            if context:
                result = await asyncio.to_thread(box.tick)
                if result:
                    try:
                        await client.send_text(to_user_id=owner, text=result, context_token=context)
                    except Exception:
                        print("微信发送未确认，请直接回复「今天」获取本地简报。")
            await asyncio.sleep(30)

    await asyncio.gather(bot.run_forever(), timer())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--profile", type=Path, default=Path.home() / ".nextpick" / "profile.json")
    ap.add_argument("--open", action="store_true")
    ap.add_argument("--settings", action="store_true")
    ap.add_argument("--wechat", action="store_true")
    ap.add_argument("--port", type=int, default=8741)
    args = ap.parse_args()
    if not args.profile.exists():
        save(args.profile, {"at": "08:00", "interests": []})
    box = Inbox(args.profile)
    if args.wechat:
        asyncio.run(weixin(box))
    else:
        from .web import serve

        serve(box, args.port, "settings" if args.settings else args.open)


if __name__ == "__main__":
    main()
