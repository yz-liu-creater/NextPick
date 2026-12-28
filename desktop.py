"""Entry point for the console-free Windows host. The host owns the input pipe."""
from pathlib import Path
import os
import sys
import threading
from nextpick import models
from nextpick.cli import save
from nextpick.inbox import Inbox
from nextpick.web import serve


def main():
    app = Path(__file__).resolve().parent
    local = Path(os.environ["LOCALAPPDATA"]) / "NextPick"
    if (app / "personal.local").is_file():
        # This marker exists only in the local development installation.
        profile = app.parent.parent / "work" / "personal.json"
        port = 8741
        if not profile.is_file():
            raise FileNotFoundError("Personal profile not found")
    else:
        profile = local / "profile.json"
        models.CONFIG = local / "desktop-model.json"
        port = 8742
        if not profile.exists():
            save(profile, {"at":"08:00","interests":[]})

    def on_ready(server, address):
        def watch():
            # EOF also stops the service if Windows closes the tray app.
            sys.stdin.buffer.readline()
            server.shutdown()
        threading.Thread(target=watch,daemon=True).start()
        print("READY "+address,flush=True)

    serve(Inbox(profile),port,on_ready=on_ready)


if __name__=="__main__":
    main()
