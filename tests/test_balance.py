"""Both editors see the same eligible categories and honor the same seven-day totals."""

from collections import Counter
from contextlib import redirect_stdout
from datetime import date, datetime, timedelta
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from nextpick import balance, cli, models
from nextpick.core import complete
from nextpick.discovery import Result
from nextpick.inbox import Inbox
from nextpick.recommend import shortlist

DAY = date(2027, 1, 10)
PROFILE = {"interests": ["agent", "开源项目", "比赛", "大厂"]}


def sample(kind, i=0, day=DAY):
    name = f"{kind}-{i}"
    item = dict(
        kind=kind,
        title="Agent " + name,
        url="https://example.org/" + name,
        date=str(day),
        text="Agent for software engineering",
        evidence="An agent reads a project and runs its tests.",
        stars=50000 if kind == "company" else 0,
    )
    if kind == "contest":
        item.update(
            task=f"Build an agent to run test suite {i}.",
            solo=True,
            eligibility="允许个人参赛",
            rules=item["url"] + "/rules",
            entry=str(day + timedelta(days=7)),
            deadline=str(day + timedelta(days=10)),
            evidence="Each person may enter individually.",
        )
    return item


def pool():
    return [sample(kind, i) for kind in ("company", "repo", "contest") for i in range(3)]


def mix(cards):
    return Counter(x["kind"] for x in cards)


class BalancedSelection(TestCase):
    def test_manual_refresh_uses_previous_publications_after_restart(self):
        with (
            TemporaryDirectory() as tmp,
            patch.object(models, "config", return_value={"mode": "local"}),
        ):
            when = datetime(2027, 1, 10, 8)
            path = Path(tmp) / "profile.json"
            cli.save(path, PROFILE)
            inbox = Inbox(path)
            inbox.refresh([sample("company", i + 7) for i in range(3)], when)
            self.assertEqual(mix(inbox.state["cards"]), {"company": 3})
            inbox = Inbox(path)
            inbox._generate(pool(), now=when + timedelta(hours=1), manual=True)
            self.assertEqual(set(mix(inbox.state["cards"])), {"repo", "contest"})
            self.assertEqual(balance.totals(Inbox(path).state, DAY).total(), 6)

    def test_compensate_by_card_across_uneven_editions(self):
        state = {}
        for i, size in enumerate([3, 1, 2, 3, 2, 1]):
            day = DAY + timedelta(days=i)
            options = [
                dict(x, score=100 if x["kind"] == "company" else 9)
                for x in pool()
                if i or x["kind"] == "company"
            ]
            picks = complete([], options, size, counts=balance.totals(state, day))
            self.assertEqual(len(picks), size)
            if i in (1, 2, 3):
                self.assertNotIn("company", mix(picks))
            balance.record(state, day, picks)
        self.assertEqual(balance.totals(state, day), {"contest": 4, "company": 4, "repo": 4})

    def test_underrepresented_contests_still_need_rules_and_interest(self):
        race = sample("contest")
        company = sample("company")
        counts = {"company": 8, "repo": 5}
        for invalid in (dict(race, entry=""), dict(race, solo=False), dict(race, entry=str(DAY))):
            result = shortlist([invalid, company], PROFILE, {}, DAY, counts=counts)
            self.assertEqual(mix(result.picks), {"company": 1})
        avoid = dict(PROFILE, avoid=["比赛"])
        self.assertFalse(shortlist([race], avoid, {}, DAY, counts=counts).picks)
        less = dict(PROFILE, feedback={"weights": {"contest": -2}})
        result = shortlist([company, race], less, {}, DAY, counts=counts)
        self.assertEqual(result.picks[0]["kind"], "company")

    def test_both_editors_and_fallback_prioritize_the_same_deficit(self):
        counts = {"company": 7, "repo": 2, "contest": 2}

        def approve(cfg, prompt, data):
            self.assertNotIn("family_counts", data)
            self.assertNotIn("history", data)
            candidates = data["items"]
            self.assertNotIn("company", [x["family"] for x in candidates[:3]])
            order = [x for x in candidates if x["family"] == "company"]
            order += [x for x in candidates if x["family"] != "company"][:3]
            return {"picks": [{"id": x["id"]} for x in order]}

        with patch.object(models, "config", return_value={"mode": "api"}):
            with patch.object(models, "ask", side_effect=approve) as ask:
                editor = shortlist(pool(), PROFILE, {}, DAY, use_model=True, counts=counts)
                ask.assert_called_once()
                self.assertEqual(editor.mode, "API 模型")
            with patch.object(models, "ask", side_effect=TimeoutError):
                fallback = shortlist(pool(), PROFILE, {}, DAY, use_model=True, counts=counts)
            with patch.object(models, "ask", return_value={"picks": [{"id": 0}]}):
                short = shortlist(pool(), PROFILE, {}, DAY, use_model=True, counts=counts)
                self.assertEqual(len(short.picks), 1)
        local = shortlist(pool(), PROFILE, {}, DAY, counts=counts)
        for result in (editor, fallback, local):
            self.assertEqual(len(result.picks), 3)
            self.assertEqual(set(mix(result.picks)), {"repo", "contest"})

    def test_duplicate_topics_and_niche_limit_survive_editor_reordering(self):
        choices = [
            dict(sample("repo", 1), topic="same"),
            dict(sample("contest"), topic="same", niche=True),
            dict(sample("company"), topic="different", niche=True),
            dict(sample("repo", 2), topic="other"),
        ]
        result = complete([], choices, editorial=True, counts={"repo": 3})
        self.assertEqual([x["topic"] for x in result], ["same", "other"])
        self.assertEqual(mix(result), {"contest": 1, "repo": 1})

    def test_preview_and_cached_cli_reports_never_double_count(self):
        with TemporaryDirectory() as tmp, redirect_stdout(StringIO()):
            profile = Path(tmp) / "test.json"
            cli.save(profile, PROFILE)
            args = ["nextpick", "--profile", str(profile)]
            stats = Path(tmp) / "daily/test/family-counts.json"
            rows = [sample(kind, day=date.today()) for kind in ("repo", "company", "contest")]
            with patch.object(cli, "discover", return_value=Result(rows, [])):
                with patch("sys.argv", args + ["--preview"]):
                    cli.main()
                    self.assertFalse(stats.exists())
                with patch("sys.argv", args):
                    cli.main()
                    cli.main()
            state = json.loads(stats.read_text(encoding="utf8"))
            self.assertEqual(
                balance.totals(state, date.today()), {"contest": 1, "repo": 1, "company": 1}
            )
