"""Start Press Box at login: a LaunchAgent on macOS, a Run entry in the registry on Windows."""
from __future__ import annotations

import os
import plistlib
import subprocess
import sys
from pathlib import Path

from . import paths

MAC_LABEL = "com.pressbox.app"
MAC_PLIST = Path.home() / "Library" / "LaunchAgents" / f"{MAC_LABEL}.plist"
WIN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
WIN_NAME = "Press Box"


def _command() -> list:
    """How to start Press Box in the background (no browser window)."""
    if paths.FROZEN:
        return [sys.executable, "--background"]
    exe = sys.executable
    if os.name == "nt":  # pythonw.exe runs without a console window
        w = Path(exe).with_name("pythonw.exe")
        exe = str(w if w.exists() else exe)
    code = f"import sys; sys.path.insert(0, {str(paths.CODE_ROOT)!r}); import pressbox.__main__ as m; m.main(['app', '--background'])"
    return [exe, "-c", code]


def supported() -> bool:
    return sys.platform == "darwin" or os.name == "nt"


def enabled() -> bool:
    if sys.platform == "darwin":
        return MAC_PLIST.exists()
    if os.name == "nt":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, WIN_KEY) as k:
                winreg.QueryValueEx(k, WIN_NAME)
                return True
        except OSError:
            return False
    return False


def enable():
    cmd = _command()
    if sys.platform == "darwin":
        MAC_PLIST.parent.mkdir(parents=True, exist_ok=True)
        log = str(paths.DATA / "pressbox.log")
        plist = dict(Label=MAC_LABEL, ProgramArguments=cmd, RunAtLoad=True, KeepAlive=False, ProcessType="Interactive",
                     StandardOutPath=log, StandardErrorPath=log, EnvironmentVariables=dict(PYTHONUNBUFFERED="1"))
        with open(MAC_PLIST, "wb") as f:
            plistlib.dump(plist, f)
        # registered for the next login; Press Box is already running now, so don't start a second copy
    elif os.name == "nt":
        import subprocess as sp
        import winreg
        line = sp.list2cmdline(cmd)
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, WIN_KEY, 0, winreg.KEY_SET_VALUE) as k:
            winreg.SetValueEx(k, WIN_NAME, 0, winreg.REG_SZ, line)


def disable():
    if sys.platform == "darwin":
        if MAC_PLIST.exists():
            subprocess.run(["launchctl", "bootout", f"gui/{os.getuid()}/{MAC_LABEL}"], capture_output=True)
            MAC_PLIST.unlink()
    elif os.name == "nt":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, WIN_KEY, 0, winreg.KEY_SET_VALUE) as k:
                winreg.DeleteValue(k, WIN_NAME)
        except OSError:
            pass
