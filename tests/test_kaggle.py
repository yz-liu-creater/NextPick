"""Offline checks for the owner-only competition reader."""

from contextlib import redirect_stdout
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from io import StringIO
import json
from pathlib import Path
import subprocess
import sys
import threading
import time
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

import requests

from nextpick import catalog, connections, evidence, kaggle_meta as kg, models, snapshots, sources
from nextpick.inbox import Inbox


def competition(slug="demo", days=6):
    today = date.today()
    return dict(
        kind="contest",
        title=slug,
        source="Kaggle",
        date=str(today),
        url=f"https://www.kaggle.com/competitions/{slug}",
        entry=str(today + timedelta(days=days)),
        deadline=str(today + timedelta(days=10)),
    )


class WorkerTests(TestCase):
    def test_network_error_during_sdk_import_is_not_mistaken_for_invalid_login(self):
        api = SimpleNamespace(_authenticated=False, authenticate=Mock())

        class Package:
            @property
            def api(self):
                try:
                    requests.Session().send(
                        requests.Request("POST", "https://api.kaggle.com").prepare()
                    )
                except requests.Timeout:
                    pass
                return api

        with (
            patch.dict(sys.modules, {"kaggle": Package()}),
            patch.object(
                requests.Session, "send", side_effect=requests.ReadTimeout("secret")
            ) as send,
            redirect_stdout(StringIO()),
            self.assertRaises(kg.KaggleError) as err,
        ):
            kg._worker(None)
        self.assertEqual(err.exception.code, "auth_timeout")
        api.authenticate.assert_not_called()
        send.assert_called_once()

    def test_finite_request_timeouts_in_child_only(self):
        req = requests.Request("POST", "https://api.kaggle.com/").prepare()
        timeouts = []

        def send(session, request, **opts):
            timeouts.append(opts.get("timeout"))
            return SimpleNamespace(status_code=200)

        def listing(**opts):
            with requests.Session() as s:
                s.send(req)
                s.send(req, timeout=2)
            return SimpleNamespace(competitions=[])

        api = SimpleNamespace(_authenticated=True, competitions_list=listing, authenticate=Mock())
        with (
            patch.dict(sys.modules, {"kaggle": SimpleNamespace(api=api)}),
            patch.object(requests.Session, "send", send),
            redirect_stdout(StringIO()),
        ):
            self.assertEqual(kg._worker(None), [])
            self.assertIs(requests.Session.send, send)
        self.assertEqual(timeouts, [(3.5, 6), 2])
        api.authenticate.assert_not_called()

    def test_one_read_retry_for_transient_network_failures(self):
        for exc in [
            requests.ReadTimeout(),
            requests.ConnectionError(),
            requests.HTTPError(response=SimpleNamespace(status_code=502, headers={})),
        ]:
            with self.subTest(err=type(exc).__name__), patch.object(kg.time, "sleep") as sleep:
                read = Mock(side_effect=[exc, ["success"]])
                self.assertEqual(kg._read(read), ["success"])
                self.assertEqual(read.call_count, 2)
                sleep.assert_called_once()
        read = Mock(side_effect=requests.ConnectTimeout("private details"))
        with patch.object(kg.time, "sleep"), self.assertRaisesRegex(kg.KaggleError, "^连接超时$"):
            kg._read(read)
        self.assertEqual(read.call_count, 2)

    def test_access_errors_and_backoff_are_not_retried(self):
        for exc, code in [
            (requests.exceptions.SSLError(), "tls"),
            (requests.HTTPError(response=SimpleNamespace(status_code=401, headers={})), "auth"),
            (requests.HTTPError(response=SimpleNamespace(status_code=403, headers={})), "denied"),
            (requests.HTTPError(response=SimpleNamespace(status_code=429, headers={})), "limit"),
            (
                requests.HTTPError(
                    response=SimpleNamespace(status_code=503, headers={"Retry-After": "8"})
                ),
                "server",
            ),
        ]:
            read = Mock(side_effect=exc)
            with self.subTest(code=code), self.assertRaises(kg.KaggleError) as err:
                kg._read(read)
            self.assertEqual(err.exception.code, code)
            read.assert_called_once()

    def test_worker_timeout_identifies_stage_and_never_starts_a_second_cli(self):
        for stage, expected in [
            ("", "组件启动超时"),
            ("auth", "授权请求超时"),
            ("list", "比赛列表超时"),
            ("pages", "规则页超时"),
        ]:
            problem = subprocess.TimeoutExpired(
                "private arguments", 22, output=("NEXT_STAGE=" + stage + "\n").encode()
            )
            with (
                self.subTest(stage=stage),
                patch.object(subprocess, "run", side_effect=problem) as run,
            ):
                with self.assertRaises(kg.KaggleError) as err:
                    list(sources.kaggle())
                self.assertEqual(snapshots.problem(err.exception), expected)
                run.assert_called_once()
                self.assertLessEqual(run.call_args.kwargs["timeout"], 22)
                self.assertEqual(run.call_args.kwargs["stdin"], subprocess.DEVNULL)

    def test_worker_output_is_sanitized_and_csv_only_for_format_changes(self):
        for code in (
            "auth",
            "read",
            "server",
            "network",
            "denied",
            "limit",
            "tls",
            "unknown private text",
        ):
            exc = subprocess.CalledProcessError(
                1, "private", output="NEXT_ERROR=" + code, stderr="private"
            )
            with self.subTest(code=code), patch.object(subprocess, "run", side_effect=exc) as run:
                with self.assertRaises(kg.KaggleError) as err:
                    list(sources.kaggle())
                self.assertNotIn("private", str(err.exception))
                run.assert_called_once()
        with patch.object(
            subprocess,
            "run",
            side_effect=[
                SimpleNamespace(stdout="NEXT_DATA=bad response"),
                SimpleNamespace(stdout="ref,title,deadline\npublic,Public,2030-12-31\n"),
            ],
        ) as run:
            self.assertEqual(list(sources.kaggle())[0]["title"], "Public")
            self.assertEqual(run.call_count, 2)
            self.assertLessEqual(run.call_args.kwargs["timeout"], 8)

    def test_actual_deadline_and_rules_from_dedicated_process(self):
        data = {
            "evidence": "Description and rules",
            "sections": {"rules": "Individuals only"},
            "rules_read": True,
        }
        with patch.object(
            subprocess,
            "run",
            return_value=SimpleNamespace(
                stdout="NEXT_STAGE=pages\nNEXT_DATA=" + json.dumps(data) + "\n"
            ),
        ) as run:
            self.assertEqual(sources.kaggle_sdk("demo"), data)
            self.assertEqual(run.call_args.args[0][-1], "demo")
            with self.assertRaises(ValueError):
                sources.kaggle_sdk("outside/name")
            run.assert_called_once()


