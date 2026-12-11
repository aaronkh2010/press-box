"""Strange game shapes found in the line score, with historical context.

box_feats finds what individual players did; this finds what the *game* did, from the runs-by-inning line:

  big_inning      8+ runs in one inning
  one_inning      a team scored all of its runs (6+) in a single inning and was blanked the rest of the way
  wasted_inning   a team scored 7+ in one inning and still lost
  comeback        the winner came back from 6+ runs down, or from 3+ down entering its last turn at bat
  every_inning    a team scored in every inning it batted
  rout            a 15+ run margin
  slugfest        30+ combined runs
  marathon        15+ innings
  outhit_win      the winner was outhit by 7+ and won anyway
  hits_no_runs    12+ hits and one run or fewer

Every oddity is measured against every big-league game in the save's logs played *before* it (regular season and
postseason), so the context ("the most since...", "the first time this season...") never changes once written and
can be cached with the game. A few famous real-world records are mentioned when a game gets close to one.
"""
from __future__ import annotations

from .compat import fmt

import numpy as np
import pandas as pd

# real-life MLB records, only for when a sim game gets near one
REAL = {
    "big_inning": (17, "the real-life modern record is 17, set by the 1953 Red Sox against the Tigers"),
    "comeback": (12, "the real-life record comeback is 12 runs, done three times, most recently by the 2001 Indians against the Mariners"),
    "rout": (27, "the real-life modern record margin is 27 runs, from the Rangers' 30-3 win over the Orioles in 2007"),
    "marathon": (26, "the longest game in real-life big-league history went 26 innings, between Brooklyn and Boston in 1920"),
}


def _ord(n):
    n = int(n)
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def _innings_word(n):
    return "inning" if n == 1 else "innings"


def _clean(arr):
    return [int(x) if x != "" and x is not None else 0 for x in arr]


def _linescores(L, g) -> dict:
    """{game_id: {'away': [...], 'home': [...]}} for just these games, in one query (no per-game pandas work)."""
    if not len(g) or not L.has("games_score", "game_id", "inning", "score", "team"):
        return {}
    ids = set(int(x) for x in g.game_id)
    s = L.q("select game_id, team, inning, score from games_score")
    out = {}
    for gid, side_val, inn, sc in zip(s.game_id.tolist(), s.team.tolist(), s.inning.tolist(), s.score.tolist()):
        gid = int(gid)
        if gid not in ids:
            continue
        side = "home" if int(side_val) == L.home_idx else "away"
        arr = out.setdefault(gid, {}).setdefault(side, [])
        i = int(inn) - 1
        if len(arr) <= i:
            arr.extend([""] * (i + 1 - len(arr)))
        arr[i] = int(sc) if sc == sc and sc is not None else ""
    return out


