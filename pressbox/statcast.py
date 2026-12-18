"""Statcast-style stats from OOTP 27's batted-ball data.

OOTP 27 tracks the exit velocity (mph) and launch angle of every ball in play and shows Statcast numbers in the
game (Barrel%, HardHit%, xBA, xSLG, xwOBA, xERA, Fielding Run Value). The data dump doesn't include those
computed numbers, but it does include each plate appearance with its exit velocity and launch angle
(players_at_bat_batting_stats), so they're worked out here the way Statcast does it:

- Barrel: 98+ mph at the right launch angle (26-30 degrees at 98 mph, widening to 8-50 at 116+).
- Hard hit: 95+ mph. Sweet spot: 8-32 degrees.
- xBA / xSLG / xwOBA: every ball in play gets the league's hit, total-base and wOBA rates for balls hit at that
  speed and angle (this save's own batted balls, binned by exit velocity and launch angle); strikeouts, walks and
  hit-by-pitches count as they happened.
- xERA: a pitcher's xwOBA against, turned into runs per nine innings.
- FRV (Fielding Run Value): the fielding runs OOTP tracks, zone rating + arm + framing.

OOTP 26 dumps have the same columns but not on a Statcast scale, so this is used only for OOTP 27 and later saves
(League.ootp_version). The at-bat table only covers the current season, so each season's results are kept on disk
next to the database and reused once that season's at-bats are gone.
"""
from __future__ import annotations

import pickle
from pathlib import Path

import numpy as np
import pandas as pd

from .xstats import W_BB, W_HBP, W_1B, W_2B, W_3B, W_HR

K, BB, GO, FO, S1, S2, S3, HR, HBP, CI = 1, 2, 4, 5, 6, 7, 8, 9, 10, 11
BIP = (GO, FO, S1, S2, S3, HR)
MIN_VERSION = 27


def available(L) -> bool:
    try:
        v = int(L.ootp_version or 0)
    except (TypeError, ValueError):
        v = 0
    return v >= MIN_VERSION and L.has("players_at_bat_batting_stats", "exit_velo", "launch_angle", "result")


def is_barrel(ev, la):
    ev, la = np.asarray(ev, float), np.asarray(la, float)
    over = np.clip(ev - 98, 0, 18)
    lo = 26 - over                     # 26 -> 8 degrees
    hi = 30 + over * 20 / 18           # 30 -> 50 degrees
    return (ev >= 98) & (la >= lo) & (la <= hi)


def _bins(ev, la, ev_w, la_w):
    return (np.floor(np.asarray(ev, float) / ev_w).astype(int) * 1000 + np.floor((np.asarray(la, float) + 90) / la_w).astype(int))


def expected_table(ab: pd.DataFrame):
    """For each ball in play: chance of a hit, expected total bases and expected wOBA, from all of this save's
    batted balls hit at a similar speed and angle (fine bins, falling back to coarser ones when they're thin)."""
    b = ab[ab.result.isin(BIP) & (ab.exit_velo > 0)].copy()
    if not len(b):
        return lambda df: (np.zeros(len(df)),) * 3
    b["hit"] = b.result.isin((S1, S2, S3, HR)).astype(float)
    b["tb"] = b.result.map({S1: 1, S2: 2, S3: 3, HR: 4}).fillna(0)
    b["w"] = b.result.map({S1: W_1B, S2: W_2B, S3: W_3B, HR: W_HR}).fillna(0)
    lg = b[["hit", "tb", "w"]].mean()
    levels = [(2, 3), (4, 6), (8, 12), (16, 30)]
    tables = []
    for ev_w, la_w in levels:
        k = _bins(b.exit_velo, b.launch_angle, ev_w, la_w)
        g = b.groupby(k)[["hit", "tb", "w"]].agg(["mean", "count"])
        tables.append((ev_w, la_w, g))

    def lookup(df):
        out = np.tile(lg.values, (len(df), 1)).astype(float)
        done = np.zeros(len(df), bool)
        for ev_w, la_w, g in tables:
            k = _bins(df.exit_velo, df.launch_angle, ev_w, la_w)
            cnt = pd.Series(k).map(g[("hit", "count")]).fillna(0).values
            ok = (cnt >= 25) & ~done
            for j, c in enumerate(("hit", "tb", "w")):
                v = pd.Series(k).map(g[(c, "mean")]).values
                out[ok, j] = v[ok]
            done |= ok
        return out[:, 0], out[:, 1], out[:, 2]

    return lookup


def _with_games(L, year):
    ab = L.q("select a.*, g.date as gdate, g.game_type from players_at_bat_batting_stats a join games g on g.game_id = a.game_id")
    ab["year"] = pd.to_numeric(ab.gdate.astype(str).str[:4], errors="coerce")
    return ab


