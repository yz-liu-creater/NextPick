"""Credential entry stays in the local terminal or the provider's own browser."""
import getpass
import os
from pathlib import Path
import shutil
import subprocess
import sys
import webbrowser

SITES=[
 ("Kaggle","https://www.kaggle.com/competitions","官方 OAuth · 登录后自动读取"),
 ("GitHub","https://github.com/login","公开读取 · 可选令牌提高配额"),
 ("Hugging Face","https://huggingface.co/login","Spaces 热榜 · 公开读取"),
 ("Devpost","https://devpost.com/hackathons","公开读取 · 降低频率"),
 ("阿里云天池","https://tianchi.aliyun.com/competition","官网登录 · 手动导入"),
 ("Datawhale","https://www.datawhale.cn/","GitHub 公开仓库 · 无需登录"),
 ("DrivenData","https://www.drivendata.org/competitions/","官网登录 · 手动导入"),
 ("AIcrowd","https://www.aicrowd.com/challenges?status=running","公开赛程与规则"),
 ("Codabench","https://www.codabench.org/","官网登录 · 手动导入"),
 ("Numerai","https://numer.ai/","官网登录 · 手动导入"),
 ("WorldQuant BRAIN","https://platform.worldquantbrain.com/competitions","IQC 规则与账号同步")]


def kaggle_command():
    if Path(sys.executable).with_name("python312._pth").exists():
        return [sys.executable,"-c","from kaggle.cli import main; main()"]
    return [cli_path()]

def cli_path():
    if Path(sys.executable).with_name("python312._pth").exists():
        return sys.executable
    name="kaggle.exe" if os.name=="nt" else "kaggle"
    local=Path(sys.executable).parent/name
    return str(local) if local.exists() else shutil.which("kaggle")


def github_token():
    token=os.getenv("GITHUB_TOKEN")
    if token:
        return token
    try:
        import keyring
        return keyring.get_password("NextPick","github")
    except Exception:
        return None


def main():
    for i,(name,_,desc) in enumerate(SITES,1):
        print(i,name,desc)
    choice=int(input("选择平台序号："))
    if not 1<=choice<=len(SITES):
        return
    if choice==1:
        if not cli_path():
            raise SystemExit("Install nextpick[login] first")
        subprocess.run([*kaggle_command(),"auth","login"],creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0),check=True)
    elif choice==2:
        import keyring
        webbrowser.open("https://github.com/settings/tokens")
        token=getpass.getpass("只需要公开信息读取权限，令牌保存在系统钥匙串。留空清除：")
        if token:
            keyring.set_password("NextPick","github",token)
        elif keyring.get_password("NextPick","github"):
            keyring.delete_password("NextPick","github")
    else:
        webbrowser.open(SITES[choice-1][1])


if __name__=="__main__":
    main()