def history(L) -> pd.DataFrame:
    """One row per (game, team) for every played big-league game with a line score. Cached on the league."""
    h = getattr(L, "_oddity_hist", None)
    if h is not None:
        return h
    g = L.scored_games()
    if "game_type" in g.columns:
        g = g[g.game_type != 2]
    ls = _linescores(L, g)
    rows = []
    for r in g.itertuples(index=False):
        x = ls.get(int(r.game_id))
        if not x or not x.get("home") or not x.get("away"):
            continue
        sides = {"home": (int(r.home_team), int(r.home_runs), int(r.home_hits)), "away": (int(r.away_team), int(r.away_runs), int(r.away_hits))}
        lines = {s: _clean(x[s]) for s in sides}
        played = {s: [v for v in x[s]] for s in sides}  # "" marks an inning not batted (home team in a won 9th)
        # running score, for comebacks: the biggest deficit each side faced, and the deficit entering its last at-bat
        a = h_ = 0
        max_deficit = {"home": 0, "away": 0}
        n = max(len(lines["away"]), len(lines["home"]))
        last_def = {"away": 0, "home": 0}
        for i in range(n):
            if i == n - 1:
                last_def["away"] = h_ - a
            a += lines["away"][i] if i < len(lines["away"]) else 0
            if i == n - 1:
                last_def["home"] = a - h_
            h_ += lines["home"][i] if i < len(lines["home"]) else 0
            max_deficit["home"] = max(max_deficit["home"], a - h_)
            max_deficit["away"] = max(max_deficit["away"], h_ - a)
        for s, (tid, runs, hits) in sides.items():
            o = "away" if s == "home" else "home"
            line = lines[s]
            big_i = int(np.argmax(line)) if line else 0
            big = line[big_i] if line else 0
            batted = [v for v in played[s] if v != ""]
            rows.append(dict(
                game_id=int(r.game_id), when=r.when, season=r.when.year, game_type=int(getattr(r, "game_type", 0) or 0),
                team_id=tid, opp_id=sides[o][0], side=s, runs=runs, opp_runs=sides[o][1], hits=hits, opp_hits=sides[o][2],
                won=runs > sides[o][1], innings=int(r.innings), big=big, big_inning=big_i + 1, rest=runs - big,
                scored_every=bool(len(batted) >= 8 and all(int(v or 0) > 0 for v in batted)), batted=len(batted),
                deficit=max_deficit[s] if runs > sides[o][1] else 0,
                last_deficit=max(last_def[s], 0) if runs > sides[o][1] else 0,
                margin=runs - sides[o][1], total=runs + sides[o][1],
            ))
    h = pd.DataFrame(rows)
    if len(h):
        h = h.sort_values(["when", "game_id"]).reset_index(drop=True)
        # quick pre-check so detect() can skip the ordinary games (keep in step with the rules in detect)
        odd = ((h.big >= 8) | ((h.big >= 6) & (h.runs == h.big)) | ((h.big >= 7) & ~h.won) | (h.deficit >= 6) | (h.last_deficit >= 3)
               | h.scored_every | (h.margin >= 15) | (h.won & (h.opp_hits - h.hits >= 7)) | ((h.hits >= 12) & (h.runs <= 1))
               | (h.total >= 30) | (h.innings >= 15))
        L._oddity_games = set(h.game_id[odd].tolist())
    L._oddity_hist = h
    return h


def _context(L, H, me, metric, value, best, label, by_team=True):
    """Where this value ranks against every big-league game on file before this one, as a sentence fragment:
    'the biggest inning by any team since this league's game logs begin (July 2026)', 'the first 13-run inning since
    the Rays on May 3, 2026', 'only the 2nd ... this season'. '' when it isn't notable."""
    before = H[(H.when < me.when) | ((H.when == me.when) & (H.game_id < me.game_id))]
    if not len(before):
        return ""
    any_ = " by any team" if by_team else ""
    at_least = before[before[metric] >= value]
    season = before[before.season == me.season]
    if not len(at_least):
        return f"{best}{any_} since this league's game logs begin ({H.when.min().strftime('%B %Y')})"
    last = at_least.iloc[-1]
    if (me.when - last.when).days >= 300:
        who = f" since the {(L.team(int(last.team_id)) or {}).get('full', 'another club')} on" if by_team else " since"
        return f"the first {label}{who} {fmt(last.when, '%B %-d, %Y')}"
    k = int((season[metric] >= value).sum()) + 1
    if k == 1:
        return f"{best}{any_} this season"
    if k <= 3:
        return f"only the {_ord(k)} {label} this season"
    return ""


