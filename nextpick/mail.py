"""Send the daily brief to the authenticated mailbox over verified TLS."""

from datetime import datetime
import hashlib
import json
import re
import smtplib
import ssl
from email.message import EmailMessage
from html import escape
from urllib.parse import urlsplit
from . import updates

SERVICE = "NextPick SMTP"
HOSTS = {
    "qq.com": "smtp.qq.com",
    "foxmail.com": "smtp.qq.com",
    "163.com": "smtp.163.com",
    "126.com": "smtp.126.com",
    "gmail.com": "smtp.gmail.com",
}


def account(box):
    return hashlib.sha256(str(box.file.resolve()).casefold().encode()).hexdigest()


def migrate(box):
    if "pushplus" not in box.state:
        return
    try:
        import keyring

        service = "NextPick PushPlus"
        if keyring.get_password(service, account(box)) is not None:
            keyring.delete_password(service, account(box))
    except Exception:
        return  # Retry cleanup on next launch. No legacy delivery code remains.
    del box.state["pushplus"]
    box.persist()


def forget(box):
    if box.state.get("mail"):
        import keyring

        if keyring.get_password(SERVICE, account(box)) is not None:
            keyring.delete_password(SERVICE, account(box))
        box.state.pop("mail", None)
        updates.cancel(box.state)


def render(cards, address=None, ref=None, *, formatter=None):
    from .inbox import card

    text, html = [], []
    for i, item in enumerate(cards[:3]):
        c = (formatter or card)(item, i)
        text.append(c["title"])
        html.append("<h2>" + escape(c["title"]) + "</h2>")
        for label, url in c["links"]:
            if urlsplit(url).scheme == "https":
                text.append(label + " " + url)
                html.append('<a href="' + escape(url) + '">' + escape(label) + "</a> ")
        for line in [
            *c["facts"],
            c["intro"],
            *c.get("overview", []),
            c["task"],
            c["timely"],
            c.get("effort"),
            *c.get("details", []),
        ]:
            if line:
                text.append(line)
                html.append("<p>" + escape(line) + "</p>")
        if ref:
            from urllib.parse import quote

            subject = quote(f"NextPick 收藏 {i + 1} · {ref}")
            body = quote(f"收藏第{i + 1}条")
            url = "mailto:" + quote(address, safe="@") + "?subject=" + subject + "&body=" + body
            html.append('<p><a href="' + escape(url) + '">收藏第' + str(i + 1) + "条</a></p>")
            text.append(f"收藏 → 回复「收藏第{i + 1}条」")
        text.append("")
    if ref:
        tip = "直接回复可调整偏好或收藏，例如「收藏第1条，多推小比赛」。"
        text.append(tip)
        html.append("<hr><p>" + tip + "</p>")
    return "\n".join(text), '<div style="max-width:680px;margin:auto;line-height:1.7">' + "".join(
        html
    ) + "</div>"


def send(address, secret, title, text, html=None, *, message_id=None):
    if not isinstance(address, str) or not re.fullmatch(
        r"[A-Za-z0-9_+.-]{1,64}@[a-z0-9.]+", address
    ):
        return False, "请填写完整的邮箱地址。"
    host = HOSTS.get(address.split("@")[1])
    if not host:
        return False, "支持 QQ、Foxmail、163、126 和 Gmail 邮箱。"
    if not isinstance(secret, str) or not re.fullmatch(r"[!-~]{6,128}", secret):
        return False, "请填写邮箱授权码或应用专用密码。"
    msg = EmailMessage()
    msg["From"] = "NextPick <" + address + ">"
    msg["To"] = address
    msg["Subject"] = title
    from email.utils import formatdate, make_msgid

    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = message_id or make_msgid(domain=address.split("@")[1])
    msg.set_content(text, cte="base64")
    if html:
        msg.add_alternative(html, subtype="html", cte="base64")
    try:
        smtp = smtplib.SMTP_SSL(host, 465, context=ssl.create_default_context(), timeout=12)
        try:
            smtp.login(address, secret)
            smtp.send_message(msg)
        finally:
            try:
                smtp.quit()
            except OSError:
                smtp.close()
    except smtplib.SMTPAuthenticationError:
        return False, "登录失败，请确认已开启 SMTP，并使用新生成的授权码。"
    except ssl.SSLError:
        return False, "未能建立加密连接，请检查网络和系统时间。"
    except smtplib.SMTPResponseException as e:
        return False, f"邮箱服务拒绝了请求（{e.smtp_code}），请检查发信权限。"
    except (OSError, smtplib.SMTPException):
        return False, "未能确认投递，请检查网络及收件箱。"
    return True, "邮件已提交，请查看收件箱或垃圾邮件。"


def saved(box):
    import keyring

    pair = json.loads(keyring.get_password(SERVICE, account(box)) or "null")
    if not pair or pair[0] != box.state.get("mail", {}).get("address"):
        raise ValueError("Mailbox mismatch")
    return pair


WEEK = list(range(7))


def schedule(box):
    state = box.state.get("mail", {})
    return dict(at=state.get("at", box.p.get("at", "08:00")), days=state.get("days", WEEK))


def selected(box, now):
    return box.state.get("mail", {}).get("enabled") and now.weekday() in schedule(box)["days"]


def reschedule(box, state, values, now):
    if values == schedule(box):
        return
    updates.cancel(box.state)
    state.pop("extra_slot", None)
    day = str(now.date())
    key = day + "T" + values["at"]
    if (
        now.weekday() in values["days"]
        and values["at"] >= now.strftime("%H:%M")
        and box.state.get("last") == day
        and key not in state.get("sent_slots", [])
        and not (state.get("attempt") == day and schedule(box)["at"] == values["at"])
    ):
        state["extra_slot"] = key
    state.update(values)


