"""What a reader must be able to verify or build from a recommendation."""

from copy import deepcopy
from datetime import date
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import requests

from nextpick import core, evidence, ideas, issues, mail, models, rules
from nextpick.accounts import preferences
from nextpick.cli import _markdown
from nextpick.feedback import respond
from nextpick.inbox import Inbox, card
from nextpick.mail_reply import apply_reply
from nextpick.preferences import rows, effective
from nextpick.recommend import shortlist

DAY = date(2027, 1, 8)
REPO = "demo/agent"
BASE = "https://github.com/" + REPO


def project(**changes):
    item = dict(
        title=REPO,
        kind="repo",
        url=BASE,
        date=str(DAY),
        text="Agent for editing files.",
        evidence="The example invokes a text editor and pastes the requested line.",
    )
    return dict(item, **changes)


def task(**changes):
    item = dict(
        number=21,
        title="Bug: clipboard paste fails on a second line",
        body="Steps to reproduce: insert a newline. Expected both lines, but only one appears.",
        html_url=BASE + "/issues/21",
        state="open",
        created_at="2027-01-02T10:15:00Z",
        updated_at="2027-01-07T10:15:00Z",
        comments=0,
        assignees=[],
        labels=[{"name": "good first issue"}],
    )
    return dict(item, **changes)


def contest(**changes):
    item = dict(
        title="Packing",
        url="https://example.org/packing",
        kind="contest",
        source="Example",
        text="Optimization challenge",
        task="Pack unit squares without an overlap.",
        date=str(DAY),
        entry="2027-01-12",
        deadline="2027-01-19",
        solo=True,
        rules="https://example.org/packing/rules",
        eligibility="允许个人参赛",
        evidence="Individuals or teams may participate. Entry deadline: 2027-01-12.",
    )
    return dict(item, **changes)


def page(**changes):
    t = task()
    item = dict(
        number=t["number"],
        repository=dict(isPrivate=False, isArchived=False, nameWithOwner=REPO),
        state="OPEN",
        isPinned=False,
        locked=False,
        duplicateOf=None,
        labels=dict(edges=[]),
        title=t["title"],
        body=t["body"],
        createdAt=t["created_at"],
        updatedAt=t["updated_at"],
        totalCommentsCount=0,
        url=t["html_url"],
        assignedActors=dict(nodes=[]),
        linkedPullRequests=dict(nodes=[]),
        closedByPullRequestsReferences=dict(nodes=[]),
    )
    return dict(item, **changes)


