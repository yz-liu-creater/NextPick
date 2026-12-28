"""User-initiated connection checks. Private values never enter the web response."""
import os
import json
import subprocess
from threading import Lock

from . import models, sources
from .login import cli_path,kaggle_command

saving = Lock()
authorizing = Lock()


def public_settings():
    cfg = models.config()
    return {k: cfg[k] for k in ("mode", "base", "model", "env") if k in cfg}


def codex_status():
    try:
        code = models.codex()
    except RuntimeError:
        return False
    result = subprocess.run([code, "login", "status"],creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0), capture_output=True, timeout=10)
    return not result.returncode and b"chatgpt" in (result.stdout+result.stderr).lower()


def kaggle_read():
    if not cli_path():
        return dict(ok=False, message="请先安装 Kaggle CLI。")
    try:
        rows = list(sources.kaggle())
    except subprocess.CalledProcessError as e:
        err = str(e.stderr or "") + str(e.stdout or "")
        if "Authentication required" in err or "401" in err:
            return dict(ok=False, message="尚未获得 API 授权。请点击「登录 Kaggle」并在浏览器确认。")
        return dict(ok=False, message="读取失败，请检查网络与 Kaggle 账号权限。")
    if not rows:
        return dict(ok=False, message="未读到比赛，暂时无法验证连接。")
    return dict(ok=True, message=f"读取成功，本次获得 {len(rows)} 场比赛。", samples=[
        {"name":x["title"], "url":x["url"]} for x in rows[:3]])


def authorize(provider):
    if not authorizing.acquire(False):
        return dict(ok=False, message="有一个登录流程正在进行。")
    try:
        if provider=="kaggle":
            if not cli_path():
                return dict(ok=False, message="请先安装 Kaggle CLI。")
            cmd=[*kaggle_command(),"auth","login"]
        else:
            if codex_status():
                return dict(ok=True,message="已登录 ChatGPT，可直接测试并保存。")
            cmd=[models.codex(),"login"]
        subprocess.run(cmd,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0), stdin=subprocess.DEVNULL, capture_output=True, timeout=240)
        if provider=="kaggle":
            from .catalog import cache
            cache.pop("Kaggle",None)
            return kaggle_read()
        ok=codex_status()
        return dict(ok=ok,message="已登录 ChatGPT，可直接测试并保存。" if ok else "未完成登录，请重试。")
    finally:
        authorizing.release()


def configure(body,commit):
    mode=body.get("mode")
    if mode not in ("local","account","api"):
        raise ValueError()
    cfg=dict(mode=mode)
    token=None
    if mode!="local":
        cfg["model"]=body.get("model","").strip()
        if mode=="account":
            if not codex_status():
                return dict(ok=False,message="请先用 Codex 登录 ChatGPT。")
        else:
            base=body["base"].strip().rstrip("/")
            url=models.endpoint(base)
            if not cfg["model"]:
                return dict(ok=False,message="请输入模型 ID。")
            cfg.update(base=base,env=body.get("env") is True)
            token=body.get("key","").strip() or None
            if cfg["env"]:
                previous=models.config()
                if previous.get("mode")!="api" or not previous.get("env") or previous.get("base")!=base:
                    return dict(ok=False,message="环境变量只可用于原先配置的服务地址。")
                token=None
            if token and not cfg["env"]:
                import keyring
            if not token and not cfg["env"] and not base.startswith(("http://localhost","http://127.0.0.1","http://[::1]")):
                import keyring
                if not keyring.get_password(models.vault(),url):
                    return dict(ok=False,message="这个地址还没有保存密钥，请填写 API Key。")
        if models.ask(cfg,'仅返回 {"ok":true}',{},test_key=token).get("ok") is not True:
            return dict(ok=False,message="未收到预期的 JSON，原配置未变。")
    if not commit:
        return dict(ok=True,message="连接测试通过，尚未保存。" if mode!="local" else "本地规则无需连接。")
    with saving:
        if mode=="api" and token:
            import keyring
            models.remember_key(url,token)
        path=models.config_path()
        path.parent.mkdir(parents=True,exist_ok=True)
        tmp=path.with_suffix(".tmp")
        tmp.write_text(json.dumps(cfg),encoding="utf8")
        tmp.replace(path)
    return dict(ok=True,message="已保存，下次回复或生成推荐时生效。",settings=public_settings())


