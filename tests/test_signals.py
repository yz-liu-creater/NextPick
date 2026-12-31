from copy import deepcopy
from datetime import date
from unittest import TestCase

from nextpick import core, feedback, preferences, signals
from nextpick.accounts import preferences as register


def scores(p, f):
    return {a["id"]: a for group in signals.chart(p, f)["groups"] for a in group["items"]}


def ranking(profile, state, names):
    today = date(2027, 1, 2)
    items = [
        dict(
            title=name,
            url=f"https://github.com/sample/{idx}",
            text="",
            date=str(today),
            kind="repo",
        )
        for idx, name in enumerate(names)
    ]
    p = preferences.effective(profile, {"feedback": state})
    return [x["title"] for x in core.rank(items, p, {}, today)]


class SignalTests(TestCase):
    def test_every_visible_tag_accepts_a_matching_text_reply(self):
        for tag in signals.TAGS.values():
            with self.subTest(tag=tag.id):
                f = {}
                feedback.respond("多推" + tag.label, f, [])
                self.assertEqual(f["weights"], {tag.key: 2})
                feedback.respond("少推" + tag.label, f, [])
                self.assertEqual(f["weights"], {tag.key: -2})

    def test_existing_profiles_keep_manually_specified_interests(self):
        profile = dict(
            goal="tool",
            background="喜欢工程和智能体",
            interests=["agent", "agents", "codex", "mcp", "rag"],
            avoid=["sandbox", "simulator"],
        )
        tags = scores(profile, {})
        for key in ("codex", "mcp", "rag"):
            self.assertGreater(tags[key]["score"], 0)
        self.assertLess(tags["simulation"]["score"], 0)
        self.assertIn("沙盒", tags["simulation"]["label"])

    def test_untrusted_picks_are_validated_before_edits(self):
        state = {"weights": {"agent": 2}}
        for data in [None, [], {"cv": 2}, {"cv": True}, {"nlp": -1, "private": 1}]:
            with self.assertRaises(ValueError):
                signals.select(state, data)
        self.assertEqual(state, {"weights": {"agent": 2}})
        self.assertFalse(signals.validate({"cv": 0}))
        self.assertTrue(signals.validate({"cv": -1}))

    def test_registration_uses_one_profile_per_account(self):
        a = register("", {"cv": 1, "nlp": -1})
        b = register("", {"cv": -1, "nlp": 1})
        pool = ["computer vision", "NLP", "LLM"]
        self.assertEqual(ranking(a, {}, pool), ["computer vision"])
        self.assertEqual(ranking(b, {}, pool), ["NLP"])
        self.assertEqual(scores(a, {})["llm"]["score"], 0)
        self.assertTrue(all(x["score"] == 0 for x in scores({}, {}).values()))
        self.assertEqual(ranking(register("", {"cv": -1}), {}, pool), ["NLP", "LLM"])

    def test_visual_and_text_edits_use_one_bounded_weight(self):
        p = register("", {"sft": 1})
        f = {}
        feedback.respond("多推微调，少看预训练", f, [], profile=p)
        self.assertEqual(scores(p, f)["sft"]["score"], 4)
        self.assertEqual(scores(p, f)["sft"]["delta"], 2)
        feedback.respond("多推 SFT", f, [], profile=p)
        feedback.respond("多推 LoRA", f, [], profile=p)
        self.assertEqual(scores(p, f)["sft"]["score"], 6)
        self.assertFalse(signals.select(f, {"sft": 1}, p))
        self.assertTrue(signals.select(f, {"sft": -1}, p))
        self.assertEqual(scores(p, f)["sft"]["delta"], -8)
        self.assertEqual(scores(p, f)["pretrain"]["score"], -2)
        feedback.respond("重置反馈", f, [], profile=p)
        self.assertEqual(scores(p, f)["sft"]["score"], 2)
        self.assertEqual(scores(p, f)["pretrain"]["score"], 0)

    def test_clearing_interests_lifts_exclusions_and_retires_old_synonyms(self):
        p = register("喜欢自然语言处理，不看视觉")
        backup = deepcopy(p)
        f = {}
        pool = ["NLP toolkit", "computer vision"]
        self.assertEqual(ranking(p, f, pool), ["NLP toolkit"])
        signals.select(f, {"cv": 1, "nlp": 0}, p)
        self.assertEqual(ranking(p, f, pool), ["computer vision"])
        self.assertEqual(scores(p, f)["nlp"]["score"], 0)
        feedback.respond("多推NLP，少推CV", f, [], profile=p)
        self.assertEqual(ranking(p, f, pool)[0], "NLP toolkit")
        self.assertEqual(backup, p)

    def test_alignment_survives_initial_description(self):
        profile = register("关注对齐和微调")
        self.assertGreater(scores(profile, {})["alignment"]["score"], 0)

    def test_legacy_profile_and_custom_topics(self):
        profile = {"background": "关注大模型、激光雷达，擅长Python和C++"}
        f = {}
        self.assertEqual(scores(profile, f)["llm"]["score"], 1)
        self.assertEqual(scores(profile, f)["nlp"]["score"], 0)
        self.assertEqual(scores(profile, f)["cpp"]["score"], 1)
        feedback.respond("优先激光雷达，少推海洋测绘", f, [], profile=profile)
        extra = {t["label"]: t for t in signals.chart(profile, f)["custom"]}
        self.assertEqual(extra["激光雷达"]["score"], 2)
        self.assertEqual(extra["激光雷达"]["delta"], 1)
        self.assertEqual(extra["海洋测绘"]["score"], -2)
        before = deepcopy(f)
        signals.chart(profile, f)
        self.assertEqual(before, f)

    def test_legacy_free_form_weights_do_not_double_count(self):
        profile = {"initial_weights": {"kw:cv": -2}, "goal": "tool"}
        f = {"weights": {"kw:sft": 2}}
        self.assertEqual(scores(profile, f)["cv"]["score"], -2)
        self.assertEqual(scores(profile, f)["sft"]["score"], 2)
        signals.select(f, {"cv": 1, "sft": 0}, profile)
        effective = preferences.effective(profile, dict(feedback=f))
        self.assertEqual(effective["goal"], "portfolio")
        self.assertEqual(effective["feedback"]["weights"], {"vision": 2, "kw:微调": 0})

    def test_assignment_feedback_knows_stage_and_uses_original_weight(self):
        p = register("", {"pretrain": 1, "inference": -1})
        f = {}
        card = dict(kind="repo", title="Pretraining", url="https://github.com/a/b")
        feedback.respond("第一条挺好", f, [card], profile=p)
        self.assertEqual(scores(p, f)["pretrain"]["score"], 4)
        self.assertEqual(scores(p, f)["inference"]["score"], -2)
        pool = ["SFT", "Pretraining", "VLLM inference"]
        self.assertEqual(ranking(p, f, pool), ["Pretraining"])

    def test_project_type_changes_rank(self):
        p = register("", {"engineering": 1, "research": -1})
        f = {}
        pool = ["Research", "Engineering"]
        self.assertEqual(ranking(p, f, pool), ["Engineering"])
        signals.select(f, {"engineering": -1, "research": 1}, p)
        self.assertEqual(ranking(p, f, pool), ["Research"])