class RuleChecks(TestCase):
    def test_solo_proof_cannot_be_inferred_from_a_maximum(self):
        for document in (
            "Maximum team size: 5",
            "Each team may have up to 4 participants",
            "每队最多 2 人。",
            "必须组队，禁止个人参赛",
            "No solo entries",
            "Teams of 2 to 4 members. Individual entries are not allowed.",
            "Minimum team size: 2. Eligible individuals must be adults.",
            "Eligible individuals must register for an account.",
            "Solo entries will not be accepted.",
            "Individuals and teams may register but all participants must join a team.",
            "个人参赛者需加入队伍，每支队伍由两名选手组成。",
            "单人报名后必须组队，个人参赛不可提交。",
        ):
            with self.subTest(document=document):
                self.assertFalse(rules.individual(document).get("solo"))

    def test_restrictions_are_preserved(self):
        self.assertEqual(rules.individual("队伍人数为 1 ～ 5 人，需实名认证。")["team_limit"], 5)
        self.assertIn(
            "实名认证", rules.individual("队伍人数为 1 ～ 5 人，需实名认证。")["eligibility"]
        )
        self.assertTrue(rules.individual("Participants can participate solo.")["solo"])
        self.assertIn("仅限单人", rules.individual("仅限个人参赛")["eligibility"])
        limited = rules.individual(
            "Individuals and teams may enter. The older of 18 years old or the age of majority. Not a resident of excluded territories."
        )
        self.assertIn("18", limited["eligibility"])
        self.assertIn("地区", limited["eligibility"])
        self.assertIn(
            "年满 21 岁",
            rules.individual("Solo entries are welcome. Entrants must be at least 21 years old.")[
                "eligibility"
            ],
        )
        self.assertIn("在校学生", rules.individual("每队1至3人，仅限在校大学生。")["eligibility"])

    def test_explicit_registration_times_keep_the_original_zone(self):
        cases = [
            ("报名截止 2027年1月12日 09:30（北京时间）", "2027-01-12 09:30 北京时间"),
            ("January 12, 2027 4:00 PM UTC - Entry Deadline", "2027-01-12 16:00 UTC"),
            ("Registration closes 2027-01-12 12:00 am PST", "2027-01-12 00:00 PST"),
            ("报名截止 2027年1月12日 18:00", "2027-01-12 18:00"),
        ]
        for line, expected in cases:
            self.assertEqual(rules.entry_details(line, None)["entry_full"], expected)
        for line in ("报名截止 2027年1月12日", "报名截止 2027年1月12日 20:00 或 21:00"):
            self.assertNotIn("entry_full", rules.entry_details(line, None))
        facts = evidence.tianchi_rules(
            "参赛规则\n参赛队伍人数为 1～5 人，可个人参赛。\n报名与初赛截止 2027年1月12日 16:00 UTC\n提交文件格式要求如下。"
        )
        self.assertEqual(facts["entry_full"], facts["deadline_full"])
        self.assertEqual(facts["deadline_full"], "2027-01-12 16:00 UTC")

    def test_not_a_registration_deadline(self):
        for line in (
            "Final submission deadline: 2027-01-09",
            "报名剩 18 天",
            "报名截止待定，决赛截止 2027-01-30",
            "报名截止待定，说明会 2027-01-10",
            "报名截止 2027-02-31",
            "报名截止 2027-01-10 报名截止 2027-01-13",
            "Early bird registration deadline 2027-01-11",
            "Registration closes January 31, 2027",
        ):
            self.assertEqual(rules.entry_details(line, "2027-01-19"), {}, line)

    def test_registration_and_submission_stay_distinct(self):
        timeline = "Jan 12, 2027 - Entry Deadline\nJanuary 17th, 2027 - Final Submission Deadline"
        self.assertEqual(rules.entry_details(timeline, "2027-01-17")["entry"], "2027-01-12")
        self.assertEqual(
            rules.entry_details("报名截止\n2027年1月11日", "2027-01-17")["entry"], "2027-01-11"
        )
        self.assertEqual(
            rules.entry_details(
                "Entry Deadline - Same as the Final Submission Deadline", "2027-01-17"
            )["entry"],
            "2027-01-17",
        )
        docs = {
            "sections": {
                "timeline": timeline + "\nAll deadlines are at 11:59 pm UTC.",
                "rules": "Individuals or teams are eligible.",
                "abstract": "Predicting employee attrition.",
            }
        }
        result = rules.kaggle_facts(contest(entry="2027-01-15"), docs)
        self.assertEqual(result["entry_full"], "2027-01-12 23:59 UTC")
        self.assertIn("离职概率", result["task"])

    def test_critical_fields_are_gates(self):
        self.assertTrue(rules.confirmed(contest(), DAY))
        for field in ("rules", "solo", "entry", "task", "eligibility", "deadline", "evidence"):
            self.assertFalse(rules.confirmed(contest(**{field: ""}), DAY), field)
        for row in (
            contest(entry=str(DAY)),
            contest(entry="2027-01-20"),
            contest(entry_full="2027-01-16 11:00 UTC"),
            contest(evidence_kind="overview"),
            contest(rules="http://example.org/rules"),
            contest(eligibility="待核实"),
            contest(eligibility="不允许个人参赛"),
            contest(task="详见官网"),
            contest(task="To be announced."),
            contest(solo="True"),
        ):
            self.assertFalse(rules.confirmed(row, DAY))

    def test_tianchi_first_phase_and_delivery_format(self):
        sample = "\n".join(
            (
                "参赛须知与组队规则",
                "参赛队伍人数为 1～5 人。",
                "报名与初赛截止 2027年2月14日",
                "提交格式：将结果直接放在单个 ZIP 压缩包根目录上传",
                "每支队伍每天最多提交 3 次。",
                "自动化要求：不得人工描图。",
            )
        )
        facts = evidence.tianchi_rules(sample)
        self.assertTrue(facts["solo"])
        self.assertEqual(facts["entry"], facts["deadline"])
        self.assertIn("ZIP", facts["requirements"])
        self.assertIn("3 次", facts["requirements"])

    def test_real_format_without_guessing(self):
        self.assertEqual(rules.submission_requirements({"evaluation": "Leaderboard score."}), "")
        details = rules.submission_requirements(
            {
                "submission": "No more than 2,000 words and fewer than 10 tables or figures.",
                "evaluation": "An attached Public Kaggle Notebook.",
            }
        )
        for word in ("2,000", "10", "Notebook"):
            self.assertIn(word, details)

    def test_notebook_runtime_is_not_personal_effort(self):
        pages = dict(
            abstract="An introduction. You'll build one offline agent that plays real-time browser games.",
            rules="Individuals or teams can enter.",
            evaluation="Every submission plays all 32 games.",
            submission='<img src="https://example.org/logo">Submissions must be made through Notebooks. CPU Notebook <= 9 hours. GPU Notebook <= 9 hours. Internet access disabled.',
        )
        x = contest(**rules.kaggle_facts(contest(), {"sections": pages}))
        self.assertIn("离线", x["task"])
        self.assertNotIn("<img", x["submission"])
        for expected in ("关闭网络", "9 小时", "32 款", "Notebook"):
            self.assertIn(expected, x["requirements"])
        output = ideas.design(x, DAY)
        self.assertEqual(output["work_hours"], [8, 12])
        self.assertIn("另留", output["effort"])
        self.assertNotIn("9 小时", output["effort"])

    def test_promptly_get_to_the_task(self):
        raw = "Welcome to today's event! " * 20 + "You will build a forecast of hourly energy use."
        self.assertTrue(rules.kaggle_task(raw).startswith("You will build"))

    def test_geometry_never_gets_a_classification_baseline(self):
        out = shortlist(
            [contest(text="A classification of unit squares")], preferences("关注比赛"), {}, DAY
        )
        self.assertEqual(len(out.picks), 1)
        x = out.picks[0]
        self.assertEqual(x["work_hours"], [5, 9])
        self.assertIn("小时", x["effort"])
        self.assertTrue({"blog", "work", "plan", "angle"}.isdisjoint(x))
        rendered = card(x, 0)
        self.assertIn("报名截止：2027-01-12", rendered["facts"])
        self.assertIn("提交截止：2027-01-19", rendered["facts"])
        self.assertIn(x["task"], rendered["intro"])

    def test_sourced_tasks_have_specific_effort_without_prescribing_a_project(self):
        for task, hours in (
            ("Image classification", [4, 8]),
            ("Text classification", [3, 6]),
            ("Machine translation", [5, 9]),
            ("Demand forecasting", [4, 7]),
            ("Data cleaning", [3, 5]),
            ("Model quantization", [5, 9]),
            ("Instruction tuning", [6, 10]),
        ):
            with self.subTest(task=task):
                (pick,) = shortlist(
                    [contest(task=task, text=task)], preferences("喜欢比赛"), {}, DAY
                ).picks
                self.assertEqual(pick["work_hours"], hours)
                self.assertEqual(pick["intro"], task)
                self.assertTrue({"blog", "work", "plan", "angle"}.isdisjoint(pick))

    def test_table_substring_and_llm_alone_do_not_imply_a_task(self):
        for description in (
            "predictable competition",
            "table tennis",
            "use large language models for writing",
            "speechless",
            "documentation about a separable function",
        ):
            self.assertIsNone(ideas._contest(description))

    def test_crowd_size_has_no_effect_on_full_selection(self):
        results = [
            shortlist([contest(participants=count)], preferences("喜欢比赛"), {}, DAY).picks[0]
            for count in (4, 10000, 999999)
        ]
        self.assertEqual(len({x["score"] for x in results}), 1)
        self.assertEqual(len({x["effort"] for x in results}), 1)


