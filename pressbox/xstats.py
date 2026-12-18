"""Expected stats ("xStats") built from the box-score numbers OOTP exports.

There's no batted-ball data in the reports, so this follows the idea behind expected stats
rather than Statcast's exact method: keep what a player controls and what stabilizes quickly
(strikeouts, walks, hit-by-pitches, and mostly home runs), and regress what is noisy (hits on
balls in play, and how many of those go for extra bases) toward the player's own career rate
and the league rate, weighted by how many balls in play each side has.

Hitters:  xBA, xOBP, xSLG, xwOBA (and the actual wOBA they're compared with), BABIP vs. xBABIP.
Pitchers: FIP (league-scaled), xFIP (home runs regressed to league rate), xERA (expected hits
          and runs from a Base Runs estimate, scaled to this league's ERA), BABIP against.

"Luck" is the gap between actual and expected: a hitter with wOBA well above his xwOBA, or a
pitcher with an ERA well below his xERA, is a regression candidate.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .stats import fmt_era, fmt_rate

# wOBA linear weights (typical modern values; only the relative sizes matter for comparisons)
W_BB, W_HBP, W_1B, W_2B, W_3B, W_HR = 0.69, 0.72, 0.89, 1.27, 1.62, 2.10

R_BABIP_BAT = 820     # balls in play before a hitter's BABIP is half skill, half league
R_XBH_BAT = 450       # same for extra-base hits per ball in play
R_HR_BAT = 170        # home runs stabilize fast; light regression
R_BABIP_PIT = 2000    # pitchers have far less control over BABIP
R_HR_PIT = 600        # ... and over home runs per contact


def _num(df, cols):
    for c in cols:
        if c not in df.columns:
            df[c] = 0
        df[c] = pd.to_numeric(df[c], errors="coerce").fillna(0)
    return df


def _career_prior(careers: dict, pid, season, league_id, num_cols, den_col):
    """Player's own rate in earlier seasons (this league), as (numerator, denominator)."""
    c = careers.get(int(pid))
    if c is None or not len(c):
        return 0.0, 0.0
    c = c[(c.year < season) & (c.league_id == league_id)] if "league_id" in c else c[c.year < season]
    if not len(c):
        return 0.0, 0.0
    num = sum(float(pd.to_numeric(c[n], errors="coerce").fillna(0).sum()) for n in num_cols)
    return num, float(den_col(c))


