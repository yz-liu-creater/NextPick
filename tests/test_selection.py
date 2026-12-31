"""End-to-end ranking with fictional URLs and local evidence."""

from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from bs4 import BeautifulSoup

from nextpick import core, evidence, models, sources
from nextpick.accounts import preferences
from nextpick.feedback import extract, respond, features
from nextpick.inbox import card
from nextpick.preferences import effective
from nextpick.recommend import shortlist

DAY = date(2027, 1, 8)


def row(title="agent", **values):
    return dict(
        dict(
            kind="repo",
            title=title,
            text="",
            url="https://example.org/" + title,
            date=str(DAY),
            source="Demo",
        ),
        **values,
    )


def event(name, **values):
    return dict(row(name, kind="contest", deadline="2027-01-25"), **values)


class MatchingTests(TestCase):
    def test_same_repository_across_channels(self):
        items = [
            row("agent", url="https://github.com/ABC/Project/"),
            row("agent 1", url="https://github.com/abc/project.git#readme", kind="company"),
            row("agent 2", url="https://github.com/abc/project/issues/42", kind="issue"),
            row("agent 3", url="https://github.com/abc/second"),
        ]
        self.assertEqual(len(core.rank(items, {"interests": ["agent"]}, {}, DAY)), 2)
        self.assertEqual(
            core.identity("https://www.kaggle.com/c/abc"),
            core.identity("https://kaggle.com/competitions/abc/overview/rules?utm_source=top"),
        )
        self.assertNotEqual(
            core.identity("https://example.org/contest?id=one"),
            core.identity("https://example.org/contest?id=two"),
        )
        self.assertEqual(
            core.identity("https://example.org/contest?id=two&gclid=x"),
            core.identity("https://example.org/contest/?id=two"),
        )

    def test_aliases_cannot_skip_history_or_hide(self):
        x = event("agent", url="https://www.kaggle.com/competitions/abc/")
        profile = {"interests": ["agent"]}
        other = "https://kaggle.com/c/abc/rules"
        self.assertFalse(core.rank([x], profile, {other: str(DAY)}, DAY))
        self.assertFalse(core.rank([x], dict(profile, feedback={"hidden": [other]}), {}, DAY))
        self.assertTrue(core.rank([x], profile, {other: str(DAY - timedelta(days=15))}, DAY))

    def test_public_filters_are_applied_again_after_acquisition(self):
        rows = [
            row(private=True),
            row(date="bad"),
            row(date="2030-10-01"),
            row("agent course"),
            row(title="agent", text="Online course materials"),
            row(kind="issue", assignees=[{}]),
            row(kind="issue", state="closed"),
            row(kind="issue", locked=True),
            event("agent", entry="2027-01-07"),
            event("agent", catalogue=True),
            event("agent", deadline="not a date"),
        ]
        self.assertFalse(core.rank(rows, {"interests": ["agent"]}, {}, DAY))

    def test_readme_reveals_a_course_but_normal_docs_survive(self):
        items = [
            row(
                "agent-notes", source="Datawhale", evidence="我的课程，第一章 从零开始构建智能体。"
            ),
            row(
                "agent-tool",
                source="Datawhale",
                evidence="A command line interface for logs. See our example tutorial.",
            ),
        ]
        self.assertEqual(
            [x["title"] for x in core.rank(items, {"interests": ["agent"]}, {}, DAY)],
            ["agent-tool"],
        )

    def test_english_boundaries_and_generic_capability_tags(self):
        self.assertNotIn("finance", extract("quantum"))
        self.assertNotIn("search", extract("storage"))
        self.assertIn("agent", extract("Agents"))
        generic = row("drawing", source="HF Spaces 热榜", text="gradio mcp-server region:us")
        self.assertNotIn("agent", features(generic))
        self.assertFalse(core.rank([generic], preferences("我想做智能体"), {}, DAY))
        self.assertFalse(
            core.rank([row("a", text="software design")], preferences("关注字体和设计"), {}, DAY)
        )

    def test_skill_alone_never_becomes_an_interest(self):
        p = preferences("我会 Python，关注语音，多推音频项目，不看金融")
        self.assertFalse(core.rank([row("Python code"), row("voice", text="finance")], p, {}, DAY))
        self.assertTrue(core.rank([row("speech")], p, {}, DAY))

    def test_a_bonus_for_favorites_is_small_and_local(self):
        p = preferences("喜欢语音和前端")
        items = [row("react"), row("speech")]
        saved = {"library": [{"title": "Voice notebook", "intro": "Audio"}]}
        before = core.rank(items, effective(p, {}), {}, DAY)
        after = core.rank(items, effective(p, saved), {}, DAY)
        self.assertEqual(before[0]["title"], "react")
        self.assertEqual(after[0]["title"], "speech")
        self.assertEqual(after[0]["score"] - before[0]["score"], 1)
        self.assertFalse(
            core.rank([row("speech")], effective(preferences("只看前端"), saved), {}, DAY)
        )
        state = dict(saved, feedback={})
        respond("少推语音", state["feedback"], [])
        self.assertEqual(core.rank(items, effective(p, state), {}, DAY)[0]["title"], "react")

    def test_soft_novelty_prefers_fresh_topic_without_forcing_slots(self):
        items = [row("speech"), row("vue")]
        p = preferences("喜欢语音和前端")
        state = {"recent": [dict(topics=["音频"], sources=["Demo"])]}
        self.assertEqual(core.rank(items, effective(p, state), {}, DAY)[0]["title"], "vue")
        self.assertTrue(core.rank(items[:1], effective(p, state), {}, DAY))

    def test_competition_screening_is_not_monopolized(self):
        items = [
            event("agent" + str(i), source="Kaggle", text="agent playground") for i in range(12)
        ]
        items += [
            event("agent-other", source="Devpost", text="agent"),
            event("agent-data", source="DrivenData", text="agent"),
        ]
        screened = core.rank(items, preferences("喜欢智能体和小比赛"), {}, DAY, pool=True)
        self.assertLessEqual(len(screened), 6)
        self.assertGreaterEqual(len({x["source"] for x in screened}), 2)
        self.assertTrue(all("participants" not in x for x in screened))

    def test_weak_popularity_cannot_swamp_a_real_match(self):
        items = [row("random", stars=900000, source="GitHub 周榜"), row("retrieval")]
        self.assertEqual(
            [x["title"] for x in core.rank(items, preferences("喜欢检索工具"), {}, DAY)],
            ["retrieval"],
        )

    def test_course_and_simulator_preferences(self):
        p = preferences("喜欢智能体，不看模拟器")
        self.assertFalse(core.rank([row("agent sandbox"), row("agent simulator")], p, {}, DAY))

    def test_explicit_reply_survives_multiple_changes(self):
        state = {"feedback": {}}
        p = preferences("喜欢语音和智能体")
        respond("不看语音", state["feedback"], [])
        self.assertFalse(core.rank([row("voice")], effective(p, state), {}, DAY))
        respond("多推语音", state["feedback"], [])
        results = core.rank([row("agent"), row("speech")], effective(p, state), {}, DAY)
        self.assertEqual(results[0]["title"], "speech")

    def test_lightweight_event_beats_equally_relevant_heavy_event(self):
        heavy = event("agent research", source="Kaggle", participants=1)
        light = event("agent playground", source="Kaggle", participants=250000)
        p = preferences("喜欢智能体小比赛")
        self.assertEqual(core.rank([heavy, light], p, {}, DAY)[0]["title"], light["title"])
        for x in (heavy, light):
            x["participants"] = 0
        self.assertEqual(core.rank([heavy, light], p, {}, DAY)[0]["title"], light["title"])