class AccountTests(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.dict(catalog.cache, {}, clear=True))
        self.listing = Mock(return_value=[competition()])
        self.enterContext(patch.dict(catalog.PROVIDERS, {"Kaggle": self.listing}))

    def check(self):
        return connections.action(dict(action="source", name="Kaggle", refresh=True), self.root)

    def test_overlapping_source_checks_share_a_failure_then_allow_manual_recovery(self):
        gate = threading.Event()

        def unavailable():
            gate.wait(timeout=3)
            raise kg.KaggleError("read")

        self.listing.side_effect = unavailable
        key = (snapshots._path(self.root, snapshots.KAGGLE_LIST), snapshots.KAGGLE_LIST)
        with ThreadPoolExecutor(2) as pool:
            jobs = [pool.submit(self.check) for _ in range(2)]
            until = time.monotonic() + 2
            while time.monotonic() < until:
                with snapshots._guard:
                    if key in snapshots._locks and snapshots._locks[key].count == 2:
                        break
                time.sleep(0.005)
            gate.set()
            self.assertEqual([j.result()["status"] for j in jobs], ["读取超时", "读取超时"])
        self.listing.assert_called_once()
        self.listing.side_effect = None
        self.assertTrue(self.check()["ok"])
        self.assertEqual(self.listing.call_count, 2)

    def test_previous_day_can_bridge_an_outage_but_never_approaching_deadlines(self):
        self.listing.return_value = [
            competition(),
            competition("closed", 0),
            competition("soon", 1),
            dict(competition("unknown"), entry=""),
        ]
        self.check()
        path = snapshots._path(self.root, snapshots.KAGGLE_LIST)
        stamp = path.stat().st_mtime
        self.listing.side_effect = kg.KaggleError("connect")
        with patch("time.time", return_value=stamp + 25 * 3600):
            snapshots.prune(self.root)
            self.assertTrue(path.exists())
            result = self.check()
            self.assertTrue(result["stale"])
            self.assertIn("缓存", result["status"])
            self.assertFalse(result["needs_login"])
            self.assertEqual([x["name"] for x in result["samples"]], ["demo"])
            self.assertEqual(result["count"], 1)
        with patch("time.time", return_value=stamp + 31 * 3600):
            self.assertFalse(self.check()["ok"])
            snapshots.prune(self.root)
            self.assertFalse(path.exists())

    def test_invalid_grant_cannot_reuse_a_snapshot_or_leak_between_users(self):
        for code in ("auth", "denied"):
            self.listing.side_effect = None
            self.assertTrue(self.check()["ok"])
            self.listing.side_effect = kg.KaggleError(code)
            result = self.check()
            self.assertFalse(result["ok"])
            self.assertEqual(result["needs_login"], code == "auth")
            self.assertFalse(snapshots._path(self.root, snapshots.KAGGLE_LIST).exists())
            self.listing.side_effect = kg.KaggleError("read")
            self.assertFalse(self.check()["ok"])
        self.listing.reset_mock()
        with patch.object(models, "scope", SimpleNamespace(get=lambda: self.root / "other")):
            self.assertFalse(self.check()["ok"])
        self.listing.assert_not_called()

    def test_login_loads_exactly_one_fresh_list(self):
        self.listing.side_effect = kg.KaggleError("auth")
        self.assertTrue(self.check()["needs_login"])
        self.listing.reset_mock()
        self.listing.side_effect = None
        with (
            patch.object(connections, "cli_path", return_value="kaggle"),
            patch.object(connections, "kaggle_command", return_value=["kaggle"]),
            patch.object(subprocess, "run", return_value=SimpleNamespace(returncode=0)),
        ):
            result = connections.action({"action": "kaggle-login"}, self.root)
        self.assertTrue(result["ok"])
        self.assertEqual(len(result["samples"]), 1)
        self.assertEqual(catalog.check("Kaggle", root=self.root)["count"], 1)
        self.listing.assert_called_once()

    def test_manual_status_survives_restart_without_touching_sent_edition(self):
        profile = self.root / "profile.json"
        profile.write_text('{"interests":["Python"]}', "utf8")
        box = Inbox(profile)
        box.state.update(
            sources=[dict(name="Kaggle", status="读取超时"), dict(name="Other", status="ok")],
            history={"a": "now"},
            last_check={"sources_failed": 1},
            revision=2,
        )
        box.record_source(self.check())
        state = Inbox(profile).state
        self.assertIn("已读取", state["sources"][0]["status"])
        self.assertNotIn("samples", state["sources"][0])
        self.assertEqual(state["sources"][1], dict(name="Other", status="ok"))
        self.assertEqual(state["history"], {"a": "now"})
        self.assertEqual(state["last_check"], {"sources_failed": 1})
        self.assertEqual(state["revision"], 2)

    def test_stale_listing_does_not_combine_with_expired_rules(self):
        row = competition()
        doc = dict(row, evidence="Specific competition rules.", rules_read=True)
        with patch.object(evidence, "enrich", return_value=doc):
            first = evidence.prepare([row], root=self.root, allow_kaggle=True)[0]
        self.assertTrue(first["rules_read"])
        now = kg.time.time()
        with (
            patch.object(sources, "kaggle_sdk", side_effect=kg.KaggleError("read")),
            patch.object(evidence, "read") as page,
            patch("time.time", return_value=now + 7 * 3600),
        ):
            result = evidence.prepare(
                [dict(row, cached_on="previous")], root=self.root, allow_kaggle=True
            )[0]
        self.assertNotIn("rules_read", result)
        self.assertTrue(result["unverified"])
        page.assert_not_called()