def _summarize(df, by, x):
    df = df.assign(bbe=df.result.isin(BIP) & (df.exit_velo > 0))
    df["ab_"] = df.result.isin((K,) + BIP) & (df.sac.fillna(0) == 0)
    df["hit"] = df.result.isin((S1, S2, S3, HR))
    df["tb"] = df.result.map({S1: 1, S2: 2, S3: 3, HR: 4}).fillna(0)
    df["wo"] = df.result.map({S1: W_1B, S2: W_2B, S3: W_3B, HR: W_HR, BB: W_BB, HBP: W_HBP}).fillna(0)
    df["xh"], df["xtb"], df["xw"] = np.where(df.bbe, x[0], 0), np.where(df.bbe, x[1], 0), np.where(df.bbe, x[2], 0)
    df["xw"] = df.xw + df.result.map({BB: W_BB, HBP: W_HBP}).fillna(0)
    df["den"] = df.result.isin((K, BB, HBP) + BIP) & (df.sac.fillna(0) == 0)
    df["barrel"] = df.bbe & is_barrel(df.exit_velo, df.launch_angle)
    df["hard"] = df.bbe & (df.exit_velo >= 95)
    df["sweet"] = df.bbe & df.launch_angle.between(8, 32)
    df["ev"] = np.where(df.bbe, df.exit_velo, np.nan)
    df["la"] = np.where(df.bbe, df.launch_angle, np.nan)
    g = df.groupby(by)
    s = g[["bbe", "ab_", "hit", "tb", "wo", "xh", "xtb", "xw", "den", "barrel", "hard", "sweet"]].sum()
    s["pa"] = g.size()
    s["avg_ev"], s["max_ev"], s["avg_la"] = g.ev.mean(), g.ev.max(), g.la.mean()
    ab_, den, bbe = s.ab_.replace(0, np.nan), s.den.replace(0, np.nan), s.bbe.replace(0, np.nan)
    out = pd.DataFrame(dict(pa=s.pa, bbe=s.bbe.astype(int), avg_ev=s.avg_ev, max_ev=s.max_ev, avg_la=s.avg_la,
                            barrel_pct=s.barrel / bbe, hardhit_pct=s.hard / bbe, sweet_pct=s.sweet / bbe, barrels=s.barrel.astype(int),
                            ba=s.hit / ab_, xba=s.xh / ab_, slg=s.tb / ab_, xslg=s.xtb / ab_, woba=s.wo / den, xwoba=s.xw / den))
    return out.reset_index()


def season(L, year=None) -> dict:
    """{'bat': per-batter DataFrame, 'pit': per-pitcher (against) DataFrame, 'lg': league averages} for one
    regular season of the major league, or {} when there's no batted-ball data for it."""
    year = int(L.season if year is None else year)
    cache = Path(L.db_path).parent / f"statcast_{year}.pkl"
    res = {}
    if available(L):
        try:
            ab = _with_games(L, year)
        except Exception:
            ab = pd.DataFrame()
        if len(ab):
            ab = ab[ab.exit_velo.notna()]
            look = expected_table(ab)  # every level and game type: more balls, same physics
            mlb = ab[(ab.year == year) & (ab.game_type == 0) & ab.team_id.isin(L.team_ids)]
            if len(mlb) >= 200:
                x = look(mlb)
                bat = _summarize(mlb, "player_id", x)
                pit = _summarize(mlb, "opponent_player_id", x).rename(columns={"opponent_player_id": "player_id"})
                lg = _summarize(mlb.assign(all=1), "all", x).iloc[0].to_dict()
                res = dict(bat=bat, pit=pit, lg=lg, year=year)
                try:
                    pickle.dump(res, open(cache, "wb"))
                except OSError:
                    pass
    if not res and cache.exists():
        try:
            res = pickle.load(open(cache, "rb"))
        except Exception:
            res = {}
    if res or available(L):
        res["frv"] = frv(L, year)  # fielding runs don't need the batted balls
    return res


def frv(L, year) -> pd.Series:
    """Fielding Run Value per player for a season: OOTP's zone rating + arm + framing runs, all positions."""
    if not L.has("players_career_fielding_stats", "zr"):
        return pd.Series(dtype=float)
    f = L.q("select player_id, zr, arm, framing from players_career_fielding_stats where year=? and league_id=?",
            (int(year), int(L.league_id)))
    if not len(f):
        return pd.Series(dtype=float)
    f = f.fillna(0)
    if not (f.get("arm", 0) != 0).any() and not (f.get("framing", 0) != 0).any():
        return pd.Series(dtype=float)  # a season OOTP didn't simulate (imported history): no fielding runs tracked
    return (f.zr + f.get("arm", 0) + f.get("framing", 0)).groupby(f.player_id).sum()


def xera_from_xwoba(pit: pd.DataFrame, lg_woba: float, lg_era: float, er_share=0.92) -> pd.Series:
    """Runs above average from wOBA (scale 1.2 runs per wOBA point per PA), per nine innings at his PA rate."""
    pa_per_9 = 38.5
    return lg_era + (pit.xwoba - lg_woba) / 1.2 * pa_per_9 * er_share
