"""Season stat lines inside OOTP's players.dat / retired.dat records.

A line is: year (u16), team_id (i32), league_id (i32), level_id (u8), then the stats. Most stats are stored only
when they aren't zero: a bitmask says which follow, in a fixed order and size. The line ends with the team's
three-letter code (bit 'team_code') and a few floating-point values.
"""
from __future__ import annotations

import struct

# batting: ab, h, k, pa, g always present (u16), then a 24-bit mask
BAT_FIXED = ("ab", "h", "k", "pa", "g")
BAT_BITS = {0: ("game_id", "i"), 1: ("split_id", "B"), 2: ("position", "B"), 3: ("stint", "B"), 4: ("pitches_seen", "H"),
            5: ("gs", "H"), 6: ("d", "B"), 7: ("t", "B"), 8: ("hr", "B"), 9: ("r", "H"), 10: ("rbi", "H"),
            11: ("sb", "H"), 12: ("cs", "B"), 13: ("bb", "H"), 14: ("ibb", "B"), 15: ("gdp", "B"), 16: ("sh", "B"),
            17: ("sf", "B"), 18: ("hp", "B"), 19: ("ci", "B"), 20: ("team_code", "S"), 21: ("wpa", "f"),
            22: ("ubr", "f"), 23: ("b23", "f")}
BAT_MASK = 3

# pitching: a 56-bit mask over everything (dump column order from 'ip')
_P = ["ip", "ab", "tb", "ha", "k", "bf", "rs", "bb", "r", "er", "gb", "fb", "pi", "ipf", "g", "gs", "w", "l", "s",
      "sa", "da", "sh", "sf", "ta", "hra", "bk", "ci", "iw", "wp", "hp", "gf", "dp", "qs", "svo", "bs", "ra", "cg",
      "sho", "sb", "cs", "hld"]
PIT_BITS = {0: ("game_id", "i"), 1: ("split_id", "B"), 2: ("stint", "B")}
for _i, _c in enumerate(_P):
    PIT_BITS[3 + _i] = (_c, "H" if _i <= 12 else "B")
PIT_BITS.update({44: ("team_code", "S"), 45: ("wpa", "f"), 46: ("ir", "B"), 47: ("irs", "B"), 48: ("li", "f"),
                 49: ("sd", "B"), 50: ("md", "B")})
PIT_MASK = 7


class Bad(Exception):
    pass


def _fields(b, p, nbytes, bits, out):
    m = int.from_bytes(b[p:p + nbytes], "little")
    p += nbytes
    for bit in range(nbytes * 8):
        if not m >> bit & 1:
            continue
        spec = bits.get(bit)
        if spec is None:
            raise Bad(f"unknown bit {bit}")
        name, f = spec
        if f == "S":
            n = struct.unpack_from("<i", b, p)[0]
            if not 0 <= n <= 8:
                raise Bad("bad string")
            out[name] = b[p + 4:p + 4 + n].decode("latin-1")
            p += 4 + n
        else:
            out[name] = struct.unpack_from("<" + f, b, p)[0]
            p += struct.calcsize(f)
    return p


def _head(b, p):
    y, t, lg, lv = struct.unpack_from("<HiiB", b, p)
    if not (1840 <= y <= 2200 and 0 <= t < 100000 and 0 <= lg < 100000 and lv < 16):
        raise Bad("header")
    return dict(year=y, team_id=t, league_id=lg, level_id=lv), p + 11


def batting_line(b, p):
    d, p = _head(b, p)
    d.update(zip(BAT_FIXED, struct.unpack_from("<5H", b, p)))
    p = _fields(b, p + 10, BAT_MASK, BAT_BITS, d)
    return d, p


def pitching_line(b, p):
    d, p = _head(b, p)
    p = _fields(b, p, PIT_MASK, PIT_BITS, d)
    return d, p


def read_list(b, p, line):
    """A u16 count, then that many lines. Raises Bad if they don't parse cleanly."""
    n = struct.unpack_from("<H", b, p)[0]
    p += 2
    out = []
    for _ in range(n):
        d, p = line(b, p)
        out.append(d)
    return out, p
