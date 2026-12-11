"""The Press Box app: one process that serves every site, rebuilds them after each sim day, and opens the dashboard.

    Press Box (double-click)          start, open the dashboard in your browser
    Press Box --background            start without opening the browser (used at login)

Opening it again while it's running just opens the dashboard. Quit from the dashboard.
"""
from __future__ import annotations

import json
import os
import sys
import threading
import time
import urllib.request
import webbrowser

from . import autoupdate, paths, saves_index, settings_store


def _already_running(p: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{p}/api/ping", timeout=2) as r:
            return bool(json.loads(r.read()).get("pressbox"))
    except Exception:
        return False


class _Tee:
    """Send output to the log file (and the console when there is one)."""
    def __init__(self, f, console):
        self.f, self.console = f, console

    def write(self, s):
        self.f.write(s)
        self.f.flush()
        if self.console:
            try:
                self.console.write(s)
            except Exception:
                pass

    def flush(self):
        self.f.flush()


def run(open_browser: bool = True, port: int = None):
    paths.ensure()
    p = port or autoupdate.port()
    url = f"http://localhost:{p}/add.html"
    if _already_running(p):
        if open_browser:
            webbrowser.open(url)
        return
    logf = open(paths.DATA / "pressbox.log", "a", encoding="utf-8", buffering=1)
    sys.stdout = _Tee(logf, sys.__stdout__)
    sys.stderr = _Tee(logf, sys.__stderr__)
    print(f"\n[{time.strftime('%Y-%m-%d %H:%M')}] Press Box started (files in {paths.HOME})", flush=True)
    settings_store.apply_env()
    saves_index.refresh(paths.SITES)  # the dashboard and the list of built saves
    try:
        httpd = autoupdate.make_server(paths.SITES, p)
    except OSError as e:
        msg = (f"Press Box couldn't use port {p} ({e}). Another program is using it. Set a different port in "
               f"{paths.SETTINGS} (\"auto_update_port\": 8010) and start Press Box again.")
        print(msg, flush=True)
        _alert(msg)
        return
    autoupdate.APP_MODE = True
    threading.Thread(target=httpd.serve_forever, daemon=True, name="web").start()
    print(f"Dashboard: {url}", flush=True)
    updater = threading.Thread(target=autoupdate.daemon, kwargs=dict(serve=False), daemon=True, name="updater")
    updater.start()
    if open_browser:
        webbrowser.open(url)
    try:
        while not autoupdate.QUIT.wait(1):
            pass
    except KeyboardInterrupt:
        pass
    print(f"[{time.strftime('%Y-%m-%d %H:%M')}] Press Box quit.", flush=True)
    httpd.shutdown()
    os._exit(0)  # don't wait for a build in progress; it starts over next time


def _alert(msg: str):
    """A visible message when there's no console (the packaged app)."""
    try:
        if sys.platform == "darwin":
            import subprocess
            subprocess.run(["osascript", "-e", f'display alert "Press Box" message {json.dumps(msg)}'], timeout=60)
        elif os.name == "nt":
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, msg, "Press Box", 0x40)
    except Exception:
        pass
