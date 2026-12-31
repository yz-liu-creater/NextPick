import unittest
from unittest.mock import patch
from bs4 import BeautifulSoup
from datetime import date
from nextpick.core import rank
from nextpick.evidence import enrich, rule_text
from nextpick.inbox import card
from nextpick.feedback import features
from nextpick.models import select


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.day = date(2026, 12, 28)
        self.item = dict(
            title="data",
            url="https://example.devpost.com/",
            date=str(self.day),
            deadline="2027-01-01",
            kind="contest",
            source="Devpost",
        )

    def test_popularity(self):
        samples = [dict(self.item, participants=n) for n in [1, 1000, 10170, 1000000]]
        ranked = [rank([x], {"interests": ["data"]}, {}, self.day)[0] for x in samples]
        self.assertEqual(len({x["score"] for x in ranked}), 1)
        self.assertEqual(features(samples[0]), features(samples[-1]))
        self.assertIn("报名规模：约 10,170 人", card(ranked[2], 0)["facts"])

    def test_incomplete(self):
        self.assertFalse(
            rule_text(
                BeautifulSoup("<title>Just a moment...</title><p>eligibility</p>", "html.parser")
            )
        )
        self.assertTrue(
            rule_text(
                BeautifulSoup(
                    "<p>Eligible individuals must register.</p><p>What to build: a demo site</p>",
                    "html.parser",
                )
            )
        )

    def test_readme(self):
        doc = BeautifulSoup(
            "<article><p>A real example showing the invoice extraction workflow.</p></article>",
            "html.parser",
        )
        with patch("nextpick.evidence.read", return_value=doc):
            self.assertIn("invoice", enrich(dict(url="https://github.com/org/repo"))["evidence"])

    def test_prompt(self):
        obj = rank(
            [dict(self.item, participants=10170, evidence="Must build a demo.")],
            {"interests": ["data"]},
            {},
            self.day,
        )
        with patch(
            "nextpick.models.ask",
            return_value={"picks": [dict(id=0, why="why", plan="plan", blog="demo")]},
        ) as ask:
            select(obj, {}, dict())
            payload = ask.call_args.args[2]["items"][0]
            self.assertNotIn("participants", payload)
            self.assertIn("demo", payload["evidence"])
