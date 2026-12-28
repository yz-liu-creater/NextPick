"""Loopback-only text conversation. Connection settings stay on this machine."""
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
import threading
from datetime import datetime
import json
import time
import socket
import sys
import re
from .login import SITES
from .connections import action
from .inbox import card
from .models import config
from .accounts import Accounts
from .preferences import rows


class LocalServer(ThreadingHTTPServer):
    allow_reuse_address=False

    def server_bind(self):
        if sys.platform=="win32":
            self.socket.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
        super().server_bind()


def serve(box,port,open_browser=False,on_ready=None):
    accounts=Accounts(box)
    accounts.cookie=f"np_session_{port}"
    host=f"127.0.0.1:{port}"
    origin="http://"+host

    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):
            pass

        def emit(self,data,kind="application/json",cookie=None):
            body=data if isinstance(data,bytes) else (json.dumps(data,ensure_ascii=False) if kind=="application/json" else data).encode()
            self.send_response(200)
            if cookie is not None:
                self.send_header("Set-Cookie",f"{accounts.cookie}={cookie}; HttpOnly; SameSite=Strict; Path=/; Max-Age={604800 if cookie else 0}")
            self.send_header("Content-Type",kind+"; charset=utf-8")
            self.send_header("Cache-Control","public, max-age=86400" if self.path.startswith("/fonts/") else "no-store")
            self.send_header("Referrer-Policy","no-referrer")
            self.send_header("X-Content-Type-Options","nosniff")
            self.send_header("Content-Security-Policy","default-src 'self'; script-src 'unsafe-inline'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'")
            self.send_header("Content-Length",str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.headers.get("Host")!=host:
                return self.send_error(403)
            if self.path=="/version":
                return self.emit({"app":"NextPick","version":2})
            if self.path=="/fonts/song.css":
                return self.emit((Path(__file__).parent/"fonts/song.css").read_text(encoding="utf8"),"text/css")
            if re.fullmatch(r"/fonts/(dm-sans|newsreader|song-[0-9]+)\.woff2",self.path):
                if not (Path(__file__).parent/self.path[1:]).is_file():
                    return self.send_error(404)
                return self.emit((Path(__file__).parent/self.path[1:]).read_bytes(),"font/woff2")
            if self.path=="/":
                return self.emit(Path(__file__).with_name("page.html").read_text(encoding="utf8"),"text/html")
            if self.path=="/state":
                user=accounts.session(self.headers.get("Cookie",""))
                if not user:
                    return self.emit(dict(guest=True,first=not accounts.users,legacy=not accounts.path.exists() and accounts.invite.exists()))
                with accounts.using(user) as box:
                    if not box:
                        return self.send_error(401)
                    return self.state_view(box,user)
            self.send_error(404)

        def state_view(self,box,user):
            owner=user["id"]=="owner"
            sites=[s for s in SITES if owner or s[0]!="Kaggle"]
            return self.emit(dict(version=2,sites=sites,uid=user['id'],name=user['name'],preferences=rows(box.p,box.state.get('feedback',{})),library=box.state.get('library',[]),busy=box.refreshing.locked(),cards=[card(x,i) for i,x in enumerate(box.state.get("cards",[]))],mode=config()["mode"],brief=box.state.get("brief",""),
                                  time=box.p.get("at","08:00"),new=not box.p.get("interests"),
                                  last=box.state.get("answer","")))

        def do_POST(self):
            if self.path not in ("/reply","/connections","/auth","/logout","/library","/delete-account","/mail") or self.headers.get("Origin")!=origin or self.headers.get("Host")!=host:
                return self.send_error(403)
            try:
                size=int(self.headers.get("Content-Length","0"))
            except ValueError:
                return self.send_error(400)
            if not 0<size<(2000000 if self.path=="/library" else 8192):
                return self.send_error(400)
            text=self.rfile.read(size).decode().strip()
            if self.path=="/auth":
                try:
                    body=json.loads(text)
                    sid,user=accounts.authenticate(body)
                    accounts.session(self.headers.get("Cookie",""),logout=True)
                except (ValueError,KeyError,TypeError,AttributeError) as e:
                    return self.emit(dict(ok=False,message=str(e) if type(e) is ValueError else "请检查输入。"))
                if body.get("register"):
                    def initial():
                        with accounts.using(user) as b:
                            if b and not b.state.get("cards") and not b.tick():
                                b.refresh()
                    threading.Thread(target=initial,daemon=True).start()
                return self.emit(dict(ok=True),cookie=sid)
            user=accounts.session(self.headers.get("Cookie",""),self.path=="/logout")
            if self.path=="/logout":
                return self.emit(dict(ok=True),cookie="")
            if not user or self.headers.get("X-NextPick")!=user["id"]:
                return self.send_error(401)
            if self.path=="/delete-account":
                try:
                    body=json.loads(text)
                    if not isinstance(body,dict):
                        return self.send_error(400)
                    accounts.delete(user,body)
                except ValueError as e:
                    return self.emit(dict(ok=False,message=str(e)))
                except Exception:
                    return self.emit(dict(ok=False,message="清理未完成，请关闭同步窗口，检查系统钥匙串与文件权限后重试。"))
                return self.emit(dict(ok=True),cookie="")
            with accounts.using(user) as box:
                if not box:
                    return self.send_error(401)
                return self.process(box,text)

        def process(self,box,text):
            if self.path=="/library":
                try:
                    payload=json.loads(text)
                    entries=[payload["card"]] if isinstance(payload,dict) else payload
                    if not isinstance(entries,list) or len(entries)>500 or not all(
                        isinstance(x,dict) and isinstance(x.get("title"),str) and isinstance(x["links"][0][1],str)
                        and x["links"][0][1].startswith("https://") for x in entries):
                        raise ValueError()
                except (ValueError,TypeError,KeyError,IndexError):
                    return self.send_error(400)
                with box.lock:
                    if isinstance(payload,dict):
                        url=entries[0]["links"][0][1]
                        keep=[c for c in box.state.get("library",[]) if c["links"][0][1]!=url]
                        entries=keep if payload.get("remove") else entries+keep
                        if len(entries)>500:
                            return self.send_error(400)
                    box.state["library"]=entries
                    box.persist()
                return self.emit(dict(ok=True,library=entries))
            if self.path in ("/connections","/mail"):
                if self.headers.get_content_type()!="application/json":
                    return self.send_error(415)
                try:
                    body=json.loads(text)
                except ValueError:
                    return self.send_error(400)
                if not isinstance(body,dict):
                    return self.send_error(400)
                if self.path=="/mail":
                    from .mail import handle
                    return self.emit(handle(box,body))
                return self.emit(action(body,box.root))
            answer=box.handle(text)
            with box.lock:
                box.state["answer"]=answer
                box.persist()
            self.emit(dict(answer=answer))

    def timer():
        # A slow fetch for one account must not hold up another account's delivery.
        workers={}
        retry={}
        last_poll={}
        syncing={}
        def poll(user):
            from .mail_reply import sync
            with accounts.using(user) as current:
                if current:
                    sync(current)

        def run(user):
            try:
                if user is None:
                    box.tick()
                else:
                    with accounts.using(user) as current:
                        if current:
                            current.tick()
            except Exception as exc:
                retry[user["id"] if user else "owner"]=time.monotonic()+30
                print("Account refresh failed:",type(exc).__name__)

        while True:
            try:
                with accounts.lock:
                    rows=[(u,accounts.boxes[u["id"]]) for u in accounts.users.values()]
                    if not rows and not accounts.path.exists():
                        rows=[(None,box)]
                for user,current in rows:
                    key=user["id"] if user else "owner"
                    mail=current.state.get("mail",{})
                    if (user and mail.get("enabled") and mail.get("replies") and mail.get("threads")
                            and time.monotonic()>=last_poll.get(key,0)
                            and (key not in syncing or not syncing[key].is_alive())):
                        last_poll[key]=time.monotonic()+120
                        syncing[key]=threading.Thread(target=poll,args=(user,),daemon=True)
                        syncing[key].start()
                    if key in workers and workers[key].is_alive():
                        continue
                    if retry.get(key,0)>time.monotonic() or not current.due(datetime.now()):
                        continue
                    workers[key]=threading.Thread(target=run,args=(user,),daemon=True)
                    workers[key].start()
            except Exception as exc:
                print("Timer error:",type(exc).__name__)
            time.sleep(1)
    try:
        server=LocalServer(("127.0.0.1",port),Handler)
    except OSError:
        if on_ready:
            raise
        from urllib.request import urlopen
        with urlopen(origin+"/version",timeout=3) as response:
            info=json.load(response)
        if info.get("app")!="NextPick" or info.get("version")!=2:
            raise
        if open_browser:
            import webbrowser
            webbrowser.open(accounts.address(origin,open_browser))
        return
    accounts.start()
    threading.Thread(target=timer,daemon=True).start()
    if on_ready:
        on_ready(server,accounts.address(origin,False))
    else:
        print(origin,flush=True)
    if open_browser:
        import webbrowser
        webbrowser.open(accounts.address(origin,open_browser))
    with server:
        server.serve_forever(poll_interval=0.2)
