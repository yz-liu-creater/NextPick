"""Build and smoke-test the console-free Windows x64 application from a clean folder."""

import argparse
import hashlib
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from urllib.request import urlretrieve
import zipfile

from windows.build_host import compile_host

PYTHON_URL = "https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip"
PYTHON_SHA256 = "4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3"
PROJECT = Path(__file__).resolve().parent


def included_files(project):
    for name in (
        "desktop.py",
        "README.md",
        "LICENSE",
        "THIRD_PARTY.md",
        "docs/guide.md",
        "docs/preview.png",
        "docs/preferences.png",
        "SECURITY.md",
        "CONTRIBUTING.md",
        "example.json",
        "nextpick/page.html",
    ):
        yield project / name
    for path in (project / "nextpick").glob("*.py"):
        if not path.name.startswith(".") and ".local." not in path.name:
            yield path
    for path in (project / "nextpick/fonts").iterdir():
        if path.suffix in (".woff2", ".css", ".txt"):
            yield path


def runtime_files(runtime, work, cache):
    archive = cache / "embed.zip" if cache else work / "embed.zip"
    if not cache:
        urlretrieve(PYTHON_URL, archive)
    if hashlib.sha256(archive.read_bytes()).hexdigest() != PYTHON_SHA256:
        raise ValueError("Unexpected CPython archive")
    with zipfile.ZipFile(archive) as z:
        z.extractall(runtime)
    (runtime / "python312._pth").write_text("python312.zip\n.\nLib\n..\n", "ascii")
    offline = ["--no-index", "--find-links", str(cache / "wheels")] if cache else []
    subprocess.run(
        [
            sys.executable,
            "-m",
            "pip",
            "install",
            "--disable-pip-version-check",
            "--target",
            str(runtime / "Lib"),
            "--ignore-installed",
            "--no-compile",
            "--require-hashes",
            "--only-binary=:all:",
            *offline,
            "-r",
            str(PROJECT / "windows-requirements.txt"),
        ],
        check=True,
    )


def build(cache=None):
    if sys.platform != "win32" or sys.version_info[:2] != (3, 12) or sys.maxsize < 2**32:
        raise SystemExit("请使用 Windows x64 和 64 位 Python 3.12 构建。")
    dest = PROJECT / "dist"
    dest.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest) as td:
        work = Path(td)
        base = work / "NextPick"
        runtime = base / "runtime"
        runtime_files(runtime, work, cache)
        for path in included_files(PROJECT):
            target = base / path.relative_to(PROJECT)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)
        compile_host(PROJECT, base, cache / "webview.zip" if cache else None)
        # Import from the embedded interpreter without touching a user's data or starting the tray.
        subprocess.run(
            [
                str(runtime / "python.exe"),
                "-B",
                "-X",
                "utf8",
                "-c",
                "import desktop, nextpick.web, nextpick.discovery, nextpick.mail_reply, keyring, playwright.sync_api; "
                "from pathlib import Path; assert Path('nextpick/page.html').is_file()",
            ],
            cwd=base,
            check=True,
        )
        archive = work / "NextPick-Windows-x64.zip"
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
            for path in sorted(base.rglob("*")):
                if (
                    not path.is_file()
                    or path.is_relative_to(runtime / "Lib/bin")
                    or "__pycache__" in path.parts
                ):
                    continue
                if path.suffix in (".pyc", ".local", ".tmp", ".log") or ".local." in path.name:
                    raise ValueError("Local file in package: " + path.name)
                z.write(path, path.relative_to(work))
        with zipfile.ZipFile(archive) as z:
            if z.testzip() is not None or "NextPick/NextPick.exe" not in z.namelist():
                raise ValueError("Incomplete archive")
        output = dest / archive.name
        archive.replace(output)
        checksum = hashlib.sha256(output.read_bytes()).hexdigest()
        output.with_suffix(".zip.sha256").write_text(
            f"{checksum}  {output.name}\n", encoding="ascii"
        )
        print(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="构建 NextPick Windows x64 桌面包。")
    parser.add_argument(
        "--offline", type=Path, help="包含 embed.zip、webview.zip 与 wheels/ 的本地目录"
    )
    build(parser.parse_args().offline)
