"""Company releases require published evidence, interfaces or an open task."""

from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from bs4 import BeautifulSoup

from nextpick import (
    accounts,
    company,
    evidence,
    feedback,
    issues,
    mail,
    material,
    models,
    preferences,
)
from nextpick.cli import _markdown
from nextpick.inbox import card, message
from nextpick.mail_reply import apply_reply
from nextpick.recommend import shortlist

TODAY = date(2027, 1, 7)
REQUEST = "大厂新库要有点说法，要么能写博客，要么能做项目，不看论文配套库"
URL = "https://github.com/sample/"
REPORT = """
<p>Serving throughput and P99 latency at the same request rate.</p>
<p>Baseline latency 12 ms vs. our backend 10 ms.</p>
<a href="/sample/lib/blob/main/benchmarks/results.md">Results</a>
"""
TOOL = """
<p>A Python CLI can extract a table from a PDF file and export CSV.</p>
<pre>tables extract invoice.pdf --output table.csv</pre>
<a href="/sample/lib/blob/main/examples/extract.py">Example</a>
"""


def listing(name="lib", **kwargs):
    return dict(
        dict(
            title="sample/" + name,
            url=URL + name,
            date=str(TODAY),
            kind="company",
            text="Python library for data processing.",
        ),
        **kwargs,
    )


def page(body):
    return BeautifulSoup("<article>" + body + "</article>", "html.parser")


def task(**kwargs):
    return dict(
        dict(
            title="Bug: CLI prints an incorrect --version flag",
            number=18,
            html_url=URL + "lib/issues/18",
            state="open",
            assignees=[],
            comments=0,
            body="Steps to reproduce: run the CLI with --version. Expected the installed version, but got a placeholder.",
            labels=[dict(name="good first issue")],
            updated_at=str(TODAY),
            created_at=str(TODAY),
        ),
        **kwargs,
    )


class CompanyPreferences(TestCase):
    def test_informal_and_unrelated_mentions_do_not_activate_filter(self):
        for text in (
            "我想做大厂项目",
            "不看大厂项目，我想做项目",
            "大厂项目少推点，我之前是写博客的",
            "想看大厂开源，比赛最好能写博客",
            "我能写一个更新库存的工具",
        ):
            with self.subTest(text=text):
                self.assertIsNone(company.instruction(text)[0])
        for msg in (
            "想看能写文章的大厂新库",
            "大厂开源项目要能独立做出作品",
            "新库里跳过论文配套代码",
        ):
            self.assertTrue(company.instruction(msg)[0])

    def test_pronoun_needs_matching_context(self):
        msg = "这个库要有点说法，要么能写文章，要么可以做项目"
        self.assertIsNone(company.instruction(msg, [listing(kind="contest")])[0])
        self.assertTrue(company.instruction(msg, [listing()])[0])

    def test_registration_is_personal_and_compact(self):
        p = accounts.preferences("会 Python，想看数据工程，" + REQUEST + "，少推多模态")
        self.assertTrue(company.enabled(p))
        rows = preferences.rows(p)
        self.assertEqual(rows["关注"].count("大厂"), 1)
        self.assertIn(company.LABEL, rows["关注"])
        self.assertIn("多模态（少推）", rows["关注"])
        self.assertIn("数据工程", rows["关注"])
        self.assertIn("Python", rows["技能"])
        self.assertNotIn("论文", p["avoid"])
        other = accounts.preferences("关注大厂开源和数据工程")
        self.assertFalse(company.enabled(other))
        self.assertNotIn(company.LABEL, preferences.rows(other)["关注"])
        self.assertIsNone(company.instruction("我想写技术博客和做项目")[0])
        self.assertFalse(company.enabled(accounts.preferences("关注大厂，想多看小比赛")))

    def test_reply_changes_the_next_screening_and_can_be_reversed(self):
        p = accounts.preferences("喜欢数据工程")
        f = {"weights": {"kw:模型训练": 2}}
        feedback.respond(REQUEST + "，少推多模态", f, [], profile=p)
        q = preferences.effective(p, {"feedback": f})
        self.assertTrue(company.enabled(q))
        self.assertIn("大厂新库", q["interests"])
        self.assertIn("模型训练（优先）", preferences.rows(q)["关注"])
        self.assertIn("多模态（少推）", preferences.rows(q)["关注"])
        feedback.respond("大厂新库恢复普通", f, [], profile=p)
        self.assertFalse(company.enabled(p, f))
        self.assertNotIn(company.LABEL, preferences.rows(p, f)["关注"])
        self.assertEqual(f["weights"]["kw:模型训练"], 2)

    def test_mail_reply_is_idempotent_and_drops_prepared_brief(self):
        p = accounts.preferences("喜欢大厂开源和数据工程")
        box = SimpleNamespace(p=p, state={"prepared": {"cards": []}})
        thread = {"seen": [], "cards": []}
        apply_reply(box, thread, "id", REQUEST)
        self.assertIn(company.LABEL, box.state["adjustment"])
        self.assertNotIn("prepared", box.state)
        self.assertEqual(box.state["revision"], 1)
        apply_reply(box, thread, "id2", REQUEST)
        self.assertEqual(box.state["revision"], 1)
        self.assertEqual(preferences.rows(p, box.state["feedback"])["关注"].count("大厂"), 1)