class OpenTaskChecks(TestCase):
    def test_task_id_or_generic_bug_is_not_an_independent_project(self):
        report = task(
            title="Bug: generation step failed",
            body=(
                "Task ID: 12abcd345678. Version 1.2. Error: TemporaryError. "
                "Expected a completed task. Retry count: 0."
            ),
        )
        self.assertIsNone(issues.assess(report, REPO, DAY))
        vague = task(title="Bug: unexpected behavior in the UI")
        concrete = task(
            number=22,
            html_url=BASE + "/issues/22",
            labels=[],
            title="Video jobs fail with HTTP 503 and video_queue_full",
            body="Expected the job to resume. Instead the client waits at zero percent.",
        )
        self.assertIsNone(ideas.design(project(issue=issues.assess(vague, REPO, DAY)), DAY))
        with patch.object(issues, "_read", return_value=[report, vague, concrete]):
            x = issues.find(project(), None, DAY, {}, profile=preferences("关注智能体"))
            self.assertEqual(x["issue"]["number"], 22)
            self.assertIn("503", ideas.design(x, DAY)["task"])

    def test_effort_depends_on_the_operation_and_the_problem(self):
        for title, detail, check in [
            (
                "Support --version for the CLI",
                "The parser should print the installed version.",
                [2, 3],
            ),
            (
                "Bug: text fails on a Windows GBK locale",
                "Expected a UTF-8 file with accents.",
                [3, 5],
            ),
            (
                "Bug: wrong resolution in screen capture",
                "A screenshot should include the whole image.",
                [3, 6],
            ),
        ]:
            result = issues.assess(task(title=title, body=detail), REPO, DAY)
            self.assertEqual(check, ideas.design(project(issue=result), DAY)["work_hours"])

    def test_same_repository_offers_different_issues_for_different_readers(self):
        speech = task(
            number=22,
            html_url=BASE + "/issues/22",
            title="Bug: speech recognition timestamps overlap after a pause",
            body="Steps to reproduce: transcribe a short audio file. Expected ordered timestamps.",
        )
        data = task(
            number=23,
            html_url=BASE + "/issues/23",
            title="Bug: CSV export drops quotes and shifts columns",
            body="Expected values in the CSV file should survive a round trip through the writer.",
        )
        with (
            TemporaryDirectory() as tmp,
            patch.object(issues, "_read", return_value=[data, speech]) as api,
        ):

            def choose(**options):
                profile = dict(interests=["agent"], **options)
                return issues.find(project(), Path(tmp), DAY, {}, profile=profile)

            for_audio = choose(feedback={"weights": {"audio": 3}})
            for_tables = choose(avoid=["语音"])
            self.assertEqual(for_audio["issue"]["number"], 22)
            self.assertEqual(for_tables["issue"]["number"], 23)
            self.assertIn("timestamps", ideas.design(for_audio, DAY)["task"])
            self.assertIn("CSV", ideas.design(for_tables, DAY)["task"])
            self.assertNotIn("issue", choose(avoid=["语音", "数据"]))
            self.assertEqual(choose(feedback={"hidden": [data["html_url"]]})["issue"]["number"], 22)
            self.assertEqual(api.call_count, 1)
            self.assertNotIn("feedback", next(Path(tmp).rglob("*.json")).read_text("utf8"))

    def test_issue_pool_keeps_a_small_bound(self):
        rows = [
            task(
                number=n,
                html_url=f"{BASE}/issues/{n}",
                title="Pagination bug with a repeated cursor",
            )
            for n in range(1, 25)
        ]
        with patch.object(issues, "_read", return_value=rows) as api:
            candidates = list(issues._tasks(REPO, None, {}, DAY))
            self.assertEqual(len(candidates), 5)
            self.assertEqual(api.call_count, 1)
            self.assertIn("cursor", ideas.design(project(issue=candidates[0]), DAY)["task"])

    def test_assigned_closed_and_fake_issues(self):
        for bad in (
            dict(state="closed"),
            dict(locked=True),
            dict(assignees=[{}]),
            dict(assignee={"id": 1}),
            dict(pull_request={"url": "test"}),
            dict(labels=[{"name": "in progress"}]),
            dict(html_url="https://github.com/different/repo/issues/21"),
            dict(body="Please assign this to me. Expected output should contain a newline."),
            dict(title="Found a bug? Please open issues only for bugs."),
            dict(body="I have no idea what happened, please help me with the app."),
            dict(updated_at="2026-12-01"),
            dict(comments=90),
            dict(pinned=True),
        ):
            with self.subTest(bad=bad):
                self.assertIsNone(issues.assess(task(**bad), REPO, DAY))
        self.assertEqual(issues.assess(task(), REPO, DAY)["number"], 21)

    def test_claimed_or_incomplete_comments_do_not_qualify(self):
        for replies in (
            [],
            [{"body": "I'm working on it now"}],
            [{"body": "Can I take this?"}],
            [{"body": "我来处理一下。"}],
            [{"body": "Fixed by #33"}],
        ):
            with patch.object(issues, "_read", side_effect=[[task(comments=1)], replies]):
                self.assertFalse(list(issues._tasks(REPO, None, {}, DAY)))
        with patch.object(
            issues, "_read", side_effect=[[task(comments=1)], [{"body": "I see it too."}]]
        ):
            self.assertTrue(list(issues._tasks(REPO, None, {}, DAY)))

    def test_public_page_requires_current_public_unclaimed_task(self):
        self.assertTrue(issues._public_issue(page(), REPO, 21, DAY))
        for bad in (
            dict(assignedActors={"nodes": [{}]}),
            dict(linkedPullRequests={"nodes": [{}]}),
            dict(isPinned=True),
            dict(isPinned=False, locked=True),
            dict(totalCommentsCount=1),
            dict(status={"category": {"key": "in_progress"}}),
            dict(agentAssignments=[{}]),
            dict(repository=dict(nameWithOwner=REPO, isPrivate=True, isArchived=False)),
        ):
            self.assertFalse(issues._public_issue(page(**bad), REPO, 21, DAY))

    def test_public_fallback_never_receives_api_credentials(self):
        index = [
            dict(
                issue=dict(
                    number=21, title=task()["title"], state="OPEN", permalink=task()["html_url"]
                )
            )
        ]
        with (
            patch.object(issues, "_read", side_effect=issues.RateLimited),
            patch.object(issues, "_public_page", side_effect=[index, page()]) as fetch,
        ):
            item = issues.find(project(), None, DAY, {"Authorization": "Bearer unshared"})
            self.assertNotIn("unshared", str(fetch.call_args_list))
            self.assertEqual(item["issue"]["checked_via"], "GitHub 公开页")
        denied = requests.Response()
        denied.status_code = 403
        with (
            patch.object(issues, "_read", side_effect=requests.HTTPError(response=denied)),
            patch.object(issues, "_public_page") as fetch,
        ):
            self.assertNotIn("issue", issues.find(project(), None, DAY, {}))
            fetch.assert_not_called()

    def test_generic_readme_without_a_workflow_or_issue_cannot_qualify(self):
        with (
            patch.object(issues, "_read", return_value=[]),
            patch.object(issues.login, "github_access", return_value=None),
        ):
            result = shortlist([project()], preferences("关注智能体"), {}, DAY)
        self.assertEqual(result.picks, [])

    def test_a_failed_batch_does_not_hide_the_next_good_issue(self):
        projects = [project(title="demo/agent" + str(i), url=BASE + str(i)) for i in range(12)]

        def fetch(path, params, headers):
            if path == "demo/agent7/issues":
                return [task(html_url=BASE + "7/issues/21")]
            return []

        with (
            patch.object(issues, "_read", side_effect=fetch) as api,
            patch.object(issues.login, "github_access", return_value=None),
        ):
            result = shortlist(projects, preferences("关注智能体"), {}, DAY)
            self.assertEqual(len(result.picks), 1)
            self.assertEqual(result.picks[0]["issue"]["repo"], "demo/agent7")
            self.assertLessEqual(api.call_count, 9)

    def test_verified_issue_links_and_email(self):
        with (
            patch.object(issues, "_read", return_value=[task()]),
            patch.object(issues.login, "github_access", return_value=None),
        ):
            result = shortlist([project()], preferences("关注智能体"), {}, DAY)
        self.assertEqual(len(result.picks), 1)
        x = dict(result.picks[0], why="never copy private preferences to email")
        c = card(x, 0)
        self.assertIn(("Issue #21", task()["html_url"]), c["links"])
        self.assertIn(("README", BASE + "#readme"), c["links"])
        self.assertIn("#21", c["task"])
        self.assertIn("clipboard", c["task"])
        self.assertTrue({"blog", "work", "plan", "angle"}.isdisjoint(c))
        text, html = mail.render([x])
        for output in (text, html, _markdown([x], str(DAY))):
            self.assertNotIn("effort", c)
            self.assertNotIn(x["effort"], output)
            for field in ("clipboard", task()["html_url"]):
                self.assertIn(field, output)
        self.assertNotIn(x["why"], text + html)

    def test_company_gives_recent_evidence_and_effort(self):
        x = project(
            kind="company",
            date="2026-12-29",
            pushed="2027-01-06",
            title="demo/kernels",
            text="Bitwise-consistent kernels for LLM training and inference.",
        )
        result = shortlist([x], preferences("关注大厂和大模型"), {}, DAY)
        self.assertEqual(len(result.picks), 1)
        pick = result.picks[0]
        for word in ("2026-12-29", "2027-01-06", "逐位"):
            self.assertIn(word, pick["timely"])
        self.assertIn("兼容设备", pick["effort"])
        self.assertNotIn("未来", ideas.timing(dict(x, pushed="2028-01-01"), DAY, "检查时间"))
        self.assertNotIn("2028", ideas.timing(dict(x, pushed="2028-01-01"), DAY, "检查时间"))

    def test_no_repeated_tasks_across_different_sources(self):
        first = project(task="clipboard", score=25)
        second = project(url="https://example.org/unrelated", task="clipboard", score=33)
        self.assertEqual(len(core.complete([], [first, second])), 1)


