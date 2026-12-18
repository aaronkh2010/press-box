"""Analysis behind the numbers: team profiles and player context the writers turn into commentary.

Everything is computed from the save: run differential vs. record, where an offense or staff ranks,
rotation vs. bullpen, close games, first half vs. second half, who carried the team, breakouts and
disappointments, payroll efficiency, how the postseason ended, and where a player ranks in the league.
"""
from __future__ import annotations

import re
from collections import defaultdict

import numpy as np
import pandas as pd

from .stats import fmt_era, fmt_money, fmt_rate


def _rank(series: pd.Series, tid, ascending=False) -> int:
    return int(series.rank(ascending=ascending, method="min").get(tid, 0) or 0)


def _rec(w, l) -> str:
    return f"{int(w)}-{int(l)}"


class Analysis:
    # ------------------------------------------------------------------ money
    def per_war(self) -> float:
        """What this league pays for a win above replacement (scaled to its salary level)."""
        if not hasattr(self, "_per_war"):
            try:
                from .market import price
                now = price(self.L)["now"]
            except Exception:
                now = None
            if now:
                self._per_war = float(now)
                return self._per_war
            c = self.L.contracts()
            mlb = c[c.org.isin(self.L.team_ids) & (c.is_major == 1)] if len(c) else c
            top = mlb.salary.sort_values(ascending=False).head(max(10, len(self.L.team_ids) * 3)) if len(mlb) else pd.Series(dtype=float)
            scale = float(top.median()) / 20_000_000 if len(top) and top.median() > 0 else 1.0
            self._per_war = 8_500_000 * scale
        return self._per_war

    # ------------------------------------------------------------------ teams
    def team_profiles(self) -> dict:
        if hasattr(self, "_profiles"):
            return self._profiles
        L = self.L
        tids = list(L.team_ids)
        st = self.standings.set_index("team_id") if len(self.standings) else pd.DataFrame()
        g = L.scored_games(regular_only=True)
        g = g[g.when.dt.year == L.season] if len(g) else g
        post = L.postseason_games()

        # team batting / pitching aggregates
        bat, pit = self.bat, self.pit
        tb = bat[bat.team_id.isin(tids)].groupby("team_id")[["ab", "h", "bb", "hp", "sf", "tb", "hr", "sb", "war", "pa"]].sum() if len(bat) else pd.DataFrame()
        if len(tb):
            tb["obp"] = (tb.h + tb.bb + tb.hp) / (tb.ab + tb.bb + tb.hp + tb.sf).replace(0, 1)
            tb["slg"] = tb.tb / tb.ab.replace(0, 1)
            tb["ops"] = tb.obp + tb.slg
        p = pit[pit.team_id.isin(tids)].copy() if len(pit) else pit
        if len(p):
            p["role"] = np.where(p.gs >= p.g * 0.5, "sp", "rp")
        tp = p.groupby("team_id")[["er", "outs", "k", "bb", "war"]].sum() if len(p) else pd.DataFrame()
        if len(tp):
            tp["era"] = tp.er * 27 / tp.outs.replace(0, 1)
        role = p.groupby(["team_id", "role"])[["er", "outs"]].sum() if len(p) else pd.DataFrame()
        if len(role):
            role["era"] = role.er * 27 / role.outs.replace(0, 1)
        sp_era = role.xs("sp", level="role").era if len(role) and "sp" in role.index.get_level_values(1) else pd.Series(dtype=float)
        rp_era = role.xs("rp", level="role").era if len(role) and "rp" in role.index.get_level_values(1) else pd.Series(dtype=float)

        c = L.contracts(split=True)
        c = c[(c.is_major == 1) & c.org.isin(tids)] if len(c) else c
        payroll = c.groupby("org").salary.sum() if len(c) else pd.Series(dtype=float)
        c1 = L.contracts()
        sal = dict(zip(c1.player_id, c1.salary)) if len(c1) else {}

        # postseason bracket: group games into series, number the rounds, name them from the final backwards
        champion, team_series = None, defaultdict(list)
        rounds_total = 0
        if len(post):
            post = post.sort_values("when")
            champion = int(post.iloc[-1].winner)
            open_series = {}
            for _, x in post.iterrows():
                key = frozenset((int(x.home_team), int(x.away_team)))
                if key not in open_series:
                    a, b = tuple(key)
                    # one past the later of the two teams' last rounds (a team with a bye skips round 1)
                    rnd = max([x_["round"] for x_ in team_series[a][-1:] + team_series[b][-1:]] or [0]) + 1
                    srs = dict(teams=key, round=rnd, wins=defaultdict(int))
                    open_series[key] = srs
                    team_series[a].append(srs)
                    team_series[b].append(srs)
                open_series[key]["wins"][int(x.winner)] += 1
            rounds_total = max(s_["round"] for v in team_series.values() for s_ in v)
        round_names = {0: "World Series", 1: "League Championship Series", 2: "Division Series", 3: "Wild Card Series"}
        prev_best = self._prev_best_war()

        out = {}
        for tid in tids:
            if tid not in st.index:
                continue
            r = st.loc[tid]
            tg = g[(g.home_team == tid) | (g.away_team == tid)].sort_values("when")
            won = (tg.winner == tid).values
            diff = np.abs(tg.home_runs - tg.away_runs).values
            prof = dict(team=r.full, record=_rec(r.w, r.l), w=int(r.w), l=int(r.l), rs=int(r.rf), ra=int(r.ra), rd=int(r.rd), live=self._live())
            gp = r.w + r.l
            prof["pyth_w"] = int(round(r.xpct * gp)) if gp else 0
            prof["luck"] = int(r.w - prof["pyth_w"])
            prof["rs_rank"] = _rank(st.rf, tid)
            prof["ra_rank"] = _rank(st.ra, tid, ascending=True)
            prof["rd_rank"] = _rank(st.rd, tid)
            prof["wins_rank"] = _rank(st.w, tid)
            prof["n_teams"] = len(st)
            if len(tg):
                one = diff == 1
                prof["one_run"] = _rec(won[one].sum(), one.sum() - won[one].sum())
                xi = (tg.innings > 9).values
                prof["extra_innings"] = _rec(won[xi].sum(), xi.sum() - won[xi].sum())
                blow = diff >= 5
                prof["blowouts"] = _rec(won[blow].sum(), blow.sum() - won[blow].sum())
                half = (tg.when.dt.month < 7) | ((tg.when.dt.month == 7) & (tg.when.dt.day <= 15))
                h1, h2 = won[half.values], won[~half.values]
                prof["first_half"] = _rec(h1.sum(), len(h1) - h1.sum())
                prof["second_half"] = _rec(h2.sum(), len(h2) - h2.sum())
                prof["second_half_pct"] = round(h2.mean(), 3) if len(h2) else None
                prof["first_half_pct"] = round(h1.mean(), 3) if len(h1) else None
                last30 = won[-30:]
                prof["last30"] = _rec(last30.sum(), len(last30) - last30.sum())
                months = defaultdict(list)
                for m, x in zip(tg.when.dt.strftime("%B"), won):
                    months[m].append(x)
                mm = [(m, sum(v), len(v) - sum(v), sum(v) / len(v)) for m, v in months.items() if len(v) >= 10]
                if mm:
                    best, worst = max(mm, key=lambda x: x[3]), min(mm, key=lambda x: x[3])
                    prof["best_month"] = dict(month=best[0], record=_rec(best[1], best[2]))
                    prof["worst_month"] = dict(month=worst[0], record=_rec(worst[1], worst[2]))
                # longest winning / losing streaks
                bw = bl = cw = cl = 0
                for x in won:
                    cw, cl = (cw + 1, 0) if x else (0, cl + 1)
                    bw, bl = max(bw, cw), max(bl, cl)
                prof["longest_win_streak"], prof["longest_losing_streak"] = int(bw), int(bl)
            prof["home"], prof["away"] = r.home, r.away
            if len(tb) and tid in tb.index:
                prof["ops"] = fmt_rate(tb.loc[tid, "ops"])
                prof["ops_rank"] = _rank(tb.ops, tid)
                prof["hr"] = int(tb.loc[tid, "hr"])
                prof["hr_rank"] = _rank(tb.hr, tid)
                prof["sb"] = int(tb.loc[tid, "sb"])
                prof["sb_rank"] = _rank(tb.sb, tid)
                prof["bat_war"] = round(float(tb.loc[tid, "war"]), 1)
            if len(tp) and tid in tp.index:
                prof["era"] = fmt_era(tp.loc[tid, "era"])
                prof["era_rank"] = _rank(tp.era, tid, ascending=True)
                prof["k_rank"] = _rank(tp.k, tid)
                prof["pit_war"] = round(float(tp.loc[tid, "war"]), 1)
            if tid in sp_era.index:
                prof["rotation_era"] = fmt_era(sp_era[tid])
                prof["rotation_rank"] = _rank(sp_era, tid, ascending=True)
            if tid in rp_era.index:
                prof["bullpen_era"] = fmt_era(rp_era[tid])
                prof["bullpen_rank"] = _rank(rp_era, tid, ascending=True)
            # who carried them
            rows = []
            for kind, df in (("bat", bat), ("pit", pit)):
                if len(df) and "war" in df:
                    for _, x in df[df.team_id == tid].iterrows():
                        rows.append((float(x.war or 0), kind, x))
            rows.sort(key=lambda x: -x[0])
            total = sum(w for w, _, _ in rows)
            prof["team_war"] = round(total, 1)
            prof["top_contributors"] = [dict(name=x["name"], pos=x.get("pos", ""), war=round(w, 1),
                                             share=round(100 * w / total) if total > 0 else 0,
                                             line=self.bat_line(x) if k == "bat" else self.pit_line(x),
                                             age=(L.player(int(x.player_id)) or {}).get("age"))
                                        for w, k, x in rows[:5]]
            top3 = sum(w for w, _, _ in rows[:3])
            prof["top3_share"] = round(100 * top3 / total) if total > 0 else 0
            ages = [c_["age"] for c_ in prof["top_contributors"] if c_.get("age")]
            prof["core_age"] = round(float(np.mean(ages)), 1) if ages else None
            prof["breakouts"] = [dict(name=x["name"], war=round(w, 1), prev_best=round(prev_best[int(x.player_id)], 1))
                                 for w, k, x in rows if w >= 3 and int(x.player_id) in prev_best
                                 and w - prev_best[int(x.player_id)] >= 2][:3]
            big = self.per_war() * 1.8
            pwar, prow = defaultdict(float), {}  # a pitcher's batting row (and a hitter's pitching row) adds to his total
            for w, k, x in rows:
                pwar[int(x.player_id)] += w
                prow.setdefault(int(x.player_id), x)
            prof["disappointments"] = [dict(name=prow[pid]["name"], salary=fmt_money(sal[pid]), war=round(w, 1))
                                       for pid, w in sorted(pwar.items(), key=lambda y: y[1])
                                       if sal.get(pid, 0) >= big and w < 1.0][:2]
            if tid in payroll.index:
                prof["payroll"] = fmt_money(payroll[tid])
                prof["payroll_rank"] = _rank(payroll, tid)
                prof["cost_per_win"] = fmt_money(payroll[tid] / max(1, r.w))
            # postseason
            if team_series.get(tid):
                series = team_series[tid]
                last = series[-1]
                rname = round_names.get(rounds_total - last["round"], f"round {last['round']}")
                if champion == tid:
                    res = "won the World Series"
                else:
                    res = f"lost in the {rname}"
                prof["postseason"] = dict(result=res, champion=champion == tid, eliminated_in=None if champion == tid else rname,
                                          series=[self._series_line(x, tid, rounds_total, round_names) for x in series])
            else:
                prof["postseason"] = None
            out[tid] = prof
        self._profiles = out
        return out

    def _series_line(self, x, tid, rounds_total, round_names):
        opp = next(t for t in x["teams"] if t != tid)
        w, l = x["wins"][tid], x["wins"][opp]
        return dict(round=round_names.get(rounds_total - x["round"], f"round {x['round']}"), opp=self.L.team(opp)["full"],
                    result=f"{'won' if w > l else 'lost'} {max(w, l)}-{min(w, l)}")

    def _prev_best_war(self) -> dict:
        """Each player's best main-league WAR season before this one."""
        L = self.L
        best = {}
        for kind in ("bat", "pit"):
            c = L.careers_frame(kind)
            if not len(c) or "war" not in c:
                continue
            c = c[(c.league_id == L.league_id) & (c.year < L.season)]
            for pid, v in c.groupby(["player_id", "year"]).war.sum().groupby(level=0).max().items():
                best[int(pid)] = max(best[int(pid)], float(v)) if int(pid) in best else float(v)
        return best

    # ------------------------------------------------------------------ players
    def player_context(self, pid) -> dict:
        """Where a player ranks in the league this season, and how the season compares to his career."""
        L = self.L
        pid = int(pid)
        cache = self.__dict__.setdefault("_pctx", {})
        if pid in cache:
            return cache[pid]
        ctx = {}
        games = int((self.standings.w + self.standings.l).max() or 162) if len(self.standings) else 162
        b = self.bat[self.bat.team_id.isin(L.team_ids)] if len(self.bat) else self.bat
        p = self.pit[self.pit.team_id.isin(L.team_ids)] if len(self.pit) else self.pit
        ranks = []
        # a pitcher who bats (NL parks, no DH) isn't ranked against hitters
        pitches = len(p) and pid in set(p.player_id) and float(p[p.player_id == pid].outs.sum()) > 0
        swings = len(b) and pid in set(b.player_id) and float(b[b.player_id == pid].pa.sum()) >= 50
        if len(b) and pid in set(b.player_id) and (swings or not pitches):
            qb = b[b.pa >= 3.1 * games]
            me = b[b.player_id == pid].iloc[0]
            for col, label, df, asc in (("war", "WAR among position players", b, False), ("ops", "OPS", qb, False),
                                        ("hr", "home runs", b, False), ("avg", "batting average", qb, False),
                                        ("sb", "stolen bases", b, False), ("rbi", "RBI", b, False)):
                if pid in set(df.player_id) and col in df:
                    v = df[df.player_id == pid][col].iloc[0]
                    if not (v == v) or float(v) <= 0:  # nothing yet (everyone tied at zero ranks "first")
                        continue
                    rk = int(df[col].rank(ascending=asc, method="min")[df.player_id == pid].iloc[0])
                    if rk <= 10:
                        ranks.append(dict(stat=label, rank=rk))
            ctx["kind"] = "bat"
        if len(p) and pid in set(p.player_id):
            qp = p[p.outs >= 3 * games]
            for col, label, df, asc in (("war", "WAR among pitchers", p, False), ("era", "ERA", qp, True),
                                        ("k", "strikeouts", p, False), ("s", "saves", p, False), ("w", "wins", p, False),
                                        ("whip", "WHIP", qp, True)):
                if pid in set(df.player_id) and col in df:
                    v = df[df.player_id == pid][col].iloc[0]
                    if not (v == v) or (not asc and float(v) <= 0):
                        continue
                    rk = int(df[col].rank(ascending=asc, method="min")[df.player_id == pid].iloc[0])
                    if rk <= 10:
                        ranks.append(dict(stat=label, rank=rk))
            ctx.setdefault("kind", "pit")
        ctx["league_ranks"] = sorted(ranks, key=lambda x: x["rank"])[:4]
        # season vs. career
        by_year = defaultdict(float)
        for kind in ("bat", "pit"):
            c = L.careers_all(kind).get(pid)
            if c is not None and "war" in c:
                for y, w in c[c.league_id == L.league_id].groupby("year").war.sum().items():
                    by_year[int(y)] += float(w or 0)
        this = by_year.get(L.season)
        prev = {y: w for y, w in by_year.items() if y < L.season}
        if this is not None and prev:
            best_y = max(prev, key=prev.get)
            ctx["career_high"] = this > prev[best_y]
            ctx["prev_best"] = dict(year=best_y, war=round(prev[best_y], 1))
            ctx["last_year_war"] = round(prev.get(L.season - 1), 1) if (L.season - 1) in prev else None
            ctx["career_avg_war"] = round(sum(prev.values()) / len(prev), 1)
        ctx["this_war"] = round(this, 1) if this is not None else None
        if this is not None and games < 150:  # in season: compare the full-season pace, not a partial total, with past years
            ctx["pace_war"] = round(this * 162 / max(games, 1), 1)
        if hasattr(self, "player_x"):
            ctx["x"] = self.player_x(pid)
        ctx["mlb_seasons"] = len(by_year)
        recent = [by_year[y] for y in sorted(by_year)[-3:]]
        ctx["recent_avg_war"] = round(sum(recent) / len(recent), 1) if recent else None
        cache[pid] = ctx
        return ctx

    # ------------------------------------------------------------------ contracts and trades
    def _market(self) -> dict:
        try:
            from .market import price
            return price(self.L)
        except Exception:
            return dict(now=self.per_war(), last=None, growth=0.03, history={}, partial=False)

    def _war_path(self, base: float, age: float, years: int, skip: int = 0) -> list:
        """Projected WAR for each season of a deal, from recent production and a simple aging curve.
        `skip` seasons pass (and age him) before the deal starts."""
        def step(w, a):
            return w * (0.93 if a >= 31 else 1.0) - (0.3 if a >= 33 else 0) + (0.15 if a <= 26 else 0)
        # the recent average is centered on last season, so age it one year before the first season projected
        w, out = step(max(0.0, base), age - 1), []
        for k in range(skip + int(years)):
            a = age + k
            if k >= skip:
                out.append(max(0.0, w))
            w = step(w, a)
        return out

    def _team_payroll(self, tid) -> float:
        c = self.L.contracts()
        if not len(c) or tid is None:
            return 0.0
        return float(c[(c.org == tid) & (c.is_major == 1)].salary.sum())

    def _deal_pool(self) -> list:
        """Recent multi-year deals around the league (reported or from the dump), for comparisons."""
        if hasattr(self, "_deals"):
            return self._deals
        L, out = self.L, []
        ev = L.events("transactions", days=500, kinds=["signing", "extension"])
        for e in ev.itertuples():
            m = re.search(r"(\d+)-year contract(?: extension)? worth a total of \$([\d,]+)", e.text)
            if not m:
                continue
            y, tot = int(m.group(1)), float(m.group(2).replace(",", ""))
            pids = L.find_players_in(e.text, 1)
            if not pids or tot < 3_000_000:
                continue
            tids = [int(t) for t in str(e.team_ids).split(",") if t.strip().isdigit()]
            out.append(dict(pid=pids[0], name=L.pname(pids[0]), pos=L.ppos(pids[0]), years=y, total=tot, aav=tot / y,
                            team=L.team(tids[0])["full"] if tids else "", kind=e.kind, date=e.date))
        self._deals = out
        return out

    def _comps(self, pid, aav, n=2, years=1) -> list:
        pitcher = (self.L.ppos(pid) or "") in ("SP", "RP", "CL", "P")
        pool = [d for d in self._deal_pool() if d["pid"] != pid and ((d["pos"] or "") in ("SP", "RP", "CL", "P")) == pitcher
                and 0.6 <= d["aav"] / max(aav, 1) <= 1.65 and (years == 1) == (d["years"] == 1)]
        pool.sort(key=lambda d: abs(d["aav"] - aav))
        out = []
        for d in pool[:n]:
            ctx = self.player_context(d["pid"])
            out.append(dict(name=d["name"], team=d["team"], years=d["years"], aav=fmt_money(d["aav"]), total=fmt_money(d["total"]),
                            kind=d["kind"], recent_war=ctx.get("recent_avg_war"), age=(self.L.player(d["pid"]) or {}).get("age")))
        return out

    def _war_by_year(self, pid) -> dict:
        by = {}
        for kind in ("bat", "pit"):
            c = self.L.careers_all(kind).get(pid)
            if c is not None and "war" in c:
                for y, w in c[c.league_id == self.L.league_id].groupby("year").war.sum().items():
                    by[int(y)] = by.get(int(y), 0.0) + float(w or 0)
        return by

    def _cutoff(self, as_of):
        """For a deal signed before this season's games began (or in an earlier year), the first season it
        shouldn't know about. None means use everything."""
        if not as_of:
            return None
        d = pd.to_datetime(as_of, errors="coerce")
        if pd.isna(d):
            return None
        g = self.L.scored_games(regular_only=True)
        first = g[g.when.dt.year == d.year].when.min() if len(g) else None
        if d.year < self.L.season or first is None or pd.isna(first) or d < first:
            return int(d.year)
        return None

    def contract_value(self, aav: float, years: int, pid, kind: str = "signing", tid=None, as_of=None) -> dict:
        """Is a deal a bargain? Projected WAR, priced season by season at this league's going rate for a win
        (rising with the trend), against the money. Plus the context a front office would weigh."""
        L = self.L
        ctx = self.player_context(pid) if pid else {}
        age = float((L.player(pid) or {}).get("age") or 30) if pid else 30
        base = ctx.get("recent_avg_war")
        cut = self._cutoff(as_of) if pid else None
        if cut is not None:  # judge the deal as it looked when it was signed
            by = {y: w for y, w in self._war_by_year(pid).items() if y < cut}
            recent = [by[y] for y in sorted(by)[-3:]]
            base = round(sum(recent) / len(recent), 1) if recent else None
            age -= max(0, int(L.season) - cut + (1 if pd.to_datetime(as_of).month <= 6 else 0) - 1)
        if base is None:
            return {}
        mk = self._market()
        P, g = float(mk.get("now") or self.per_war()), float(mk.get("growth") or 0.03)
        # an extension starts when the current deal ends
        skip = 0
        if kind == "extension" and pid:
            ext = L.extensions().get(int(pid)) if hasattr(L, "extensions") else None
            if ext and ext.get("starts"):
                skip = max(0, int(ext["starts"]) - int(L.season))
            else:
                c = L.contracts()
                row = c[c.player_id == pid] if len(c) else c
                skip = int(row.years_left.iloc[0]) if len(row) else 1
        path = self._war_path(base, age, years, skip)
        prices = [P * (1 + g) ** (skip + k) for k in range(int(years))]
        worth = sum(w * p for w, p in zip(path, prices))
        cost = aav * years
        ratio = worth / cost if cost else 0
        verdict = "bargain" if ratio >= 1.25 else "fair" if ratio >= 0.85 else "pricey" if ratio >= 0.6 else "overpay"
        breakeven = cost / sum(prices) if sum(prices) else 0
        out = dict(expected_war=round(sum(path), 1), expected_value=fmt_money(worth), verdict=verdict,
                   price_per_war=fmt_money(P), age_at_end=int(age + skip + years - 1), age_at_start=int(age + skip),
                   recent_avg_war=base, breakeven_war=round(breakeven, 1), growth_pct=round(g * 100, 1),
                   surplus=fmt_money(worth - cost), surplus_raw=worth - cost, starts_in=skip,
                   war_by_year=[round(w, 1) for w in path], ratio=round(ratio, 2))
        # the market, this year and last
        hist = mk.get("history") or {}
        done = sorted(y for y in hist if not hist[y].get("partial"))
        if done:
            out["market_last"] = dict(year=done[-1], price=fmt_money(hist[done[-1]]["per_war"]))
            if len(done) >= 2:
                out["market_before"] = dict(year=done[-2], price=fmt_money(hist[done[-2]]["per_war"]))
        out["market_partial"] = bool(mk.get("partial"))
        # years of team control the deal covers (extensions)
        if kind == "extension" and pid:
            svc = float(L.service_time().get(pid, 0) or 0)
            at_start = int(svc) + skip
            pre = max(0, min(int(years), 3 - at_start))
            arb = max(0, min(int(years) - pre, 6 - max(at_start, 3)))
            out["control"] = dict(service=round(svc, 1), pre_arb=pre, arb=arb, fa=int(years) - pre - arb,
                                  fa_after=max(0, 6 - int(svc)))
        # share of payroll
        pay = self._team_payroll(tid)
        if pay > 0:
            out["payroll_share"] = round(100 * aav / pay, 1)
            out["payroll"] = fmt_money(pay)
        out["comps"] = self._comps(pid, aav, years=int(years)) if pid else []
        if kind == "signing" and pid:
            out["fa"] = self._fa_view(pid, aav, int(years), base, age, P, tid, cut)
        out["as_of_season"] = cut - 1 if cut else None
        return out

    def _role_group(self, pid) -> str:
        pos = self.L.ppos(pid) or ""
        if pos in ("SP", "RP", "CL", "P"):
            if pos == "P":
                ps = self.pit[self.pit.player_id == pid] if len(self.pit) else self.pit
                return "SP" if len(ps) and ps.gs.sum() >= ps.g.sum() * 0.5 else "RP"
            return "RP" if pos == "CL" else pos
        return pos

    def _fa_pool(self) -> list:
        """Unsigned free agents with recent big-league production, best first."""
        if hasattr(self, "_fa_pool_cache"):
            return self._fa_pool_cache
        L = self.L
        ids = set(L.free_agent_ids())
        pl = L.players
        if not ids and "free_agent" in pl:
            ids = set(pl[(pd.to_numeric(pl.free_agent, errors="coerce") == 1) & (pd.to_numeric(pl.get("retired", 0), errors="coerce").fillna(0) == 0)].player_id)
        war = {}
        for y in (L.season, L.season - 1):
            for kind in ("bat", "pit"):
                s = L.season_stats(kind, y)
                if len(s) and "war" in s:
                    for pid_, w in s.groupby("player_id").war.sum().items():
                        if pid_ in ids:
                            war[int(pid_)] = war.get(int(pid_), 0) + float(w)
        pool = [dict(pid=p_, name=L.pname(p_), war=round(w, 1), age=(L.player(p_) or {}).get("age")) for p_, w in war.items() if w >= 0.8]
        pool.sort(key=lambda d: -d["war"])
        self._fa_pool_cache = pool
        return pool

    def _fa_view(self, pid, aav, years, base, age, P, tid, cut=None) -> dict:
        """How a free-agent deal compares with what we'd have projected, where he came from and who's left."""
        L = self.L
        # our projection, the same model the free-agent board uses
        pw = self._war_path(base, age, 1)[0]
        py = 6 if age <= 27 else 5 if age <= 29 else 4 if age <= 31 else 3 if age <= 33 else 2 if age <= 35 else 1
        if pw < 1.5:
            py = min(py, 2)
        if pw < 0.5:
            py = 1
        c = L.contracts()
        floor = float(c[c.is_major == 1].salary[c.salary > 0].min()) if len(c) else 760_000
        paav = max(floor, pw * P * (0.9 if py >= 4 else 1.0))
        paav = round(paav / 250_000) * 250_000
        out = dict(proj_years=py, proj_aav=fmt_money(paav), proj_total=fmt_money(paav * py), proj_war=round(pw, 1),
                   vs_proj=round((aav * years) / max(paav * py, 1), 2), aav_vs=round(aav / max(paav, 1), 2))
        last = None
        rows = [c for c in (L.player_career(pid, "bat"), L.player_career(pid, "pit")) if len(c)]
        if rows:
            r = pd.concat(rows)
            r = r[(r.league_id == L.league_id) & (r.year < (cut or L.season + 1))]
            if cut is None and len(r):
                r = r[r.team_id.map(L.org_of) != tid] if (r.team_id.map(L.org_of) != tid).any() and r.year.max() == L.season else r
            last = int(r.sort_values("year").team_id.iloc[-1]) if len(r) else None
        if last and L.org_of(last) != tid:
            out["last_team"] = L.team(L.org_of(last) or last)["full"]
        elif last:
            out["reunion"] = True
        grp = self._role_group(pid)
        alts = [d for d in self._fa_pool() if d["pid"] != pid and self._role_group(d["pid"]) == grp][:2]
        out["alternatives"] = alts
        out["role"] = grp
        out["one_year"] = years == 1
        return out

    def player_surplus(self, pid) -> dict:
        """What a player is worth to a new team: projected WAR over his remaining control, priced at this league's
        rate for a win, minus what he's owed (estimated arbitration raises included). Prospects use their FV."""
        L = self.L
        p = L.player(pid) or {}
        age = float(p.get("age") or 28)
        mk = self._market()
        P, g = float(mk.get("now") or self.per_war()), float(mk.get("growth") or 0.03)
        ctx = self.player_context(pid)
        c = L.contracts()
        row = c[c.player_id == pid] if len(c) else c
        svc = float(L.service_time().get(pid, 0) or 0)
        mlb = ctx.get("mlb_seasons", 0) and ctx.get("recent_avg_war") is not None
        if not mlb or (age <= 24 and (ctx.get("recent_avg_war") or 0) < 0.5 and svc < 1):
            try:
                from .fv import fv as fv_grade
                team = L.team(p.get("team_id")) or {}
                r = fv_grade(p.get("oa"), p.get("pot"), age, p.get("pos") or "", team.get("level"), L.season)
            except Exception:
                r = None
            if r:
                return dict(kind="prospect", fv=r["fv"], eta=r["eta"], role=r["role"], risk=r["risk"],
                            value=fmt_money(r["value"] * P), value_raw=r["value"] * P)
            return {}
        frac_left = 1.0
        try:
            from .market import _season_fraction
            frac_left = 1 - _season_fraction(L)
        except Exception:
            pass
        yl = int(row.years_left.iloc[0]) if len(row) else 1
        control = max(yl, 6 - int(svc)) if svc < 6 else yl
        path = self._war_path(ctx.get("recent_avg_war") or 0, age, control)
        worth = owed = 0.0
        salary = float(row.salary.iloc[0]) if len(row) else 0.0
        for k, w in enumerate(path):
            share = frac_left if k == 0 else 1.0
            price = P * (1 + g) ** k
            worth += w * price * share
            if k < yl and len(row):
                pay = salary if k == 0 else float(row.iloc[0].get(f"salary{int(row.current_year.iloc[0]) + k}", salary) or salary)
            else:  # beyond the contract but still under control: arbitration, roughly 40/60/80% of market value
                yr = int(svc) + k
                pay = w * price * (0.4 if yr <= 3 else 0.6 if yr == 4 else 0.8) if yr >= 3 else 760_000
            owed += pay * share
        return dict(kind="mlb", control=control, value=fmt_money(worth), owed=fmt_money(owed),
                    surplus=fmt_money(worth - owed), surplus_raw=worth - owed, war=round(sum(path) - (path[0] * (1 - frac_left) if path else 0), 1))


