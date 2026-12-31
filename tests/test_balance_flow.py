"""Only published cards contribute to the account's rolling category counts."""

from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from nextpick import mail, models
from nextpick.cli import save
from nextpick.inbox import Inbox


SLOT = datetime(2027, 1, 8, 8)
DAY = str(SLOT.date())


def item(kind, name):
    return dict(kind=kind, title=name, url="https://example.org/" + name, date=DAY)


class CategoryHistoryTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "profile.json"
        save(self.path, dict(interests=["python", "audio"], at="08:00"))
        self.box = Inbox(self.path)

    def test_preparing_then_sending_counts_only_the_published_item(self):
        self.box.state["mail"] = dict(enabled=True, at="08:00", replies=True)
        row = dict(item("repo", "python"), text="audio source separation", evidence="Audio tools")
        with (
            patch.object(models, "config", return_value={"mode": "local"}),
            patch("nextpick.inbox.discover", side_effect=AssertionError),
            patch.object(mail, "saved", return_value=("test@example.org", "fake")),
            patch.object(mail, "send", return_value=(True, "ok")) as send,
        ):
            self.box.tick(SLOT - timedelta(minutes=5), [row])
            self.assertTrue(self.box.state["prepared"]["cards"])
            self.assertFalse(self.box.state.get("family_counts"))
            send.assert_not_called()
            resumed = Inbox(self.path)
            resumed.tick(SLOT)
            resumed.tick(SLOT + timedelta(minutes=1))
            send.assert_called_once()
            resumed._generate([], now=SLOT + timedelta(minutes=2), manual=True)
        self.assertEqual(Inbox(self.path).state["family_counts"], {DAY: {"repo": 1}})

    def test_accounts_count_each_card_and_expire_the_eighth_day(self):
        other = self.path.with_name("second.json")
        save(other, self.box.p)
        second = Inbox(other)
        second.publish(SLOT, SLOT, [item("contest", "separate")], "digest", {})
        second.persist()
        for days, cards in [
            (7, [item("company", "expired")]),
            (6, [item("contest", "oldest")]),
            (0, [item("issue", "bug"), item("peer", "tool"), item("company", "new")]),
            (0, [item("repo", "library")]),
        ]:
            when = SLOT - timedelta(days=days)
            self.box.publish(when, when, cards, "digest", {})
        self.box.persist()
        self.assertEqual(
            Inbox(self.path).state["family_counts"],
            {"2027-01-02": {"contest": 1}, DAY: {"repo": 3, "company": 1}},
        )
        self.assertEqual(Inbox(other).state["family_counts"], {DAY: {"contest": 1}})

    def test_legacy_mail_and_current_cards_are_backfilled_only_once(self):
        contest = item("contest", "race")
        company = item("company", "sdk")
        repo = item("repo", "lib")
        self.box.state.update(
            cards=[company, repo],
            mail={"threads": [{"cards": [contest, company]}]},
            history={c["url"]: "2027-01-07" for c in (contest, company, repo)},
        )
        self.box.publish(SLOT, SLOT, [item("contest", "new")], "digest", {})
        self.box.persist()
        restored = Inbox(self.path)
        previous = {"contest": 1, "company": 1, "repo": 1}
        self.assertEqual(
            restored.state["family_counts"],
            {"2027-01-07": previous, DAY: {"contest": 1}},
        )
        restored.publish(SLOT, SLOT, [item("repo", "next")], "digest", {})
        self.assertEqual(restored.state["family_counts"]["2027-01-07"], previous)
