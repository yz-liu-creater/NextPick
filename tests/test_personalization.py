"""Registration, chart persistence and old local data crossing display boundaries."""

from copy import deepcopy
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from nextpick import accounts, cli, inbox, mail, mail_reply, web


class Personalization(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "profile.json"
        cli.save(self.path, dict(interests=[]))
        self.box = inbox.Inbox(self.path)

    def item(self, tag):
        return next(
            v
            for g in web.preference_state(self.box)["tastes"]["groups"]
            for v in g["items"]
            if v["id"] == tag
        )

    def test_registration_changes_and_queued_mail(self):
        store = accounts.Accounts(self.box)
        with patch.object(accounts.Accounts, "_digest", return_value="placeholder"):
            _, owner = store.authenticate(
                dict(
                    name="test1",
                    password="example-only",
                    register=True,
                    picks={"cv": -1, "sft": 1},
                    preferences="不看模拟器",
                )
            )
            _, second = store.authenticate(
                dict(
                    name="test2",
                    password="example-only",
                    register=True,
                    picks={"cv": 1},
                )
            )
        self.assertEqual(self.box.p["goal"], "portfolio")
        self.assertEqual(self.item("sft")["score"], 2)
        self.assertEqual(self.item("cv")["score"], -2)
        with store.using(owner) as box:
            box.state["prepared"] = {"target": "old"}
            box.select_preferences({"cv": 1})
            self.assertNotIn("prepared", box.state)
            self.assertEqual(self.item("cv")["delta"], 4)
            old = deepcopy(box.state)
            box.select_preferences({"cv": 1})
            self.assertEqual(box.state, old)
            with self.assertRaises(ValueError):
                box.select_preferences({"sft": 0, "cv": "yes"})
            self.assertEqual(box.state, old)
        self.box = inbox.Inbox(self.path)
        self.assertEqual(self.item("cv")["score"], 2)
        self.box.state["prepared"] = {"target": "old"}
        thread = {"cards": [], "seen": []}
        mail_reply.apply_reply(self.box, thread, "1", "多推微调")
        self.assertNotIn("prepared", self.box.state)
        self.assertEqual(self.item("sft")["score"], 4)
        self.assertEqual(self.item("sft")["delta"], 2)
        self.box.reply("重置反馈")
        self.assertEqual(self.item("sft")["score"], 2)
        self.assertEqual(self.item("cv")["score"], -2)
        with store.using(second) as self.box:
            self.assertEqual(self.item("sft")["score"], 0)
            self.assertEqual(self.item("cv")["score"], 2)

    def test_legacy_text_is_omitted_everywhere(self):
        self.box.p = accounts.preferences("开源项目")
        day = str(date.today())
        old = dict(
            title="demo",
            url="https://github.com/test/demo",
            kind="repo",
            date=day,
            intro="Indexing tool",
            work="obsolete",
            plan="obsolete",
            blog="obsolete",
            effort="obsolete 3–5 小时",
            why="obsolete",
            time="obsolete",
            timely="Updates。obsolete",
            details=["obsolete"],
        )
        saved = dict(old, links=[["GitHub", old["url"]]], facts=[])
        self.box.state.update(cards=[old], brief="obsolete", brief_day=day)
        for output in [
            self.box.card(old, 0),
            self.box.bookmarks([saved], [old]),
            self.box.handle("今天"),
            mail.render([old]),
            cli._markdown([old], day),
        ]:
            self.assertNotIn("obsolete", str(output))
            self.assertNotIn("3–5 小时", str(output))
            self.assertIn("Indexing tool", str(output))
        self.assertEqual(old["blog"], "obsolete")

    def test_sourced_details_are_kept_on_all_surfaces(self):
        old = dict(
            title="audio",
            url="https://github.com/sample/audio",
            kind="repo",
            date="2026-12-20",
            intro="Speech analysis.",
            evidence="The tool converts meeting audio into transcripts and exports timestamped captions.",
        )
        rendered = self.box.card(old, 0)
        detail = rendered["overview"][0]
        self.assertNotEqual(detail, rendered["intro"])
        saved = {k: v for k, v in rendered.items() if k != "overview"}
        self.assertEqual(self.box.bookmarks([saved], [old])[0]["overview"], [detail])
        self.assertEqual(self.box.bookmarks([rendered], [])[0]["overview"], [detail])
        for text in [
            inbox.message([old], old["date"]),
            cli._markdown([old], old["date"]),
            *mail.render([old]),
        ]:
            self.assertEqual(text.count(detail), 1)
            self.assertNotIn("博客选题", text)