def detect(L, g) -> list:
    """Oddities for one played game (a row from scored_games). Same shape as box_feats.detect()."""
    H = history(L)
    if not len(H):
        return []
    if int(g.game_id) not in getattr(L, "_oddity_games", ()):
        return []
    idx = getattr(L, "_oddity_idx", None)
    if idx is None:
        idx = L._oddity_idx = {gid: ix.values for gid, ix in H.groupby("game_id").groups.items()}
    if int(g.game_id) not in idx:
        return []
    rows = H.loc[idx[int(g.game_id)]]
    if not len(rows):
        return []
    out = []
    team = lambda tid: (L.team(int(tid)) or {}).get("full", "")  # noqa: E731

    def add(kind, pri, me, text, ctx=None, real=None, value=None, **detail):
        """ctx = (metric, best, label[, by_team]) for the history check."""
        hist = _context(L, H, me, ctx[0], value, *ctx[1:]) if ctx else ""
        note = ""
        if real in REAL and value is not None and value >= REAL[real][0] - 4:
            note = REAL[real][1]
        out.append(dict(kind="odd_" + kind, pri=pri + (1.5 if hist and "since" in hist else 0), pid=None, name=None,
                        team_id=int(me.team_id), opp_id=int(me.opp_id), text=text,
                        detail=dict(detail, history=hist, real=note, team=team(me.team_id), opponent=team(me.opp_id),
                                    runs=int(me.runs), opp_runs=int(me.opp_runs), hits=int(me.hits), opp_hits=int(me.opp_hits))))

    for me in rows.itertuples(index=False):
        T = f"the {team(me.team_id)}"
        inn = _ord(me.big_inning)
        others = me.batted - 1
        big = int(me.big)
        inn_ctx = ("big", "the biggest inning", f"inning of {big} or more runs")
        if big >= 6 and me.runs == big:
            add("one_inning", 5 + max(big - 6, 0) * 0.5, me,
                f"{T} scored all {big} of their runs in the {inn} inning and were held scoreless in the other {others} {_innings_word(others)}",
                ctx=inn_ctx if big >= 8 else None, real="big_inning", value=big, inning=int(me.big_inning), big=big, others=int(others))
        elif big >= 8:
            add("big_inning", {8: 4, 9: 4.5, 10: 5.5, 11: 6, 12: 7}.get(big, 8), me, f"{T} scored {big} runs in the {inn} inning",
                ctx=inn_ctx, real="big_inning", value=big, inning=int(me.big_inning), big=big, rest=int(me.rest))
        if big >= 7 and not me.won:
            add("wasted_inning", 5.5, me, f"{T} scored {big} runs in the {inn} inning and still lost",
                inning=int(me.big_inning), big=big)
        if me.won and me.deficit >= 6:
            d = int(me.deficit)
            add("comeback", 4 + (d - 6) * 0.8, me, f"{T} came back from {d} runs down to win",
                ctx=("deficit", "the biggest comeback", f"comeback from {d} or more runs down"), real="comeback", value=d, deficit=d)
        elif me.won and me.last_deficit >= 3:
            d = int(me.last_deficit)
            add("comeback", 4.5 + (d - 3) * 0.7, me, f"{T} trailed by {d} going into their last turn at bat and won",
                ctx=("last_deficit", "the biggest last-inning comeback", f"last-inning comeback from {d} or more down"),
                value=d, deficit=d, late=True)
        if me.scored_every:
            add("every_inning", 6, me, f"{T} scored in every inning they came to bat ({me.batted} for {me.batted})",
                ctx=("scored_every", "the first time a team has scored in every inning", "team to score in every inning", False), value=True)
        if me.margin >= 15:
            m = int(me.margin)
            add("rout", 4 + (m - 15) * 0.4, me, f"{T} won by {m} runs",
                ctx=("margin", "the widest margin of victory", f"win by {m} or more"), real="rout", value=m, margin=m)
        if me.won and me.opp_hits - me.hits >= 7:
            add("outhit_win", 3.5, me, f"{T} were outhit {me.opp_hits}-{me.hits} and won anyway")
        if me.hits >= 12 and me.runs <= 1:
            add("hits_no_runs", 3.5, me, f"{T} had {me.hits} hits but scored {'only once' if me.runs == 1 else 'no runs'}")
    first = rows.iloc[0]
    if first.total >= 30:
        t = int(first.total)
        add("slugfest", 5, first, f"the two teams combined for {t} runs",
            ctx=("total", "the most combined runs in a game", f"game with {t} or more combined runs", False), value=t, total=t)
    if first.innings >= 15:
        me = rows[rows.won].iloc[0] if rows.won.any() else first
        n = int(first.innings)
        add("marathon", 4 + (n - 15) * 0.5, me, f"the game went {n} innings",
            ctx=("innings", "the longest game", f"game of {n} or more innings", False), real="marathon", value=n, innings=n)
    out.sort(key=lambda x: -x["pri"])
    return out
