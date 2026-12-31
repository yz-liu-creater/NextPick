"""Exercise repository recommendations without relying on a live GitHub account."""

from datetime import date
from unittest import TestCase
from unittest.mock import patch

from bs4 import BeautifulSoup
import requests

from nextpick import evidence, issues, mail, models
from nextpick.cli import _markdown
from nextpick.inbox import card
from nextpick.recommend import shortlist


DAY = date(2027, 1, 8)
URL = "https://github.com/demo/stream"
PROFILE = {"interests": ["data", "开源项目"], "goal": "portfolio"}
TOOL = """
<p>This CLI converts Parquet records to JSON for downstream services.</p>
<pre>stream convert orders.parquet --out orders.json</pre>
<a href="/demo/stream/blob/main/examples/convert.py">Example</a>"""
COMPARISON = """
<p>Serving throughput and P99 latency at equal request rates.</p>
<p>Baseline latency 13 ms vs. buffered mode 8 ms.</p>
<a href="/demo/stream/blob/main/benchmarks/report.md">Report</a>"""
DESIGN = """
<p>Unlike buffering all data, this decoder reads UTF-8 characters from a stream.</p>
<a href="/demo/stream/blob/main/tests/decoder.py">Tests</a>"""


def listing(**changes):
    return dict(
        dict(kind="repo", title="demo/stream", url=URL, date=str(DAY), text="Data processing CLI"),
        **changes,
    )


def task(**changes):
    return dict(
        dict(
            title="Bug: CLI prints an incorrect --version flag",
            body="Steps to reproduce: run the CLI with --version. Expected the installed version.",
            html_url=URL + "/issues/8",
            number=8,
            state="open",
            created_at=str(DAY),
            updated_at=str(DAY),
            labels=[{"name": "good first issue"}],
            assignees=[],
            comments=0,
        ),
        **changes,
    )


