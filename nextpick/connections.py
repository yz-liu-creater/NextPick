"""User-initiated connection checks. Private values never enter the web response."""

import os
import json
import subprocess
from threading import Lock

from . import models, sources, providers, model_catalog
import requests
from .kaggle_meta import KaggleError
from .login import cli_path, kaggle_command

saving = Lock()
authorizing = Lock()


def public_settings():
    cfg = models.config()
    return {k: cfg[k] for k in ("mode", "base", "model", "env") if k in cfg}


def _source(name, root, refresh):
    from .catalog import check

    item = check(name, refresh, root)
    result = {k: item[k] for k in ("name", "status", "ok", "samples", "failed", "count", "stale")}
    if name == "Kaggle":
        result["needs_login"] = item["status"] == "需授权"
    return result


def kaggle_read(root=None):
    if not cli_path():
        return dict(ok=False, message="请先安装 Kaggle CLI。")
    if root is not None:
        result = _source("Kaggle", root, True)
        return dict(result, message=result["status"])
    try:
        rows = list(sources.kaggle())
    except KaggleError as exc:
        return dict(ok=False, message=str(exc), needs_login=exc.code == "auth")
    except subprocess.CalledProcessError as e:
        err = str(e.stderr or "") + str(e.stdout or "")
        if "Authentication required" in err or "401" in err:
            return dict(
                ok=False, message="尚未获得 API 授权。请点击「登录 Kaggle」并在浏览器确认。"
            )
        return dict(ok=False, message="读取失败，请检查网络与 Kaggle 账号权限。")
    if not rows:
        return dict(ok=False, message="未读到比赛，暂时无法验证连接。")
    return dict(
        ok=True,
        message=f"读取成功，本次获得 {len(rows)} 场比赛。",
        samples=[{"name": x["title"], "url": x["url"]} for x in rows[:3]],
    )


def authorize(provider, root=None):
    if not authorizing.acquire(False):
        return dict(ok=False, message="有一个登录流程正在进行。")
    try:
        if provider != "kaggle" or not cli_path():
            return dict(ok=False, message="请先安装 Kaggle CLI。")
        cmd = [*kaggle_command(), "auth", "login"]
        result = subprocess.run(
            cmd,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=240,
        )
        if result.returncode:
            return dict(ok=False, message="未完成 Kaggle 授权。")
        return kaggle_read(root)
    finally:
        authorizing.release()


def configure(body, commit):
    mode = body.get("mode")
    if mode not in ("local", "api"):
        return dict(ok=False, message="仅支持 API Key 或本地规则。")
    cfg = dict(mode=mode)
    token = None
    if mode == "api":
        cfg["model"] = body.get("model", "").strip()
        if not cfg["model"] or not providers.allowed(cfg["model"], body.get("base", "")):
            return dict(ok=False, message="请选择支持的对话模型。")
        base = body["base"].strip().rstrip("/")
        url = models.endpoint(base)
        cfg.update(base=base, env=body.get("env") is True)
        token = body.get("key", "").strip() or None
        if cfg["env"]:
            previous = models.config()
            if (
                previous.get("mode") != "api"
                or not previous.get("env")
                or previous.get("base") != base
            ):
                return dict(ok=False, message="环境变量只可用于原先配置的服务地址。")
            token = None
        if (
            not token
            and not cfg["env"]
            and not base.startswith(("http://localhost", "http://127.0.0.1", "http://[::1]"))
        ):
            import keyring

            if not keyring.get_password(models.vault(), url):
                return dict(ok=False, message="这个地址还没有保存密钥，请填写 API Key。")
        response = models.ask(cfg, '仅返回 {"ok":true}', {}, test_key=token)
        if response.get("ok") is not True:
            return dict(ok=False, message="未收到预期的 JSON，原配置未变。")
    if not commit:
        return dict(
            ok=True, message="连接测试通过，尚未保存。" if mode != "local" else "本地规则无需连接。"
        )
    with saving:
        if mode == "api" and token:
            models.remember_key(url, token)
        path = models.config_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(cfg), encoding="utf8")
        tmp.replace(path)
    return dict(ok=True, message="已保存，下次回复或生成推荐时生效。", settings=public_settings())


def problem(status):
    return {
        400: "模型或参数不受支持，请换一个对话模型。",
        401: "密钥无效或已过期，请重新授权或填写密钥。",
        402: "服务商余额不足，请检查额度。",
        403: "当前账号没有访问权限，请检查模型权限和服务区域。",
        404: "此接口或模型不可用，请核对模型 ID。",
        429: "请求过于频繁或额度已用完，请稍后再试。",
    }.get(status, f"模型服务暂时不可用（HTTP {status}）。")


