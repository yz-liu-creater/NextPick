"""Network failures and restarts using synthetic public responses only."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta, datetime
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import Mock, patch

import requests

from nextpick import catalog, discovery, snapshots, transport, models, sources
from nextpick.cli import save
from nextpick.inbox import Inbox


def row(name="project", **values):
    return dict(
        dict(title=name, url="https://example.org/" + name, kind="repo", date=str(date.today())),
        **values,
    )


def response(code=200, **headers):
    resp = Mock(status_code=code, headers=headers)
    if code >= 400:
        resp.raise_for_status.side_effect = requests.HTTPError("private explanation", response=resp)
    return resp


class TransportTests(unittest.TestCase):
    def setUp(self):
        transport._cooldown.clear()
        self.addCleanup(transport._cooldown.clear)
        p = patch("nextpick.transport.time.sleep")
        self.sleep = p.start()
        self.addCleanup(p.stop)

    def test_retry_once_on_timeout_and_temporary_status(self):
        for first in [requests.Timeout(), requests.ConnectionError(), response(502)]:
            with (
                self.subTest(first=first),
                patch("requests.get", side_effect=[first, response()]) as call,
            ):
                result = transport.get("https://example.org/list", timeout=3)
                self.assertEqual(result.status_code, 200)
                self.assertEqual(call.call_count, 2)
                self.assertEqual(call.call_args.kwargs["timeout"], 3)
        self.assertEqual(self.sleep.call_count, 3)

    def test_no_retry_for_bad_tls_or_auth(self):
        with patch("requests.get", side_effect=requests.exceptions.SSLError()) as call:
            self.assertRaises(requests.exceptions.SSLError, transport.get, "https://example.org")
            call.assert_called_once()
        for status in (401, 403, 404):
            with patch("requests.get", return_value=response(status)) as call:
                self.assertEqual(transport.get("https://example.org").status_code, status)
                call.assert_called_once()
        self.sleep.assert_not_called()

    def test_retry_after_does_not_block_other_hosts_or_github_core(self):
        limited = response(429, **{"Retry-After": "45"})
        query = "https://api.github.com/search/issues"
        with patch(
            "requests.get", side_effect=[limited, response(), response(), response()]
        ) as call:
            with patch("time.monotonic", return_value=50):
                self.assertRaises(transport.RateLimited, transport.get, query)
                self.assertRaises(transport.RateLimited, transport.get, query)
                call.assert_called_once()
                self.assertEqual(
                    transport.get("https://api.github.com/orgs/example").status_code, 200
                )
                self.assertEqual(transport.get("https://example.org").status_code, 200)
            with patch("time.monotonic", return_value=96):
                self.assertEqual(transport.get(query).status_code, 200)
        self.sleep.assert_not_called()
        limited.close.assert_called_once()

    def test_last_github_result_starts_cooldown_only_for_that_token_and_resource(self):
        final = response(200, **{"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1060"})
        org = "https://api.github.com/orgs/demo/repos"
        search = "https://api.github.com/search/repositories"
        first = {"Authorization": "Bearer example-first"}
        second = {"Authorization": "Bearer example-second"}
        with (
            patch("requests.get", side_effect=[final, response(), response(), response()]) as call,
            patch("time.time", return_value=1000),
            patch("time.monotonic", return_value=1) as clock,
        ):
            self.assertIs(transport.get(org, headers=first), final)
            final.close.assert_not_called()
            self.assertRaises(transport.RateLimited, transport.get, org, headers=first)
            self.assertEqual(transport.get(org, headers=second).status_code, 200)
            self.assertEqual(transport.get(search, headers=first).status_code, 200)
            self.assertNotIn("example-first", str(transport._cooldown))
            clock.return_value = 61
            self.assertEqual(transport.get(org, headers=first).status_code, 200)
            self.assertEqual(call.call_count, 4)

    def test_error_reports_have_no_raw_message(self):
        for exc in (
            ValueError("sensitive"),
            requests.Timeout("sensitive"),
            requests.HTTPError("sensitive", response=response(403)),
            RuntimeError("sensitive"),
        ):
            self.assertNotIn("sensitive", snapshots.problem(exc))


class DiskCacheTests(unittest.TestCase):
    def setUp(self):
        d = TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = Path(d.name)
        catalog.cache.clear()
        self.addCleanup(catalog.cache.clear)

    def test_listings_survive_restart_but_expire(self):
        snapshot = snapshots.load(self.root, "query", lambda: [row()])
        read = Mock(side_effect=requests.Timeout("private token"))
        with patch("time.time", return_value=snapshot.stamp + 310):
            rescued = snapshots.load(self.root, "query", read)
            self.assertTrue(rescued.stale)
            self.assertEqual(rescued.error, "读取超时")
            self.assertIn("cached_on", next(snapshots.entries(rescued)))
            self.assertFalse(snapshots.load(self.root / "another", "query", read).rows)
        with patch("time.time", return_value=snapshot.stamp + 86400):
            self.assertFalse(snapshots.load(self.root, "query", read).available)
        self.assertNotIn("private", snapshots._path(self.root, "query").read_text("utf8"))

    def test_successful_empty_clears_previous_snapshot(self):
        snapshots.load(self.root, "query", lambda: [row()])
        empty = snapshots.load(self.root, "query", lambda: [], refresh=True)
        self.assertTrue(empty.available)
        self.assertEqual(empty.rows, [])
        self.assertFalse(
            snapshots.load(self.root, "query", Mock(side_effect=OSError()), refresh=True).rows
        )

    def test_a_forced_refresh_in_the_same_clock_tick_still_reads(self):
        with patch("time.time", return_value=1700000000):
            snapshots.load(self.root, "query", lambda: [row()])
            empty = snapshots.load(self.root, "query", list, refresh=True)
            self.assertEqual(empty.rows, [])
            failed = Mock(side_effect=requests.HTTPError(response=response(401)))
            self.assertEqual(
                snapshots.load(self.root, "query", failed, refresh=True).error, "需授权"
            )
            self.assertFalse(snapshots._path(self.root, "query").exists())

    def test_only_an_overlapping_refresh_can_be_shared(self):
        key = (snapshots._path(self.root, "query"), "query")
        entered = threading.Event()
        release = threading.Event()

        def read():
            entered.set()
            self.assertTrue(release.wait(4))
            return [row()]

        first, second = Mock(side_effect=read), Mock(return_value=[])
        with ThreadPoolExecutor(2) as workers:
            f = workers.submit(snapshots.load, self.root, "query", first, refresh=True)
            self.assertTrue(entered.wait(2))
            g = workers.submit(snapshots.load, self.root, "query", second, refresh=True)
            for _ in range(200):
                with snapshots._guard:
                    if snapshots._locks[key].count == 2:
                        break
                release.wait(0.005)
            release.set()
            self.assertEqual(f.result().rows, g.result().rows)
        second.assert_not_called()
        self.assertFalse(snapshots._locks)
        self.assertFalse(snapshots.load(self.root, "query", second, refresh=True).rows)
        second.assert_called_once()

    def test_unauthorized_cannot_reuse_previous_data(self):
        snapshots.load(self.root, "query", lambda: [row()])
        failed = Mock(side_effect=requests.HTTPError(response=response(401)))
        result = snapshots.load(self.root, "query", failed, refresh=True)
        self.assertEqual(result.error, "需授权")
        self.assertFalse(result.rows)
        self.assertFalse(snapshots.load(self.root, "query", failed).rows)

    def test_corrupt_cache_does_not_block_fresh_rows(self):
        snapshots.load(self.root, "query", lambda: [row()])
        path = snapshots._path(self.root, "query")
        path.write_text("{oops", "utf8")
        snapshot = snapshots.load(self.root, "query", lambda: [row("live")])
        self.assertEqual(snapshot.rows[0]["title"], "live")
        self.assertEqual(json.loads(path.read_text("utf8"))["rows"], snapshot.rows)
        self.assertFalse(list(path.parent.glob("*.tmp")))

    def test_duplicate_concurrent_requests_share_a_single_call(self):
        entered = threading.Event()
        release = threading.Event()

        def read():
            entered.set()
            release.wait(3)
            return [row()]

        call = Mock(side_effect=read)
        with ThreadPoolExecutor(2) as workers:
            f = workers.submit(snapshots.load, self.root, "query", call)
            self.assertTrue(entered.wait(2))
            g = workers.submit(snapshots.load, self.root, "query", call)
            release.set()
            self.assertEqual(f.result().rows, g.result().rows)
        call.assert_called_once()
        self.assertFalse(snapshots._locks)

    def test_recheck_deadlines_and_never_offer_a_cached_issue(self):
        today = date.today()

        def after(days):
            return str(today + timedelta(days=days))

        batch = snapshots.Batch(
            [
                row("past", kind="contest", deadline=after(0)),
                row("closed", kind="contest", entry=after(-1), deadline=after(4)),
                row("soon", kind="contest", entry=after(1), deadline=after(4)),
                row("task", kind="issue"),
                row("live", kind="contest", entry=after(4), deadline=after(7)),
                row("wait", catalogue=True),
            ],
            1,
            stale=True,
        )
        self.assertEqual([x["title"] for x in snapshots.entries(batch, today)], ["live"])
        batch.stale = False
        self.assertEqual(len(list(snapshots.entries(batch, today))), 3)
        self.assertEqual(len(list(snapshots.entries(batch, today + timedelta(days=2)))), 2)

    def test_malformed_and_unsafe_rows_are_dropped(self):
        bad = [
            None,
            row(private=True),
            row(url="http://localhost"),
            row(date="bad"),
            row(url="https://a:b@example.org"),
            row(rules="javascript:alert(1)"),
            row(deadline="2023-02-30"),
            row(participants="no"),
            row(text=None),
        ]
        batch = snapshots.load(self.root, "query", lambda: bad + [row()])
        self.assertEqual(len(batch.rows), 1)
        self.assertEqual(batch.invalid, len(bad))
        self.assertTrue(snapshots.load(self.root, "query", lambda: bad, refresh=True).stale)

    def test_broken_provider_does_not_destroy_partial_results(self):
        def read():
            yield row("first")
            raise requests.Timeout()

        batch = snapshots.load(self.root, "query", read)
        self.assertTrue(batch.available)
        self.assertEqual(batch.error, "读取超时")
        self.assertFalse(snapshots._path(self.root, "query").exists())

    def test_cache_cleanup_is_scoped(self):
        snapshots.load(self.root, "query", lambda: [row()])
        folder = snapshots._path(self.root, "query").parent
        note = folder / "unrelated.txt"
        note.write_text("ok")
        with patch("time.time", return_value=note.stat().st_mtime + 86401):
            snapshots.prune(self.root)
        self.assertEqual(list(folder.iterdir()), [note])
        snapshots.load(self.root, "query", lambda: [row()])
        snapshots.purge(self.root)
        self.assertEqual(note.read_text(), "ok")

    def test_provider_reports_stale_and_does_not_cross_accounts(self):
        with patch.dict(
            catalog.PROVIDERS,
            {"Demo": Mock(side_effect=[[row()], requests.Timeout(), requests.Timeout()])},
            clear=True,
        ):
            first = catalog.check("Demo", root=self.root)
            self.assertTrue(first["ok"])
            catalog.cache.clear()
            again = catalog.check("Demo", refresh=True, root=self.root)
            self.assertTrue(again["stale"])
            self.assertIn("缓存", again["status"])
            self.assertFalse(catalog.check("Demo", root=self.root / "guest")["ok"])

    def test_one_query_can_recover_organization_outage_without_private_data(self):
        item = {
            "full_name": "First/sample",
            "html_url": "https://github.com/First/sample",
            "created_at": str(date.today()),
            "pushed_at": str(date.today()),
            "stargazers_count": 20,
        }
        api = response()
        api.json.return_value = dict(
            items=[
                item,
                dict(item, private=True),
                dict(item, full_name="Third/sample", html_url="https://github.com/Third/sample"),
                dict(item, html_url="https://invalid.example/First/sample"),
            ]
        )
        with (
            patch.dict(catalog.PROVIDERS, {}, clear=True),
            patch.object(sources, "company", side_effect=transport.RateLimited),
            patch.object(sources, "get", return_value=api) as get,
            patch("nextpick.login.github_access", return_value=None) as token,
        ):
            result = discovery.discover(
                dict(companies=["First", "Second"], background="must stay private"),
                root=self.root,
                public=True,
            )
            get.assert_called_once()
            token.assert_called_once_with(None, False)
            query = get.call_args.kwargs["params"]["q"]
            self.assertIn("org:First org:Second", query)
            self.assertIn("is:public", query)
            self.assertNotIn("must stay private", query)
            self.assertEqual([x["title"] for x in result.items], ["First/sample"])
            self.assertEqual(result.items[0]["kind"], "company")
            self.assertFalse(result.unavailable)

    def test_org_fallback_does_not_retry_rejected_authentication(self):
        with (
            patch.dict(catalog.PROVIDERS, {}, clear=True),
            patch.object(
                sources, "company", side_effect=requests.HTTPError(response=response(401))
            ),
            patch.object(sources, "company_search") as fallback,
        ):
            result = discovery.discover(dict(companies=["Demo"]), root=self.root)
            fallback.assert_not_called()
            self.assertTrue(result.unavailable)

    def test_public_diagnostic_never_uses_account_logins(self):
        with (
            patch.dict(
                catalog.PROVIDERS, {"Kaggle": Mock(), "Example": lambda: [row()]}, clear=True
            ),
            patch("nextpick.login.cli_path") as cli,
            patch("nextpick.sources.feed") as feed,
            patch("nextpick.sources.github", return_value=[]) as gh,
        ):
            result = discovery.discover(
                dict(companies=[], queries=["test"], peers=["test"]), public=True
            )
            self.assertEqual(len(result.items), 1)
            cli.assert_not_called()
            feed.assert_not_called()
            for call in gh.call_args_list:
                self.assertFalse(call.args[-1])

    def test_second_account_discovery_does_not_serialize_its_profile(self):
        token = models.scope.set(self.root)
        self.addCleanup(models.scope.reset, token)
        with (
            patch.dict(catalog.PROVIDERS, {"Kaggle": Mock()}, clear=True),
            patch.object(sources, "company", return_value=[]) as company,
            patch.object(sources, "github", return_value=[]) as gh,
        ):
            result = discovery.discover(
                dict(goal="", companies=[], queries=[], background="private detail")
            )
            catalog.PROVIDERS["Kaggle"].assert_not_called()
            self.assertGreater(company.call_count, 0)
            self.assertEqual(gh.call_count, 2)
            for call in gh.call_args_list:
                self.assertNotIn("private detail", str(call.args))
                self.assertFalse(call.args[-1])
            self.assertFalse(result.unavailable)


class DailyRecoveryTests(unittest.TestCase):
    def test_outage_does_not_consume_the_delivery_slot(self):
        clock = datetime(2027, 1, 5, 8, 0)
        down = discovery.Result([], [dict(name="one", failed=True, status="读取超时")])
        healthy = discovery.Result(
            [row("python", text="audio source separation", date="2027-01-05")],
            [dict(name="one", failed=False, status="ok")],
        )
        with (
            TemporaryDirectory() as folder,
            patch("nextpick.inbox.discover", side_effect=[down, healthy]) as collect,
            patch("nextpick.models.config", return_value={"mode": "local"}),
            patch("nextpick.mail.daily") as send,
            patch("nextpick.mail.selected", return_value=True),
        ):
            path = Path(folder) / "profile.json"
            save(path, dict(interests=["python"], at="08:00"))
            box = Inbox(path)
            box.state.update(cards=[row("previous")], brief="old")
            self.assertIsNone(box.tick(clock))
            self.assertFalse(box.due(clock + timedelta(minutes=1)))
            self.assertNotIn("last", box.state)
            self.assertEqual(Inbox(path).state["brief"], "old")
            send.assert_not_called()
            later = clock + timedelta(minutes=15)
            self.assertTrue(box.due(later))
            self.assertIn("python", box.tick(later))
            self.assertIsNone(box.tick(later))
            send.assert_called_once()
            self.assertEqual(collect.call_count, 2)
            self.assertNotIn("notice", box.state)
