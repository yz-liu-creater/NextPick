"""Account isolation, public-only repositories and rate feedback without real keys."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch, Mock

from nextpick import connections, login, models, sources, transport


class GitHubConnectionTests(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "first"
        self.other = Path(temp.name) / "another"
        self.vault = {}
        self.demo = "fixture-value-only"
        for method, handler in [
            ("get_password", lambda k, v: self.vault.get((k, v))),
            ("set_password", lambda k, v, t: self.vault.update({(k, v): t})),
            ("delete_password", lambda k, v: self.vault.pop((k, v))),
        ]:
            p = patch("keyring." + method, side_effect=handler)
            p.start()
            self.addCleanup(p.stop)

    def connect(self):
        response = Mock(status_code=200)
        response.json.return_value = {"resources": {"search": {"remaining": 3}}}
        with patch.object(transport, "get", return_value=response) as get:
            reply = connections.action({"action": "github-save", "key": self.demo}, self.root)
            self.assertTrue(reply["ok"])
            self.assertNotIn(self.demo, str(reply))
            self.assertEqual(get.call_args.args[0], "https://api.github.com/rate_limit")
            self.assertFalse(get.call_args.kwargs["allow_redirects"])

    def test_key_is_isolated_verified_and_removable(self):
        self.connect()
        self.assertTrue(login.github_linked(self.root))
        self.assertEqual(login.github_access(self.root, False), self.demo)
        self.assertIsNone(login.github_access(self.other, False))
        for path in self.root.rglob("*"):
            if path.is_file():
                self.assertNotIn(self.demo.encode(), path.read_bytes())
        with patch.object(transport, "get", return_value=Mock(status_code=401)):
            result = connections.action(
                {"action": "github-save", "key": "another-value"}, self.root
            )
            self.assertFalse(result["ok"])
        self.assertEqual(login.github_access(self.root, False), self.demo)
        self.assertTrue(connections.action({"action": "github-remove"}, self.root)["ok"])
        self.assertFalse(login.github_linked(self.root))
        self.assertFalse(self.vault)

    def test_secondary_accounts_never_inherit_cli_secrets(self):
        scope = models.scope.set(self.root)
        self.addCleanup(models.scope.reset, scope)
        with (
            patch.object(login, "github_token", return_value="owner") as cli,
            patch.object(sources, "get") as request,
        ):
            request.return_value.json.return_value = {"items": []}
            list(sources.github("ai", "repo", 30, False, root=self.root))
            self.assertEqual(request.call_args.kwargs["headers"], {})
            self.connect()
            list(sources.github("ai", "repo", 30, False, root=self.root))
            self.assertEqual(
                request.call_args.kwargs["headers"]["Authorization"], "Bearer " + self.demo
            )
            self.assertFalse(request.call_args.kwargs["allow_redirects"])
            cli.assert_not_called()

    def test_invalid_input_and_storage_failure_leave_no_secret(self):
        with patch.object(transport, "get") as get:
            result = connections.action(dict(action="github-save", key="a\r\nb"), self.root)
            self.assertFalse(result["ok"])
            get.assert_not_called()
            get.return_value.status_code = 200
            get.return_value.json.return_value = {"resources": {"search": {}}}
            with patch("keyring.set_password", side_effect=RuntimeError(self.demo)):
                result = connections.action(dict(action="github-save", key=self.demo), self.root)
                self.assertFalse(result["ok"])
                self.assertNotIn(self.demo, str(result))
            self.assertFalse(login.github_linked(self.root))

    def test_open_unclaimed_issues_only(self):
        valid = dict(
            title="Handle dates",
            updated_at="2027-01-01",
            html_url="https://github.com/test/repo/issues/1",
        )
        variants = [
            dict(valid, **kw)
            for kw in [
                dict(private=True),
                dict(archived=True),
                dict(state="closed"),
                dict(locked=True),
                dict(assignees=[{}]),
                dict(pull_request={"url": "test"}),
                dict(html_url="https://example.org"),
            ]
        ]
        with patch.object(sources, "get") as get:
            get.return_value.json.return_value = {"items": [valid, *variants]}
            results = list(sources.github("example", "issue", 30, False))
            self.assertEqual(len(results), 1)
            self.assertIn("no:assignee", get.call_args.kwargs["params"]["q"])
            self.assertEqual(results[0]["url"], valid["html_url"])
