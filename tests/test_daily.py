import json
from pathlib import Path
import unittest
from tempfile import TemporaryDirectory
from datetime import date, datetime
from nextpick.core import rank
from nextpick.feedback import respond
from nextpick.inbox import Inbox
from nextpick.sources import contests

DAY = date(2026, 12, 28)


def item(title, kind="repo", **kwargs):
    return dict(kind=kind, title=title, url="https://example.com/" + title, date=str(DAY), **kwargs)


class Tests(unittest.TestCase):
    def setUp(self):
        from unittest.mock import patch

        cfg = patch("nextpick.models.config", return_value={"mode": "local"})
        cfg.start()
        self.addCleanup(cfg.stop)
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "profile.json"
        self.profile = {"interests": ["agent", "finance", "data"], "goal": "tool", "at": "08:00"}
        self.path.write_text(json.dumps(self.profile))
        self.box = Inbox(self.path)

    def test_timer(self):
        self.assertIsNone(self.box.tick(datetime(2026, 12, 28, 7, 59), []))
        self.assertIn("agent", self.box.tick(datetime(2026, 12, 28, 8), [item("agent")]))
        self.assertIsNone(Inbox(self.path).tick(datetime(2026, 12, 28, 9), []))
        self.assertIn(
            "finance", Inbox(self.path).tick(datetime(2026, 12, 29, 8), [item("finance")])
        )

    def test_reply(self):
        self.box.state["cards"] = [item("agent"), item("finance")]
        self.box.reply("第一条太重了，多来点金融数据小赛")
        s = Inbox(self.path).state["feedback"]
        self.assertGreater(s["weights"]["small"], 0)
        self.assertLess(s["weights"]["agent"], 0)
        self.assertGreater(s["weights"]["contest"], 0)
        pool = [item("agent developer"), item("finance data")]
        self.assertEqual(
            rank(pool, dict(self.profile, feedback=s), {}, DAY)[0]["title"], "finance data"
        )

    def test_seen(self):
        s = {}
        respond("第一条看过了", s, [item("agent")])
        self.assertEqual(s["weights"], {})
        self.assertFalse(rank([item("agent")], dict(self.profile, feedback=s), {}, DAY))

    def test_niche(self):
        pool = [item("finance", niche=True), item("agent", "contest", niche=True)]
        self.assertEqual(len(rank(pool, self.profile, {}, DAY)), 1)

    def test_dates(self):
        self.assertFalse(rank([item("agent", "contest", deadline=str(DAY))], self.profile, {}, DAY))
        self.assertFalse(rank([item("agent")], self.profile, {item("agent")["url"]: str(DAY)}, DAY))

    def test_profile(self):
        for word in ("agent", "finance"):
            self.assertEqual(
                rank([item("agent"), item("finance")], {"interests": [word]}, {}, DAY)[0]["title"],
                word,
            )

    def test_csv(self):
        p = self.path.parent / "input.csv"
        p.write_text("title,ref,deadline\nagent,demo,2027-01-03\n")
        self.assertIn("kaggle.com", list(contests(p))[0]["url"])

    def test_kaggle_login_output(self):
        from unittest.mock import patch
        from nextpick.sources import kaggle

        with patch("subprocess.run") as run:
            run.return_value.stdout = "Next Page Token = example\nref,title,deadline,teamCount\ndemo,Sample,2027-01-11,45\n"
            x = list(kaggle())[0]
            self.assertEqual(x["participants"], 45)
            self.assertEqual(x["url"], "https://www.kaggle.com/competitions/demo")

    def test_reorder(self):
        pool = [item("agent"), item("finance")]
        before = rank(pool, self.profile, {}, DAY)[0]
        self.assertEqual(before["title"], "agent")
        state = {}
        respond("我想看金融", state, pool)
        after = rank(pool, dict(self.profile, feedback=state), {}, DAY)[0]
        self.assertEqual(after["title"], "finance")
