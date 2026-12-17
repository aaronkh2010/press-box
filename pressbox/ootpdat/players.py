"""Read players.dat (and names.dat) from an OOTP 26 save folder.

Records sit back to back in player-id order, separated by zero padding, with no index. A record starts with
player_id, first-name id, last-name id and the birth date, so we find records by scanning for that pattern and
keeping the run of hits whose ids increase. See FORMAT.md.
"""
from __future__ import annotations

import re
import struct
from pathlib import Path

from .lines import Bad, batting_line, pitching_line, read_list


def save_date(b: bytes):
    """The game date in a .dat header: int32 day, month, year somewhere in the first 0xb0 bytes."""
    for p in range(0x30, 0xa0):
        d, m, y = struct.unpack_from("<iii", b, p)
        if 1 <= d <= 31 and 1 <= m <= 12 and 1840 <= y <= 2300:
            return y, m, d
    return None


def load_names(folder: Path) -> dict:
    b = (Path(folder) / "names.dat").read_bytes()
    out = {}
    for m in re.finditer(rb"([\x07\x27])([\x01-\x60])\x00\x00\x00", b[0xa9:], re.S):
        s = m.end() + 0xa9
        n = m.group(2)[0]
        if b[s + n:s + n + 4] != b"\0\0\0\0":
            continue
        t = b[s:s + n]
        try:
            txt = t.decode("utf-8")
        except UnicodeDecodeError:
            txt = t.decode("latin-1")
        if txt.isprintable():
            out[struct.unpack_from("<i", b, s + n + 4)[0]] = txt
    return out


def find_records(b: bytes, names: dict, year: int) -> list:
    """[(offset, player_id)] of every player record, in file order."""
    hits = []
    unpack = struct.unpack_from
    # birth day 1-31, month 1-12, year 1820-2200 at +12..+15, after zero padding (or the first record)
    pat = re.compile(rb"(?=.{12}[\x01-\x1f][\x01-\x0c][\x00-\xff][\x07\x08])", re.S)
    for m in pat.finditer(b, 0xa9, len(b) - 80):
        i = m.start()
        y = b[i + 14] | b[i + 15] << 8
        if 1820 <= y <= 2200 and abs(year - y - b[i + 19]) <= 1 and (b[i - 4:i] == b"\0\0\0\0" or not hits):
            pid, f, l = unpack("<iii", b, i)
            if 0 < pid < 10_000_000 and f in names and l in names:
                hits.append((i, pid))
    # keep the longest run of increasing player ids (drops the odd coincidental match)
    import bisect
    tails, tail_idx, prev = [], [], [-1] * len(hits)
    for k, (_, pid) in enumerate(hits):
        j = bisect.bisect_left(tails, pid)
        if j == len(tails):
            tails.append(pid); tail_idx.append(k)
        else:
            tails[j] = pid; tail_idx[j] = k
        prev[k] = tail_idx[j - 1] if j else -1
    out, k = [], tail_idx[-1] if tail_idx else -1
    while k >= 0:
        out.append(hits[k]); k = prev[k]
    return out[::-1]


# variable header after offset 71: a 24-bit mask at 55, then these fields in bit order
HEAD_BITS = {0: ("team_id", "i"), 1: ("last_team_id", "i"), 2: ("organization_id", "i"), 3: ("last_organization_id", "i"),
             4: ("league_id", "i"), 5: ("last_league_id", "i"), 8: ("strategy_dtd_allow_ph", ""), 10: ("h10", "i"),
             12: ("language_ids0", "H"), 13: ("language_ids1", "H"), 14: ("bats", "B"), 15: ("throws", "B"),
             18: ("h18", "B"), 20: ("h20", "H")}


