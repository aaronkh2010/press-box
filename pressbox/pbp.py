"""Play-by-play: OOTP writes a text log of every game (news/txt/leagues/log_<game_id>.txt), pitch by pitch, with
exit velocity and home-run distance. This replays it to find what box scores can't show: the go-ahead hit, the
walk-off, the big inning, lead changes, the longest homer, the hardest-hit ball.

Each half-inning's runs are checked against OOTP's own end-of-inning summary, so a misread never makes it into a story.
"""
from __future__ import annotations

import re
import sqlite3
from pathlib import Path
from typing import Optional

NAME = re.compile(r'<a href="[^"]*player_(\d+)\.html">([^<]+)</a>')
HEAD = re.compile(r"^(Top|Bottom) of the (\d+)\w* - (.+?) batting - Pitching for (.+?) : \w+ (.*)$")
END = re.compile(r"over - (\d+) runs?, (\d+) hits?, (\d+) errors?, (\d+) left on base; (.+?) (\d+) - (.+?) (\d+)\s*$")
COUNT = re.compile(r"^(\d)-(\d):\s*(.*)$")
PITCH_ONLY = re.compile(r"^(Ball|Called Strike|Swinging Strike|Foul Ball|Bunted foul|Bunt missed)", re.I)
HR = re.compile(r"(SOLO|(\d)-RUN|GRAND SLAM) HOME RUN")
EV = re.compile(r"EV ([\d.]+) MPH")
DIST = re.compile(r"Distance : (\d+) ft")


def _strip(s):
    s = NAME.sub(lambda m: m.group(2), s)
    return re.sub(r"</?b>", "", s).strip()


def log_dir_for(db_path) -> Optional[Path]:
    try:
        con = sqlite3.connect(db_path)
        r = con.execute("select value from _meta where key='source'").fetchone()
        con.close()
    except sqlite3.Error:
        return None
    if not r:
        return None
    src = Path(r[0])
    d = src.parent / "txt" / "leagues"  # imported from the HTML reports: news/html -> news/txt/leagues
    if d.is_dir():
        return d
    for up in (src, *src.parents):  # imported from a CSV dump (save.lg/import_export/csv): the save's own news folder
        if up.suffix == ".lg":
            d = up / "news" / "txt" / "leagues"
            return d if d.is_dir() else None
    return None


def _outs_on(text):
    t = text.lower()
    if "triple play" in t:
        return 3
    if "double play" in t or "into dp" in t or re.search(r"\bdp\b", t):
        return 2
    if "runner out" in t and "batter safe" in t:
        return 1
    if "reaches first" in t or "batter safe" in t or "runner safe" in t:
        return 0
    if t.startswith(("strikes out", "fly out", "ground out", "grounds out", "pop out", "line out", "lined out", "fielders choice",
                     "grounds into fielders choice", "bunt - flyout", "bunt - popout", "foul out", "batter strikes out")):
        return 1
    if "batter out" in t or "runner out" in t:
        return 1
    return 0


def _runner_outs(text):
    t = text.lower()
    if "into dp" in t or "double play" in t:
        return 1  # the batter's out is already on his own line
    if ("caught stealing" in t or ("pickoff" in t and "out" in t) or "and out" in t or "out at" in t or "out!" in t
            or "out after" in t):
        return 1
    return 0