class EvidenceTests(TestCase):
    def test_driven_partner_rules_stay_on_the_allowlist(self):
        page = BeautifulSoup(
            """<p>Each registered individual or Team is a Participant.</p>
                <p>The number of submissions allowed each day is limited.</p>
                <p>External data may only be used with permission.</p>""",
            "html.parser",
        )
        link = "https://competitions.mozilladatacollective.com/competitions/9/demo"
        x = event("speech", source="DrivenData", url=link + "/page/11/")
        with patch.object(evidence, "read", return_value=page) as read:
            result = evidence.enrich(x)
            self.assertTrue(result["rules_read"])
            read.assert_called_once_with(link + "/rules/")
            for bad in (
                "https://untrusted.org/competitions/9/demo/",
                link + "/../a",
                link + ":8080",
                "https://wrong@competitions.mozilladatacollective.com/competitions/9/demo/",
            ):
                self.assertNotIn("rules_read", evidence.enrich(dict(x, url=bad)))
            self.assertEqual(read.call_count, 1)

    def test_overview_is_not_a_rule_and_is_not_sent_to_the_model(self):
        x = event("agent", evidence_kind="overview", evidence="short description")
        with patch.object(models, "ask") as ask:
            result = shortlist([x], {"interests": ["agent"]}, {}, DAY, use_model=True)
            self.assertEqual(result.picks, [])
            self.assertEqual(result.rejected, 1)
            ask.assert_not_called()

    def test_tianchi_rules_are_kept_and_presented(self):
        body = "参赛规则\n本赛题不允许多人组队。\n团队数\n1042\n指定基础大模型：只能使用指定模型。\n文件格式要求：提交 CSV 文件。"
        self.assertEqual(evidence.tianchi_rules("报名成功后再阅读规则"), {})
        parsed = evidence.tianchi_rules(body)
        self.assertEqual(parsed["team_limit"], 1)
        x = event("demo", source="天池", evidence_kind="rules", **parsed)
        facts = " ".join(card(x, 0)["facts"])
        self.assertIn("指定基础大模型", facts)
        self.assertIn("1,042 支队伍", facts)
        self.assertNotIn("完整规则需", facts)

    def test_unauthorized_kaggle_calls_are_never_made_in_worker_threads(self):
        item = event("agent", source="Kaggle", url="https://www.kaggle.com/competitions/demo")
        token = models.scope.set(Path("other"))
        self.addCleanup(models.scope.reset, token)
        with (
            patch.object(sources, "kaggle_sdk") as sdk,
            patch.object(evidence, "read", return_value=None),
        ):
            self.assertEqual(
                shortlist([item], {"interests": ["agent"], "kaggle": True}, {}, DAY).picks, []
            )
            sdk.assert_not_called()

    def test_readme_fallback_and_cache_do_not_store_profile_or_score(self):
        item = row(
            "agent", url="https://github.com/demo/agent", why="private explanation", score=42
        )
        with (
            TemporaryDirectory() as tmp,
            patch.object(evidence, "read", return_value=None) as read,
            patch.object(evidence, "_markdown", return_value="First example") as raw,
        ):
            first = evidence.prepare([item], root=tmp)
            second = evidence.prepare([dict(item, why="changed")], root=tmp)
            read.assert_called_once()
            raw.assert_called_once_with(
                "https://raw.githubusercontent.com/demo/agent/HEAD/README.md", facts={}
            )
            self.assertEqual(first[0]["evidence"], second[0]["evidence"])
            self.assertEqual(second[0]["why"], "changed")
            content = next(Path(tmp).rglob("*.json")).read_text("utf8")
            self.assertNotIn("private explanation", content)
            self.assertNotIn("score", content)

    def test_rules_must_match_the_current_deadline(self):
        item = event("agent", rules="https://example.org/rules")
        note = {item["url"]: dict(deadline="2027-01-21", rules=item["rules"], evidence="old note")}
        self.assertNotIn("evidence", evidence.prepare([item], note)[0])
        note[item["url"]]["deadline"] = item["deadline"]
        self.assertEqual(evidence.prepare([item], note)[0]["evidence_kind"], "note")

    def test_single_model_call_untrusted_or_duplicate_choices(self):
        a = row("agent", evidence="Example")
        b = event("agent contest", evidence="Rules apply")
        c = row("speech", evidence="Speech")
        profile = preferences("喜欢智能体、语音和比赛")
        model = {
            "picks": [
                None,
                {},
                {"id": 99},
                {"id": True, "why": "invalid", "plan": "x"},
                {"id": 0, "why": "match", "plan": "plan", "url": "https://invalid.example"},
                {"id": 0, "why": "second", "plan": "plan"},
            ]
        }
        with (
            patch.object(models, "config", return_value=dict(mode="api")),
            patch.object(models, "ask", return_value=model) as ask,
        ):
            result = shortlist([a, b, c], profile, {}, DAY, use_model=True)
            ask.assert_called_once()
            self.assertEqual(result.mode, "API 模型")
            self.assertEqual(len(result.picks), 1)
            self.assertIn(result.picks[0]["url"], {a["url"], c["url"]})
            self.assertNotIn("invalid.example", str(result.picks))

    def test_model_failure_falls_back_to_the_same_verified_list(self):
        items = [row("agent", evidence="Example"), event("agent contest")]
        with (
            patch.object(models, "config", return_value=dict(mode="api")),
            patch.object(models, "ask", side_effect=TimeoutError),
        ):
            result = shortlist(items, {"interests": ["agent"]}, {}, DAY, use_model=True)
            self.assertEqual([x["title"] for x in result.picks], ["agent"])
            self.assertIn("本地规则", result.mode)
