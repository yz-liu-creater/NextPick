import subprocess
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from nextpick import connections as c


class SettingsTests(TestCase):
    def test_no_key_saved_on_failed_test(self):
        with (
            TemporaryDirectory() as tmp,
            patch.object(c.models, "CONFIG", Path(tmp) / "cfg"),
            patch.object(c.models, "ask", return_value={"ok": False}),
            patch("keyring.set_password") as save,
        ):
            r = c.action(
                dict(
                    action="save",
                    mode="api",
                    model="demo",
                    base="https://example.org/v1",
                    key="fixture",
                )
            )
            self.assertFalse(r["ok"])
            save.assert_not_called()
            self.assertFalse(c.models.CONFIG.exists())

    def test_old_accounts_are_disabled(self):
        import json

        with (
            TemporaryDirectory() as tmp,
            patch.object(c.models, "CONFIG", Path(tmp) / "cfg"),
            patch.object(c.models, "ask") as send,
        ):
            for mode in ("account", "gemini", "qwen", "kimi", "router"):
                c.models.CONFIG.write_text(
                    json.dumps({"mode": mode, "model": "old", "kimi_reply": "old"})
                )
                self.assertEqual(c.models.config(), {"mode": "local"})
                self.assertFalse(c.action(dict(action="save", mode=mode))["ok"])
            for action in (
                "client-check",
                "client-login",
                "account-models",
                "account-login",
                "router-login",
            ):
                self.assertFalse(c.action(dict(action=action))["ok"])
            self.assertEqual(
                set(c.action({"action": "status"})), {"ok", "settings", "services", "catalog"}
            )
            send.assert_not_called()

    def test_kaggle_read(self):
        with (
            patch.object(c, "cli_path", return_value="kaggle"),
            patch.object(c.sources, "kaggle") as read,
        ):
            read.side_effect = subprocess.CalledProcessError(
                1, "kaggle", stderr="Authentication required"
            )
            self.assertFalse(c.kaggle_read()["ok"])
            read.side_effect = None
            read.return_value = [
                {"title": "First", "url": "https://www.kaggle.com/competitions/first"}
            ]
            self.assertEqual(c.kaggle_read()["samples"][0]["name"], "First")

    def test_public_search_and_account_boundary(self):
        from nextpick.sources import github

        with patch("nextpick.login.github_token") as token, patch("nextpick.sources.get") as get:
            get.return_value.json.return_value = {
                "items": [{"private": True}, {"visibility": "internal"}]
            }
            self.assertEqual(list(github("python", "repo", 10, False)), [])
            token.assert_not_called()
            self.assertIn("is:public", get.call_args.kwargs["params"]["q"])
            self.assertFalse(get.call_args.kwargs["allow_redirects"])
            self.assertEqual(list(github("is:private", "issue", 10)), [])
            self.assertEqual(get.call_count, 1)

    def test_prompt_redaction_before_api(self):
        data = dict(
            message="Python demo@example.org 密码：dummy_demo_value", notes=["hello sk-" + "x" * 30]
        )
        with patch("nextpick.model_gateway.complete", return_value="{}") as send:
            c.models.ask(
                dict(mode="api", base="https://example.org", model="test"),
                "demo",
                data,
                test_key="fixture",
            )
            other = send.call_args.args[4]
        for body in (other,):
            self.assertIn("Python", body)
            for s in ("demo@example.org", "dummy_demo_value", "x" * 30):
                self.assertNotIn(s, body)