class Screening(TestCase):
    def setUp(self):
        self.profile = dict(accounts.preferences(REQUEST), companies=["sample"])
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(issues.login, "github_access", return_value=None))
        self.api = self.enterContext(patch.object(issues, "_read", return_value=[]))
        self.read = self.enterContext(patch.object(evidence, "read", return_value=page(REPORT)))
        self.enterContext(patch.object(models, "config", return_value={"mode": "api"}))
        self.ask = self.enterContext(patch.object(models, "ask", return_value={"picks": []}))

    def run_list(self, *items, model=False):
        return shortlist(
            list(items) or [listing()], self.profile, {}, TODAY, root=self.root, use_model=model
        )

    def test_comparison_keeps_published_metrics_without_added_instructions(self):
        (x,) = self.run_list().picks
        self.assertIn("P99", x["timely"])
        self.assertIn("小时", x["effort"])
        self.assertTrue({"work", "blog", "angle", "plan"}.isdisjoint(x))
        self.assertNotIn("issue", x)
        self.assertIn(
            ("对照数据", URL + "lib/blob/main/benchmarks/results.md"), card(x, 0)["links"]
        )
        for output in (*mail.render([x]), message([x], str(TODAY)), _markdown([x], str(TODAY))):
            self.assertIn("P99", output)
            self.assertNotIn("个人作品", output)
            self.assertNotIn("博客选题", output)

    def test_tool_shows_published_interface(self):
        self.read.return_value = page(TOOL)
        (x,) = self.run_list().picks
        self.assertTrue(all(v in x["timely"] for v in ("PDF", "CSV")))
        self.assertTrue({"work", "blog", "angle", "plan"}.isdisjoint(card(x, 0)))
        for output in (*mail.render([x]), message([x], str(TODAY)), _markdown([x], str(TODAY))):
            self.assertIn("CSV", output)
            self.assertNotIn("博客选题", output)
            self.assertNotIn("初探", output)

    def test_markdown_fallback_preserves_real_interfaces(self):
        self.read.return_value = None
        doc = b"Python CLI to extract tables from a multi-page PDF.\n\x60\x60\x60sh\ntables extract invoice.pdf --output table.csv\n\x60\x60\x60\n"
        with patch.object(evidence, "_download", return_value=doc):
            (x,) = self.run_list().picks
        self.assertEqual(x["opportunity"], "tool")
        self.assertIn("PDF", x["timely"])

    def test_imports_and_file_names_are_not_a_workflow(self):
        html = page(
            "<p>A Python library for training data. See our new demo.</p><pre>import json\nexport DATA=test.csv</pre>"
        )
        self.assertNotIn("workflow", material.from_page(html, "sample/lib"))

    def test_can_analyse_published_results_without_access_to_the_hardware(self):
        self.read.return_value = page("""
        <p>Bitwise-consistent training and inference compare log probabilities from rollout and training.
        Distributed training requires 8 GPUs. We compare floating-point reduction order.</p>
        <p>Baseline execution time 15 ms vs. our backend 12 ms.</p>
        <a href="/sample/lib/blob/main/experiments/report.md">Results</a>
        <a href="/sample/lib/blob/main/examples/check.py">Numerical check</a>""")
        (x,) = self.run_list().picks
        self.assertIn("对数概率", x["timely"])
        self.assertNotIn("首版", x["effort"])
        self.assertEqual([k for k, v in company.links(x)], ["对照数据", "官方示例"])

    def test_published_scores_can_support_independent_projects(self):
        self.read.return_value = page("""
        <p>Rank compression ratios by harmonic mean across corpora compared with a baseline.</p>
        <p>Reference runs in results/*.json include per-corpus compression ratio.</p>
        <a href="/sample/lib/tree/main/results">Results</a>""")
        (x,) = self.run_list().picks
        self.assertIn("语料", x["timely"])
        self.assertIn("调和平均", x["timely"])
        self.assertNotIn("blog", x)

    def test_project_from_model_requires_io_related_to_a_real_example(self):
        self.read.return_value = page("""
        <p>This CLI can convert Parquet columns to JSON data.</p>
        <pre>table convert rows.parquet --out rows.json</pre>""")
        valid = dict(
            id=0,
            intro="这个命令行程序把 Parquet 表格转为 JSON 记录。",
            why="方便检查大整数转换带来的精度损失。",
            now="仓库有从列式表格导出记录的命令，方便核对整数精度。",
            hours=[2, 4],
        )
        self.ask.return_value = {"picks": [valid]}
        (x,) = self.run_list(model=True).picks
        self.assertNotIn("blog", card(x, 0))
        self.assertEqual(x["intro"], valid["intro"])
        self.ask.return_value = {
            "picks": [
                dict(
                    valid,
                    intro="自动提取语音文件中的时间信息，输出文字稿和字幕。",
                )
            ]
        }
        self.assertFalse(self.run_list(model=True).picks)

    def test_design_tradeoff_needs_an_actual_test_and_a_matching_explanation(self):
        text = "<p>Unlike eager buffering, the parser uses streaming to bound memory.</p>"
        proof = '<a href="/sample/lib/blob/main/tests/streaming.py">Tests</a>'
        self.assertNotIn("design", material.from_page(page(text), "sample/lib"))
        self.read.return_value = page(text + proof)
        model = dict(
            id=0,
            intro="这个解析器用分段读入的方式控制内存使用量。",
            why="小机器上也需要解析大文件。",
            now="现有的 streaming 测试覆盖了分块读入的内存边界。",
            hours=[3, 4],
        )
        self.ask.return_value = {"picks": [model]}
        (x,) = self.run_list(model=True).picks
        self.assertIn("测试用例", dict(card(x, 0)["links"]))
        self.assertIn("streaming", x["timely"])

    def test_paper_beyond_the_excerpt_does_not_reenter_via_trending(self):
        self.read.return_value = page(
            TOOL + "<p>" + ("A detailed description. " * 100) + "</p><h2>Reproduce our paper</h2>"
        )
        result = self.run_list(
            listing(stars=400000), listing(kind="repo", source="GitHub 周榜"), model=True
        )
        self.assertEqual(result.picks, [])
        self.assertEqual(result.screened, 1)
        self.api.assert_not_called()
        self.ask.assert_not_called()

    def test_citation_alone_is_not_a_paper_release(self):
        self.read.return_value = page(
            REPORT + "<h2>Citation</h2><p>See also an unrelated paper on arXiv.</p>"
        )
        self.assertEqual(len(self.run_list().picks), 1)
        self.assertTrue(material.paper("Official code for our CVPR paper"))
        self.assertTrue(material.paper("这是论文配套代码和模型权重。"))

    def test_not_upstream(self):
        result = self.run_list(
            listing(url=URL + "copy"),
            listing(title="other/lib", url="https://github.com/other/lib"),
            listing(private=True),
        )
        self.assertEqual(result.screened, 0)
        self.read.assert_not_called()

    def test_copies_and_inactive_listings_never_pass_as_upstream(self):
        for flag in ("disabled", "archived", "fork", "private"):
            self.assertFalse(company.source(listing(**{flag: True}), self.profile))

    def test_real_design_decision_with_evidence(self):
        self.read.return_value = page("""
        <p>Unlike buffering the entire input, the UTF-8 decoder works on a stream.</p>
        <a href="/sample/lib/blob/main/tests/decoder.py">Tests</a>""")
        (x,) = self.run_list().picks
        self.assertIn("流式解码", x["timely"])
        self.assertIn("测试用例", dict(card(x, 0)["links"]))
        self.assertNotIn("work", x)

    def test_unrelated_or_malformed_links_are_discarded(self):
        body = (
            REPORT
            + """
        <a href="https://[bad">bad</a>
        <a href="/other/lib/blob/main/examples/compare.py">fork</a>
        <a href="/sample/lib/blob/main/examples/../secrets">outside</a>
        <a href="https://test.invalid/sample/lib/blob/main/tests/check.py">test</a>"""
        )
        data = material.from_page(page(body), "sample/lib")
        self.assertEqual(data["links"], {"report": URL + "lib/blob/main/benchmarks/results.md"})

    def test_massive_popularity_and_generic_demo_do_not_reach_the_model(self):
        self.read.return_value = page(
            "<p>New AI agent available today. Just run this demo.</p><pre>pip install sample</pre>"
        )
        self.api.return_value = [task(title="License question about example snippets in README")]
        result = self.run_list(listing(stars=100000), model=True)
        self.assertEqual(result.picks, [])
        self.ask.assert_not_called()

    def test_heavy_equipment_and_claimed_issues_are_not_entry_points(self):
        self.read.return_value = page(TOOL + "<p>The example requires an A100 GPU cluster.</p>")
        self.api.return_value = [
            task(assignees=[{"login": "person"}]),
            task(
                number=19,
                html_url=URL + "lib/issues/19",
                body="Expected output requires 8 GPUs for our example batch.",
            ),
        ]
        self.assertEqual(self.run_list().picks, [])

    def test_verified_small_task_is_also_a_project(self):
        self.read.return_value = page("<p>A command line application to process data.</p>")
        self.api.return_value = [task()]
        (x,) = self.run_list().picks
        self.assertIn("--version", x["task"])
        self.assertEqual(x["work_hours"], [2, 3])
        self.assertIn(("Issue #18", URL + "lib/issues/18"), card(x, 0)["links"])

    def test_allowed_to_look_beyond_paper_heavy_first_pass(self):
        self.read.side_effect = lambda url: page(
            TOOL
            if url.endswith("useful")
            else REPORT
            if url.endswith("lib")
            else "<p>Official implementation of our paper.</p>"
        )
        result = self.run_list(
            listing(), *(listing("paper" + str(i)) for i in range(5)), listing("useful")
        )
        self.assertEqual({x["title"] for x in result.picks}, {"sample/lib", "sample/useful"})
        self.assertEqual(result.screened, 7)

    def test_attached_evidence_survives_cache_but_is_not_model_instructions(self):
        first = self.run_list().picks
        self.assertEqual(len(first), 1)
        self.ask.return_value = {"picks": [{"id": 0, "work": "改写成大模型通用体验展示页"}]}
        result = self.run_list(model=True)
        self.assertEqual(result.picks[0]["timely"], first[0]["timely"])
        self.assertNotIn("work", result.picks[0])
        sent = self.ask.call_args.args[2]["items"][0]
        self.assertIn("comparison", sent["material"])
        self.assertNotIn("links", sent["material"])
        self.assertTrue({"sample_work", "sample_plan", "sample_blog"}.isdisjoint(sent))
        self.assertEqual(self.read.call_count, 1)
        self.ask.return_value = {"picks": []}
        self.assertFalse(self.run_list(model=True).picks)
        self.ask.side_effect = ValueError("unavailable")
        self.assertEqual(self.run_list(model=True).picks, first)

    def test_model_cannot_bypass_metrics_or_add_instructions(self):
        self.read.return_value = page(REPORT.replace("throughput and P99", "median"))
        (local,) = self.run_list().picks
        self.assertEqual(local["opportunity"], "comparison")
        self.assertIn("延迟", local["timely"])
        self.assertNotIn("issue", local)
        answer = dict(
            id=0,
            intro="这套后端给出了相同请求速率时两种配置的延迟数据。",
            why="能检查服务等待时间的变化。",
            now="仓库附带相同请求速率下测得的延迟基线结果。",
            hours=[2, 4],
        )
        self.ask.return_value = {"picks": [answer]}
        (x,) = self.run_list(model=True).picks
        self.assertIn("2–4 小时", x["effort"])
        self.assertEqual(x["intro"], answer["intro"])
        for override in (
            dict(intro="建议你跑通官方示例，再做一个图表页面，用公开报告的延迟对比运行效果。"),
            dict(
                intro="该模型给出了不同输入下的准确率与压缩率。",
                now="报告反映的是不同语料和模型的压缩率。",
            ),
            dict(hours=[0, 400]),
            dict(why="", intro=""),
        ):
            self.ask.return_value = {"picks": [dict(answer, **override)]}
            self.assertFalse(self.run_list(model=True).picks)
