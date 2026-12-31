from unittest import TestCase
from unittest.mock import patch
from nextpick.accounts import preferences
from nextpick.preferences import rows, effective
from nextpick.feedback import respond
from nextpick import models


class Profiles(TestCase):
    def test_starting_preferences_have_no_connective_words(self):
        p = preferences(
            "我会 Python，想找能独立做的小比赛，也想看看最近大厂开源了什么。喜欢语音识别和开发工具，不看模拟器和网课。"
        )
        self.assertEqual(
            rows(p),
            {
                "技能": "Python",
                "关注": "小比赛、大厂新项目、语音识别、开发工具",
                "排除": "模拟器、网课",
            },
        )

    def test_initial_less_is_not_an_interest(self):
        p = preferences("喜欢小比赛，少推金融")
        self.assertNotIn("金融", p["interests"])
        self.assertIn("金融（少推）", rows(p)["关注"])
        self.assertEqual(effective(p, {})["feedback"]["weights"]["finance"], -2)
        f = {}
        respond("多推金融", f, [])
        self.assertIn("金融（优先）", rows(p, f)["关注"])
        respond("重置反馈", f, [])
        self.assertIn("金融（少推）", rows(p, f)["关注"])

    def test_platform_and_family_are_independent(self):
        from nextpick.core import rank
        from datetime import date

        today = date(2027, 1, 8)
        items = [
            dict(
                kind="contest", title="voice", text="speech", source=name, date=str(today), url=url
            )
            for name, url in [
                ("Kaggle", "https://www.kaggle.com/competitions/voice"),
                ("天池", "https://tianchi.aliyun.com/competition/entrance/42"),
            ]
        ]
        p = preferences("喜欢语音和比赛")
        f = {}
        respond("少推 Kaggle 比赛", f, [])
        self.assertEqual(f["weights"], {"kaggle": -2})
        self.assertEqual(
            rank(items, effective(p, dict(feedback=f)), {}, today)[0]["source"], "天池"
        )
        respond("不看 Kaggle", f, [])
        self.assertEqual(
            [x["source"] for x in rank(items, effective(p, dict(feedback=f)), {}, today)], ["天池"]
        )
        respond("多推 Kaggle", f, [])
        self.assertEqual(
            rank(items, effective(p, dict(feedback=f)), {}, today)[0]["source"], "Kaggle"
        )

    def test_rejecting_an_issue_does_not_ban_github(self):
        x = dict(title="agent", url="https://github.com/demo/agent", kind="repo")
        f = {}
        respond("第一条没兴趣", f, [x])
        self.assertNotIn("github", f["weights"])
        self.assertLess(f["weights"]["agent"], 0)

    def test_previous_and_new_accounts(self):
        text = "我会Python、SQL，想探索机器人和语音，喜欢轻量项目，不看课程"
        expected = {
            "技能": "Python、SQL",
            "探索": "机器人、语音",
            "关注": "轻量项目",
            "排除": "课程",
        }
        self.assertEqual(rows({"background": text}), expected)
        self.assertEqual(rows(preferences(text)), expected)
        self.assertNotIn("Python", str(rows(preferences("想做前端，不看金融"))))

    def test_later_replies_replace(self):
        p = preferences("喜欢做金融工具，熟悉Python")
        f = {}
        respond("金融不必每期固定安排", f, [])
        self.assertIn("按需", rows(p, f)["关注"])
        respond("多推金融", f, [])
        self.assertNotIn("按需", rows(p, f)["关注"])
        respond("少推金融", f, [])
        self.assertIn("少推", rows(p, f)["关注"])
        self.assertNotIn("优先", str(rows(p, f)))
        respond("重置反馈", f, [])
        self.assertEqual(rows(p, f), rows(p))

    def test_fields_and_scope(self):
        p = preferences("想做前端，不看金融")
        f = {}
        respond("我会 Rust，想探索嵌入式", f, [])
        self.assertEqual(rows(p, f)["技能"], "Rust")
        self.assertEqual(rows(p, f)["探索"], "嵌入式")
        respond("多推金融", f, [])
        current = effective(p, dict(feedback=f))
        self.assertFalse(current["avoid"])
        self.assertIn("金融（优先）", rows(current)["关注"])
        self.assertEqual(p["avoid"], ["金融"])
        self.assertNotIn("技能", rows(p))

    def test_model_uses_one_summary(self):
        p = preferences("我会Python，喜欢视觉项目")
        p["feedback"] = {"weights": {"vision": -2}}
        item = dict(title="A", family="repo", date="2026-12-28", score=1, niche=False)
        with patch.object(
            models, "ask", return_value={"picks": [{"id": 0, "why": "匹配", "plan": "试用"}]}
        ) as ask:
            models.select([item], p, {})
        payload = ask.call_args.args[-1]
        self.assertEqual(payload["preferences"], rows(p))
        self.assertNotIn("notes", payload)
        self.assertNotIn("background", payload)
