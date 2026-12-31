"""Rapid manual refreshes through the real discovery, cache and ranking paths."""

from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from nextpick import catalog, evidence, models, sources, transport
from nextpick.cli import save
from nextpick.inbox import Inbox


START = datetime.now().replace(hour=10, minute=30, second=0, microsecond=0)


def listings(prefix, total=3):
    return [
        dict(
            kind="repo",
            title=f"{prefix}-{i}",
            text="python audio source separation",
            url=f"https://example.org/{prefix}-{i}",
            date=str(START.date()),
            evidence="Separate an audio source",
        )
        for i in range(total)
    ]


class RapidRefreshTests(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.provider = Mock()
        self.enterContext(patch.dict(catalog.PROVIDERS, {"Demo": self.provider}, clear=True))
        self.enterContext(patch.dict(catalog.cache, {}, clear=True))
        self.org = self.enterContext(patch.object(sources, "company", return_value=[]))
        self.search = self.enterContext(patch.object(sources, "github", return_value=[]))
        self.enterContext(patch.object(models, "config", return_value={"mode": "local"}))
        self.enterContext(patch("requests.sessions.Session.request", side_effect=AssertionError))
        self.enterContext(patch("nextpick.login.github_access", side_effect=AssertionError))
        self.enterContext(patch("nextpick.mail.send", side_effect=AssertionError))
        self.box = self.account("first")

    def account(self, name):
        path = self.root / (name + ".json")
        save(path, dict(interests=["python", "audio"], companies=["Demo"], queries=["audio"]))
        return Inbox(path)

    def refresh(self, seconds, box=None):
        box = box or self.box
        now = START + timedelta(seconds=seconds)
        with (
            patch("time.time", return_value=now.timestamp()),
            patch("time.monotonic", return_value=1000 + seconds),
        ):
            box._generate(now=now, manual=True)
        return {item["title"] for item in box.state.get("cards", [])}

    def test_four_different_editions_share_the_list_until_it_expires(self):
        self.provider.return_value = listings("initial", 15)
        seen = set()
        for seconds in (0, 2, 6, 299):
            titles = self.refresh(seconds)
            self.assertEqual(len(titles), 3)
            self.assertTrue(seen.isdisjoint(titles))
            seen.update(titles)
        self.provider.assert_called_once()
        self.org.assert_called_once()
        self.assertEqual(self.search.call_count, 2)  # one repo search and one Issue search
        self.provider.return_value = listings("fresh")
        self.assertEqual(self.refresh(301), {"fresh-0", "fresh-1", "fresh-2"})
        self.assertEqual(self.provider.call_count, 2)
        self.assertEqual(self.org.call_count, 2)
        self.assertEqual(self.search.call_count, 4)

    def test_manual_cache_is_account_local(self):
        other = self.account("second")
        self.provider.return_value = listings("one", 6)
        self.refresh(0)
        self.provider.return_value = listings("two")
        self.assertEqual(self.refresh(1, other), {"two-0", "two-1", "two-2"})
        self.assertEqual(self.refresh(2), {"one-3", "one-4", "one-5"})
        self.assertEqual(self.provider.call_count, 2)

    def test_an_empty_run_can_be_retried_immediately(self):
        self.provider.side_effect = [[], listings("available")]
        self.assertFalse(self.refresh(0))
        self.assertEqual(self.refresh(1), {"available-0", "available-1", "available-2"})
        self.assertEqual(self.provider.call_count, 2)

    def test_unread_details_do_not_block_other_candidates_or_retry_in_a_loop(self):
        bad = dict(listings("blocked", 1)[0], url="https://github.com/demo/repo")
        bad.pop("evidence")
        self.provider.return_value = [bad]
        with patch.object(evidence, "enrich", side_effect=TimeoutError()) as read:
            self.refresh(0)
            self.assertIn("1 条详情未能核实", self.box.state["notice"])
            self.refresh(2)
            read.assert_called_once()
            self.refresh(61)
            self.assertEqual(read.call_count, 2)
        self.assertNotIn("blocked-0", self.box.file.read_text("utf8"))

    def test_limit_and_deliberate_model_pass_are_distinct_and_new_preferences_apply(self):
        self.provider.return_value = listings("first", 1)
        self.org.side_effect = transport.RateLimited()
        with (
            patch.object(sources, "company_search", side_effect=transport.RateLimited()),
            patch.object(models, "config", return_value={"mode": "api"}),
            patch.object(models, "select", return_value=[]) as select,
        ):
            self.refresh(0)
            self.assertIn("GitHub 请求限流", self.box.state["notice"])
            self.assertIn("模型未选中", self.box.state["notice"])
            self.assertEqual(self.box.state["last_check"]["listings"], 1)
            self.refresh(1)
            select.assert_called_once()
            self.box.state["revision"] = 1
            self.refresh(2)
            self.assertEqual(select.call_count, 2)
            self.provider.assert_called_once()

    def test_explicit_source_check_replaces_fresh_list(self):
        self.provider.side_effect = [listings("old"), listings("new")]
        self.refresh(0)
        with (
            patch("time.time", return_value=START.timestamp()),
            patch("time.monotonic", return_value=1000),
        ):
            catalog.check("Demo", root=self.box.root, refresh=True)
        self.assertEqual(self.refresh(1), {"new-0", "new-1", "new-2"})
        self.assertEqual(self.provider.call_count, 2)
        self.org.assert_called_once()