def batting_xstats(L, year=None, by_team=False) -> pd.DataFrame:
    year = L.season if year is None else year
    b = L.season_stats("bat", year, by_team=by_team)
    if not len(b):
        return b
    b = b[b.team_id.isin(L.team_ids)].copy() if len(b) else b
    b = _num(b, ["ab", "h", "d", "t", "hr", "bb", "hp", "sf", "k", "pa", "ibb"])
    b["s1"] = b.h - b.d - b.t - b.hr
    b["bip"] = (b.ab - b.k - b.hr + b.sf).clip(lower=0)
    b["hbip"] = b.h - b.hr
    lg = b.sum(numeric_only=True)
    lg_babip = lg.hbip / max(lg.bip, 1)
    lg_xbh = (lg.d + lg.t) / max(lg.bip, 1)
    lg_hr = lg.hr / max(lg.ab - lg.k, 1)
    lg_tri = lg.t / max(lg.d + lg.t, 1)
    careers = L.careers_all("bat")

    def prior(pid, kind):
        if kind == "babip":
            n, d = _career_prior(careers, pid, year, L.league_id, ["h"], lambda c: (c.ab - c.k - c.hr + c.sf).clip(lower=0).sum())
            n -= _career_prior(careers, pid, year, L.league_id, ["hr"], lambda c: 0)[0]
            k, lgv = R_BABIP_BAT, lg_babip
        elif kind == "xbh":
            n, d = _career_prior(careers, pid, year, L.league_id, ["d", "t"], lambda c: (c.ab - c.k - c.hr + c.sf).clip(lower=0).sum())
            k, lgv = R_XBH_BAT, lg_xbh
        else:
            n, d = _career_prior(careers, pid, year, L.league_id, ["hr"], lambda c: (c.ab - c.k).clip(lower=0).sum())
            k, lgv = R_HR_BAT * 2, lg_hr
        # the player's history pulls the prior away from league average, but only as far as its sample earns
        return (n + lgv * k) / (d + k) if d > 0 else lgv

    rows = []
    for _, r in b.iterrows():
        pid = r.player_id
        p_babip, p_xbh, p_hr = prior(pid, "babip"), prior(pid, "xbh"), prior(pid, "hr")
        contact = max(r.ab - r.k, 0)
        x_hr = (r.hr + p_hr * R_HR_BAT) / (contact + R_HR_BAT) * contact if contact else 0
        x_bip = max(r.ab - r.k - x_hr + r.sf, 0)
        x_babip = (r.hbip + p_babip * R_BABIP_BAT) / (r.bip + R_BABIP_BAT) if r.bip + R_BABIP_BAT else lg_babip
        x_xbhr = (r.d + r.t + p_xbh * R_XBH_BAT) / (r.bip + R_XBH_BAT)
        x_hbip = x_babip * x_bip
        x_xbh = min(x_xbhr * x_bip, x_hbip)
        tri = (r.t + lg_tri * 20) / (r.d + r.t + 20)
        x_t, x_d = x_xbh * tri, x_xbh * (1 - tri)
        x_1b = x_hbip - x_xbh
        x_h = x_1b + x_d + x_t + x_hr
        ab = max(r.ab, 1)
        obp_den = max(r.ab + r.bb + r.hp + r.sf, 1)
        ubb = r.bb - r.ibb
        woba_den = max(r.ab + r.bb - r.ibb + r.sf + r.hp, 1)
        woba = (W_BB * ubb + W_HBP * r.hp + W_1B * r.s1 + W_2B * r.d + W_3B * r.t + W_HR * r.hr) / woba_den
        xwoba = (W_BB * ubb + W_HBP * r.hp + W_1B * x_1b + W_2B * x_d + W_3B * x_t + W_HR * x_hr) / woba_den
        rows.append(dict(player_id=pid, team_id=r.team_id, xba=x_h / ab, xobp=(x_h + r.bb + r.hp) / obp_den,
                         xslg=(x_1b + 2 * x_d + 3 * x_t + 4 * x_hr) / ab, woba=woba, xwoba=xwoba,
                         babip=r.hbip / r.bip if r.bip else np.nan, xbabip=x_babip, xhr=x_hr))
    x = pd.DataFrame(rows)
    keys = ["player_id", "team_id"] if by_team else ["player_id"]
    out = b.merge(x if by_team else x.drop(columns="team_id"), on=keys, how="left")
    out = _with_statcast_bat(L, year, out)
    out["woba_diff"] = out.woba - out.xwoba
    out.attrs["lg"] = dict(babip=lg_babip, woba=float(np.nansum(out.woba * out.pa) / max(out.pa.sum(), 1)))
    return out


SC_MIN_BBE = 15   # balls in play before a player's Statcast numbers replace the box-score estimates
SC_COLS = ["bbe", "avg_ev", "max_ev", "avg_la", "barrel_pct", "hardhit_pct", "sweet_pct", "barrels"]


def statcast_for(L, year):
    """OOTP 27+ batted-ball (Statcast) numbers for a season, cached on the League; {} when there are none."""
    cache = L.__dict__.setdefault("_statcast", {})
    if year not in cache:
        try:
            from .statcast import season
            cache[year] = season(L, year)
        except Exception:
            import os
            if os.environ.get("PRESSBOX_DEBUG"):
                import traceback
                traceback.print_exc()
            cache[year] = {}
    return cache[year]


