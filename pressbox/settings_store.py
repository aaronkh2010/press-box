"""Global settings (press.json) and secrets (secrets.json, readable only by you) in Press Box's home folder."""
from __future__ import annotations

import json
import os
import threading

from . import paths

_lock = threading.Lock()
SECRETS = paths.HOME / "secrets.json"


def load() -> dict:
    try:
        return json.loads(paths.SETTINGS.read_text(encoding="utf-8")) if paths.SETTINGS.exists() else {}
    except ValueError:
        return {}


def update(**vals) -> dict:
    with _lock:
        cur = load()
        for k, v in vals.items():
            if isinstance(v, dict) and isinstance(cur.get(k), dict):
                cur[k] = dict(cur[k], **v)
            else:
                cur[k] = v
        paths.SETTINGS.parent.mkdir(parents=True, exist_ok=True)
        paths.SETTINGS.write_text(json.dumps(cur, indent=2), encoding="utf-8")
        return cur


def _secrets() -> dict:
    try:
        return json.loads(SECRETS.read_text(encoding="utf-8")) if SECRETS.exists() else {}
    except ValueError:
        return {}


def secret(name: str) -> str:
    return _secrets().get(name) or ""


def set_secret(name: str, value: str):
    with _lock:
        cur = _secrets()
        if value:
            cur[name] = value
        else:
            cur.pop(name, None)
        SECRETS.parent.mkdir(parents=True, exist_ok=True)
        SECRETS.write_text(json.dumps(cur, indent=2), encoding="utf-8")
        try:
            os.chmod(SECRETS, 0o600)
        except OSError:
            pass


def apply_env():
    """Hand a saved Anthropic key to the Claude client (an ANTHROPIC_API_KEY already in the environment wins)."""
    key = secret("anthropic_api_key")
    if key and not os.environ.get("ANTHROPIC_API_KEY"):
        os.environ["ANTHROPIC_API_KEY"] = key