class RepoOpportunities(TestCase):
    def setUp(self):
        self.read = self.enterContext(patch.object(evidence, "read"))
        self.raw = self.enterContext(patch.object(evidence, "_download", return_value=b""))
        self.enterContext(patch.object(issues.login, "github_access", return_value=None))
        self.api = self.enterContext(patch.object(issues, "_read", return_value=[]))
        self.enterContext(patch.object(models, "config", return_value={"mode": "api"}))
        self.ask = self.enterContext(patch.object(models, "ask", return_value={"picks": []}))

    def screen(self, html=TOOL, *, model=False, **changes):
        self.read.return_value = (
            BeautifulSoup("<article>" + html + "</article>", "html.parser") if html else None
        )
        return shortlist([listing(**changes)], PROFILE, {}, DAY, use_model=model).picks

    def test_independent_paths_with_no_issues(self):
        for html, route, link in (
            (TOOL, "tool", "官方示例"),
            (COMPARISON, "comparison", "对照数据"),
            (DESIGN, "design", "测试用例"),
        ):
            with self.subTest(route=route):
                (pick,) = self.screen(html)
                self.assertEqual(pick["opportunity"], route)
                self.assertEqual(pick["family"], "repo")
                self.assertNotIn("issue", pick)
                entry = card(pick, 0)
                links = dict(entry["links"])
                self.assertEqual(links["README"], URL + "#readme")
                self.assertTrue(links[link].startswith(URL + "/blob/"))
                for text in (str(entry), *mail.render([pick]), _markdown([pick], str(DAY))):
                    self.assertNotIn("Issue #", text)
                    self.assertNotIn("/issues/", text)
                    self.assertNotIn("博客选题", text)

    def test_company_without_special_preferences_can_use_the_same_project_evidence(self):
        (pick,) = self.screen(kind="company")
        self.assertEqual(pick["opportunity"], "tool")
        self.assertNotIn("issue", pick)
        self.assertEqual(pick["family"], "company")

    def test_claimed_task_and_unavailable_api_do_not_hide_the_tool(self):
        self.api.return_value = [task(assignees=[{"login": "taken"}])]
        (claimed,) = self.screen()
        self.api.side_effect = requests.Timeout()
        self.enterContext(patch.object(issues, "_public_page", side_effect=ValueError))
        (offline,) = self.screen()
        for pick in (claimed, offline):
            self.assertEqual(pick["opportunity"], "tool")
            self.assertNotIn("issue", pick)

    def test_rate_limited_optional_issue_needs_no_public_page_or_retry(self):
        self.api.side_effect = issues.RateLimited()
        with patch.object(issues, "_public_page") as public:
            (pick,) = self.screen()
        public.assert_not_called()
        self.assertNotIn("unverified", pick)
        self.assertNotIn("issue", pick)
        self.assertEqual(pick["opportunity"], "tool")

    def test_verified_issue_improves_the_same_repository(self):
        (before,) = self.screen()
        self.api.return_value = [task()]
        (after,) = self.screen()
        self.assertGreater(after["score"], before["score"])
        self.assertIn(("Issue #8", URL + "/issues/8"), card(after, 0)["links"])

    def test_data_loading_and_query_examples_work_without_a_ticket_or_a_file_conversion(self):
        for code in (
            'rows = load_dataset("demo/weather", split="train")',
            'hits = index.search("rainfall in May")',
            'rows = Dataset("weather").observations()',
        ):
            html = f"<p>This Python SDK provides access to weather datasets.</p><pre>{code}</pre>"
            (pick,) = self.screen(html)
            self.assertEqual(pick["opportunity"], "tool")
            self.assertIn(code, pick["material"]["workflow"])

    def test_failed_issue_search_does_not_consume_the_separate_repo_listing(self):
        self.read.return_value = BeautifulSoup("<article>" + TOOL + "</article>", "html.parser")
        self.api.side_effect = lambda path, *args: (
            task(state="closed") if path.endswith("/8") else []
        )
        old = listing(kind="issue", url=URL + "/issues/8", text="Data processing CLI")
        result = shortlist([old, listing()], PROFILE, {}, DAY)
        (pick,) = result.picks
        self.assertEqual(pick["url"], URL)
        self.assertNotIn("issue", pick)

    def test_raw_markdown_tradeoff_links_stay_with_the_repository(self):
        text = "Unlike buffering the whole file, streaming limits memory usage."
        for link in ("https://other.example/tests/a.py", "../tests/a.py"):
            self.assertFalse(self.screen(evidence=text + "\n[Proof](" + link + ")"))
        (pick,) = self.screen(evidence=text + "\n[Proof](./tests/stream.py)")
        self.assertEqual(pick["opportunity"], "design")
        self.assertIn(("测试用例", URL + "/blob/HEAD/tests/stream.py"), card(pick, 0)["links"])

    def test_editor_cannot_invent_a_ticket(self):
        self.ask.return_value = {
            "picks": [dict(id=0, intro="该仓库已开放新人任务，附有待认领的 Issue。")]
        }
        (pick,) = self.screen(model=True)
        self.assertNotIn("待认领", str(card(pick, 0)))
        self.assertNotIn("issue", pick)

    def test_promotion_and_paper_code_alone_do_not_pass(self):
        for body in (
            "<p>Popular AI data platform. Try our demo today!</p><pre>pip install stream</pre>",
            "<p>Official code for our paper. Reproduce the paper results.</p>" + TOOL,
        ):
            with self.subTest(body=body[:25]):
                self.assertEqual(self.screen(body, stars=100000, model=True), [])
        self.ask.assert_not_called()

    def test_closed_direct_issue_is_not_a_repository_recommendation(self):
        self.api.return_value = task(state="closed")
        self.assertEqual(self.screen(kind="issue", url=URL + "/issues/8", model=True), [])
        self.assertEqual(self.screen(kind="repo", url=URL + "/issues/8", model=True), [])
        self.ask.assert_not_called()

    def test_raw_markdown_preserves_real_relative_links(self):
        self.raw.return_value = (
            b"Unlike reading the full file, the stream parser uses a bounded buffer.\n"
            b"[Proof](tests/parse.py)\n"
        )
        (pick,) = self.screen(None)
        self.assertIn(("测试用例", URL + "/blob/HEAD/tests/parse.py"), card(pick, 0)["links"])

    def test_raw_readme_and_editor_keep_real_workflow(self):
        self.raw.return_value = (
            b"This CLI converts Parquet records to JSON.\n```sh\n"
            b"stream convert orders.parquet --out orders.json\n```\n"
        )
        self.ask.return_value = {
            "picks": [
                dict(
                    id=0,
                    intro="这个命令行工具能将 Parquet 记录转换为 JSON 文件。",
                    why="支持将列式表格导出为便于阅读的文本记录。",
                    hours=[2, 4],
                )
            ]
        }
        (pick,) = self.screen(None, model=True)
        self.ask.assert_called_once()
        (sent,) = self.ask.call_args.args[2]["items"]
        self.assertEqual(sent["opportunity"], "tool")
        self.assertIn("orders.parquet", str(sent["material"]["workflow"]))
        self.assertFalse(sent.get("issue"))
        self.assertNotIn("issue", pick)
