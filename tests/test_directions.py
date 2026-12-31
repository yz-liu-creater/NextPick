"""Preference edits must reach the same account's summary and the actual scorer."""

from copy import deepcopy
from datetime import date
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from nextpick import core, directions, models
from nextpick.accounts import preferences
from nextpick.feedback import respond
from nextpick.inbox import Inbox
from nextpick.mail_reply import apply_reply
from nextpick.preferences import effective, rows


DAY = date(2026, 12, 29)


def item(name, **extra):
    return dict(
        title=name,
        kind="repo",
        url="https://example.org/" + name.replace(" ", "-"),
        date=str(DAY),
        text="Agent development",
        **extra,
    )


def scores(p, feedback, names):
    candidates = [item(name) for name in names]
    ranked = core.rank(candidates, effective(p, {"feedback": feedback}), {}, DAY, limit=len(names))
    return {r["title"]: r["score"] for r in ranked}


class DirectionTests(TestCase):
    def test_unknown_topics_work_in_both_word_orders(self):
        p = preferences("我喜欢智能体")
        for message in (
            "优先看海洋声学，少推星系测光",
            "海洋声学优先，降低星系测光优先级",
            "把海洋声学的优先级提高，把星系测光的权重降低",
            "海洋声学多一些，星系测光少一点",
            "我更喜欢海洋声学，星系测光的优先级可以低一点",
            "希望多一些海洋声学项目，少一些星系测光项目",
            "多推海洋声学类项目少推星系测光类项目",
            "希望更关注海洋声学，对星系测光没那么感兴趣",
            "我想看海洋声学，星系测光靠后",
            "喜欢海洋声学，少一点星系测光",
            "后面多推点海洋声学，不要太多星系测光",
            "海洋声学优先，别总是推荐星系测光",
        ):
            with self.subTest(message=message):
                f = {}
                respond(message, f, [])
                self.assertIn("海洋声学（优先）", rows(p, f)["关注"])
                self.assertIn("星系测光（少推）", rows(p, f)["关注"])
                self.assertNotIn("notes", f)
                s = scores(p, f, ["海洋声学", "普通", "星系测光"])
                self.assertGreater(s["海洋声学"], s["普通"])
                self.assertGreater(s["普通"], s["星系测光"])

    def test_training_and_multimodal_are_independent_cross_language(self):
        f = {}
        p = preferences("关注智能体")
        respond("调高模型训练权重，调低多模态权重", f, [])
        names = [
            "Model training toolkit",
            "Agent baseline",
            "Multimodal toolkit",
            "Multimodal model training",
        ]
        s = scores(p, f, names)
        self.assertGreater(s[names[0]], s[names[1]])
        self.assertGreater(s[names[1]], s[names[2]])
        self.assertEqual(s[names[3]], s[names[1]])
        self.assertNotIn("多模态", effective(p, {"feedback": f})["interests"])
        respond("多推 multimodal，降低 model training 的优先级", f, [])
        flipped = scores(p, f, names)
        self.assertGreater(flipped[names[2]], flipped[names[0]])
        self.assertEqual(len(f["weights"]), 2)

    def test_registration_both_ways_and_reset(self):
        p = preferences("我会 Python，喜欢智能体，天文测光优先，降低激光雷达的优先级")
        self.assertEqual(rows(p)["技能"], "Python")
        self.assertIn("天文测光（优先）", rows(p)["关注"])
        self.assertIn("激光雷达（少推）", rows(p)["关注"])
        self.assertNotIn("激光雷达", p["interests"])
        names = ["天文测光", "激光雷达"]
        before = scores(p, {}, names)
        self.assertGreater(before[names[0]], before[names[1]])
        f = {}
        respond("优先激光雷达，少看天文测光", f, [])
        after = scores(p, f, names)
        self.assertGreater(after[names[1]], after[names[0]])
        respond("重置反馈", f, [])
        self.assertEqual(scores(p, f, names), before)
        self.assertEqual(rows(p, f), rows(p))

    def test_long_profile_does_not_drop_edits_or_earlier_fields(self):
        p = preferences(
            "我会 Python，喜欢智能体、金融、检索、数据、开源项目、语音、前端、物理、天文、物流"
        )
        f = {}
        respond("优先 TinyGo 和 Rust，少推音视频编解码", f, [])
        focus = rows(p, f)["关注"]
        for phrase in (
            "TinyGo（优先）",
            "Rust（优先）",
            "音视频编解码（少推）",
            "物流",
            "天文",
            "金融",
        ):
            self.assertIn(phrase, focus)
        self.assertEqual(rows(p, f)["技能"], "Python")

    def test_query_after_adding_free_topic_and_stable_name(self):
        f = {}
        respond("先多推模型训练", f, [])
        respond("少推 model training", f, [])
        self.assertIn("模型训练 -2", respond("我的偏好", f, []))
        self.assertEqual(rows({}, f)["关注"], "模型训练（少推）")

    def test_exclude_then_allow_a_narrow_topic(self):
        f = {}
        p = preferences("喜欢智能体和数据分析")
        subjects = ["Vector database", "data analysis"]
        respond("不看向量数据库", f, [])
        self.assertEqual(rows(p, f)["排除"], "向量数据库")
        self.assertIn("数据分析", rows(p, f)["关注"])
        self.assertEqual(list(scores(p, f, subjects)), ["data analysis"])
        respond("少推向量数据库", f, [])
        self.assertNotIn("排除", rows(p, f))
        self.assertIn("向量数据库（少推）", rows(p, f)["关注"])
        self.assertIn("Vector database", scores(p, f, subjects))
        respond("向量数据库恢复正常", f, [])
        self.assertNotIn("少推", str(rows(p, f)))

    def test_user_does_not_need_a_builtin_match_to_qualify(self):
        p = preferences("关注机器人")
        f = {}
        respond("优先 TidalFlow，少推 Rust", f, [])
        candidates = [
            item("TidalFlow module"),
            item("untitled", evidence="TidalFlow example"),
            item("trust"),
            item("unrelated"),
        ]
        ranks = core.rank(candidates, effective(p, {"feedback": f}), {}, DAY)
        self.assertEqual({x["title"] for x in ranks}, {"TidalFlow module", "untitled"})
        self.assertFalse(core.rank(candidates, p, {}, DAY))
        self.assertNotIn("TidalFlow", str(rows(p)))

    def test_repeated_text_last_request_wins_but_is_counted_once(self):
        f = {}
        respond("多推 KDoc，优先 kdoc，少推 KDoc", f, [])
        self.assertEqual(list(f["weights"].values()), [-2])
        self.assertEqual(rows({}, f)["关注"], "KDoc（少推）")
        respond("多推 KDoc", f, [])
        self.assertEqual(rows({}, f)["关注"], "KDoc（优先）")

    def test_do_not_promote_sensitive_input_or_ambiguous_negation(self):
        for text in (
            "优先 my@test.invalid",
            "优先 token1234567890",
            "少推 api_key=invalid",
            "不必降低语音优先级",
        ):
            f = {}
            respond(text, f, [])
            self.assertEqual(f, {})

    def test_mixed_reference_is_atomic(self):
        f = {}
        respond("第九条看过了，优先粒子物理，少推酒类", f, [item("a")])
        self.assertEqual(f, {})
        respond("第一条看过了，优先粒子物理，少推酒类", f, [item("a")])
        self.assertEqual(f["hidden"], [item("a")["url"]])
        self.assertIn("粒子物理（优先）", rows({}, f)["关注"])
        self.assertIn("酒类（少推）", rows({}, f)["关注"])


