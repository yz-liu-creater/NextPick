import json, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
from nextpick.accounts import Accounts
from nextpick.inbox import Inbox
from nextpick.cli import save
from nextpick import models, connections


class LocalAccounts(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.path = Path(d.name) / "profile.json"
        save(self.path, {"background": "private", "interests": ["finance"]})
        self.store = Accounts(Inbox(self.path))
        self.store.start()
        self.addCleanup(models.scope.set, None)

    def test_migration_and_isolation(self):
        a = self.store
        owner = dict(name="one", password="only-for-testing", register=True)
        with self.assertRaises(ValueError):
            a.authenticate(owner)
        sid, user = a.authenticate(dict(owner, setup=json.loads(a.invite.read_text())))
        self.assertIn("private", user["initial"])
        self.assertNotIn(owner["password"], a.path.read_text())
        inbox = a.activate(user)
        inbox.state["library"] = [{"title": "private"}]
        inbox.persist()
        second = dict(owner, name="two", preferences=" ")
        with self.assertRaises(ValueError):
            a.authenticate(second)
        sid2, u = a.authenticate(dict(second, preferences="想做前端，不看金融"))
        b = a.activate(u)
        self.assertNotIn("private", str(b.state) + u["initial"])
        self.assertIn("react", b.p["interests"])
        self.assertEqual(b.p["avoid"], ["金融"])
        self.assertNotEqual(models.config_path(), models.CONFIG)
        self.assertNotEqual(models.vault(), "NextPick API")
        self.assertFalse(connections.action({"action": "save", "mode": "account"})["ok"])
        self.assertIsNone(a.session("np_session=wrong"))
        a.session("np_session=" + sid, logout=True)
        self.assertIsNone(a.session("np_session=" + sid))
        self.assertEqual(a.session("np_session=" + sid2), u)
        fresh = Accounts(Inbox(self.path))
        with self.assertRaises(ValueError):
            fresh.authenticate(dict(owner, register=False, password="another-password"))
        _, existing = fresh.authenticate(dict(owner, register=False))
        self.assertEqual(fresh.activate(existing).state["library"][0]["title"], "private")

    def test_first_public_registration(self):
        save(self.path, {"interests": []})
        a = Accounts(Inbox(self.path))
        a.start()
        body = dict(name="user", password="only-for-testing", register=True)
        with self.assertRaises(ValueError):
            a.authenticate(body)
        with self.assertRaises(ValueError):
            a.authenticate(dict(body, password="test123", preferences="机器人"))
        _, user = a.authenticate(dict(body, password="test1234", preferences="机器人"))
        self.assertEqual(user["initial"], "机器人")
        self.assertNotIn("finance", a.activate(user).p["interests"])

    def test_delete_and_register_again(self):
        a = self.store
        cred = dict(name="owner", password="local-test-123")
        sid, u = a.authenticate(dict(cred, register=True, setup=json.loads(a.invite.read_text())))
        sid2, _ = a.authenticate(cred)
        sid3, v = a.authenticate(
            dict(name="other", password="just-a-test", register=True, preferences="机器人")
        )
        b = a.activate(u)
        b.state["library"] = [dict(title="private")]
        b.persist()
        save(b.root / "brain.json", {})
        save(b.root / "brain-browser" / "state", {})
        save(b.root / "2026-12-29.txt", {})
        body = dict(confirm="owner", password=cred["password"])
        with patch.object(models, "CONFIG", self.path.parent / "model.json"):
            with self.assertRaises(ValueError):
                a.delete(u, dict(body, password="incorrect-password"))
            with self.assertRaises(ValueError):
                a.delete(u, dict(body, confirm="other"))
            with a.using(u):
                with self.assertRaises(ValueError):
                    a.delete(u, body)
            self.assertTrue(b.file.exists())
            with (
                patch("keyring.set_password"),
                patch("keyring.get_password", return_value="fake"),
                patch("keyring.delete_password") as clear,
            ):
                models.remember_key("https://example.org/v1/chat/completions", "fake")
                a.delete(u, body)
                clear.assert_called_once()
            self.assertFalse(b.file.exists())
            self.assertFalse((b.root / "brain-browser").exists())
            self.assertFalse((b.root / "2026-12-29.txt").exists())
            self.assertIsNone(a.session("np_session=" + sid))
            self.assertIsNone(a.session("np_session=" + sid2))
            self.assertEqual(a.session("np_session=" + sid3), v)
            with a.using(u) as expired:
                self.assertIsNone(expired)
            with self.assertRaises(ValueError):
                a.authenticate(cred)
            a.delete(v, dict(confirm="other", password="just-a-test"))
            fresh = Accounts(Inbox(self.path))
            _, new = fresh.authenticate(dict(cred, register=True, preferences="前端"))
            self.assertNotEqual(new["id"], "owner")
            self.assertFalse(fresh.activate(new).state)
            self.assertNotIn("private", new["initial"])