def _with_statcast_bat(L, year, out):
    sc = statcast_for(L, year)
    if not sc or "bat" not in sc or not len(sc["bat"]):
        return out
    b = sc["bat"].set_index("player_id")
    for c in SC_COLS:
        out[c] = out.player_id.map(b[c])
    ok = out.bbe.fillna(0) >= SC_MIN_BBE
    for c in ("xba", "xslg", "xwoba"):
        out.loc[ok, c] = out.loc[ok, "player_id"].map(b[c])
    out["statcast"] = ok
    return out


def pitching_xstats(L, year=None, by_team=False) -> pd.DataFrame:
    year = L.season if year is None else year
    p = L.season_stats("pit", year, by_team=by_team)
    if not len(p):
        return p
    p = p[p.team_id.isin(L.team_ids)].copy()
    p = _num(p, ["outs", "ha", "hra", "bb", "k", "hp", "er", "r"])
    p["bf"] = p.outs + p.ha + p.bb + p.hp
    p["contact"] = (p.bf - p.k - p.bb - p.hp).clip(lower=0)
    p["bip"] = (p.contact - p.hra).clip(lower=0)
    lg = p.sum(numeric_only=True)
    inn = max(lg.outs / 3, 1)
    lg_era = lg.er * 9 / inn
    c_fip = lg_era - (13 * lg.hra + 3 * (lg.bb + lg.hp) - 2 * lg.k) / inn
    lg_hr = lg.hra / max(lg.contact, 1)
    lg_babip = (lg.ha - lg.hra) / max(lg.bip, 1)
    lg_er_r = lg.er / max(lg.r, 1) if lg.r else 0.92
    # league total bases per non-HR hit, from the hitters (pitching lines don't split hit types)
    bat = L.season_stats("bat", year)
    bat = bat[bat.team_id.isin(L.team_ids)] if len(bat) else bat
    if len(bat):
        s = bat.sum(numeric_only=True)
        tb_per_nonhr = (s.h - s.hr + s.d + 2 * s.t) / max(s.h - s.hr, 1)
    else:
        tb_per_nonhr = 1.27

    def base_runs(h, hr, bb_hp, outs):
        tb = (h - hr) * tb_per_nonhr + 4 * hr
        A = h + bb_hp - hr
        B = (1.4 * tb - 0.6 * h - 3 * hr + 0.1 * bb_hp) * 1.02
        return A * B / (B + outs) + hr if (B + outs) > 0 else 0

    # calibrate Base Runs to this league's actual runs
    lg_br = base_runs(lg.ha, lg.hra, lg.bb + lg.hp, lg.outs)
    calib = lg.r / lg_br if lg_br else 1.0
    rows = []
    for _, r in p.iterrows():
        ip = r.outs / 3
        if ip <= 0:
            continue
        fip = (13 * r.hra + 3 * (r.bb + r.hp) - 2 * r.k) / ip + c_fip
        x_hr = (r.hra + lg_hr * R_HR_PIT) / (r.contact + R_HR_PIT) * r.contact if r.contact else 0
        xfip = (13 * x_hr + 3 * (r.bb + r.hp) - 2 * r.k) / ip + c_fip
        x_babip = ((r.ha - r.hra) + lg_babip * R_BABIP_PIT) / (r.bip + R_BABIP_PIT)
        x_bip = max(r.contact - x_hr, 0)
        x_h = x_babip * x_bip + x_hr
        # keep outs fixed: an innings count is what it is; more hits just mean more runners
        x_r = base_runs(x_h, x_hr, r.bb + r.hp, r.outs) * calib
        xera = x_r * lg_er_r * 9 / ip
        rows.append(dict(player_id=r.player_id, team_id=r.team_id, fip=fip, xfip=xfip, xera=xera,
                         babip=(r.ha - r.hra) / r.bip if r.bip else np.nan, xbabip=x_babip,
                         k_pct=r.k / r.bf if r.bf else np.nan, bb_pct=r.bb / r.bf if r.bf else np.nan))
    x = pd.DataFrame(rows)
    keys = ["player_id", "team_id"] if by_team else ["player_id"]
    out = p.drop(columns=[c for c in ("fip",) if c in p.columns]).merge(x if by_team else x.drop(columns="team_id"), on=keys, how="left")
    sc = statcast_for(L, year)
    if sc and "pit" in sc and len(sc["pit"]):
        q = sc["pit"].set_index("player_id")
        for c in SC_COLS + ["xwoba", "woba"]:
            out[c + "_against" if c in ("xwoba", "woba") else c] = out.player_id.map(q[c])
        ok = out.bbe.fillna(0) >= SC_MIN_BBE
        from .statcast import xera_from_xwoba
        x = xera_from_xwoba(out.rename(columns={"xwoba_against": "xwoba"}), float(sc["lg"]["woba"]), lg_era)
        out.loc[ok, "xera"] = x[ok]
        out["statcast"] = ok
    out["era_diff"] = out.era - out.xera
    out.attrs["lg"] = dict(era=lg_era, babip=lg_babip, fip_const=c_fip)
    return out


