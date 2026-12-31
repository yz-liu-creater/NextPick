"""A scheduled check and the last published edition are different things."""

from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from nextpick import mail, models
from nextpick.cli import save
from nextpick.discovery import Result
from nextpick.inbox import Inbox


SLOT = datetime(2027, 1, 4, 10, 30)
KEY = SLOT.isoformat(timespec="minutes")
EARLY = "2027-01-04T08:00"


def report(*names, failure=""):
    rows = [
        dict(
            kind="repo",
            title=name,
            text="python audio source separation" if name != "irrelevant" else "weather",
            url="https://example.org/" + name,
            evidence="Separate an audio source",
            date=str(SLOT.date()),
        )
        for name in names
    ]
    checks = [dict(name="one", failed=False, status="ok")]
    if failure:
        checks.append(dict(name="two", failed=True, status=failure))
    return Result(rows, checks)


class RecoveryTests(TestCase):
    def setUp(self):
        d = TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.path = Path(d.name) / "test.json"
        save(self.path, dict(interests=["python", "audio"], at="08:00"))
        self.box = Inbox(self.path)
        self.box.state.update(
            last=str(SLOT.date()),
            cards=[dict(title="first")],
            brief="first",
            published_at=EARLY,
            mail=dict(
                enabled=True,
                at="10:30",
                sent_slots=[EARLY],
                attempt=str(SLOT.date()),
                extra_slot=KEY,
                replies=False,
            ),
        )
        self.collect = self.enterContext(patch("nextpick.inbox.discover"))
        self.enterContext(patch.object(models, "config", return_value={"mode": "local"}))
        self.enterContext(patch.object(mail, "saved", return_value=("test@example.org", "fake")))
        self.send = self.enterContext(patch.object(mail, "send", return_value=(True, "ok")))

    def test_partial_outage_then_recovery_restarts_and_sends_once(self):
        self.collect.side_effect = [
            report("irrelevant", failure="读取超时"),
            report("new", failure="请求限流"),
        ]
        self.assertIsNone(self.box.tick(SLOT))
        self.send.assert_not_called()
        self.assertEqual(self.box.state["brief"], "first")
        self.assertEqual(self.box.state["published_at"], EARLY)
        self.assertIn("10:35", self.box.state["notice"])
        self.assertEqual(self.box.state["last_check"]["status"], "retry")
        self.assertNotIn("prepared", self.box.state)
        resumed = Inbox(self.path)
        self.assertFalse(resumed.due(SLOT + timedelta(minutes=4, seconds=59)))
        self.assertEqual(resumed.state["mail"]["extra_slot"], KEY)
        self.assertTrue(resumed.due(SLOT + timedelta(minutes=5)))
        self.assertIn("new", resumed.tick(SLOT + timedelta(minutes=5)))
        self.send.assert_called_once()
        self.assertIn("new", self.send.call_args.args[3])
        self.assertNotIn("first", self.send.call_args.args[3])
        self.assertEqual(resumed.state["mail"]["sent_slots"], [EARLY, KEY])
        self.assertNotIn("refresh_retry", resumed.state)
        self.assertNotIn("notice", resumed.state)
        self.assertEqual(resumed.state["published_at"], "2027-01-04T10:35")
        self.assertEqual(resumed.state["last_check"]["picks"], 1)
        self.assertFalse(Inbox(self.path).due(SLOT + timedelta(minutes=30)))

    def test_prep_error_is_not_a_ready_empty_edition(self):
        self.collect.side_effect = [report("irrelevant", failure="请求限流"), report("ok")]
        early = SLOT - timedelta(minutes=3)
        self.box.tick(early)
        self.assertNotIn("prepared", self.box.state)
        self.assertFalse(self.box.due(SLOT - timedelta(seconds=1)))
        self.assertTrue(Inbox(self.path).due(SLOT))
        self.box.tick(SLOT)
        self.send.assert_called_once()

    def test_good_empty_check_or_disconnected_account_does_not_loop(self):
        self.collect.return_value = report("irrelevant", failure="需授权")
        self.box.tick(SLOT)
        self.assertIn("保留上期", self.box.state["notice"])
        self.assertEqual(self.box.state["last_check"]["status"], "empty")
        self.assertFalse(self.box.due(SLOT + timedelta(minutes=5)))
        self.assertEqual(self.box.state["published_at"], EARLY)
        self.send.assert_not_called()

    def test_retry_budget_is_bounded(self):
        self.collect.return_value = report("irrelevant", failure="HTTP 503")
        for minutes in (0, 1, 5, 6, 19, 20, 25, 40, 100):
            self.box.tick(SLOT + timedelta(minutes=minutes))
        self.assertEqual(self.collect.call_count, 3)
        self.assertNotIn("refresh_retry", self.box.state)
        self.assertEqual(self.box.state["last_check"]["status"], "incomplete")
        self.assertEqual(self.box.state["brief"], "first")
        self.assertEqual(self.box.state["mail"]["sent_slots"], [EARLY])
        self.send.assert_not_called()

    def test_a_deliberate_model_pass_is_not_retried_on_the_same_project(self):
        self.collect.side_effect = [report("skipme", failure="读取超时"), report("skipme", "new")]
        with (
            patch.object(models, "config", return_value={"mode": "api"}),
            patch.object(models, "select", return_value=[]) as select,
        ):
            self.box.tick(SLOT)
            self.assertEqual(select.call_count, 1)
            self.assertTrue(self.box.state["last_check"]["editor_declined"])
            self.assertNotIn("skipme", str(self.box.state["refresh_retry"]))
            self.box.tick(SLOT + timedelta(minutes=5))
            self.assertEqual([x["title"] for x in select.call_args.args[0]], ["new"])
            self.assertFalse(self.box.due(SLOT + timedelta(minutes=40)))
            self.send.assert_not_called()

    def test_a_schedule_change_drops_the_previous_retry(self):
        self.collect.return_value = report("irrelevant", failure="无法连接")
        self.box.tick(SLOT)
        mail.reschedule(self.box, self.box.state["mail"], dict(at="11:00", days=[0]), SLOT)
        self.assertNotIn("refresh_retry", self.box.state)
        self.assertNotIn("notice", self.box.state)
        self.assertFalse(self.box.due(SLOT + timedelta(minutes=5)))
        self.assertTrue(self.box.due(SLOT + timedelta(minutes=25)))
        self.send.assert_not_called()

    def test_manual_refresh_skips_current_and_queued_items_without_delivering(self):
        from copy import deepcopy

        self.collect.return_value = report("current", "queued", "fresh")
        b = self.box
        b.state["cards"] = report("current").items
        b.state["brief_day"] = str(SLOT.date())
        b.state["prepared"] = dict(target=SLOT.isoformat(), cards=report("queued").items)
        original = deepcopy(b.state)
        b._generate(now=SLOT - timedelta(minutes=2), manual=True)
        self.assertTrue(self.collect.call_args.kwargs["refresh"])
        self.assertEqual([c["title"] for c in b.state["cards"]], ["fresh"])
        self.assertEqual(b.state["edition"], (SLOT - timedelta(minutes=2)).isoformat())
        for field in ("last", "mail", "prepared"):
            self.assertEqual(b.state[field], original[field])
        self.send.assert_not_called()
        self.collect.return_value = report("fresh")
        old = deepcopy(b.state)
        b._generate(now=SLOT - timedelta(minutes=1), manual=True)
        self.assertIn("保留上期", b.state["notice"])
        for field in ("cards", "history", "brief", "last", "edition", "prepared", "mail"):
            self.assertEqual(b.state[field], old[field])
        self.send.assert_not_called()

    def test_manual_click_reserves_worker_and_recovers_from_failure(self):
        from contextlib import nullcontext
        from threading import Event

        started, done = Event(), Event()
        b = self.box

        def fail(*args, **kwargs):
            started.set()
            done.wait(4)
            raise TimeoutError("private diagnostic")

        self.collect.side_effect = fail
        try:
            self.assertTrue(b.request_refresh(lambda: nullcontext(b)))
            self.assertTrue(started.wait(3))
            self.assertTrue(b.refreshing.locked())
            self.assertFalse(b.request_refresh(lambda: nullcontext(b)))
        finally:
            done.set()
        self.assertTrue(b.refreshing.acquire(timeout=3))
        b.refreshing.release()
        self.collect.assert_called_once()
        self.assertIn("重新推荐失败", b.state["notice"])
        self.assertNotIn("diagnostic", b.state["notice"])
        self.assertEqual(b.state["brief"], "first")
        self.send.assert_not_called()