def parse(path) -> Optional[dict]:
    """Replay one game's log. Returns half-innings and plate appearances, or None if it can't be read cleanly."""
    try:
        lines = Path(path).read_text(errors="replace").splitlines()
    except OSError:
        return None
    halves, pas = [], []
    score = {"away": 0, "home": 0}
    half = None
    pa = None
    pitcher = {}

    def close_pa():
        nonlocal pa
        if pa is not None and (pa["result"] or pa["runs"]):
            pas.append(pa)
        pa = None

    for raw in lines:
        tag, _, body = raw.partition("\t")
        if tag == "[%T]":
            close_pa()
            m = HEAD.match(_strip(body))
            if not m:
                return None
            side = "away" if m.group(1) == "Top" else "home"
            nm = NAME.search(body)
            pitcher[side] = (int(nm.group(1)), nm.group(2)) if nm else (None, "")
            half = dict(inning=int(m.group(2)), side=side, team=m.group(3), runs=0, outs=0, start=dict(score), pas=[], ok=True)
            halves.append(half)
        elif tag == "[%B]" and half is not None:
            nm = NAME.search(body)
            if body.startswith("Pitching:") and nm:
                pitcher[half["side"]] = (int(nm.group(1)), nm.group(2))
            elif body.startswith(("Batting:", "Pinch Hitting:")) and nm:
                close_pa()
                pid, pname = pitcher.get(half["side"], (None, ""))
                pa = dict(inning=half["inning"], side=half["side"], team=half["team"], batter=nm.group(2), batter_id=int(nm.group(1)),
                          pitcher=pname, pitcher_id=pid, result="", runs=0, rbi_runs=0, outs_before=half["outs"], ev=None, dist=None,
                          before=dict(score), after=None)
        elif tag == "[%N]" and half is not None:
            text = _strip(body)
            m = COUNT.match(text)
            if m and pa is not None:
                what = m.group(3).strip()
                if PITCH_ONLY.match(what):
                    continue
                pa["result"] = what
                pa["count"] = f"{m.group(1)}-{m.group(2)}"
                e = EV.search(what)
                d = DIST.search(what)
                pa["ev"] = float(e.group(1)) if e else None
                pa["dist"] = int(d.group(1)) if d else None
                if re.search(r"attempt at home, Runner SAFE", what, re.I):
                    pa["runs"] += 1
                    pa["rbi_runs"] += 1
                    score[half["side"]] += 1
                    half["runs"] += 1
                h = HR.search(what)
                if h:
                    n = 1 if h.group(1) == "SOLO" else 4 if h.group(1) == "GRAND SLAM" else int(h.group(2))
                    pa["runs"] += n
                    pa["rbi_runs"] += n
                    score[half["side"]] += n
                    half["runs"] += n
                o = _outs_on(what)
                half["outs"] += o
                pa["outs_on"] = o
            else:
                if pa is not None and not pa["result"]:
                    pa.setdefault("pre_text", []).append(text)
                runs = 1 if (re.search(r"\bscores\b", text) or "SCORES" in text or re.search(r"Home, SAFE|SAFE at home", text)) else 0
                if runs:
                    score[half["side"]] += 1
                    half["runs"] += 1
                    if pa is not None:
                        pa["runs"] += 1
                        if pa["result"]:
                            pa["rbi_runs"] += 1
                        else:
                            pa.setdefault("pre_runs", []).append(text)
                half["outs"] += _runner_outs(text)
            if pa is not None:
                pa["after"] = dict(score)
        elif tag == "[%F]" and half is not None:
            close_pa()
            m = END.search(_strip(body))
            if m:
                half["hits"], half["errors"], half["lob"] = int(m.group(2)), int(m.group(3)), int(m.group(4))
                if int(m.group(1)) != half["runs"]:
                    half["ok"] = False
                    # trust OOTP's count for the score
                    diff = int(m.group(1)) - half["runs"]
                    score[half["side"]] += diff
                    half["runs"] = int(m.group(1))
                half["end"] = dict(score)
    close_pa()
    for p in pas:
        if p["after"] is None:
            p["after"] = dict(p["before"])
    for h in halves:
        h["pas"] = [p for p in pas if p["inning"] == h["inning"] and p["side"] == h["side"]]
    return dict(halves=halves, pas=pas, final=dict(score), ok=all(h["ok"] for h in halves))


# ------------------------------------------------------------------ what happened
NUMW = {1: "", 2: "two-run ", 3: "three-run ", 4: "four-run ", 5: "five-run "}