class Enrich:
    def _pid_named(self, name, among=None):
        if not name:
            return None
        if among:
            for pid in among:
                if self.L.pname(pid) == name:
                    return int(pid)
        if not hasattr(self, "_name_pid"):
            pl = self.L.players
            self._name_pid = dict(zip(pl.name, pl.player_id)) if "name" in pl else {}
        pid = self._name_pid.get(name)
        return int(pid) if pid is not None else None

    def enrich(self, stories):
        """Attach analysis to the stories that can use it (the writers turn it into commentary)."""
        import re
        L = self.L
        prof = self.team_profiles()
        abbr_tid = {L.team(t)["abbr"]: t for t in L.team_ids}
        needs = self._team_needs() if hasattr(self, "_team_needs") else {}
        for s in stories:
            f = s.facts
            k = s.kind
            try:
                if k in ("fa_board", "trade_board"):
                    for e in f.get("entries", []):
                        pid = self._pid_named(e.get("player") or e.get("name") or e.get("key"), s.players)
                        if pid:
                            e["x"] = self.player_x(pid)
                elif k == "leaders":
                    checks = []
                    for lg, cats in f.get("groups", {}).items():
                        for cat, top in cats.items():
                            if cat not in ("Batting average", "AVG", "OPS", "ERA", "Home runs") or not top:
                                continue
                            pid = self._pid_named(top[0].get("name"), None)
                            x = self.player_x(pid) if pid else {}
                            b, pp = x.get("bat") or {}, x.get("pit") or {}
                            nm = top[0]["name"]
                            if b.get("luck") == "lucky":
                                checks.append(f"{nm} leads the {lg} in {cat.lower() if cat != 'OPS' else 'OPS'}, but his {b['xwoba']} xwOBA (vs. a {b['woba']} wOBA) and {b['babip']} BABIP suggest some good fortune.")
                            elif b and cat != "ERA":
                                checks.append(f"{nm}'s {lg} {cat if cat == 'OPS' else cat.lower()} lead looks legitimate: a {b['xba']} xBA and {b['xwoba']} xwOBA back it up.")
                            elif pp.get("luck") == "lucky":
                                checks.append(f"{nm}'s {lg}-leading ERA comes with an asterisk: his xERA is {pp['xera']} and his FIP {pp['fip']}.")
                            elif pp and cat == "ERA":
                                checks.append(f"{nm}'s {lg} ERA {'title' if not self._live() else 'lead'} is no fluke, with a {pp['xera']} xERA and {pp['fip']} FIP.")
                    f["luck_check"] = checks[:4]
                elif k == "power_rankings":
                    for e in f["entries"]:
                        t = abbr_tid.get(e.get("key"))
                        if t in prof:
                            p = dict(prof[t])
                            p["top_contributors"] = [dict(name=c["name"], pos=c["pos"], war=c["war"], share=c["share"])
                                                     for c in p["top_contributors"][:3]]
                            p["x"] = self.team_x(t)
                            e["profile"] = p
                elif k in ("outlook", "notebook", "preview") and s.teams and s.teams[0] in prof:
                    f["profile"] = dict(prof[s.teams[0]], x=self.team_x(s.teams[0]))
                    if k in ("outlook", "notebook") and needs.get(s.teams[0]):
                        f["targets"] = self.targets_for(s.teams[0], needs[s.teams[0]][:3])
                    if k == "preview" and len(s.teams) > 1 and s.teams[1] in prof:
                        f["opp_profile"] = prof[s.teams[1]]
                elif k in ("spotlight", "feat", "injury", "rumor", "honors") and s.players:
                    pid = s.players[0]
                    f["context"] = self.player_context(pid)
                    tid = s.teams[0] if s.teams else None
                    if tid in prof and f["context"].get("this_war") is not None and prof[tid]["team_war"] > 0:
                        f["context"]["share_of_team_war"] = round(100 * f["context"]["this_war"] / prof[tid]["team_war"])
                    if k == "rumor":
                        for sx in f.get("suitors", []):
                            t = self._tid(sx["team"])
                            if t in prof:
                                pp = prof[t]
                                sx["profile"] = dict(rs_rank=pp.get("rs_rank"), era_rank=pp.get("era_rank"),
                                                     rotation_rank=pp.get("rotation_rank"), bullpen_rank=pp.get("bullpen_rank"),
                                                     payroll_rank=pp.get("payroll_rank"), postseason=pp.get("postseason"))
                elif k == "award" and not f.get("positional_award") and s.players:
                    f["context"] = self.player_context(s.players[0])
                    prior = []
                    H = self._history() if hasattr(self, "_history") else None
                    if H is not None and len(H["awards"]):
                        aw = H["awards"]
                        m = re.search(r"(AL|NL) (.+?) Award", f["award"])
                        if m:
                            name = (f["results"][0].get("player") or {}).get("name")
                            hist = aw[(aw.name == name) & (aw.award == m.group(2)) & (aw.year < L.season)]
                            prior = sorted(int(y) for y in hist.year)
                    f["prior_wins"] = prior
                elif k == "trade":
                    for p, pid in zip(f.get("players", []), s.players):
                        p["context"] = self.player_context(pid)
                        c = L.contracts()
                        row = c[c.player_id == pid] if len(c) else c
                        if len(row):
                            p["contract"] = dict(salary=fmt_money(row.salary.iloc[0]), years_left=int(row.years_left.iloc[0]),
                                                 total_left=fmt_money(row.total_left.iloc[0]))
                        p["surplus"] = self.player_surplus(pid)
                    for t in f.get("teams", []):
                        tid = self._tid(t["team"])
                        if tid in prof:
                            t["profile"] = dict(rs_rank=prof[tid].get("rs_rank"), era_rank=prof[tid].get("era_rank"),
                                                postseason=prof[tid].get("postseason"), n_teams=prof[tid]["n_teams"])
                elif k == "signing" and s.players:
                    m = re.search(r"(\d+)-year contract(?: extension)? worth a total of \$([\d,]+)", f["transaction"])
                    if m:
                        years, total = int(m.group(1)), float(m.group(2).replace(",", ""))
                        f["value"] = self.contract_value(total / years, years, s.players[0], kind=f.get("kind", "signing"),
                                                         tid=s.teams[0] if s.teams else None, as_of=s.date)
                        f["context"] = self.player_context(s.players[0])
                        tid = s.teams[0] if s.teams else None
                        pos = (L.player(s.players[0]) or {}).get("pos")
                        f["fills_need"] = bool(pos and pos in needs.get(tid, []))
                        if tid in prof:
                            f["team_profile"] = dict(record=prof[tid]["record"], postseason=prof[tid].get("postseason"),
                                                     payroll_rank=prof[tid].get("payroll_rank"))
            except Exception as e:  # analysis is a bonus; never block the story
                f.setdefault("_analysis_error", f"{type(e).__name__}: {e}")
        return stories


