from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import smtplib
from nextpick.inbox import Inbox
from nextpick.cli import save
from nextpick import mail


class MailTests(TestCase):
    def setUp(self):
        td = TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.path = Path(td.name) / "profile.json"
        save(self.path, dict(interests=["python", "audio"], at="08:00"))
        cfg = patch("nextpick.models.config", return_value={"mode": "local"})
        cfg.start()
        self.addCleanup(cfg.stop)
        self.b = Inbox(self.path)
        self.vault = {}
        for name, fn in [
            ("get_password", lambda k, u: self.vault.get((k, u))),
            ("set_password", lambda k, u, v: self.vault.update({(k, u): v})),
            ("delete_password", lambda k, u: self.vault.pop((k, u))),
        ]:
            p = patch("keyring." + name, side_effect=fn)
            p.start()
            self.addCleanup(p.stop)
        p = patch("nextpick.mail.smtplib.SMTP_SSL")
        self.smtp = p.start()
        self.addCleanup(p.stop)
        self.secret = "test-secret-fake"

    def call(self, action, address="demo@qq.com"):
        result = mail.handle(self.b, dict(action=action, address=address, secret=self.secret))
        self.assertNotIn(self.secret, str(result))
        return result

    def deliver(self, clock):
        # A distinct, actionable example for each time slot. Empty days have their own test.
        item = dict(
            title="python audio",
            date=str(clock.date()),
            kind="repo",
            url="https://example.org/voice-" + clock.strftime("%Y%m%d%H%M"),
            text="audio source separation",
        )
        return self.b.tick(clock, [item])

    def test_empty_day_sends_no_digest_and_keeps_previous(self):
        self.call("enable")
        self.b.state.update(cards=[dict(title="previous")], brief="previous")
        self.b.tick(datetime(2027, 1, 4, 8), [])
        self.assertEqual(self.smtp.call_count, 1)  # Only the setup test.
        self.assertEqual(self.b.state["brief"], "previous")
        self.assertIn("没有足够合适", self.b.state["notice"])
        self.assertFalse(self.b.due(datetime(2027, 1, 4, 8, 10)))

    def test_day(self):
        self.assertTrue(self.call("enable")["enabled"])
        self.assertNotIn(self.secret, self.b.file.read_text("utf8"))
        self.assertEqual(self.smtp.call_args.args, ("smtp.qq.com", 465))
        self.assertTrue(self.smtp.call_args.kwargs["context"].check_hostname)
        self.b = Inbox(self.path)
        self.deliver(datetime(2027, 1, 2, 7, 59))
        self.deliver(datetime(2027, 1, 2, 8))
        self.deliver(datetime(2027, 1, 2, 9))
        self.assertEqual(self.smtp.call_count, 2)
        msg = self.smtp.return_value.send_message.call_args.args[0]
        self.assertEqual(str(msg["To"]), "demo@qq.com")
        self.assertNotIn(self.secret, str(msg))
        self.call("pause")
        self.deliver(datetime(2027, 1, 3, 8))
        self.assertEqual(self.smtp.call_count, 2)
        self.call("resume")
        self.deliver(datetime(2027, 1, 4, 8))
        self.assertEqual(self.smtp.call_count, 3)
        self.assertTrue(self.call("test")["ok"])
        self.assertFalse(self.call("unlink")["enabled"])
        self.assertFalse(self.vault)
        self.assertFalse(Inbox(self.path).state.get("mail"))

    def test_failed_auth(self):
        self.smtp.return_value.login.side_effect = smtplib.SMTPAuthenticationError(
            535, self.secret.encode()
        )
        self.assertFalse(self.call("enable")["ok"])
        self.assertFalse(self.vault)
        self.assertFalse(self.call("status")["enabled"])

    def test_invalid(self):
        for addr in ("user@example.com", "a@qq.com\nBcc: other@qq.com", None, "a@gmail.com@qq.com"):
            self.assertFalse(self.call("enable", addr)["ok"])
        self.smtp.assert_not_called()

    def test_render(self):
        x = dict(
            title="a<b",
            kind="repo",
            url="https://github.com/a/b",
            date="2026-12-20",
            intro="demo",
            plan="try",
            why="private preference",
            blog="blog",
        )
        text, body = mail.render([x])
        self.assertIn("a&lt;b", body)
        self.assertIn("https://github.com/a/b", text)
        self.assertNotIn("private preference", body)

    def test_timeout(self):
        self.call("enable")
        self.smtp.side_effect = TimeoutError()
        self.deliver(datetime(2027, 1, 5, 8))
        self.b = Inbox(self.path)
        self.deliver(datetime(2027, 1, 5, 9))
        self.assertEqual(self.smtp.call_count, 2)

    def test_cleanup(self):
        self.b.state["pushplus"] = {"enabled": True}
        self.vault[("NextPick PushPlus", mail.account(self.b))] = "obsolete"
        self.b.persist()
        self.assertNotIn("pushplus", Inbox(self.path).state)
        self.assertFalse(self.vault)

    def test_schedule(self):
        self.call("enable")
        r = mail.handle(self.b, dict(action="schedule", days=[4, 0, 4], at="16:05"))
        self.assertEqual(r["days"], [0, 4])
        self.assertEqual(self.smtp.call_count, 1)
        self.b = Inbox(self.path)
        self.assertEqual(self.call("status")["at"], "16:05")
        self.assertIsNone(self.deliver(datetime(2027, 1, 4, 16, 4)))
        self.deliver(datetime(2027, 1, 4, 16, 5))
        self.deliver(datetime(2027, 1, 4, 17, 0))
        self.assertEqual(self.smtp.call_count, 2)
        self.assertIsNotNone(self.deliver(datetime(2027, 1, 5, 8)))
        self.assertEqual(self.smtp.call_count, 2)
        self.deliver(datetime(2027, 1, 8, 19))
        self.assertEqual(self.smtp.call_count, 3)

    def test_invalid_schedule(self):
        self.call("enable")
        for at, days in [
            ("24:00", [0]),
            ("00:01", []),
            ("07:00", [True]),
            ("12:30", [7]),
            ("12:60", [3]),
        ]:
            self.assertFalse(mail.handle(self.b, dict(action="schedule", at=at, days=days))["ok"])
        self.assertEqual(self.call("status")["at"], "08:00")

    def test_weekly(self):
        mail.handle(
            self.b,
            dict(action="enable", address="test@163.com", secret=self.secret, at="06:30", days=[6]),
        )
        self.deliver(datetime(2027, 1, 3, 6, 30))
        self.deliver(datetime(2027, 1, 4, 8))
        self.assertEqual(self.smtp.call_count, 2)

    def test_mailboxes_separate(self):
        self.call("enable")
        owner = self.b
        second = self.path.parent / "other.json"
        save(second, dict(interests=["data"]))
        self.b = Inbox(second)
        self.assertEqual(self.call("status")["address"], "")
        self.assertFalse(self.call("test")["ok"])
        self.call("enable", "second@126.com")
        self.assertEqual(len(self.vault), 2)
        self.call("unlink")
        self.assertEqual(len(self.vault), 1)
        self.b = owner
        self.assertTrue(self.call("test")["ok"])
        self.assertEqual(
            str(self.smtp.return_value.send_message.call_args.args[0]["To"]), "demo@qq.com"
        )

    def test_five_minute_window_survives_restart(self):
        self.call("enable")
        self.assertFalse(self.b.due(datetime(2027, 1, 4, 7, 54, 59)))
        self.assertTrue(self.b.due(datetime(2027, 1, 4, 7, 55)))
        with (
            patch("nextpick.models.config", return_value={"mode": "local"}),
            patch("nextpick.evidence.prepare", side_effect=lambda x, n, **kwargs: x),
        ):
            item = dict(
                title="python",
                date="2027-01-04",
                kind="repo",
                url="https://example.org/python",
                text="python audio",
            )
            self.assertIsNone(self.b.tick(datetime(2027, 1, 4, 7, 55), [item]))
        self.assertFalse(self.b.state.get("history"))
        self.assertNotIn("cards", self.b.state)
        self.b = Inbox(self.path)
        self.assertFalse(self.b.due(datetime(2027, 1, 4, 7, 59, 59)))
        self.assertEqual(self.smtp.call_count, 1)
        with patch.object(self.b, "refresh", side_effect=AssertionError):
            self.assertIn("python", self.b.tick(datetime(2027, 1, 4, 8)))
        self.assertNotIn("prepared", self.b.state)
        self.assertEqual(self.smtp.call_count, 2)

    def test_midnight(self):
        self.call("enable")
        mail.handle(self.b, dict(action="schedule", at="00:02", days=[0]))
        self.deliver(datetime(2027, 1, 3, 8))
        self.assertFalse(self.b.due(datetime(2027, 1, 3, 23, 56, 59)))
        self.deliver(datetime(2027, 1, 3, 23, 57))
        self.assertEqual(self.b.state["prepared"]["target"], "2027-01-04T00:02:00")
        self.assertEqual(self.smtp.call_count, 1)
        self.deliver(datetime(2027, 1, 4, 0, 2))
        self.assertEqual(self.smtp.call_count, 2)

    def test_short_notice_and_same_day(self):
        self.call("enable")
        self.deliver(datetime(2027, 1, 4, 8))

        def change(at):
            with patch("nextpick.mail.datetime") as clock:
                clock.now.return_value = datetime(2027, 1, 4, 8, 57, 23)
                self.assertTrue(mail.handle(self.b, dict(action="schedule", at=at))["ok"])

        change("09:00")
        self.deliver(datetime(2027, 1, 4, 8, 57, 24))
        self.assertIn("prepared", self.b.state)
        self.assertEqual(self.smtp.call_count, 2)
        change("09:00")
        self.assertIn("prepared", self.b.state)
        self.deliver(datetime(2027, 1, 4, 9))
        change("09:00")
        self.deliver(datetime(2027, 1, 4, 9, 1))
        self.assertEqual(self.smtp.call_count, 3)

    def test_change_or_pause_while_ready(self):
        self.call("enable")
        self.deliver(datetime(2027, 1, 4, 7, 56))
        mail.handle(self.b, dict(action="schedule", at="08:04"))
        self.assertNotIn("prepared", self.b.state)
        self.deliver(datetime(2027, 1, 4, 8))
        self.assertIn("prepared", self.b.state)
        self.call("pause")
        self.deliver(datetime(2027, 1, 4, 8, 4))
        self.assertEqual(self.smtp.call_count, 1)

    def test_reply_collection_and_preference(self):
        from nextpick import mail_reply as mr
        from email.message import EmailMessage
        from unittest.mock import MagicMock

        self.call("enable")
        self.assertFalse(self.call("status")["replies"])
        with patch("nextpick.mail_reply.mailbox") as mb:
            self.assertTrue(self.call("replies-on")["ok"])
            cards = [
                dict(
                    title="project" + str(i),
                    url="https://example.org/" + str(i),
                    date="2027-01-04",
                    kind="repo",
                    text="python",
                )
                for i in range(3)
            ]
            self.b.state.update(cards=cards, brief="sample")
            mail.daily(self.b, datetime(2027, 1, 4, 8), "sample")
            original = self.smtp.return_value.send_message.call_args.args[0]
            self.assertIn("mailto:", original.get_body().get_content())
            self.b.state["cards"] = list(reversed(cards))
            address = "demo@qq.com"
            reply = EmailMessage()
            reply["From"] = reply["To"] = address
            reply["Subject"] = "Re: " + original["Subject"]
            reply["In-Reply-To"] = str(original["Message-ID"])
            reply["Message-ID"] = "<local@example.org>"
            reply.set_content("收藏第1条，多推小比赛\n\n> 少推小比赛")
            raw = reply.as_bytes()
            client = MagicMock()
            mb.return_value.__enter__.return_value = (client, address)
            client.uid.side_effect = lambda op, *args: (
                "OK",
                [b"123"] if op == "search" else [(b"", raw)],
            )
            self.call("sync")
            self.call("sync")
            self.assertEqual(len(self.b.state["library"]), 1)
            self.assertEqual(self.b.state["library"][0]["links"][0][1], cards[0]["url"])
            self.assertEqual(self.b.state["feedback"]["weights"]["small"], 2)
            reply.replace_header("From", "someone@example.org")
            self.assertIsNone(mr.match(reply, address, self.b.state["mail"]["threads"]))
            self.call("replies-off")
            self.assertNotIn("threads", self.b.state["mail"])

    def test_sent_and_button(self):
        from nextpick import mail_reply as mr
        from email.message import EmailMessage
        from unittest.mock import Mock

        client = Mock()
        client.list.return_value = (
            "OK",
            [b'(\\HasNoChildren) "/" "INBOX"', b'(\\Sent) "/" "Sent Messages"'],
        )
        self.assertEqual(mr.sent_folder(client), '"Sent Messages"')
        msg = EmailMessage()
        msg["From"] = msg["To"] = "demo@qq.com"
        msg["Subject"] = "NextPick 收藏 2 · abc"
        msg.set_content("<p>收藏第2条</p><blockquote>不要小比赛</blockquote>", subtype="html")
        t = dict(mid="<a@b>", ref="abc")
        self.assertIs(mr.match(msg, "demo@qq.com", [t]), t)
        self.assertEqual(mr.parse_text(msg), "收藏第2条")

    def test_change_mailbox(self):
        self.call("enable")
        mail.handle(self.b, dict(action="schedule", at="15:15", days=[1, 3]))
        self.call("pause")
        replacement = dict(
            action="replace", address="other@qq.com", secret="replacement-fake", replies=True
        )
        with patch("nextpick.mail_reply.mailbox", side_effect=TimeoutError):
            self.assertFalse(mail.handle(self.b, replacement)["ok"])
        self.assertEqual(mail.saved(self.b), ["demo@qq.com", self.secret])
        with patch("nextpick.mail_reply.mailbox"):
            result = mail.handle(self.b, replacement)
        self.assertTrue(result["ok"])
        self.assertTrue(result["replies"])
        self.assertFalse(result["enabled"])
        self.assertEqual(result["days"], [1, 3])
        self.assertEqual(result["at"], "15:15")
        self.assertEqual(mail.saved(Inbox(self.path)), ["other@qq.com", "replacement-fake"])
        self.assertNotIn("replacement-fake", self.b.file.read_text("utf8"))

    def test_change_mailbox_rollback(self):
        self.call("enable")
        with patch.object(self.b, "persist", side_effect=OSError):
            self.assertFalse(self.call("replace", "new@163.com")["ok"])
        self.assertEqual(mail.saved(self.b), ["demo@qq.com", self.secret])
        self.assertEqual(self.call("status")["address"], "demo@qq.com")

    def test_qq_quote_without_reply_headers(self):
        from nextpick import mail_reply as mr
        from email.message import EmailMessage

        thread = dict(ref="abcdefgh0123456789", mid="<demo@example.org>", seen=[], cards=[])
        msg = EmailMessage()
        msg["From"] = msg["To"] = "demo@qq.com"
        msg["Subject"] = "NextPick · 今日推荐 · 2027-01-04"
        msg.set_content("不用每期必须有一条和视觉有关\n> 原邮件")
        msg.add_alternative(
            "<div>新回复</div><blockquote>" + thread["ref"] + "</blockquote>", subtype="html"
        )
        self.assertIsNone(mr.match(msg, "demo@qq.com", [thread]))
        self.assertIs(mr.quoted_thread(msg, "demo@qq.com", [thread]), thread)
        self.assertIsNone(mr.quoted_thread(msg, "other@qq.com", [thread]))
        self.assertIsNone(mr.quoted_thread(msg, "demo@qq.com", [dict(thread, ref="no-match")]))
        for i in range(2):
            mr.apply_reply(self.b, thread, "same", mr.parse_text(msg))
        self.assertEqual(len(self.b.state["feedback"]["notes"]), 1)
        self.assertIn("视觉", self.b.state["feedback"]["notes"][0])
        self.assertFalse(self.b.state["feedback"].get("weights"))

    def test_inbox_only_collection_buttons(self):
        from nextpick import mail_reply as mr
        from unittest.mock import Mock
        from email.message import EmailMessage

        address = "demo@qq.com"
        thread = dict(
            ref="a" * 24,
            mid="<old@demo>",
            seen=[],
            cards=[
                dict(
                    title="project" + str(i),
                    url="https://example.org/" + str(i),
                    date="2027-01-04",
                    kind="repo",
                    text="python",
                )
                for i in range(3)
            ],
        )

        def header(uid):
            m = EmailMessage()
            m["From"] = "other@example.org" if uid == b"1" else address
            m["To"] = address
            m["Message-ID"] = "<" + uid.decode() + "@example.org>"
            m["Subject"] = (
                "NextPick 收藏 "
                + ("1" if uid in (b"1", b"2") else "3")
                + " · "
                + ("b" * 24 if uid == b"2" else thread["ref"])
            )
            return m.as_bytes()

        client = Mock()
        client.select.return_value = ("OK", [])

        def request(op, *args):
            if op == "search":
                return "OK", [b"1 2 3 4"]
            self.assertIn("BODY.PEEK[HEADER.FIELDS", args[1])
            return "OK", [(b"", header(args[0]))]

        client.uid.side_effect = request
        for t, ident, body in mr.inbox_buttons(client, address, [thread]):
            mr.apply_reply(self.b, t, ident, body)
        client.select.assert_called_once_with("INBOX", readonly=True)
        self.assertEqual(len(thread["seen"]), 2)
        self.assertEqual(len(self.b.state["library"]), 1)
        self.assertEqual(self.b.state["library"][0]["links"][0][1], thread["cards"][2]["url"])
        self.assertEqual(list(mr.inbox_buttons(client, address, [thread])), [])