def play(pa) -> dict:
    """How to say what a plate appearance did: noun ("two-run double") and verb phrase ("hit a two-run double")."""
    r = pa["result"]
    u = r.upper()
    n = pa.get("rbi_runs", 0)
    pre = " ".join(pa.get("pre_text") or [])
    if pa["runs"] and not n and pa.get("pre_runs"):
        p = pre.lower()
        how = ("a wild pitch" if "wild pitch" in p else "a passed ball" if "passed ball" in p else "a balk" if "balk" in p
               else "a throwing error" if "throwing error" in p else "an error" if "error" in p
               else "a steal of home" if "steals home" in p or "steals 4th" in p or "steal of home" in p else None)
        m = re.match(r"^(.+?) scores", pa["pre_runs"][0])
        return dict(kind="other", noun=how or "a play without a hit", scorer=m.group(1) if m else None,
                    verb=(f"scored on {how}" if how else "scored"), by_batter=False)
    lead = NUMW.get(n, f"{n}-run ") if n > 1 else ("RBI " if n == 1 else "")
    m = HR.search(u)
    if m:
        noun = "grand slam" if "GRAND" in u else "solo homer" if "SOLO" in u else f"{NUMW.get(int(m.group(2)), '')}homer"
        return dict(kind="hr", noun=noun, verb=f"hit a {noun}" if noun != "grand slam" else "hit a grand slam", by_batter=True)
    for k, w in (("SINGLE", "single"), ("DOUBLE", "double"), ("TRIPLE", "triple")):
        if u.startswith(k) or u.startswith(k.title()):
            noun = f"{lead}{w}"
            if "INFIELD HIT" in u and w == "single":
                noun = f"{lead}infield single"
            return dict(kind="hit", noun=noun, verb=f"{'lined' if 'Line Drive' in r else 'hit'} {'an' if noun[0] in 'aeiouAEIOU' or noun.startswith('RBI') else 'a'} {noun}", by_batter=True)
    if u.startswith("BASE ON BALLS") or u.startswith("INTENTIONAL WALK"):
        return dict(kind="walk", noun="bases-loaded walk" if n else "walk", verb="drew a bases-loaded walk" if n else "walked", by_batter=True)
    if u.startswith("HIT BY PITCH"):
        return dict(kind="hbp", noun="hit-by-pitch", verb="was hit by a pitch with the bases loaded" if n else "was hit by a pitch", by_batter=True)
    if u.startswith("FLY OUT") and n:
        return dict(kind="sf", noun="sacrifice fly", verb="lifted a sacrifice fly", by_batter=True)
    if ("SQUEEZE" in u or "SAC BUNT" in u) and n:
        return dict(kind="squeeze", noun="squeeze bunt", verb="laid down a squeeze bunt", by_batter=True)
    if "DOUBLE PLAY" in u and n:
        return dict(kind="dp", noun="double-play grounder", verb="grounded into a double play that brought in a run", by_batter=True)
    if u.startswith(("GROUND OUT", "GROUNDS OUT")) and n:
        return dict(kind="go", noun="RBI groundout", verb="drove in a run with a groundout", by_batter=True)
    if "FIELDERS CHOICE" in u and n:
        return dict(kind="fc", noun="fielder's choice", verb="reached on a fielder's choice that brought in a run", by_batter=True)
    if "ERROR" in u:
        return dict(kind="error", noun="error", verb="reached on an error" + (f" that let {'a run' if n == 1 else f'{n} runs'} score" if n else ""), by_batter=True)
    return dict(kind="other", noun=lead + "hit" if n else "play", verb="drove in a run" if n == 1 else f"drove in {n}" if n else "reached", by_batter=True)


