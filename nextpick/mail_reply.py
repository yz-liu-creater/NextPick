"""Opt-in, read-only synchronization for replies and self-addressed collection actions."""

import base64
from contextlib import contextmanager
from datetime import datetime
from email import policy
from email.parser import BytesParser
from email.utils import getaddresses
import hashlib
import imaplib
import re
import ssl
from bs4 import BeautifulSoup
from .mail import saved
from .feedback import respond

HOSTS = {
    "qq.com": "imap.qq.com",
    "foxmail.com": "imap.qq.com",
    "163.com": "imap.163.com",
    "126.com": "imap.126.com",
    "gmail.com": "imap.gmail.com",
}
NUMBERS = "一二三"
MARK = re.compile(
    r"(?:帮我|请)?收藏\s*(?:第\s*)?([一二三123](?:[、,，和及 ]+(?:第)?[一二三123])*)\s*(?:条|项|个)?|(?:全部收藏|收藏全部)|第([一二三123])(?:条|项|个)?\s*收藏"
)


def sent_folder(client):
    status, rows = client.list()
    if status != "OK":
        raise ValueError()
    names = [b"sent", b"sent messages", b"sent items", b"[gmail]/sent mail"]
    for name in ["已发送", "已发邮件", "已发送邮件", "已发信", "已传送邮件"]:
        names.append(
            b"&"
            + base64.b64encode(name.encode("utf-16-be")).rstrip(b"=").replace(b"/", b",")
            + b"-"
        )
    for row in rows:
        if not isinstance(row, bytes):
            continue
        m = re.match(rb'^\((.*?)\)\s+(?:"[^"]*"|NIL)\s+(.+)$', row)
        if not m:
            continue
        flags, folder = m.groups()
        raw = folder.strip(b'"')
        if b"\\sent" in flags.lower().split() or raw.lower() in names or raw in names:
            if re.search(rb'["\r\n\\]', raw):
                continue
            return '"' + raw.decode("ascii") + '"'
    raise ValueError("No sent mailbox")


@contextmanager
def mailbox(box, credentials=None):
    address, secret = credentials or saved(box)
    host = HOSTS[address.split("@")[1]]
    with imaplib.IMAP4_SSL(
        host, 993, ssl_context=ssl.create_default_context(), timeout=12
    ) as client:
        client.sock.settimeout(15)
        client.login(address, secret)
        if host in ("imap.163.com", "imap.126.com") and "ID" in client.capabilities:
            imaplib.Commands.setdefault("ID", ("AUTH",))
            client._simple_command("ID", '("name" "NextPick" "version" "0.1")')
        if client.select(sent_folder(client), readonly=True)[0] != "OK":
            raise ValueError()
        yield client, address


def parse_text(msg):
    part = msg.get_body(preferencelist=("plain", "html"))
    if not part:
        return ""
    body = part.get_content()
    if part.get_content_subtype() == "html":
        soup = BeautifulSoup(body, "html.parser")
        for q in soup.select(
            "blockquote,.gmail_quote,.gmail_signature,#divRplyFwdMsg,.qqmail_quote,.AppleOriginalContents"
        ):
            q.decompose()
        body = soup.get_text("\n")
    lines = []
    for line in body.splitlines():
        v = line.strip()
        if re.match(
            r"(?i)^(?:>|-{2,}|_{4,}|on .+wrote\s*:|在.+写道[：:]?|发件人[：:]|from:|sent from |发送自|来自我的|原始邮件|①\s|直接回复可调整)",
            v,
        ):
            break
        lines.append(v)
    return "\n".join(lines).strip()[:600]


def is_self(msg, address):
    for field in ("From", "To"):
        if [a.lower() for _, a in getaddresses(msg.get_all(field, []))] != [address.lower()]:
            return None
    if msg.get("Cc") or msg.get("Bcc") or msg.get("Auto-Submitted", "no").lower() != "no":
        return None
    return True