def bio(rec: bytes, names: dict) -> dict:
    pid, f, l = struct.unpack_from("<iii", rec, 0)
    d = dict(player_id=pid, first_name=names.get(f, ""), last_name=names.get(l, ""),
             date_of_birth=f"{rec[14] | rec[15] << 8}-{rec[13]}-{rec[12]}", age=rec[19],
             nation_id=struct.unpack_from("<i", rec, 21)[0], city_of_birth_id=struct.unpack_from("<i", rec, 27)[0],
             weight=struct.unpack_from("<H", rec, 31)[0], height=rec[33], uniform_number=rec[35], experience=rec[36],
             personality_intelligence=rec[49], bats=1, throws=1, team_id=0, organization_id=0, league_id=0)
    m = int.from_bytes(rec[55:58], "little")
    q = 58
    for bit in sorted(HEAD_BITS):
        if m >> bit & 1:
            name, fmt = HEAD_BITS[bit]
            if fmt:
                d[name] = struct.unpack_from("<" + fmt, rec, q)[0]
                q += struct.calcsize(fmt)
            else:
                d[name] = 1
    if m >> 17 & 1:
        n = struct.unpack_from("<i", rec, q)[0]
        d["bbref_id"] = rec[q + 4:q + 4 + n].decode("latin-1") if 0 <= n <= 16 else ""
    return d


def _valid(lst, year, teams, gamelog):
    for x in lst:
        # All-Star and exhibition teams aren't in teams.dat, so game logs are only checked for shape
        if x["year"] > year or (teams and not gamelog and x["team_id"] not in teams):
            return False
        if "pa" in x and (x["ab"] > x["pa"] or x["h"] > x["ab"]):
            return False
        if "pa" not in x and x.get("ip", 0) > 0 and not (x.get("bf", 0) or x.get("ab", 0) or x.get("ha", 0)):
            return False
        if "pa" not in x and (x.get("split_id", 1) == 0 or (not gamelog and x.get("split_id", 1) == 1 and not x.get("g", 0))):
            return False
        if gamelog != ("game_id" in x):
            return False
    return True


_LIST_START = re.compile(rb"(?=[\x00-\xff][\x00-\x02][\x00-\xff][\x07\x08])", re.S)


def stat_lists(rec: bytes, line, year: int, teams=None):
    """(career lines, this season's game log) for one record and one line type (batting_line or pitching_line).

    A record holds several lists of the same shape (real-life history in historical leagues, then the career list);
    the career list is the last one followed by a game log (or by an empty list)."""
    rec = rec + b"\0" * 64
    end = len(rec) - 64
    cands = []
    last = 0
    # a list starts with a u16 count (1-600) and the first line's year (1840..2200: high byte 7 or 8)
    for m in _LIST_START.finditer(rec, 0, end):
        p = m.start()
        if p < last:
            continue
        n = rec[p] | rec[p + 1] << 8
        if not (1 <= n <= 600 and 1840 <= (rec[p + 2] | rec[p + 3] << 8) <= year):
            continue
        try:
            lst, q = read_list(rec, p, line)
        except (Bad, struct.error, UnicodeDecodeError):
            continue
        if _valid(lst, year, teams, False):
            cands.append((p, lst, q))
            last = q
    best = None
    for i, (p, lst, q) in enumerate(cands):
        nxt = rec[q] | rec[q + 1] << 8
        log, score = [], 0
        if nxt == 0:
            score = 1
        else:
            try:
                log, _ = read_list(rec, q, line)
                score = 2 if _valid(log, year, teams, True) else 0
            except (Bad, struct.error, UnicodeDecodeError):
                score = 0
            if score == 0:
                log = []
        if score and (best is None or (score, len(lst) > 1, i) >= best[0]):
            best = ((score, len(lst) > 1, i), lst, log)
    return (best[1], best[2]) if best else ([], [])


def read_players(folder, teams=None, file="players.dat", names=None):
    """Yield one dict per player: bio fields plus 'batting', 'pitching' (career lines) and 'batting_games',
    'pitching_games' (this season's game logs). file: players.dat (active) or retired.dat (same format)."""
    folder = Path(folder)
    if teams is None:
        from .teams import read_teams
        teams = set(read_teams(folder)) | {0}
    b = (folder / file).read_bytes()
    year = save_date(b)[0]
    names = names if names is not None else load_names(folder)
    recs = find_records(b, names, year)
    for k, (o, pid) in enumerate(recs):
        e = recs[k + 1][0] if k + 1 < len(recs) else len(b)
        rec = b[o:e]
        d = bio(rec, names)
        d["retired"] = int(file == "retired.dat")
        d["batting"], d["batting_games"] = stat_lists(rec, batting_line, year, teams)
        d["pitching"], d["pitching_games"] = stat_lists(rec, pitching_line, year, teams)
        if file == "players.dat":
            from .status import contract, injury
            (d["contract"], d["extension"]), d["injury"] = contract(rec, pid), injury(rec, year)
        yield d