def moments(g, away_name, home_name) -> Optional[dict]:
    """Key moments of a replayed game, with each side as 'away'/'home'. None if the log doesn't match the box score."""
    if g is None or not g["halves"]:
        return None
    if g["halves"][0]["team"] != away_name:
        return None
    pas = g["pas"]
    fa, fh = g["final"]["away"], g["final"]["home"]
    if fa == fh:
        return None
    w, l = ("home", "away") if fh > fa else ("away", "home")
    outs_ok = {(h["inning"], h["side"]): h["outs"] == 3 or h is g["halves"][-1] for h in g["halves"]}

    def lead(sc, side):
        return sc[side] - sc["away" if side == "home" else "home"]

    def info(pa):
        if pa is None:
            return None
        d = dict(pa)
        d.update(play(pa))
        d["two_outs"] = pa["outs_before"] == 2 and outs_ok.get((pa["inning"], pa["side"]), False)
        return d

    scoring = [p for p in pas if p["runs"]]
    # the run that won it: the last time the winners went from not leading to leading
    go = None
    for p in scoring:
        if p["side"] == w and lead(p["before"], w) <= 0 < lead(p["after"], w):
            go = p
    tie = None  # the winners' game-tying play, when they came from behind late, before going ahead
    if go is not None:
        for p in scoring:
            if p is go:
                break
            if p["side"] == w and lead(p["before"], w) < 0 == lead(p["after"], w) and p["inning"] >= 6:
                tie = p
        if tie is not None and any(q["side"] == l and q["runs"] for q in scoring if scoring.index(tie) < scoring.index(q) < scoring.index(go)):
            tie = None
    # lead changes and ties
    changes, ties, leader = 0, 0, None
    for p in scoring:
        a, h = p["after"]["away"], p["after"]["home"]
        now = "away" if a > h else "home" if h > a else None
        if now is None and leader is not None:
            ties += 1
        if now and leader and now != leader:
            changes += 1
        if now:
            leader = now
    never_trailed = all(lead(p["after"], w) >= 0 for p in pas)
    first = scoring[0] if scoring else None
    walkoff = bool(go is not None and w == "home" and go["inning"] >= 9 and go is pas[-1] or
                   (go is not None and w == "home" and go["inning"] >= 9 and all(q["inning"] == go["inning"] and q["side"] == "home" for q in pas[pas.index(go):])))
    # biggest half-inning
    big = max(g["halves"], key=lambda h: h["runs"])
    big_inning = None
    if big["runs"] >= 4:
        keys = sorted([p for p in big["pas"] if p.get("rbi_runs")], key=lambda p: -p["rbi_runs"])[:4]
        big_inning = dict(side=big["side"], inning=big["inning"], runs=big["runs"], hits=big.get("hits"), key=[info(p) for p in keys])
    # longest homer, hardest-hit ball
    hrs = [p for p in pas if HR.search(p["result"].upper()) and p.get("dist")]
    longest = max(hrs, key=lambda p: p["dist"]) if hrs else None
    hard = max((p for p in pas if p.get("ev")), key=lambda p: p["ev"], default=None)
    # struck out the side (late)
    kside = []
    for h in g["halves"]:
        if h["inning"] >= 7 and len(h["pas"]) == 3 and all(p["result"].lower().startswith("strikes out") for p in h["pas"]) \
                and len({p["pitcher"] for p in h["pas"]}) == 1 and h["runs"] == 0:
            kside.append(dict(pitcher=h["pas"][0]["pitcher"], pitcher_id=h["pas"][0]["pitcher_id"], inning=h["inning"], side=h["side"]))
    last = pas[-1] if pas else None
    final_out = None
    if last is not None and not walkoff and last["side"] == l and last["result"]:
        t = last["result"].lower()
        if t.startswith("strikes out"):
            final_out = dict(batter=last["batter"], pitcher=last["pitcher"], how="looking" if "looking" in t else "swinging")
    lob = {"away": sum(h.get("lob", 0) for h in g["halves"] if h["side"] == "away"),
           "home": sum(h.get("lob", 0) for h in g["halves"] if h["side"] == "home")}
    dps = {s: sum(1 for p in pas if p["side"] != s and ("double play" in p["result"].lower() or "into dp" in p["result"].lower())) for s in ("away", "home")}
    scoring_plays = [dict(inning=p["inning"], side=p["side"], batter=p["batter"], batter_id=p["batter_id"], pitcher=p["pitcher"],
                          runs=p["runs"], away=p["after"]["away"], home=p["after"]["home"], dist=p.get("dist"), ev=p.get("ev"),
                          **{k: v for k, v in play(p).items() if k in ("noun", "verb", "kind", "by_batter", "scorer")}) for p in scoring]
    for sp in scoring_plays:
        if sp.get("by_batter"):
            sp["text"] = f"{sp['batter']} {sp['verb']}" + (f" ({sp['dist']} ft)" if sp.get("dist") else "")
        else:
            sp["text"] = (f"{sp['scorer']} {sp['verb']}" if sp.get("scorer") else f"A run {sp['verb']}") + f" ({sp['batter']} batting)"
    return dict(winner=w, loser=l, go_ahead=info(go), tying=info(tie), walkoff=walkoff, lead_changes=changes, ties=ties,
                never_trailed=never_trailed, first=info(first), big_inning=big_inning,
                longest_hr=info(longest) if longest and longest["dist"] >= 400 else None,
                hardest=info(hard) if hard and hard["ev"] >= 110 else None,
                struck_out_side=kside, final_out=final_out, lob=lob, dp_turned=dps, scoring_plays=scoring_plays,
                verified=g["ok"])


_cache = {}


def game_moments(db_path, game_id, away_name, home_name, final=None):
    """Moments for one game, or None when there's no matching log."""
    d = _cache.get(("dir", str(db_path)))
    if d is None:
        d = log_dir_for(db_path) or False
        _cache[("dir", str(db_path))] = d
    if not d:
        return None
    p = d / f"log_{int(game_id)}.txt"
    if not p.exists():
        return None
    g = parse(p)
    if g is None:
        return None
    if final is not None and (g["final"]["away"], g["final"]["home"]) != tuple(final):
        return None
    return moments(g, away_name, home_name)
