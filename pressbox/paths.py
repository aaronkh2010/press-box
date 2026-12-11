"""Where Press Box keeps its files, on every OS.

    <home>/press.json      settings for every save (favorite teams, writing mode, publishing ...)
    <home>/data/<save>/    each save's imported database and article archive
    <home>/sites/<save>/   each save's built site (sites.noindex on macOS, so Spotlight skips ~20,000 pages)

<home> is, in order:
  1. the PRESSBOX_HOME environment variable, if set;
  2. the folder Press Box is running from, when it's a source checkout that already has a data folder
     (older installs kept everything next to the code);
  3. the per-user app-data folder:
       macOS    ~/Library/Application Support/Press Box
       Windows  %LOCALAPPDATA%\\Press Box
       Linux    ~/.local/share/press-box
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

CODE_ROOT = Path(__file__).resolve().parent.parent
FROZEN = bool(getattr(sys, "frozen", False))  # running from the packaged app (PyInstaller)
APP_NAME = "Press Box"


def _user_dir() -> Path:
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_NAME
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / APP_NAME
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "press-box"


def _home() -> Path:
    env = os.environ.get("PRESSBOX_HOME")
    if env:
        return Path(env).expanduser()
    if not FROZEN and (CODE_ROOT / "data").is_dir():
        return CODE_ROOT
    return _user_dir()


HOME = _home()
DATA = HOME / "data"
SETTINGS = HOME / "press.json"


def _site_dir() -> Path:
    # an older checkout already has site.noindex next to the code; keep using it
    if HOME == CODE_ROOT and (CODE_ROOT / "site.noindex").is_dir():
        return CODE_ROOT / "site.noindex"
    return HOME / ("sites.noindex" if sys.platform == "darwin" else "sites")


SITES = _site_dir()


def ensure():
    for d in (DATA, SITES):
        d.mkdir(parents=True, exist_ok=True)