class XStats:
    """Mixin for StoryFinder: cached xStats and a per-player summary the writers can use."""

    def xstats(self):
        if not hasattr(self, "_xstats"):
            try:
                self._xstats = (batting_xstats(self.L), pitching_xstats(self.L))
            except Exception as e:  # never block a build over a bonus feature
                import os
                if os.environ.get("PRESSBOX_DEBUG"):
                    import traceback
                    traceback.print_exc()
                self._xstats = (pd.DataFrame(), pd.DataFrame())
        return self._xstats

    def player_x(self, pid) -> dict:
        """xStats summary for one player, with a luck verdict when the sample is big enough."""
        xb, xp = self.xstats()
        pid = int(pid)
        out = {}
        if len(xb) and pid in set(xb.player_id):
            r = xb[xb.player_id == pid].iloc[0]
            if r.pa >= 100 and pd.notna(r.xwoba):
                d = float(r.woba - r.xwoba)
                out["bat"] = dict(pa=int(r.pa), avg=fmt_rate(r.avg), xba=fmt_rate(r.xba), slg=fmt_rate(r.slg), xslg=fmt_rate(r.xslg),
                                  woba=fmt_rate(r.woba), xwoba=fmt_rate(r.xwoba), babip=fmt_rate(r.babip), xbabip=fmt_rate(r.xbabip),
                                  diff=round(d, 3), **sc_fmt(r),
                                  luck="lucky" if d >= 0.020 and r.pa >= 250 else "unlucky" if d <= -0.020 and r.pa >= 250
                                  else "earned")
        if len(xp) and pid in set(xp.player_id):
            r = xp[xp.player_id == pid].iloc[0]
            if r.outs >= 90 and pd.notna(r.xera):
                d = float(r.era - r.xera)
                big = r.outs >= 150
                out["pit"] = dict(ip=round(r.outs / 3), era=fmt_era(r.era), xera=fmt_era(r.xera), fip=fmt_era(r.fip), xfip=fmt_era(r.xfip),
                                  babip=fmt_rate(r.babip), diff=round(d, 2), **sc_fmt(r),
                                  luck="lucky" if d <= -0.60 and big else "unlucky" if d >= 0.60 and big else "earned")
        return out

    def luck_board(self, n=5):
        """The biggest over- and under-performers vs. their expected stats."""
        xb, xp = self.xstats()
        res = {}
        if len(xb):
            q = xb[xb.pa >= 300].dropna(subset=["xwoba"])
            res["bat_lucky"] = q.sort_values("woba_diff", ascending=False).head(n)
            res["bat_unlucky"] = q.sort_values("woba_diff").head(n)
        if len(xp):
            q = xp[xp.outs >= 300].dropna(subset=["xera"])
            res["pit_lucky"] = q.sort_values("era_diff").head(n)
            res["pit_unlucky"] = q.sort_values("era_diff", ascending=False).head(n)
        return res

    def xstats_report(self):
        """A column on who's been lucky and unlucky: actual results against expected stats."""
        L = self.L
        xb, xp = self.xstats()
        if not len(xb) or not len(xp) or not len(self.standings):
            return []
        played = int((self.standings.w + self.standings.l).max() or 0)
        if played < 30:
            return []
        frac = min(1.0, played / 162)
        min_pa, min_outs = 300 * frac, 330 * frac
        lgb, lgp = xb.attrs.get("lg", {}), xp.attrs.get("lg", {})

        def bat(r):
            return dict(name=r["name"], team=L.team(r.team_id)["full"], pid=int(r.player_id), pa=int(r.pa),
                        avg=fmt_rate(r.avg), xba=fmt_rate(r.xba), slg=fmt_rate(r.slg), xslg=fmt_rate(r.xslg),
                        woba=fmt_rate(r.woba), xwoba=fmt_rate(r.xwoba), babip=fmt_rate(r.babip), diff=round(float(r.woba_diff), 3),
                        **sc_fmt(r))

        def pit(r):
            return dict(name=r["name"], team=L.team(r.team_id)["full"], pid=int(r.player_id), ip=r.ipd,
                        era=fmt_era(r.era), xera=fmt_era(r.xera), fip=fmt_era(r.fip), xfip=fmt_era(r.xfip),
                        babip=fmt_rate(r.babip), k_pct=round(100 * float(r.k_pct)), diff=round(float(r.era_diff), 2),
                        **sc_fmt(r))

        qb = xb[xb.pa >= min_pa].dropna(subset=["xwoba"])
        qp = xp[xp.outs >= min_outs].dropna(subset=["xera"])
        if len(qb) < 20 or len(qp) < 20:
            return []
        facts = dict(
            offseason=self.is_offseason(), season=L.season, games=played,
            lg_babip=fmt_rate(lgb.get("babip")), lg_woba=fmt_rate(lgb.get("woba")), lg_era=fmt_era(lgp.get("era")),
            bat_unlucky=[bat(r) for _, r in qb.sort_values("woba_diff").head(5).iterrows()],
            bat_lucky=[bat(r) for _, r in qb.sort_values("woba_diff", ascending=False).head(5).iterrows()],
            pit_unlucky=[pit(r) for _, r in qp.sort_values("era_diff", ascending=False).head(5).iterrows()],
            pit_lucky=[pit(r) for _, r in qp.sort_values("era_diff").head(5).iterrows()],
            best_xwoba=[bat(r) for _, r in qb.sort_values("xwoba", ascending=False).head(5).iterrows()],
            best_xera=[pit(r) for _, r in qp.sort_values("xera").head(5).iterrows()],
        )
        if "bbe" in xb.columns and xb.bbe.fillna(0).ge(SC_MIN_BBE).any():
            facts["statcast"] = True
            sc = statcast_for(L, L.season)
            lgsc = sc.get("lg", {})
            facts["lg_barrel"], facts["lg_hardhit"], facts["lg_ev"] = pct(lgsc.get("barrel_pct")), pct(lgsc.get("hardhit_pct")), f"{lgsc.get('avg_ev', 0):.1f}"
            qs = xb[xb.bbe.fillna(0) >= max(SC_MIN_BBE, 0.6 * min_pa)]
            facts["barrel_leaders"] = [bat(r) for _, r in qs.sort_values("barrel_pct", ascending=False).head(5).iterrows()]
            facts["ev_leaders"] = [bat(r) for _, r in qs.sort_values("avg_ev", ascending=False).head(5).iterrows()]
            frv = sc.get("frv")
            if frv is not None and len(frv):
                facts["frv_leaders"] = [dict(name=L.pname(pid), pid=int(pid), frv=f"{v:+.1f}",
                                             team=L.team((L.player(pid) or {}).get("team_id"))["full"] if (L.player(pid) or {}).get("team_id") in L.team_ids else "")
                                        for pid, v in frv.sort_values(ascending=False).head(5).items()]
        mine = self.team_x(self.my) if getattr(self, "my", None) else {}
        if mine:
            facts["my_team"] = dict(team=L.team(self.my)["full"], **mine)
        ids = [e["pid"] for k in ("bat_unlucky", "bat_lucky", "pit_unlucky", "pit_lucky") for e in facts[k]]
        sid = f"xstats-{L.season}" if facts["offseason"] else f"xstats-{self.week}"
        teams = sorted({self._tid(e["team"]) for k in ("bat_unlucky", "bat_lucky", "pit_unlucky", "pit_lucky") for e in facts[k]} - {None})
        return [self.Story(id=sid, kind="xstats", section="Stats", priority=6.5 if not facts["offseason"] else 6,
                           date=self.today.isoformat(), author=self.staff.national["columnist"], facts=facts,
                           teams=teams, players=ids)]


