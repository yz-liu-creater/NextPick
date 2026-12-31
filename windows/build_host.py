import os, subprocess, hashlib, zipfile, tempfile
from pathlib import Path
from urllib.request import urlretrieve


def compile_host(project, base, cache=None):
    version = "1.0.2903.40"
    with tempfile.TemporaryDirectory() as temp:
        sdk = Path(temp)
        pkg = cache or sdk / "webview.zip"
        if not cache:
            urlretrieve(
                f"https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/{version}/microsoft.web.webview2.{version}.nupkg",
                pkg,
            )
        if (
            hashlib.sha256(pkg.read_bytes()).hexdigest()
            != "ef128016dd1e51c59178c827ed5b8aa3322c57afa8675d930f8109505542ad74"
        ):
            raise ValueError("Unexpected WebView2 SDK")
        libs = ["Microsoft.Web.WebView2.Core.dll", "Microsoft.Web.WebView2.WinForms.dll"]
        with zipfile.ZipFile(pkg) as z:
            for name in ["lib/net462/" + x for x in libs] + [
                "runtimes/win-x64/native/WebView2Loader.dll",
                "LICENSE.txt",
                "NOTICE.txt",
            ]:
                out = Path(name).name
                (base / ("WebView2-" + out if out.endswith(".txt") else out)).write_bytes(
                    z.read(name)
                )
        compiler = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
        subprocess.run(
            [
                str(compiler),
                "/nologo",
                "/target:winexe",
                "/platform:x64",
                "/optimize+",
                "/codepage:65001",
                "/out:" + str(base / "NextPick.exe"),
                "/win32icon:" + str(project / "windows/NextPick.ico"),
                "/reference:System.Windows.Forms.dll",
                "/reference:System.Drawing.dll",
                "/reference:Microsoft.CSharp.dll",
                *["/reference:" + str(base / x) for x in libs],
                str(project / "windows/NextPick.cs"),
            ],
            check=True,
        )
