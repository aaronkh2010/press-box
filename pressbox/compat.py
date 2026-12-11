"""Small helpers that keep Press Box working the same on macOS, Windows and Linux."""
from __future__ import annotations

import re

_NOPAD = re.compile(r"%-([dmIHMSjy])")


def fmt(d, f: str) -> str:
    """strftime with the "%-d" (no leading zero) codes, which Windows' C library doesn't support."""
    if d is None:
        return ""
    return d.strftime(_NOPAD.sub(lambda m: str(int(d.strftime("%" + m.group(1)))), f))
