"""Local accounts. The original CLI profile stays with its owner."""

import hashlib, hmac, json, re, secrets, threading, time
import shutil
from contextlib import contextmanager
from http.cookies import SimpleCookie
from .cli import save
from .inbox import Inbox
from . import company, models


def preferences(text, picks=None):
    from . import signals

    if not isinstance(text, str):
        raise ValueError("请检查偏好描述。")
    text = text.strip()
    selected = signals.validate(picks if picks is not None else {})
    if not selected and not text:
        raise ValueError("请选一个标签或描述想看的方向。")
    if len(text) > 600 or (text and not re.search(r"\w", text)):
        raise ValueError("偏好描述最多 600 字。")
    profile = dict(
        background="",
        company_projects=False,
        initial_weights={},
        interests=[],
        avoid=[],
        skills=[],
        explore=[],
        goal="portfolio",
        at="08:00",
        kaggle=False,
        companies=[],
        queries=[],
    )
    if text:
        profile.update(_description(text, selected))
    if selected:
        signals.initialize(profile, picks)
    return profile


def _description(text, selected):
    background = text
    focus, _ = company.instruction(text)
    text = company.initial(text)
    positive, negative = [], []
    for part in re.split(r"[,，、。；;\n]|(?=不想|不要|排除|不看|不喜欢)", text):
        skip = re.match(r"\s*(不想看?|不要|排除|不看|不喜欢|避免)", part)
        terms = negative if skip else positive
        part = part[skip.end() :] if skip else part
        terms.extend(re.findall(r"[a-zA-Z][a-zA-Z0-9+#.-]*|[\u4e00-\u9fff]+", part))
    if not positive and not selected:
        raise ValueError("请至少写一个想看的方向。")
    from .preferences import split, initial_weights
    from .directions import keys
    from .feedback import TOPICS, extract
    from .core import BROAD

    fields = split(text)
    weights = initial_weights(text)
    lower = {k for k, v in weights.items() if v < 0}
    negative = fields["排除"] or negative
    positive = list(fields["关注"] or fields["探索"] or positive)
    positive = [v for v in positive if not set(keys(v)) <= lower]
    if not positive and not selected:
        raise ValueError("请至少写一个想看的方向。")
    positive.extend(v.lower() for v in list(positive) if v.isascii())
    # Expand specific topics, without turning "one small contest" into every platform name.
    for tag in sorted(extract(" ".join(positive)) - extract(" ".join(negative)) - BROAD):
        positive.extend(TOPICS[tag])
    return dict(
        background=background,
        company_projects=focus is True,
        initial_weights=weights,
        interests=list(dict.fromkeys(positive)),
        avoid=negative,
        skills=fields["技能"],
        explore=fields["探索"],
    )


def summary(p):
    from .preferences import rows

    data = rows(p)
    if list(data) == ["关注"]:
        return data["关注"]
    return "\n".join(k + "　" + v for k, v in data.items())


