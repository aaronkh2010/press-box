"""This season's schedule from world.dat, with results filled in from the players' game logs.

A game record: a flag byte (0x08 set when attendance is stored), int32 game_id, [int32 attendance], int32 league_id,
int32 away team, int32 home team, u8 day, u8 month, u16 year, u16 start time (e.g. 1905), then the result
(pitchers of record, starters, runs/hits by team; not decoded field by field: the game logs give the same numbers).
"""
from __future__ import annotations

import re
import struct
from collections import defaultdict
from pathlib import Path


def read_schedule(folder, year: int) -> list:
    b = (Path(folder) / "world.dat").read_bytes()
    y = struct.pack("<H", year)
    pat = re.compile(rb"(?=(....)(....)(....)([\x01-\x1f])([\x01-\x0c])" + re.escape(y) + rb"(..))", re.S)
    out, seen = [], set()
    for m in pat.finditer(b):
        o = m.start()
        lg, away, home = (struct.unpack("<i", m.group(i))[0] for i in (1, 2, 3))
        if not (0 <= lg < 100000 and 0 < home < 100000 and 0 < away < 100000) or home == away:
            continue
        t = struct.unpack("<H", m.group(6))[0]
        if t > 2400:
            continue
        for back, has_att in ((9, True), (5, False)):
            if o < back or bool(b[o - back] & 8) != has_att:
                continue
            gid = struct.unpack_from("<i", b, o - back + 1)[0]
            if 0 < gid < 10_000_000 and gid not in seen:
                seen.add(gid)
                att = struct.unpack_from("<i", b, o - 4)[0] if has_att else 0
                out.append(dict(game_id=gid, league_id=lg, home_team=home, away_team=away, attendance=att,
                                date=f"{year}-{m.group(5)[0]:02d}-{m.group(4)[0]:02d}", time=t))
                break
    return out


def _outs(x):
    return x.get("ip", 0) * 3 + x.get("ipf", 0)


def with_results(schedule: list, players: list, today: str = None) -> list:
    """Fill runs/hits/pitchers of record/starters/innings from the game logs (dump column names: '0' = away).
    Game ids are reused (spring training, other levels), so a game counts as played only on or before the save
    date and only from lines filed under its own two teams."""
    bat = defaultdict(lambda: defaultdict(lambda: [0, 0]))   # gid -> team -> [runs, hits]
    pit = defaultdict(list)                                 # gid -> [(pid, team, line)]
    for p in players:
        for x in p["batting_games"]:
            if x.get("split_id", 1) in (0, 1):
                t = bat[x["game_id"]][x["team_id"]]
                t[0] += x.get("r", 0)
                t[1] += x.get("h", 0)
        for x in p["pitching_games"]:
            if x.get("split_id", 1) in (0, 1):
                pit[x["game_id"]].append((p["player_id"], x["team_id"], x))
    out = []
    for g in schedule:
        g = dict(g, game_type=0, played=0, innings=0, runs0=0, runs1=0, hits0=0, hits1=0, errors0=0, errors1=0,
                 winning_pitcher=0, losing_pitcher=0, save_pitcher=0, starter0=0, starter1=0)
        gid = g["game_id"]
        mine = {g["away_team"], g["home_team"]}
        if today and str(g["date"]) > today:
            pass
        elif any(t in mine for t in bat.get(gid, ())) or any(t in mine for _, t, _ in pit.get(gid, ())):
            g["played"] = 1
            a, h = g["away_team"], g["home_team"]
            g["runs0"], g["hits0"] = bat[gid][a] if a in bat[gid] else (0, 0)
            g["runs1"], g["hits1"] = bat[gid][h] if h in bat[gid] else (0, 0)
            outs = defaultdict(int)
            for pid, team, x in pit[gid]:
                if team not in mine:
                    continue
                outs[team] += _outs(x)
                if x.get("w"):
                    g["winning_pitcher"] = pid
                if x.get("l"):
                    g["losing_pitcher"] = pid
                if x.get("s"):
                    g["save_pitcher"] = pid
                if x.get("gs"):
                    g["starter0" if team == a else "starter1"] = pid
            if outs:
                g["innings"] = max(9, -(-max(outs.values()) // 3))
        out.append(g)
    return out