class Targets:
    """Who could fill a team's holes: free agents (or pending free agents in season) and trade candidates."""

    def _role(self, pid, pos):
        if pos != "P":
            return pos
        ps = self.pit[self.pit.player_id == pid] if len(self.pit) else self.pit
        return "SP" if len(ps) and ps.gs.sum() >= ps.g.sum() * 0.5 else "RP"

    def _fits(self, need, pid, pos):
        role = self._role(pid, pos)
        if need == "DH":
            return role not in ("SP", "RP", "P", "C")
        if need in ("LF", "RF"):
            return role in ("LF", "RF", "CF")
        return role == need

    def _war_map(self):
        if not hasattr(self, "_wmap"):
            m = {}
            for df in (self.bat, self.pit):
                if len(df) and "war" in df:
                    for pid, w in df.groupby("player_id").war.sum().items():
                        m[pid] = m.get(pid, 0) + float(w)
            self._wmap = m
        return self._wmap

    def targets_for(self, tid, needs, offseason=None) -> list:
        L = self.L
        offseason = self.is_offseason() if offseason is None else offseason
        wm = self._war_map()
        fa = self.fa_projections()
        c = L.contracts()
        status, _ = self._contender_status() if hasattr(self, "_contender_status") else ({}, [])
        prof = self.team_profiles()
        out = []
        used, used_tr = set(), set()
        tb = self.bat[self.bat.team_id == tid] if len(self.bat) else self.bat
        tp = self.pit[self.pit.team_id == tid] if len(self.pit) else self.pit
        for need in needs:
            item = dict(pos=need)
            # who played there
            if need in ("SP", "RP"):
                g = tp[(tp.gs >= tp.g * 0.5) if need == "SP" else (tp.gs < tp.g * 0.5)] if len(tp) else tp
                item["incumbent_war"] = round(float(g.war.sum()), 1) if len(g) else 0.0
                item["group"] = "rotation" if need == "SP" else "bullpen"
            else:
                g = tb[tb.pos == need] if len(tb) else tb
                item["incumbent_war"] = round(float(g.war.sum()), 1) if len(g) else 0.0
                if len(g):
                    top = g.sort_values("pa", ascending=False).iloc[0]
                    item["incumbent"] = dict(name=top["name"], war=round(float(top.war), 1), pa=int(top.pa))
            # free agents (offseason) or pending free agents (in season: rentals)
            fas = []
            if len(fa):
                for _, r in fa.iterrows():
                    if r.player_id in used or int(r.get("org") if pd.notna(r.get("org")) else -1) == tid or not self._fits(need, r.player_id, r.pos):
                        continue
                    if r.proj_war < 1.0:
                        continue
                    x = self.player_x(r.player_id) if hasattr(self, "player_x") else {}
                    xs = x.get("bat") or x.get("pit") or {}
                    fas.append(dict(name=r["name"], pos=self._role(r.player_id, r.pos), age=int(r.age) if pd.notna(r.age) else None,
                                    proj_war=round(float(r.proj_war), 1), aav=fmt_money(r.aav), years=int(r.years),
                                    war=round(wm.get(r.player_id, 0), 1), luck=xs.get("luck")))
                    used.add(r.player_id)
                    if len(fas) >= 2:
                        break
            item["free_agents"] = fas
            # trade candidates: productive players on clubs that aren't contending, with short control
            trades = []
            closed = not offseason and hasattr(self, "trade_window_closed") and self.trade_window_closed()
            if closed and not offseason:
                item["free_agents"] = []  # in season the "free agents" are rentals, which need a trade too
            if len(c) and not closed:
                cc = c[c.org.isin(L.team_ids) & (c.is_major == 1) & (c.org != tid) & (c.no_trade == 0)].copy()
                cc["war"] = cc.player_id.map(wm).fillna(0)
                cc = cc[(cc.war >= 2.0) & (cc.years_left <= 3)]
                cc = cc[cc.org.map(lambda t: status.get(t) == "seller" or (offseason and (prof.get(t, {}).get("wins_rank", 0) or 0) > len(L.team_ids) // 2))]
                for _, r in cc.sort_values("war", ascending=False).iterrows():
                    if r.player_id in used_tr or not self._fits(need, r.player_id, r.pos):
                        continue
                    used_tr.add(r.player_id)
                    x = self.player_x(r.player_id) if hasattr(self, "player_x") else {}
                    xs = x.get("bat") or x.get("pit") or {}
                    trades.append(dict(name=r["name"], team=L.team(r.org)["full"], pos=self._role(r.player_id, r.pos),
                                       age=int(r.age) if pd.notna(r.age) else None, war=round(float(r.war), 1),
                                       years_left=int(r.years_left), salary=fmt_money(r.salary), luck=xs.get("luck")))
                    if len(trades) >= 2:
                        break
            item["trade_targets"] = trades
            if fas or trades:
                out.append(item)
        return out

    def team_x(self, tid) -> dict:
        """Which of a team's regulars out- or under-performed their expected stats."""
        if not hasattr(self, "xstats"):
            return {}
        xb, xp = self.xstats()
        res = dict(lucky=[], unlucky=[])
        if len(xb):
            q = xb[(xb.team_id == tid) & (xb.pa >= 250)]
            for _, r in q.iterrows():
                d = r.woba - r.xwoba
                e = dict(name=r["name"], kind="bat", actual=fmt_rate(r.woba), expected=fmt_rate(r.xwoba), avg=fmt_rate(r.avg),
                         xba=fmt_rate(r.xba), babip=fmt_rate(r.babip), diff=round(float(d), 3))
                if d >= 0.020:
                    res["lucky"].append(e)
                elif d <= -0.020:
                    res["unlucky"].append(e)
            if len(q):
                res["team_woba"] = fmt_rate((q.woba * q.pa).sum() / q.pa.sum())
                res["team_xwoba"] = fmt_rate((q.xwoba * q.pa).sum() / q.pa.sum())
        if len(xp):
            q = xp[(xp.team_id == tid) & (xp.outs >= 150)]
            for _, r in q.iterrows():
                d = r.era - r.xera
                e = dict(name=r["name"], kind="pit", actual=fmt_era(r.era), expected=fmt_era(r.xera), fip=fmt_era(r.fip),
                         babip=fmt_rate(r.babip), diff=round(float(d), 2))
                if d <= -0.60:
                    res["lucky"].append(e)
                elif d >= 0.60:
                    res["unlucky"].append(e)
        res["lucky"].sort(key=lambda e: -abs(e["diff"]) * (100 if e["kind"] == "bat" else 1))
        res["unlucky"].sort(key=lambda e: -abs(e["diff"]) * (100 if e["kind"] == "bat" else 1))
        return res