def match(msg, address, threads):
    if not is_self(msg, address):
        return None
    parent = str(msg.get("In-Reply-To", "")).strip()
    subject = str(msg.get("Subject", "")).strip()
    for thread in threads:
        if parent == thread["mid"]:
            return thread
        if re.fullmatch(r"NextPick 收藏 [123] · " + thread["ref"], subject):
            return thread
    return None


def quoted_thread(msg, address, threads):
    # Some mobile clients drop In-Reply-To and rewrite the original Message-ID.
    if not is_self(msg, address) or not digest_subject(msg):
        return None
    html = msg.get_body(preferencelist=("html",))
    if not html:
        return None
    content = html.get_content()
    hits = [
        t for t in threads if t["ref"] in content and str(msg.get("Message-ID", "")) != t["mid"]
    ]
    if len(hits) != 1:
        return None
    text = parse_text(msg)
    if not text or text.startswith(("①", "②", "③", "NextPick")) or "收藏 → 回复" in text:
        return None
    return hits[0]


def digest_subject(msg):
    return bool(
        re.fullmatch(
            r"(?:(?:回复|Re|答复)\s*[:：]\s*)*NextPick\s*·\s*今日推荐\s*·\s*\d{4}-\d{2}-\d{2}",
            str(msg.get("Subject", "")).strip(),
            re.I,
        )
    )


def fetch(client, uid, query):
    ok, data = client.uid("fetch", uid, query)
    if ok == "OK":
        for row in data:
            if isinstance(row, tuple) and isinstance(row[1], bytes):
                return row[1]
    return b""


def messages(client, address, threads):
    # Filter on the server first. Fetch bodies only for verified direct replies.
    ok, data = client.uid("search", None, "HEADER", "Subject", '"NextPick"')
    if ok != "OK":
        raise ValueError()
    for uid in (data[0] or b"").split()[-40:]:
        head = fetch(
            client,
            uid,
            "(BODY.PEEK[HEADER.FIELDS (FROM TO CC BCC SUBJECT AUTO-SUBMITTED IN-REPLY-TO MESSAGE-ID)])",
        )
        msg = BytesParser(policy=policy.default).parsebytes(head)
        thread = match(msg, address, threads)
        if not thread and not (is_self(msg, address) and digest_subject(msg)):
            continue
        ident = hashlib.sha256(str(msg.get("Message-ID") or uid).encode()).hexdigest()
        if any(ident in t["seen"] for t in threads):
            continue
        raw = fetch(client, uid, "(BODY.PEEK[]<0.131072>)")
        if not raw:
            continue
        full = BytesParser(policy=policy.default).parsebytes(raw)
        verified = match(full, address, threads) or quoted_thread(full, address, threads)
        if verified and (not thread or verified is thread):
            yield verified, ident, parse_text(full)


def inbox_buttons(client, address, threads):
    """Some clients deliver mailto actions only to INBOX. Never fetch inbox bodies."""
    if client.select("INBOX", readonly=True)[0] != "OK":
        return
    sender = '"' + address.replace(chr(92), chr(92) * 2).replace('"', chr(92) + '"') + '"'
    ok, data = client.uid("search", None, "FROM", sender, "TO", sender)
    if ok != "OK":
        raise ValueError()
    for uid in (data[0] or b"").split()[-40:]:
        head = fetch(
            client,
            uid,
            "(BODY.PEEK[HEADER.FIELDS (FROM TO CC BCC SUBJECT AUTO-SUBMITTED MESSAGE-ID)])",
        )
        msg = BytesParser(policy=policy.default).parsebytes(head)
        if not is_self(msg, address):
            continue
        button = re.fullmatch(
            r"NextPick 收藏 ([123]) · ([a-f0-9]{24})", str(msg.get("Subject", "")).strip()
        )
        if not button:
            continue
        index, ref = button.groups()
        thread = next((t for t in threads if t["ref"] == ref), None)
        if not thread or int(index) > len(thread["cards"]):
            continue
        ident = hashlib.sha256(str(msg.get("Message-ID") or b"inbox:" + uid).encode()).hexdigest()
        if ident not in thread["seen"]:
            yield thread, ident, "收藏第" + index + "条"