def season_x_rows(L, year) -> dict:
    """{('bat'|'pit', player_id): {...}} expected stats for one MLB season, formatted for tables."""
    out = {}
    b = batting_xstats(L, year, by_team=True)
    if len(b):
        for r in b.itertuples():
            if r.pa >= 20 and pd.notna(r.xwoba):
                out[("bat", int(r.player_id), int(r.team_id))] = dict(woba=fmt_rate(r.woba), xwoba=fmt_rate(r.xwoba), xba=fmt_rate(r.xba),
                                                       xslg=fmt_rate(r.xslg), babip=fmt_rate(r.babip) if pd.notna(r.babip) else "",
                                                       **sc_fmt(r))
    p = pitching_xstats(L, year, by_team=True)
    if len(p):
        for r in p.itertuples():
            if r.outs >= 30 and pd.notna(r.xera):
                out[("pit", int(r.player_id), int(r.team_id))] = dict(fip=fmt_era(r.fip), xfip=fmt_era(r.xfip), xera=fmt_era(r.xera),
                                                       babip=fmt_rate(r.babip) if pd.notna(r.babip) else "",
                                                       **sc_fmt(r))
    frv = statcast_for(L, year).get("frv")
    if frv is not None and len(frv):
        for k in [k for k in out if k[0] == "bat"]:
            if k[1] in frv.index:
                out[k]["frv"] = f"{frv[k[1]]:+.1f}"
    return out


