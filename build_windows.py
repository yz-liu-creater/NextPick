"""Build a local x64 ZIP with Windows CPython 3.12, without copying any account data."""
import hashlib, shutil, subprocess, sys, tempfile, zipfile
from pathlib import Path
from windows.build_host import compile_host
from urllib.request import urlretrieve

def build():
    if sys.platform!="win32" or sys.version_info[:2]!=(3,12) or sys.maxsize<2**32:
        raise SystemExit("Build with Windows x64 Python 3.12")
    project=Path(__file__).resolve().parent
    dest=project/"dist"
    dest.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as td:
        base=Path(td)/"NextPick"
        runtime=base/"runtime"
        archive=Path(td)/"embed.zip"
        urlretrieve("https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip",archive)
        if hashlib.sha256(archive.read_bytes()).hexdigest()!="4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3":
            raise ValueError("Unexpected runtime archive")
        with zipfile.ZipFile(archive) as z:
            z.extractall(runtime)
        (runtime/"python312._pth").write_text("python312.zip\n.\nLib\n..\n","ascii")
        subprocess.run([sys.executable,"-m","pip","install","--target",str(runtime/"Lib"),
            "--ignore-installed","--no-compile","-r",str(project/"windows-requirements.txt")],check=True)
        for path in [project/"desktop.py",project/"README.md",
                     project/"nextpick/page.html",*(project/"nextpick").glob("*.py"),*(project/"nextpick/fonts").glob("*")]:
            target=base/path.relative_to(project)
            target.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(path,target)
        compile_host(project,base)
        with zipfile.ZipFile(dest/"NextPick-Windows-x64.zip","w",zipfile.ZIP_DEFLATED) as z:
            for p in base.rglob("*"):
                if not p.is_file() or p.is_relative_to(runtime/"Lib/bin") or "__pycache__" in p.parts:continue
                z.write(p,p.relative_to(td))

if __name__=="__main__":
    build()
