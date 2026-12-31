import unittest, json, requests
from unittest.mock import patch
from bs4 import BeautifulSoup
from nextpick import catalog as c


class DatawhaleTests(unittest.TestCase):
    def tearDown(self):
        from nextpick.transport import _cooldown

        _cooldown.clear()
        c.cache.pop("Datawhale", None)

    @patch.object(c, "html")
    @patch("requests.get")
    def test_public_fallback(self, get, page):
        r = get.return_value
        r.status_code = 403
        r.headers = {"X-RateLimit-Remaining": "0"}
        r.raise_for_status.side_effect = requests.HTTPError()
        repo = dict(name="sample", lastUpdated={"timestamp": "2026-12-28T08:00:00Z"})
        items = [
            repo,
            dict(repo, isFork=True),
            dict(repo, isArchived=True),
            dict(repo, name="../other"),
        ]
        payload = json.dumps(dict(payload=dict(orgReposPageRoute=dict(repositories=items))))
        page.return_value = BeautifulSoup(
            '<script data-target="react-app.embeddedData">' + payload + "</script>", "html.parser"
        )
        result = c.check("Datawhale", True)
        self.assertTrue(result["ok"])
        self.assertIn("限流", result["status"])
        self.assertEqual(len(result["entries"]), 1)
        self.assertEqual(result["entries"][0]["url"], "https://github.com/datawhalechina/sample")
        page.side_effect = requests.Timeout()
        self.assertFalse(c.check("Datawhale", True)["ok"])

    @patch.object(c, "html")
    @patch("requests.get")
    def test_normal(self, get, page):
        get.return_value.json.return_value = [
            dict(name="project", pushed_at="2026-12-28T13:00:00Z")
        ]
        self.assertEqual(list(c.datawhale())[0]["date"], "2026-12-28")
        page.assert_not_called()