def action(payload, root=None):
    try:
        task = payload.get("action")
        if task == "model-catalog":
            catalog = model_catalog.refresh()
            return dict(
                ok=True,
                catalog=catalog,
                message="" if model_catalog.last else "目录服务暂不可用，沿用内置列表。",
            )
        if task == "status":
            return dict(
                ok=True,
                settings=public_settings(),
                services=providers.SERVICES,
                catalog=model_catalog.cache,
            )
        if models.scope.get():
            if (
                task
                not in (
                    "brain-login",
                    "source",
                    "api-models",
                    "forget",
                    "test",
                    "save",
                    "github-save",
                    "github-remove",
                )
                or payload.get("name") == "Kaggle"
                or payload.get("env")
            ):
                return dict(ok=False, message="此连接仅供本机原账号使用。")
        if root and task in ("github-save", "github-remove"):
            from .login import github_configure, github_forget

            with saving:
                if task == "github-save":
                    return github_configure(root, payload.get("key"))
                github_forget(root)
                return dict(ok=True, message="已移除这个账号的令牌。")
        if task == "api-models":
            return api_models(payload)
        if task == "forget":
            return forget(payload)
        if task == "sources":
            from .catalog import scan

            return dict(ok=True, rows=scan(payload.get("refresh") is True))
        if task == "brain-login" and root:
            from .competitions import sync

            try:
                sync(root, login=True)
                from .catalog import cache

                cache.pop(("WorldQuant BRAIN", str(root)), None)
                return dict(ok=True)
            except Exception:
                return dict(
                    ok=False, message="同步未完成。请在专用窗口登录并打开比赛列表，原记录已保留。"
                )
        if task == "source":
            from .catalog import PROVIDERS

            name = payload["name"]
            if name in PROVIDERS:
                return _source(name, root, payload.get("refresh") is True)
        if task == "kaggle-check":
            return kaggle_read(root)
        if task == "kaggle-login":
            return authorize(task.split("-")[0], root)
        if task in ("test", "save"):
            return configure(payload, task == "save")
    except (subprocess.TimeoutExpired, requests.Timeout):
        return dict(ok=False, message="连接超时，请稍后重试。")
    except requests.HTTPError as e:
        return dict(
            ok=False, message=problem(e.response.status_code if e.response is not None else 0)
        )
    except requests.ConnectionError:
        return dict(ok=False, message="无法连接服务，请检查网络和服务地址。")
    except Exception as e:
        return dict(
            ok=False,
            message="操作失败，未切换配置。请检查服务地址、密钥或模型 ID。",
            error=type(e).__name__,
        )
    return dict(ok=False, message="不支持的操作。")


def api_models(body):
    import requests
    import keyring

    base = body["base"].strip().rstrip("/")
    url = models.endpoint(base)
    if not providers.allowed("", base):
        return dict(ok=False, message="不支持此服务。")
    cfg = models.config()
    key = body.get("key", "").strip()
    if not key and cfg.get("mode") == "api" and cfg.get("base") == base and cfg.get("env"):
        key = os.environ.get("NEXTPICK_API_KEY")
    if not key:
        key = keyring.get_password(models.vault(), url)
    if not key and models.urlsplit(url).hostname not in ("localhost", "127.0.0.1", "::1"):
        return dict(ok=False, message="请先输入这个服务的 API Key。")
    gemini = base == "https://generativelanguage.googleapis.com/v1beta/openai"
    headers = {"Authorization": "Bearer " + key} if key else {}
    r = requests.get(
        "https://generativelanguage.googleapis.com/v1beta/models?pageSize=1000"
        if gemini
        else base + "/models",
        headers={"x-goog-api-key": key} if gemini else headers,
        allow_redirects=False,
        timeout=(5, 15),
    )
    if r.status_code != 200:
        return dict(
            ok=False,
            message=problem(r.status_code)
            if r.status_code not in (404, 405)
            else "服务商未提供模型列表，请选择预设或填写模型 ID。",
        )
    payload = r.json()
    rows = payload.get("data", [])
    if gemini:
        rows = [
            {"id": m["name"].removeprefix("models/")}
            for m in payload.get("models", [])
            if "generateContent" in m.get("supportedGenerationMethods", [])
            and m.get("name", "").startswith("models/gemini-")
        ]
    options = sorted(
        {
            m["id"]
            for m in rows
            if isinstance(m, dict)
            and isinstance(m.get("id"), str)
            and providers.allowed(m["id"])
            and (
                not isinstance(m.get("architecture"), dict)
                or "text" in m["architecture"].get("output_modalities", ["text"])
            )
            and not any(
                k in m["id"].lower()
                for k in (
                    "embedding",
                    "tts",
                    "image-",
                    "whisper",
                    "moderation",
                    "transcribe",
                    "rerank",
                    "realtime",
                    "audio",
                    "dall-e",
                    "video",
                    "omni-moderation",
                    "bge-",
                    "speech",
                    "asr-",
                )
            )
        }
    )
    return dict(
        ok=bool(options),
        models=model_catalog.rank(rows, base, options),
        message="已读取模型，请选择。" if options else "没有读到模型，仍可手动输入。",
    )


def forget(body):
    import keyring

    base = body["base"].strip().rstrip("/")
    url = models.endpoint(base)
    with saving:
        cfg = models.config()
        if keyring.get_password(models.vault(), url):
            keyring.delete_password(models.vault(), url)
        if cfg.get("mode") == "api" and cfg.get("base") == base and not cfg.get("env"):
            tmp = models.config_path().with_suffix(".tmp")
            local = {"mode": "local"}
            tmp.write_text(json.dumps(local), encoding="utf8")
            tmp.replace(models.config_path())
    return dict(
        ok=True, settings=public_settings(), message="已清除这个地址保存在系统钥匙串中的密钥。"
    )