class EditorialChecks(TestCase):
    def setUp(self):
        config = patch.object(models, "config", return_value={"mode": "api"})
        config.start()
        self.addCleanup(config.stop)
        self.profile = preferences("喜欢比赛和设计")

    def test_model_may_decline_every_item(self):
        with patch.object(models, "ask", return_value={"picks": []}) as ask:
            result = shortlist([contest()], self.profile, {}, DAY, use_model=True)
        ask.assert_called_once()
        self.assertEqual(result.picks, [])
        self.assertEqual(result.mode, "API 模型")

    def test_small_means_a_short_first_version_even_without_a_playground_label(self):
        def ranking(count):
            heavy = contest(
                title="Playground",
                task="Build an agent for real-time browser games.",
                text="Agent competition",
                participants=1,
            )
            light = contest(
                title="Employee attrition",
                task="Predict employee attrition.",
                text="Prediction competition",
                url="https://example.org/csv",
                participants=count,
            )
            p = dict(interests=["比赛"], feedback={"weights": {"small": 2}})
            return shortlist([heavy, light], p, {}, DAY).picks

        results = ranking(250000)
        self.assertEqual(results[0]["work_hours"], [3, 5])
        self.assertEqual(results[1]["work_hours"], [8, 12])
        self.assertIn("另留", results[0]["effort"])
        self.assertEqual([x["score"] for x in results], [x["score"] for x in ranking(1)])

    def test_no_gpu_is_not_a_systems_programming_project(self):
        item = project(title="Video editor", text="No GPU required. Works without CUDA.")
        self.assertFalse(core.rank([item], preferences("关注系统编程"), {}, DAY))

    def test_github_creation_is_distinct_from_retrieval(self):
        facts = card(project(source="GitHub 搜索"), 0)["facts"]
        self.assertIn("GitHub 搜索 · 建库于 " + str(DAY), facts)

    def test_model_cannot_insert_unverified_facts_in_reasons(self):
        for reason in (
            "这场比赛没有年龄限制，你可以报名。",
            "预计整场比赛只需要两天，报名前 1 月试试，2月4日截止。",
            "只要 1 小时就可以完成整场比赛。",
            "比赛允许单人参赛，最后可以拿到奖金。",
        ):
            with patch.object(models, "ask", return_value={"picks": [{"id": 0, "why": reason}]}):
                x = shortlist([contest()], self.profile, {}, DAY, use_model=True).picks[0]
                self.assertNotIn(reason, str(x))

    def test_incomplete_events_do_not_reach_the_model(self):
        with patch.object(models, "ask") as ask:
            result = shortlist(
                [contest(entry=""), contest(url="https://example.org/other", solo=None)],
                self.profile,
                {},
                DAY,
                use_model=True,
            )
        ask.assert_not_called()
        self.assertFalse(result.picks)

    def test_model_cannot_change_evidence_or_overwrite_with_fluff(self):
        weak = dict(
            id=0,
            work="做个小工具",
            plan="随便看看",
            intro="报名截止 2029-06-11",
            blog="试用",
            why="保证合并",
            hours=[0, 120],
            entry="2029-06-11",
            rules="https://wrong.example",
            issue={"number": 2},
        )
        with patch.object(models, "ask", return_value={"picks": [weak]}):
            result = shortlist([contest()], self.profile, {}, DAY, use_model=True)
        self.assertEqual(result.picks[0]["entry"], "2027-01-12")
        self.assertNotIn("wrong", str(result.picks))
        self.assertNotIn("2029", str(result.picks))
        self.assertIn("unit squares", result.picks[0]["task"])
        self.assertTrue({"work", "blog", "plan", "angle"}.isdisjoint(result.picks[0]))
        self.assertIn("小时", result.picks[0]["effort"])
        self.assertNotIn("issue", result.picks[0])

    def test_valid_new_domain_can_be_supplied_by_editor(self):
        item = contest(
            title="设计海报", task="制作一张可以适配不同纸张尺寸的海报。", text="设计比赛"
        )
        self.assertFalse(shortlist([item], self.profile, {}, DAY).picks)
        valid = dict(
            id=0,
            why="可以直接验证你喜欢的版式设计。",
            intro="制作一张在不同打印尺寸下都能对齐的中文海报。",
            hours=[2, 5],
        )
        with patch.object(models, "ask", return_value={"picks": [valid]}):
            pick = shortlist([item], self.profile, {}, DAY, use_model=True).picks[0]
            self.assertEqual(pick["why"], valid["why"])
            self.assertEqual(pick["intro"], item["task"])
            self.assertNotIn("_draft", pick)
            self.assertIn("2–5 小时", pick["effort"])
        for incomplete in (
            dict(valid, hours=[9, 1]),
            dict(valid, intro="看看文档"),
            dict(valid, why=""),
        ):
            with patch.object(models, "ask", return_value={"picks": [incomplete]}):
                self.assertFalse(shortlist([item], self.profile, {}, DAY, use_model=True).picks)
        with patch.object(models, "ask", side_effect=TimeoutError):
            self.assertFalse(shortlist([item], self.profile, {}, DAY, use_model=True).picks)