def actions(client, address, threads):
    yield from messages(client, address, threads)
    yield from inbox_buttons(client, address, threads)


def apply_reply(box, thread, ident, text):
    if ident in thread["seen"]:
        return ""
    cards = thread["cards"]
    from copy import deepcopy
    from .changes import describe, remember, library_effect

    before = deepcopy(box.state.get("feedback", {}))
    library = box.state.setdefault("library", [])
    previous = list(library)
    selected = set()
    for m in MARK.finditer(text):
        nums = m[1] or m[2]
        if not nums:
            selected.update(range(len(cards)))
        else:
            selected.update(
                int(n) - 1 if n.isdigit() else NUMBERS.index(n) for n in nums if n in "123一二三"
            )
    answers = []
    for i in sorted(selected, reverse=True):
        if i >= len(cards):
            answers.append("没有这一条")
            continue
        c = box.card(cards[i], i)
        if not any(x["links"][0][1] == c["links"][0][1] for x in library):
            if len(library) >= 500:
                answers.append("收藏已满")
                continue
            library.insert(0, c)
        answers.append(f"已收藏第{i + 1}条")
    feedback = MARK.sub("", text).strip(" ，,。!！；;\n")
    if feedback and feedback.lower().strip() not in ("我的偏好", "偏好", "重置偏好", "重置反馈"):
        # Keep email contents local, including unrecognized signatures.
        answers.append(
            respond(feedback, box.state.setdefault("feedback", {}), cards, profile=box.p)
        )
    changes = describe(before, box.state.get("feedback", {}), cards, box.p)
    edited = [a for a in answers if a.startswith("已收藏")] if previous != library else []
    if edited:
        effect = library_effect(box, previous, library)
        if effect:
            edited.append(effect)
    if changes:
        edited.append(changes)
    if edited:
        remember(box, "邮件　" + "　·　".join(edited))
    thread["seen"].append(ident)
    return " · ".join(answers) or "未识别到收藏或偏好"


def sync(box):
    if not box.sync_lock.acquire(False):
        return "正在同步"
    try:
        return read_replies(box)
    finally:
        box.sync_lock.release()


def read_replies(box):
    with box.lock:
        state = box.state.get("mail", {})
        threads = list(state.get("threads", []))
        if not state.get("replies") or not state.get("enabled") or not threads:
            return "暂无可同步的推荐邮件。"
    try:
        with mailbox(box) as (client, address):
            for thread, ident, text in actions(client, address, threads):
                with box.lock:
                    if (
                        box.state.get("mail") is not state
                        or not state.get("replies")
                        or not state.get("enabled")
                        or thread not in state.get("threads", [])
                    ):
                        return ""
                    result = apply_reply(box, thread, ident, text)
                    if result:
                        state["reply_info"] = (
                            datetime.now().strftime("%m-%d %H:%M") + " · " + result
                        )
                        box.persist()
        with box.lock:
            if state is box.state.get("mail") and state.get("reply_info", "").startswith(
                "同步失败"
            ):
                state.pop("reply_info", None)
                box.persist()
        return "已同步"
    except Exception:
        with box.lock:
            if state is box.state.get("mail") and state.get("replies"):
                state["reply_info"] = "同步失败，请检查 IMAP 服务和授权码。"
                box.persist()
        return "同步失败，请检查 IMAP 服务和授权码。"


def configure(box, state, action):
    if action == "replies-off":
        for key in ("threads", "reply_info", "replies"):
            state.pop(key, None)
        box.persist()
        return True, "已关闭邮件回复。"
    try:
        with mailbox(box):
            pass
    except Exception:
        return False, "无法读取已发送文件夹，请在邮箱开启 IMAP 并检查授权码。"
    state["replies"] = True
    box.persist()
    return True, "从下一封推荐开始，可直接回复。"