def handle(box, body):
    if body.get("action") == "sync":
        from .mail_reply import sync

        info = sync(box)
        return dict(handle(box, {"action": "status"}), message=info)
    with box.mail_lock, box.lock:
        state = box.state.get("mail", {})

        def reply(ok=True, message=""):
            return dict(
                ok=ok,
                message=message,
                address=state.get("address", ""),
                enabled=bool(state.get("enabled")),
                replies=bool(state.get("replies")),
                reply_info=state.get("reply_info", ""),
                last=state.get("last", ""),
                **schedule(box),
            )

        action = body.get("action")
        if action == "status":
            return reply()
        if action in ("enable", "schedule", "replace"):
            values = schedule(box)
            at = body.get("at", values["at"])
            days = body.get("days", values["days"])
            if not isinstance(at, str) or not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", at):
                return reply(False, "请填写有效的发送时间。")
            if (
                not isinstance(days, list)
                or not 1 <= len(days) <= 7
                or any(type(d) is not int or d not in WEEK for d in days)
            ):
                return reply(False, "请至少选择一个发送日。")
            values = dict(at=at, days=sorted(set(days)))
        try:
            if action in ("enable", "replace"):
                if (action == "replace") != bool(state):
                    return reply(False, "绑定状态已变化，请刷新。")
                address = body.get("address")
                secret = body.get("secret")
                if isinstance(address, str):
                    address = address.strip().lower()
                if isinstance(secret, str):
                    secret = secret.strip().replace(" ", "")
                ok, info = send(
                    address, secret, "NextPick · 测试邮件", "你已成功收到 NextPick 的测试邮件。"
                )
                if not ok:
                    return reply(False, info)
                replies = body.get("replies") is True
                if replies:
                    from .mail_reply import mailbox

                    try:
                        with mailbox(box, (address, secret)):
                            pass
                    except Exception:
                        if state:
                            return reply(
                                False,
                                "新邮箱 IMAP 验证失败，原绑定已保留。请开启 IMAP 或取消勾选邮件回复。",
                            )
                        replies = False
                        info = "已开启推送。请开启邮箱 IMAP 后再启用回复。"
                import keyring

                previous = keyring.get_password(SERVICE, account(box))
                new = dict(
                    address=address, enabled=state.get("enabled", True), replies=replies, **values
                )
                for key in ("attempt", "sent_slots", "extra_slot"):
                    if key in state:
                        new[key] = state[key]
                keyring.set_password(SERVICE, account(box), json.dumps([address, secret]))
                try:
                    box.state["mail"] = new
                    box.persist()
                except Exception:
                    if state:
                        box.state["mail"] = state
                    else:
                        box.state.pop("mail", None)
                    if previous:
                        keyring.set_password(SERVICE, account(box), previous)
                    else:
                        keyring.delete_password(SERVICE, account(box))
                    raise
                state = new
                return reply(True, "邮箱已更换，发送计划已保留。" if action == "replace" else info)
            if not state:
                return reply(False, "请先配置邮箱。")
            if action in ("replies-on", "replies-off"):
                from .mail_reply import configure

                return reply(*configure(box, state, action))
            if action == "schedule":
                reschedule(box, state, values, datetime.now())
                box.persist()
                now = datetime.now()
                if selected(box, now) and box.due(now):
                    return reply(True, "已保存，正在准备本次推荐。")
                return reply(True, "发送计划已保存。")
            if action == "test":
                return reply(
                    *send(*saved(box), "NextPick · 测试邮件", "你已成功收到 NextPick 的测试邮件。")
                )
            if action == "unlink":
                forget(box)
                state = {}
            elif action in ("pause", "resume"):
                state["enabled"] = action == "resume"
                updates.cancel(box.state)
            else:
                return reply(False, "不支持此操作。")
            box.persist()
            return reply()
        except Exception:
            return reply(False, "无法读写本机邮箱配置，请检查凭据管理器和磁盘权限。")


def daily(box, now, brief):
    day = str(now.date())
    with box.mail_lock, box.lock:
        state = box.state.get("mail", {})
        key = day + "T" + schedule(box)["at"]
        if (
            not selected(box, now)
            or now.strftime("%H:%M") < schedule(box)["at"]
            or key in state.get("sent_slots", [])
            or (state.get("attempt") == day and state.get("extra_slot") != key)
        ):
            return
        state.pop("extra_slot", None)
        state["sent_slots"] = [x for x in state.get("sent_slots", []) if x.startswith(day)] + [key]
        state.update(attempt=day, last=day + " · 正在提交")
        box.persist()
        try:
            cards = box.state.get("cards", []) if brief == box.state.get("brief") else []
            import secrets

            address, secret = saved(box)
            ref = secrets.token_hex(12) if cards and state.get("replies") else None
            mid = f"<nextpick.{ref}@{address.split('@')[1]}>" if ref else None
            content = (
                render(cards, address, ref, formatter=box.card)
                if cards
                else ("今天暂无符合偏好的新推荐。",)
            )
            if ref:
                state["threads"] = (
                    state.get("threads", []) + [dict(ref=ref, mid=mid, cards=cards, seen=[])]
                )[-7:]
                box.persist()
            ok, info = send(
                address, secret, "NextPick · 今日推荐 · " + day, *content, message_id=mid
            )
            if ok:
                info = "已提交"
        except Exception:
            info = "推送失败，请检查邮箱配置并发送测试邮件。"
        state["last"] = day + " · " + info
        box.persist()