class FeedbackChecks(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "profile.json"
        path.write_text(json.dumps(preferences("喜欢智能体和音频")), encoding="utf8")
        self.box = Inbox(path)
        self.cards = [
            project(),
            contest(),
            project(title="Speech", url="https://example.org/speech", text="audio sample"),
        ]
        self.box.state.update(cards=self.cards, prepared={"target": "tomorrow"})

    def test_plain_language_is_deterministic_and_visible_after_restart(self):
        with (
            patch.object(models, "config", return_value={"mode": "api"}),
            patch.object(models, "ask") as ask,
        ):
            self.assertIn("普通 → 优先", self.box.reply("多推语音"))
            self.assertIn("优先 → 重点推荐", self.box.reply("多推语音"))
            self.assertIn("重点推荐 → 少推", self.box.reply("少推语音"))
            ask.assert_not_called()
        recovered = Inbox(self.box.profile)
        self.assertEqual(recovered.state["revision"], 3)
        self.assertNotIn("prepared", recovered.state)
        self.assertIn("少推", rows(recovered.p, recovered.state["feedback"])["关注"])
        self.assertIn("少推", recovered.state["adjustment"])
        self.assertNotIn("多推语音", str(recovered.state))
        self.assertFalse(recovered.state["feedback"]["hidden"])

    def test_bad_reference_is_atomic_and_never_teaches_wrong_topic(self):
        state = {"weights": {"agent": 2}}
        before = deepcopy(state)
        self.assertIn("没找到", respond("第一条看过了，第九条也看过了", state, self.cards))
        self.assertEqual(state, before)
        self.box.reply("第一条看过了，少推语音")
        self.assertEqual(self.box.state["feedback"]["hidden"], [BASE])
        self.assertEqual(self.box.state["feedback"]["weights"], {"audio": -2})

    def test_seen_without_dislike_and_explicit_reset(self):
        self.box.reply("第二条看过了")
        self.assertFalse(self.box.state["feedback"]["weights"])
        self.assertIn("Packing", self.box.state["adjustment"])
        self.assertIn("初始偏好", self.box.reply("重置偏好"))
        self.assertFalse(self.box.state["feedback"])

    def test_reply_to_old_mail_uses_its_own_numbering_and_invalidates_drafts(self):
        original = deepcopy(self.cards)
        self.box.state["cards"] = self.cards[:1]
        thread = {"cards": original, "seen": []}
        result = apply_reply(self.box, thread, "message", "收藏第三条，多推小比赛")
        self.assertIn("已收藏第3条", result)
        self.assertNotIn("prepared", self.box.state)
        self.assertIn("比赛", self.box.state["adjustment"])
        self.assertIn("略微靠前", self.box.state["adjustment"])
        self.assertIn("audio", effective(self.box.p, self.box.state)["saved_topics"])
        self.assertNotIn("多推小比赛", str(self.box.state))
        self.assertEqual(self.box.state["library"][0]["links"][0][1], original[-1]["url"])
        before = deepcopy(self.box.state)
        self.assertFalse(apply_reply(self.box, thread, "message", "收藏第三条，多推小比赛"))
        self.assertEqual(before, self.box.state)

    def test_change_during_generation_discards_stale_list(self):
        from nextpick.recommend import Selection

        def until_reply(*a, **kw):
            self.box.reply("多推音频")
            return Selection([project()], "本地规则", 1, 0, 0)

        with patch("nextpick.inbox.shortlist", side_effect=until_reply):
            self.assertIn("已丢弃", self.box.refresh(items=[project()], prepare=True))
        self.assertNotIn("prepared", self.box.state)
        self.assertNotIn("history", self.box.state)