def action(payload,root=None):
    try:
        task=payload.get("action")
        if models.scope.get():
            if task=="status":
                return dict(ok=True,settings=public_settings(),logged=False)
            if (task not in ("brain-login","source","api-models","forget","test","save") or
                    payload.get("name")=="Kaggle" or payload.get("mode")=="account" or payload.get("env")):
                return dict(ok=False,message="此连接仅供本机原账号使用。")
        if task=="account-models":
            return dict(ok=True,models=account_models())
        if task=="api-models":
            return api_models(payload)
        if task=="forget":
            return forget(payload)
        if task=="sources":
            from .catalog import scan
            return dict(ok=True,rows=scan(payload.get("refresh") is True))
        if task=="brain-login" and root:
            from .competitions import sync
            try:
                sync(root,login=True)
                from .catalog import cache
                cache.pop(("WorldQuant BRAIN",str(root)),None)
                return dict(ok=True)
            except Exception:
                return dict(ok=False,message="同步未完成。请在专用窗口登录并打开比赛列表，原记录已保留。")
        if task=="source":
            from .catalog import check,PROVIDERS
            name=payload["name"]
            if name in PROVIDERS:
                item=check(name,payload.get("refresh") is True,root)
                return {k:item[k] for k in ("name","status","ok","samples")}
        if task=="status":
            return dict(ok=True,settings=public_settings(),logged=codex_status())
        if task=="kaggle-check":
            return kaggle_read()
        if task in ("kaggle-login","account-login"):
            return authorize(task.split("-")[0])
        if task in ("test","save"):
            return configure(payload,task=="save")
    except subprocess.TimeoutExpired:
        return dict(ok=False,message="等待超时，请重新检查连接。")
    except Exception as e:
        return dict(ok=False,message="操作失败，未切换配置。请检查服务地址、密钥、模型 ID 或账号状态。",error=type(e).__name__)
    return dict(ok=False,message="不支持的操作。")

def account_models():
    """Query Codex app-server without reading or copying its login state."""
    import threading
    proc=subprocess.Popen([models.codex(),"app-server"],creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0),stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                          text=True,encoding="utf8")
    timer=threading.Timer(22,proc.kill)
    timer.start()
    try:
        def send(message):
            proc.stdin.write(json.dumps(message)+"\n")
            proc.stdin.flush()
            if "id" not in message:
                return
            for line in proc.stdout:
                row=json.loads(line)
                if row.get("id")==message["id"]:
                    return row["result"]
            raise RuntimeError("No response")
        send(dict(id=1,method="initialize",params=dict(clientInfo=dict(name="nextpick",version="1.0.0"))))
        send(dict(method="initialized"))
        info=send(dict(id=2,method="model/list",params=dict(limit=80)))
        return [dict(id=x["model"],name=x.get("displayName") or x["model"],default=x.get("isDefault",False))
                for x in info["data"] if not x.get("hidden")]
    finally:
        proc.stdin.close()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        timer.cancel()
        proc.stdout.close()


def api_models(body):
    import requests
    import keyring
    base=body["base"].strip().rstrip("/")
    url=models.endpoint(base)
    cfg=models.config()
    key=body.get("key","").strip()
    if not key and cfg.get("mode")=="api" and cfg.get("base")==base and cfg.get("env"):
        key=os.environ.get("NEXTPICK_API_KEY")
    if not key:
        key=keyring.get_password(models.vault(),url)
    if not key and models.urlsplit(url).hostname not in ("localhost","127.0.0.1","::1"):
        return dict(ok=False,message="请先输入这个服务的 API Key。")
    r=requests.get(base+"/models",headers={"Authorization":"Bearer "+key} if key else {},
                   allow_redirects=False,timeout=(5,15))
    if r.status_code!=200:
        return dict(ok=False,message=f"模型列表读取失败（HTTP {r.status_code}），请检查密钥，或手动指定模型。")
    rows=r.json().get("data",[])
    options=sorted({m["id"] for m in rows if isinstance(m.get("id"),str)
                    and not any(k in m["id"].lower() for k in ("embedding","tts","image-","whisper","moderation","transcribe"))})
    return dict(ok=bool(options),models=options,message="已读取模型，请选择。" if options else "没有读到模型，仍可手动输入。")


def forget(body):
    import keyring
    base=body["base"].strip().rstrip("/")
    url=models.endpoint(base)
    with saving:
        cfg=models.config()
        if keyring.get_password(models.vault(),url):
            keyring.delete_password(models.vault(),url)
        if cfg.get("mode")=="api" and cfg.get("base")==base and not cfg.get("env"):
            tmp=models.config_path().with_suffix(".tmp")
            tmp.write_text('{"mode":"local"}',encoding="utf8")
            tmp.replace(models.config_path())
    return dict(ok=True,settings=public_settings(),message="已清除这个地址保存在系统钥匙串中的密钥。")
