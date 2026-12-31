"""Credential entry stays in the local terminal or the provider's own browser."""

import getpass
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import webbrowser

SITES = [
    ("Kaggle", "https://www.kaggle.com/competitions", "官方 OAuth · 登录后自动读取"),
    ("GitHub", "https://github.com/login", "公开读取 · 可选令牌提高配额"),
    ("Hugging Face", "https://huggingface.co/login", "Spaces 热榜 · 公开读取"),
    ("Devpost", "https://devpost.com/hackathons", "公开读取 · 降低频率"),
    ("阿里云天池", "https://tianchi.aliyun.com/competition", "公开赛程与规则"),
    ("Datawhale", "https://www.datawhale.cn/", "GitHub 公开仓库 · 无需登录"),
    ("DrivenData", "https://www.drivendata.org/competitions/", "公开赛程与规则"),
    ("AIcrowd", "https://www.aicrowd.com/challenges?status=running", "公开赛程与规则"),
    ("Codabench", "https://www.codabench.org/", "公开阶段与条款"),
    ("Numerai", "https://numer.ai/", "公开赛程与提交说明"),
    ("WorldQuant BRAIN", "https://platform.worldquantbrain.com/competitions", "IQC 规则与账号同步"),
]


def kaggle_command():
    if Path(sys.executable).with_name("python312._pth").exists():
        return [sys.executable, "-c", "from kaggle.cli import main; main()"]
    return [cli_path()]


def cli_path():
    if Path(sys.executable).with_name("python312._pth").exists():
        return sys.executable
    name = "kaggle.exe" if os.name == "nt" else "kaggle"
    local = Path(sys.executable).parent / name
    return str(local) if local.exists() else shutil.which("kaggle")


def github_token():
    token = os.getenv("GITHUB_TOKEN")
    if token:
        return token
    try:
        import keyring

        return keyring.get_password("NextPick", "github")
    except Exception:
        return None


GITHUB_VAULT = "NextPick GitHub"


def github_id(root):
    return hashlib.sha256(str(Path(root).resolve()).encode("utf-8")).hexdigest()


def github_linked(root):
    return bool(root and (Path(root) / "github.local").is_file())


def github_access(root, owner):
    """Per-account credentials take priority. Only the original account uses CLI settings."""
    if github_linked(root):
        try:
            import keyring

            return keyring.get_password(GITHUB_VAULT, github_id(root))
        except Exception:
            return None
    return github_token() if owner else None


def github_forget(root):
    if github_linked(root):
        import keyring

        if keyring.get_password(GITHUB_VAULT, github_id(root)) is not None:
            keyring.delete_password(GITHUB_VAULT, github_id(root))
        (Path(root) / "github.local").unlink(missing_ok=True)


def github_configure(root, key):
    from .transport import get

    if (
        not isinstance(key, str)
        or not key
        or len(key) > 512
        or not key.isascii()
        or not key.isprintable()
        or " " in key
    ):
        return dict(ok=False, message="请填写有效的 GitHub 令牌。")
    response = get(
        "https://api.github.com/rate_limit",
        headers={"Authorization": "Bearer " + key},
        timeout=(4, 7),
        allow_redirects=False,
    )
    if response.status_code != 200 or "search" not in response.json().get("resources", {}):
        return dict(ok=False, message="未通过 GitHub 验证，原设置已保留。")
    import keyring

    root = Path(root)
    root.mkdir(exist_ok=True, parents=True)
    marker = root / "github.local"
    replacing = marker.exists()
    marker.write_text("linked\n", encoding="ascii")
    try:
        keyring.set_password(GITHUB_VAULT, github_id(root), key)
    except Exception:
        if not replacing:
            marker.unlink(missing_ok=True)
        raise
    return dict(ok=True, message="已连接 GitHub。")


def main():
    for i, (name, _, desc) in enumerate(SITES, 1):
        print(i, name, desc)
    choice = int(input("选择平台序号："))
    if not 1 <= choice <= len(SITES):
        return
    if choice == 1:
        if not cli_path():
            raise SystemExit("Install nextpick[login] first")
        subprocess.run(
            [*kaggle_command(), "auth", "login"],
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            check=True,
        )
    elif choice == 2:
        import keyring

        webbrowser.open("https://github.com/settings/tokens")
        token = getpass.getpass("只需要公开信息读取权限，令牌保存在系统钥匙串。留空清除：")
        if token:
            keyring.set_password("NextPick", "github", token)
        elif keyring.get_password("NextPick", "github"):
            keyring.delete_password("NextPick", "github")
    else:
        webbrowser.open(SITES[choice - 1][1])


if __name__ == "__main__":
    main()