class Accounts:
    def __init__(self, owner):
        self.root = owner.root / "accounts"
        self.path = self.root / "users.json"
        self.users = json.loads(self.path.read_text("utf8")) if self.path.exists() else {}
        self.boxes = {"owner": owner}
        for user in self.users.values():
            uid = user["id"]
            if uid != "owner":
                self.boxes[uid] = Inbox(self.root / uid / "profile.json")
        self.lock = threading.RLock()
        self.cookie = "np_session"
        self.sessions = {}
        self.failures = {}
        self.active = {}
        self.invite = self.root / "setup.local.txt"

    def start(self):
        if not self.path.exists() and self.boxes["owner"].p.get("interests"):
            save(self.invite, secrets.token_urlsafe(32))

    def address(self, origin, settings):
        if self.invite.exists() and not self.path.exists():
            return origin + "/#/setup/" + json.loads(self.invite.read_text("utf8"))
        return origin + ("/#/settings" if settings == "settings" else "")

    def session(self, cookie, logout=False):
        jar = SimpleCookie()
        try:
            jar.load(cookie)
            sid = jar[self.cookie].value
        except Exception:
            return None
        with self.lock:
            pair = self.sessions.pop(sid, None) if logout else self.sessions.get(sid)
            if pair and pair[1] > time.time():
                return self.users[pair[0]]

    def authenticate(self, body):
        if not isinstance(body, dict) or not all(
            isinstance(body.get(k), str) for k in ("name", "password")
        ):
            raise ValueError("请填写账号名和密码。")
        name = body["name"].strip()
        key = name.casefold()
        password = body["password"]
        if (
            not re.fullmatch(r"[\w.@+-]{1,48}", name)
            or not 8 <= len(password) <= 256
            or not password.strip()
        ):
            raise ValueError("账号名可用文字、数字和 . @ + - _，密码需 8 至 256 位。")
        with self.lock:
            user = self.users.get(key)
            now = time.time()
            fails = [t for t in self.failures.get(key, []) if now - t < 60]
            if len(fails) >= 6:
                raise ValueError("尝试次数过多，请一分钟后再试。")
            register = body.get("register") is True
            if register and user:
                raise ValueError("该名称已使用，请登录或换个名称。")
            salt = user["salt"] if user else secrets.token_hex(16)
            digest = self._digest(password, salt)
            if register:
                owner = not self.users and not self.path.exists()
                uid = "owner" if owner else secrets.token_hex(16)
                if owner and self.boxes["owner"].p.get("interests"):
                    if not secrets.compare_digest(
                        body.get("setup", ""), json.loads(self.invite.read_text("utf8"))
                    ):
                        raise ValueError("请从本机启动器打开，绑定已有资料。")
                    box = self.boxes["owner"]
                else:
                    p = preferences(body.get("preferences", ""), body.get("picks", {}))
                    if owner:
                        box = self.boxes["owner"]
                        box.p = p
                        p["kaggle"] = True
                        save(box.profile, p)
                    else:
                        path = self.root / uid / "profile.json"
                        save(path, p)
                        box = Inbox(path)
                user = dict(name=name, id=uid, salt=salt, digest=digest, initial=summary(box.p))
                updated = {**self.users, key: user}
                tmp = self.path.with_suffix(".tmp")
                save(tmp, updated)
                tmp.replace(self.path)
                self.users = updated
                if owner and self.invite.exists():
                    save(self.invite, "")
                self.boxes[uid] = box
            elif not user or not hmac.compare_digest(digest, user["digest"]):
                self.failures[key] = fails + [now]
                raise ValueError("账号或密码不正确。")
            self.failures.pop(key, None)
            sid = secrets.token_urlsafe(32)
            self.sessions = {k: v for k, v in self.sessions.items() if v[1] > now}
            self.sessions[sid] = (key, now + 604800)
            return sid, user

    def activate(self, user):
        uid = user["id"]
        box = self.boxes[uid]
        models.scope.set(None if uid == "owner" else box.profile.parent)
        return box

    @staticmethod
    def _digest(password, salt):
        return hashlib.scrypt(
            password.encode(), salt=bytes.fromhex(salt), n=2**17, r=8, p=1, maxmem=256 * 1024**2
        ).hex()

    @contextmanager
    def using(self, user):
        """Prevent a timer or a delayed request from restoring deleted files."""
        uid = user["id"]
        with self.lock:
            valid = self.users.get(user["name"].casefold()) is user
            if valid:
                self.active[uid] = self.active.get(uid, 0) + 1
        if not valid:
            yield None
            return
        old = models.scope.get()
        try:
            yield self.activate(user)
        finally:
            models.scope.set(old)
            with self.lock:
                self.active[uid] -= 1

    def delete(self, user, body):
        from .catalog import cache
        from .connections import saving

        key = user["name"].casefold()
        uid = user["id"]
        with self.lock:
            if self.users.get(key) is not user or body.get("confirm") != user["name"]:
                raise ValueError("请输入当前账号名确认注销。")
            if self.active.get(uid):
                raise ValueError("正在生成推荐或读取数据，请等完成后再注销。")
            now = time.time()
            fails = [t for t in self.failures.get(key, []) if now - t < 60]
            if len(fails) >= 6:
                raise ValueError("尝试次数过多，请一分钟后再试。")
            pw = body.get("password")
            if (
                not isinstance(pw, str)
                or not 8 <= len(pw) <= 256
                or not hmac.compare_digest(self._digest(pw, user["salt"]), user["digest"])
            ):
                self.failures[key] = fails + [now]
                raise ValueError("密码不正确，账号未注销。")
            updated = {k: v for k, v in self.users.items() if k != key}
            tmp = self.path.with_suffix(".tmp")
            save(tmp, updated)
            with self.using(user) as box, saving:
                if uid != "owner" and (
                    not re.fullmatch("[0-9a-f]{32}", uid)
                    or box.profile.parent.resolve() != self.root.resolve() / uid
                ):
                    raise OSError("Invalid account directory")
                if box.root.resolve() != box.profile.parent.resolve() / "daily" / box.profile.stem:
                    raise OSError("Invalid data directory")
                from .mail import forget
                from .snapshots import purge
                from .login import github_forget

                github_forget(box.root)
                purge(box.root)
                forget(box)
                models.remove_keys()
                browser = box.root / "brain-browser"
                if browser.exists():
                    if browser.resolve() != box.root.resolve() / "brain-browser":
                        raise OSError("Invalid session directory")
                    shutil.rmtree(browser)
                for path in [
                    box.file,
                    box.file.with_suffix(".tmp"),
                    box.root / "brain.json",
                    box.root / "brain.tmp",
                    models.config_path(),
                    models.config_path().with_suffix(".tmp"),
                    models.key_index().with_suffix(".tmp"),
                    *box.root.glob("????-??-??.txt"),
                ]:
                    path.unlink(missing_ok=True)
                clean = {"at": "08:00", "interests": []}
                save(box.profile, clean)
                box.state = {}
                box.p = clean
                tmp.replace(self.path)
                for cache_key in list(cache):
                    if isinstance(cache_key, tuple) and cache_key[1] == str(box.root):
                        cache.pop(cache_key, None)
            self.users = updated
            self.sessions = {k: v for k, v in self.sessions.items() if v[0] != key}
            self.failures.pop(key, None)
            self.active.pop(uid, None)
            if uid != "owner":
                self.boxes.pop(uid, None)
                try:
                    box.profile.unlink(missing_ok=True)
                    for d in (box.root, box.root.parent, box.profile.parent):
                        if d.exists():
                            d.rmdir()
                except OSError:
                    pass  # Never remove unknown files in a profile directory.