class ChannelTests(TestCase):
    def setUp(self):
        d = TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = Path(d.name)
        self.profile = self.root / "profile.json"
        self.profile.write_text(json.dumps(preferences("我喜欢智能体和数据")), encoding="utf8")
        self.box = Inbox(self.profile)
        mock = patch.object(models, "config", return_value={"mode": "local"})
        mock.start()
        self.addCleanup(mock.stop)

    def test_ui_reply_visible_after_restart_and_isolated(self):
        self.box.state["prepared"] = {"target": "tomorrow"}
        with patch.object(models, "ask") as call:
            report = self.box.reply("优先 Rust，少推音频插件")
            call.assert_not_called()
        self.assertIn("Rust　普通 → 优先", report)
        self.assertIn("音频插件　普通 → 少推", report)
        restored = Inbox(self.profile)
        self.assertEqual(restored.state["adjustment"], report)
        self.assertNotIn("prepared", restored.state)
        self.assertIn("音频插件（少推）", restored.reply("我的偏好"))
        other = self.root / "other.json"
        other.write_bytes(self.profile.read_bytes())
        self.assertNotIn("音频插件", Inbox(other).reply("偏好"))

    def test_initial_preferences_are_the_starting_point_for_replies(self):
        self.box.p = preferences("海洋声学优先，少推星系测光")
        report = self.box.reply("再多推一点海洋声学")
        self.assertIn("海洋声学　优先 → 重点推荐", report)
        self.assertEqual(len(self.box.state["feedback"]["weights"]), 1)
        apply_reply(self.box, dict(seen=[], cards=[]), "reply", "少推星系测光")
        self.assertIn("星系测光　少推 → 尽量少推", self.box.state["adjustment"])
        self.box.reply("少推星系测光")
        rev = self.box.state["revision"]
        self.assertIn("保持不变", self.box.reply("少推星系测光"))
        self.assertEqual(self.box.state["revision"], rev)
        self.assertIn("尽量少推 → 优先", self.box.reply("优先星系测光"))
        self.box.reply("重置反馈")
        self.assertIn("星系测光（少推）", self.box.reply("偏好"))

    def test_first_message_has_the_same_preferences_as_registration(self):
        path = self.root / "empty.json"
        path.write_text("{}", encoding="utf8")
        message = "我熟悉 Python，优先语音识别，少推语音合成"
        box = Inbox(path)
        box.reply(message)
        self.assertEqual(rows(Inbox(path).p), rows(preferences(message)))
        self.assertNotIn("语音合成", box.p["interests"])

    def test_old_mixed_note_preserves_unrelated_text_and_does_not_boost_downrank(self):
        f = {"notes": ["天气预报，降低星系测光的优先级"]}
        clean, _ = directions.normalized(f)
        self.assertEqual(clean["notes"], ["天气预报"])
        self.assertIn("星系测光（少推）", rows(self.box.p, clean)["关注"])
        actual = effective(self.box.p, {"feedback": clean})["interests"]
        self.assertNotIn("星系测光", actual)
        self.assertIn("天气预报", actual)
        self.assertEqual(directions.normalized(clean), (clean, []))

    def test_real_email_route_combines_save_and_unlisted_topics_once(self):
        thread = dict(cards=[item("first"), item("second"), item("third")], seen=[])
        with patch.object(models, "ask") as ask:
            apply_reply(self.box, thread, "unique", "收藏第三条，多推海洋气象，降低恒星演化优先级")
            s = deepcopy(self.box.state)
            apply_reply(self.box, thread, "unique", "收藏第三条，多推海洋气象，降低恒星演化优先级")
            self.assertEqual(s, self.box.state)
            ask.assert_not_called()
        self.assertEqual(s["library"][0]["links"][0][1], item("third")["url"])
        self.assertIn("恒星演化（少推）", self.box.reply("偏好"))
        self.assertIn("海洋气象（优先）", self.box.reply("偏好"))
        self.assertIn("恒星演化　普通 → 少推", s["adjustment"])

    def test_old_notes_are_recovered_exactly_once_without_replaying_history(self):
        old = "时间序列优先，降低流体力学优先级"
        extra = "金融可以推荐，按相关性选择，不必每期固定安排。"
        self.box.state.update(
            feedback={"notes": [extra, old], "hidden": ["X"], "weights": {}},
            revision=9,
            adjustment="关注「" + old + "」",
            answer=old,
            history={"U": "2026-12-28"},
            library=[{"title": "X"}],
            prepared={"target": "X"},
        )
        self.box.persist()
        self.assertIn("时间序列（优先）", rows(self.box.p, self.box.state["feedback"])["关注"])
        restored = Inbox(self.profile)
        self.assertEqual(restored.state["revision"], 10)
        self.assertNotIn("prepared", restored.state)
        self.assertEqual(restored.state["history"], self.box.state["history"])
        self.assertEqual(restored.state["library"], self.box.state["library"])
        self.assertNotIn(old, str(restored.state))
        self.assertIn("流体力学　普通 → 少推", restored.state["adjustment"])
        self.assertEqual(restored.state["feedback"]["notes"], [extra])
        self.assertEqual(restored.state, Inbox(self.profile).state)

    def test_old_note_does_not_override_newer_signed_change(self):
        f = {"weights": {"finance": -2}, "notes": ["金融优先，少看虚拟现实", "无障碍设计"]}
        clean, removed = directions.normalized(f)
        self.assertEqual(removed, ["金融优先，少看虚拟现实"])
        self.assertEqual(clean["weights"]["finance"], -2)
        self.assertEqual(clean["notes"], ["无障碍设计"])
        self.assertEqual(len(f["notes"]), 2)

    def test_model_output_is_structured_and_legacy_signed_prefer_still_works(self):
        out = {
            "edits": [
                {"topic": "恒星演化", "aliases": ["stellar evolution"], "action": "more"},
                {"topic": "量子光学", "action": "less", "aliases": ["quantum optics"]},
                {"topic": "test@invalid.com", "action": "more"},
                {"topic": "恶意", "action": "unrecognized"},
            ],
            "prefer": "环境音优先，降低机械振动优先级",
        }
        with patch.object(models, "ask", return_value=out):
            f = {}
            models.feedback("a paraphrase", f, [], {})
        self.assertNotIn("notes", f)
        self.assertNotIn("invalid", str(f))
        self.assertNotIn("恶意", str(f))
        s = scores(self.box.p, f, ["stellar evolution", "quantum optics", "baseline"])
        self.assertGreater(s["stellar evolution"], s["baseline"])
        self.assertLess(s["quantum optics"], s["baseline"])
        rendered = rows(self.box.p, f)["关注"]
        self.assertIn("恒星演化（优先）", rendered)
        self.assertIn("量子光学（少推）", rendered)
        self.assertIn("机械振动（少推）", rendered)
        self.assertIn("环境音（优先）", rendered)
