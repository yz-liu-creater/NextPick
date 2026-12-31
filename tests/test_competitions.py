import unittest
from datetime import date, timedelta
from unittest.mock import patch
from bs4 import BeautifulSoup
from nextpick import competitions as c
from nextpick.catalog import check, cache


def html(s):
    return BeautifulSoup(s, "html.parser")


class Competitions(unittest.TestCase):
    def test_crowd(self):
        end = str(date.today() + timedelta(days=14))
        card = html(
            f'<div><span class="badge" title="{end} 14:00:00 UTC">14 days left</span><h5 class="card-title"><a href="/challenges/event">Data</a></h5></div>'
        )
        self.assertTrue(c.ai_card(card, True)["catalogue"])
        with patch.object(
            c,
            "public",
            side_effect=[
                html('<a href="/challenges/event/challenge_rules">Rules</a>'),
                html(
                    "<p>Participants must register an individual user account.</p><p>Submission requirements include a report and a model.</p>"
                ),
            ],
        ):
            v = c.ai_card(card, False)
            self.assertFalse(v["catalogue"])
            self.assertEqual(v["deadline"], end)
        card.span.string = "Post Challenge Round"
        self.assertTrue(c.ai_card(card, False)["catalogue"])
        card.span.string = "Completed"
        self.assertIsNone(c.ai_card(card, False))

    def test_iqc(self):
        t = date.today()

        def d(i):
            return (t + timedelta(days=i)).strftime("%B %d, %Y")

        for i in (-1, 3):
            title = f'<title>IQC {d(-5)[-4:]}</title><a href="/brain/iqc-guidelines/">official guidelines</a>'
            rules = f"The IQC is a team-based competition. Teams can only be formed from {d(-5)} through {d(i)}. (qualifier level), {d(-5)} to {d(5)}."
            with patch.object(c, "public", side_effect=[html(title), html(rules)]):
                self.assertEqual(c.iqc()["catalogue"], i < 0)

    def test_brain(self):
        row = dict(
            title="Challenge", url=c.BRAIN + "/competition/challenge", body="Participating Ongoing"
        )
        self.assertTrue(next(c.brain_rows([row]))["catalogue"])
        self.assertFalse(list(c.brain_rows([dict(row, url="https://example.com/")])))
        with patch("nextpick.catalog.worldquant", side_effect=[list(c.brain_rows([row])), []]):
            self.assertTrue(check(c.NAME, True, "one")["samples"])
            self.assertFalse(check(c.NAME, True, "two")["samples"])
        cache.clear()