def pct(x, digits=1):
    return f"{100 * float(x):.{digits}f}%" if x is not None and pd.notna(x) else ""


def sc_fmt(r) -> dict:
    """Formatted Statcast numbers from an xStats row (OOTP 27+), or {} when the player has too few balls in play."""
    bbe = getattr(r, "bbe", None) if not isinstance(r, dict) else r.get("bbe")
    if bbe is None or pd.isna(bbe) or bbe < SC_MIN_BBE:
        return {}
    g = (lambda k: r.get(k)) if isinstance(r, dict) else (lambda k: getattr(r, k, None))
    return dict(bbe=int(bbe), ev=f"{g('avg_ev'):.1f}", maxev=f"{g('max_ev'):.1f}", barrel=pct(g("barrel_pct")),
                hardhit=pct(g("hardhit_pct")), sweet=pct(g("sweet_pct")))


def all_seasons_x(L) -> dict:
    """{year: season_x_rows} for every MLB season. Finished seasons are cached on disk next to the database."""
    import pickle
    from pathlib import Path
    f = Path(L.db_path).parent / "xstats_seasons.pkl"
    try:
        cache = pickle.loads(f.read_bytes()) if f.exists() else {}
    except Exception:
        cache = {}
    years = set()
    for kind in ("bat", "pit"):
        fr = L.careers_frame(kind)
        if len(fr):
            years |= set(int(y) for y in fr.loc[fr.league_id == L.league_id, "year"].unique())
    out, changed = {}, False
    for y in sorted(years):
        if y < L.season and y in cache and cache[y].get("v") == 2:
            out[y] = cache[y]["rows"]
            continue
        try:
            rows = season_x_rows(L, y)
        except Exception:
            rows = {}
        out[y] = rows
        if y < L.season:
            cache[y] = dict(v=2, rows=rows)
            changed = True
    if changed:
        try:
            f.write_bytes(pickle.dumps(cache))
        except OSError:
            pass
    return out
