"""What a win costs in this league, season by season.

The market price of a win is what teams pay free-agent-eligible veterans (6+ years of service) above the league
minimum, divided by the WAR those veterans produced. Pre-arbitration and arbitration players are left out because
their pay is set by the rules, not the market. Seasons come from OOTP's salary history (in the data dump); the
current season can also come from today's contracts. Mid-season, the figure is blended with last season's in
proportion to how much of the year has been played, and every season's figure is saved so the trend survives
even after the dump stops carrying old salaries.
"""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

FALLBACK = 8_500_000
SEASON_GAMES = 162


def _war_by_player_year(L) -> dict:
    """{(player_id, year): WAR in this league}, hitting and pitching together (one grouped sum, not a loop per player)."""
    frames = []
    for k in ("bat", "pit"):
        f = L.careers_frame(k)
        if len(f) and "war" in f:
            frames.append(f.loc[f.league_id == L.league_id, ["player_id", "year", "war"]])
    if not frames:
        return {}
    w = pd.concat(frames).fillna({"war": 0}).groupby(["player_id", "year"]).war.sum()
    return {(int(p), int(y)): float(v) for (p, y), v in w.items()}


def _season_fraction(L) -> float:
    try:
        st = L.standings()
        g = float((st.w + st.l).mean())
        return max(0.02, min(1.0, g / SEASON_GAMES))
    except Exception:
        return 1.0


def compute(L) -> dict:
    """{season: dict(per_war, war, spend, players, partial)} for every season we can price."""
    svc = L.service_time()
    if not len(svc):
        return {}
    war = _war_by_player_year(L)
    sal = {}
    if L.has("players_salary_history", "player_id", "year", "salary"):
        sh = L.q("select player_id, team_id, year, salary from players_salary_history where year > 0")
        sh = sh[sh.team_id.isin(list(L.team_ids))]
        for y, g in sh.groupby("year"):
            sal[int(y)] = g.groupby("player_id").salary.sum()
    if L.season not in sal:
        c = L.contracts()
        if len(c):
            c = c[c.org.isin(list(L.team_ids)) & (c.is_major == 1)]
            sal[L.season] = c.groupby("player_id").salary.sum()
    out = {}
    for y, s in sal.items():
        s = s[s > 0]
        if not len(s):
            continue
        low = s[(s >= 300_000) & (s <= 1_500_000)].round(-4)
        floor = float(low.mode().iloc[0]) if len(low) else 0.0  # the league minimum: the most common low salary
        vets = [p for p in s.index if svc.get(p, 0) - (L.season - y) >= 6]
        if len(vets) < 30:
            continue
        spend = float((s[vets] - floor).clip(lower=0).sum())
        w = sum(max(war.get((int(p), y), 0.0), 0.0) for p in vets)
        frac = _season_fraction(L) if y == L.season else 1.0
        if w * (1 / frac) < 50:
            continue
        per = spend * frac / w
        if not 1_000_000 <= per <= 80_000_000:
            continue
        out[y] = dict(per_war=round(per), war=round(w, 1), spend=round(spend), players=len(vets), partial=frac < 1.0,
                      minimum=round(floor))
    return out


def history(L) -> dict:
    """Computed seasons merged with the ones saved before, saved back. Keys are ints."""
    f = Path(L.db_path).parent / "per_war.json"
    saved = {}
    if f.exists():
        try:
            saved = {int(k): v for k, v in json.loads(f.read_text()).items()}
        except (ValueError, OSError):
            saved = {}
    fresh = compute(L)
    for y, v in fresh.items():
        if y in saved and not saved[y].get("partial") and v.get("partial"):
            continue
        saved[y] = v
    try:
        f.write_text(json.dumps({str(k): saved[k] for k in sorted(saved)}, indent=1))
    except OSError:
        pass
    return saved


def price(L) -> dict:
    """This season's price per win (blended with last season while it's young), the trend, and the history."""
    if getattr(L, "_market", None) is not None:
        return L._market
    h = history(L)
    cur, prev = h.get(L.season), h.get(L.season - 1)
    if cur and cur.get("partial") and prev:
        frac = _season_fraction(L)
        now = cur["per_war"] * frac + prev["per_war"] * (1 - frac)
    elif cur:
        now = cur["per_war"]
    elif prev:
        now = prev["per_war"]
    else:
        now = None
    years = sorted(y for y in h if not h[y].get("partial"))
    growth = 0.03
    if len(years) >= 2:
        rates = [(h[b]["per_war"] / h[a]["per_war"]) - 1 for a, b in zip(years, years[1:]) if b == a + 1]
        if rates:
            growth = max(-0.02, min(0.06, sum(rates) / len(rates)))
    L._market = dict(now=now, last=prev["per_war"] if prev else None, growth=growth, history=h,
                     partial=bool(cur and cur.get("partial")))
    return L._market
