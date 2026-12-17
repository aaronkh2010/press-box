"""Read teams.dat from an OOTP 26 or 27 save folder (team ids, names and abbreviations so far).

Each team record starts with a flag byte (0x20, 0x28, 0x38, 0xa8 seen), then int32 team_id and five
strings: name, abbreviation, nickname, logo file and full name. A team with no city name (the Athletics) leaves
the name out entirely, and in OOTP 27 a club with no logo (the minor-league clubs) leaves the logo out. See FORMAT.md.
"""
from __future__ import annotations

import re
import struct
from pathlib import Path

_PAT = re.compile(rb"(?=(....)([\x00-\x3c])\x00\x00\x00)", re.S)


def _str(b, p, lo=0, hi=80):
    n = struct.unpack_from("<i", b, p)[0]
    if not lo <= n <= hi:
        return None, p
    t = b[p + 4:p + 4 + n]
    if any(c < 32 for c in t):
        return None, p
    try:
        return t.decode("utf-8"), p + 4 + n
    except UnicodeDecodeError:
        return t.decode("latin-1"), p + 4 + n


def read_teams(folder) -> dict:
    """{team_id: dict(team_id, name, abbr, nickname, logo_file_name, full_name)}"""
    b = (Path(folder) / "teams.dat").read_bytes()
    out = {}
    for m in _PAT.finditer(b):
        tid = struct.unpack("<i", m.group(1))[0]
        if not 0 < tid < 100000 or tid in out:
            continue
        p = m.start() + 4
        vals = []
        for _ in range(5):
            s, p = _str(b, p, 0, 80)
            if s is None:
                break
            vals.append(s)
        logo = next((i for i, v in enumerate(vals[:4]) if v.lower().endswith(".png")), None)
        if logo == 2 and len(vals) >= 4:  # no city name
            vals = [""] + vals
        elif logo is None and len(vals) >= 4 and vals[3] == f"{vals[0]} {vals[2]}".strip():
            vals = vals[:3] + [""] + vals[3:4]  # no logo file (OOTP 27's minor-league clubs)
        elif logo != 3 or len(vals) < 5:
            continue
        if 1 <= len(vals[1]) <= 6 and vals[1].replace(".", "").replace("-", "").replace(" ", "").isalnum():
            out[tid] = dict(team_id=tid, name=vals[0], abbr=vals[1], nickname=vals[2], logo_file_name=vals[3],
                            full_name=vals[4])
    return out
