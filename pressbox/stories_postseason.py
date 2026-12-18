"""Postseason coverage: the bracket, a preview when each series starts, a story when each one ends, and the
World Series champion.

Series are put together from the playoff games themselves (both clubs, in date order). OOTP's playoff setup
(league_playoffs: round names and best-of lengths; league_playoff_fixtures: who met whom in which round) names and
sizes them when the dump has it; otherwise rounds are counted from the final backwards with MLB's names.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import timedelta
from typing import List

import pandas as pd

from .compat import fmt
from .stats import add_batting_rates, add_pitching_rates, fmt_era, fmt_rate

MLB_ROUNDS = ["Wild Card Series", "Division Series", "League Championship Series", "World Series"]
MLB_BEST_OF = [3, 5, 7, 7]


def _wpa(r):
    v = r.get("wpa") if hasattr(r, "get") else None
    return float(v) if v is not None and pd.notna(v) else 0.0


def _bat_value(r):
    """Runs created (plus RBI and win probability added as tiebreakers): who produced the most in a series."""
    on = float(r.h) + float(r.bb) + float(r.get("hp", 0) or 0)
    opp = float(r.ab) + float(r.bb) + float(r.get("hp", 0) or 0)
    return (on * float(r.tb) / opp if opp else 0.0) + 0.25 * float(r.rbi) + _wpa(r)


def _pit_value(r):
    """Runs saved against a 4.50 ERA, plus strikeouts and win probability added as tiebreakers."""
    return 4.5 * float(r.outs) / 27 - float(r.er) + 0.03 * float(r.k) + _wpa(r)


class PostseasonStories:
    # ------------------------------------------------------------------ the bracket
    def _ps_format(self):
        """(round names, best-of lengths) from OOTP's playoff setup, or MLB's."""
        L = self.L
        names, best = list(MLB_ROUNDS), list(MLB_BEST_OF)
        if L.has("league_playoffs", "max_round"):
            try:
                r = L.q("select * from league_playoffs where league_id=?", (int(L.league_id),))
            except Exception:
                r = pd.DataFrame()
            if len(r):
                r = r.iloc[0]
                n = int(r.get("max_round") or 0)
                nm = [str(r.get(f"round_names{i}") or "").strip("' ") for i in range(n)]
                bo = [int(r.get(f"best_of{i}") or 0) if str(r.get(f"best_of{i}")).strip("' ").isdigit() else 0 for i in range(n)]
                if n and all(nm) and all(bo):
                    names = [x.replace("Wildcard", "Wild Card") for x in nm]
                    best = bo
        return names, best

    def _ps_fixture_rounds(self):
        """{frozenset(team pair): round index} from OOTP's fixtures (this season's bracket)."""
        L = self.L
        if not L.has("league_playoff_fixtures", "round", "team_id0", "team_id1"):
            return {}
        try:
            f = L.q("select team_id0, team_id1, round from league_playoff_fixtures where league_id=?", (int(L.league_id),))
        except Exception:
            return {}
        return {frozenset((int(a), int(b))): int(r) for a, b, r in zip(f.team_id0, f.team_id1, f["round"]) if a and b}

    def ps_bracket(self) -> list:
        """This season's playoff series, in the order they started."""
        if "_ps_bracket" in self.__dict__:
            return self._ps_bracket
        L = self.L
        post = L.postseason_games()
        out = []
        if len(post):
            names, best = self._ps_format()
            fixed = self._ps_fixture_rounds()
            sub_of = L.teams.sub_league_id.to_dict() if "sub_league_id" in L.teams.columns else {}
            subs = L.division_names()["sub"]
            open_s, by_team = {}, defaultdict(list)
            for _, x in post.sort_values(["when", "game_id"]).iterrows():
                h, a = int(x.home_team), int(x.away_team)
                key = frozenset((h, a))
                s = open_s.get(key)
                if s is None or s["done"]:
                    rnd = fixed.get(key)
                    if rnd is None:
                        rnd = max([y["rnd"] for y in by_team[h][-1:] + by_team[a][-1:]] or [-1]) + 1
                    s = dict(key=key, rnd=rnd, teams=[h, a], games=[], wins=defaultdict(int), done=False, winner=None)
                    open_s[key] = s
                    by_team[h].append(s)
                    by_team[a].append(s)
                    out.append(s)
                w = int(x.winner)
                s["wins"][w] += 1
                s["games"].append(dict(game_id=int(x.game_id), when=x.when, home=h, away=a, hr=int(x.home_runs),
                                       ar=int(x.away_runs), winner=w, no=len(s["games"]) + 1))
                need = (best[s["rnd"]] // 2 + 1) if s["rnd"] < len(best) else 4
                if s["wins"][w] >= need:
                    s["done"], s["winner"] = True, w
            if not fixed and out:  # no OOTP bracket: the last round played is the final only if it's one series
                top = max(s["rnd"] for s in out)
                shift = (len(names) - 1 - top) if sum(s["rnd"] == top for s in out) == 1 else 0
                for s in out:
                    s["rnd"] += max(shift, 0)
            for s in out:
                i = min(s["rnd"], len(names) - 1)
                s["round"] = names[i]
                s["best_of"] = best[i] if i < len(best) else 7
                s["final"] = i == len(names) - 1
                lg = {sub_of.get(t) for t in s["teams"]}
                lgname = subs.get(next(iter(lg))) if len(lg) == 1 and not s["final"] else None
                s["league"] = lgname
                ab = "".join(w[0] for w in lgname.split()) if lgname else ""
                s["full_round"] = ((f"{lgname} {s['round'][len('League '):]}" if s["round"].startswith("League ") else f"{lgname} {s['round']}")
                                   if lgname else s["round"])
                code = {"Division Series": "DS", "League Championship Series": "CS", "Championship Series": "CS"}.get(s["round"])
                s["short"] = f"{ab}{code}" if lgname and code else f"{ab} {s['round']}" if lgname else s["round"]
                s["loser"] = next((t for t in s["teams"] if t != s["winner"]), None) if s["done"] else None
                s["start"], s["end"] = s["games"][0]["when"].date(), s["games"][-1]["when"].date()
                s["id"] = f"{L.season}-{s['short'].lower().replace(' ', '-')}-{min(s['teams'])}-{max(s['teams'])}"
        self._ps_bracket = out
        return out

    def ps_champion(self):
        f = [s for s in self.ps_bracket() if s["final"] and s["done"]]
        return f[-1]["winner"] if f else None

    def ps_game(self, game_id):
        """A playoff game's place in its series: round, game number, the series score after it, what it decided."""
        for s in self.ps_bracket():
            for g in s["games"]:
                if g["game_id"] == int(game_id):
                    w = g["winner"]
                    l_ = g["home"] if w == g["away"] else g["away"]
                    upto = s["games"][:g["no"]]
                    ww = sum(1 for y in upto if y["winner"] == w)
                    lw = g["no"] - ww
                    need = s["best_of"] // 2 + 1
                    return dict(round=s["full_round"], short=s["short"], final=s["final"], game_no=g["no"], best_of=s["best_of"],
                                wins=ww, losses=lw, clinched=ww == need, eliminated=self.L.team(l_)["full"] if ww == need else None,
                                elimination_game=lw == need - 1 and ww < need, decisive=ww == lw + 1 == need,
                                series_id=s["id"], next_round=self._next_round(s) if ww == need else None)
        return None

    def _next_round(self, s):
        names, _ = self._ps_format()
        if s["final"]:
            return None
        i = min(s["rnd"] + 1, len(names) - 1)
        nxt = names[i]
        lg = s.get("league")
        if not lg or i == len(names) - 1:
            return nxt
        return f"{lg} {nxt[len('League '):]}" if nxt.startswith("League ") else f"{lg} {nxt}"

    # ------------------------------------------------------------------ series numbers
    def _series_lines(self, s):
        """Each player's batting and pitching in the series, from the game logs."""
        L = self.L
        ids = [g["game_id"] for g in s["games"]]
        out = {}
        for kind in ("bat", "pit"):
            lg = L.game_logs(kind)
            lg = lg[lg.game_id.isin(ids) & (lg.when.dt.year == L.season)] if len(lg) else lg
            if not len(lg):
                out[kind] = lg
                continue
            num = [c for c in lg.select_dtypes("number").columns if c not in ("player_id", "team_id", "game_id", "split_id", "year",
                                                                            "league_id", "level_id", "position", "stint")]
            agg = lg.groupby(["player_id", "team_id"])[num].sum().reset_index()
            agg = add_batting_rates(agg) if kind == "bat" else add_pitching_rates(agg)
            agg["name"] = agg.player_id.map(L.pname)
            out[kind] = agg
        return out

    def _standouts(self, s, tid, n=2):
        """The team's best hitters and pitcher in the series."""
        x = self._series_lines(s) if "_lines" not in s else s["_lines"]
        s["_lines"] = x
        b, p = x.get("bat", pd.DataFrame()), x.get("pit", pd.DataFrame())
        hit, arm = [], []
        if len(b):
            q = b[(b.team_id == tid) & (b.pa >= max(4, len(s["games"]) * 2))].copy()
            if len(q):
                q["score"] = [_bat_value(r) for _, r in q.iterrows()]
                for _, r in q.sort_values("score", ascending=False).head(n).iterrows():
                    bits = [f"{int(r.h)}-for-{int(r.ab)}"] + [f"{int(r[c])} {lab}" for c, lab in (("hr", "HR"), ("rbi", "RBI"), ("d", "2B"), ("bb", "BB"))
                                                              if c in r and int(r[c] or 0) > 0]
                    hit.append(dict(name=r["name"], pid=int(r.player_id), line=", ".join(bits), slash=f"{fmt_rate(r.avg)}/{fmt_rate(r.obp)}/{fmt_rate(r.slg)}",
                                    wpa=round(float(r.wpa), 2) if "wpa" in r and pd.notna(r.wpa) else None))
        if len(p):
            q = p[(p.team_id == tid) & (p.outs >= 9)].copy()
            if len(q):
                q["score"] = [_pit_value(r) for _, r in q.iterrows()]
                for _, r in q.sort_values("score", ascending=False).head(1).iterrows():
                    arm.append(dict(name=r["name"], pid=int(r.player_id), ip=r.ipd, era=fmt_era(r.era), k=int(r.k),
                                    w=int(r.get("w", 0) or 0), sv=int(r.get("s", 0) or 0),
                                    wpa=round(float(r.wpa), 2) if "wpa" in r and pd.notna(r.wpa) else None))
        return hit, arm

    def _series_mvp(self, s, tid):
        """The champion's best World Series performer: win probability added if the logs have it, else production."""
        x = s.get("_lines") or self._series_lines(s)
        s["_lines"] = x
        cands = []
        for kind, df in x.items():
            if not len(df):
                continue
            d = df[df.team_id == tid]
            for _, r in d.iterrows():
                if kind == "bat" and r.pa >= 8:
                    cands.append((_bat_value(r), kind, r))
                elif kind == "pit" and r.outs >= 12:
                    cands.append((_pit_value(r), kind, r))
        if not cands:
            return None
        v, kind, r = max(cands, key=lambda c: c[0])
        if kind == "bat":
            line = f"{int(r.h)}-for-{int(r.ab)}, {int(r.hr)} HR, {int(r.rbi)} RBI, a {fmt_rate(r.avg)}/{fmt_rate(r.obp)}/{fmt_rate(r.slg)} line"
        else:
            line = f"{r.ipd} IP, {fmt_era(r.era)} ERA, {int(r.k)} K" + (f", {int(r.w)} wins" if int(r.get('w', 0) or 0) > 1 else "")
        return dict(name=r["name"], pid=int(r.player_id), line=line, kind=kind)

    def _h2h(self, a, b):
        g = self.L.scored_games(regular_only=True)
        g = g[(g.when.dt.year == self.L.season) & (((g.home_team == a) & (g.away_team == b)) | ((g.home_team == b) & (g.away_team == a)))]
        if not len(g):
            return None
        aw = int((g.winner == a).sum())
        return f"{aw}-{len(g) - aw}"

    def _ps_team(self, tid):
        L = self.L
        prof = self.team_profiles().get(tid, {}) if hasattr(self, "team_profiles") else {}
        st = self.standing_blurb(tid)
        hitters = [self.bat_line(r) for _, r in self.regular_bats(tid).sort_values("war" if "war" in self.bat else "ops", ascending=False).head(2).iterrows()] \
            if hasattr(self, "regular_bats") else []
        tp = self.pit[(self.pit.team_id == tid) & (self.pit.gs >= 10)] if len(self.pit) else self.pit
        starters = [self.pit_line(r) for _, r in tp.sort_values("era").head(2).iterrows()] if len(tp) else []
        return dict(team=L.team(tid)["full"], record=st.get("record") or prof.get("record"), standing=st,
                    rs=prof.get("rs"), ra=prof.get("ra"), rd=prof.get("rd"), ops_rank=prof.get("ops_rank"), era_rank=prof.get("era_rank"),
                    rotation_era=prof.get("rotation_era"), bullpen_era=prof.get("bullpen_era"), n_teams=prof.get("n_teams"),
                    hitters=hitters, starters=starters)

    # ------------------------------------------------------------------ stories
    def postseason_coverage(self) -> List:
        L = self.L
        br = self.ps_bracket()
        if not br:
            return []
        out = []
        writer = self.staff.national.get("columnist") or self.staff.national["insider"]
        mine = lambda s: self.my in s["teams"]  # noqa: E731
        prev = defaultdict(list)  # each team's finished series so far
        for s in br:
            a, b = s["teams"]  # home team in Game 1 first: the higher seed
            names = (L.team(a)["full"], L.team(b)["full"])
            path = {t: [dict(round=x["full_round"], opp=L.team(x["loser"])["full"], result=f"{x['wins'][t]}-{x['wins'][x['loser']]}")
                        for x in prev[t]] for t in (a, b)}
            # preview, the day the series starts
            facts = dict(round=s["full_round"], short=s["short"], best_of=s["best_of"], final=s["final"], season=L.season,
                         start=fmt(pd.Timestamp(s["start"]), "%A, %B %-d"), home=self._ps_team(a), away=self._ps_team(b),
                         h2h=self._h2h(a, b), path={names[0]: path[a], names[1]: path[b]})
            out.append(self.Story(id=f"ps-preview-{s['id']}", kind="ps_preview", section="Postseason",
                                  priority=7.5 + (2 if mine(s) else 0) + (1.5 if s["final"] else 0) - min((self.today - s["start"]).days / 4, 5),
                                  date=s["start"].isoformat(), author=self.staff.beat.get(self.my) if mine(s) else writer,
                                  facts=facts, teams=[a, b]))
            if s["done"]:
                w, l_ = s["winner"], s["loser"]
                wh, wa = self._standouts(s, w)
                lh, la = self._standouts(s, l_, 1)
                games = [dict(no=g["no"], winner=L.team(g["winner"])["full"],
                              score=f"{max(g['hr'], g['ar'])}-{min(g['hr'], g['ar'])}",
                              at=L.team(g["home"])["full"], date=fmt(g["when"], "%B %-d"), game_id=g["game_id"]) for g in s["games"]]
                nxt = next((x for x in br if x is not s and w in x["teams"] and x["start"] >= s["end"]), None)
                facts = dict(round=s["full_round"], short=s["short"], final=s["final"], season=L.season, best_of=s["best_of"],
                             winner=L.team(w)["full"], loser=L.team(l_)["full"], result=f"{s['wins'][w]}-{s['wins'][l_]}",
                             sweep=s["wins"][l_] == 0, went_distance=len(s["games"]) == s["best_of"], games=games,
                             clinch=dict(date=fmt(s["games"][-1]["when"], "%B %-d"), game_id=s["games"][-1]["game_id"], no=len(s["games"])),
                             came_back=self._came_back(s, w), winner_stars=wh, winner_arm=wa, loser_stars=lh, loser_arm=la,
                             next_round=self._next_round(s), next_opp=L.team(next(t for t in nxt["teams"] if t != w))["full"] if nxt else None,
                             path=path[w])
                if s["final"]:
                    facts["mvp"] = self._series_mvp(s, w)
                    facts["titles"] = self._titles_before(L.team(w)["full"])
                    facts["record"] = self.standing_blurb(w).get("record")
                kind = "world_series" if s["final"] else "series_result"
                out.append(self.Story(id=f"ps-result-{s['id']}", kind=kind, section="Postseason",
                                      priority=(11 if s["final"] else 8) + (2 if mine(s) else 0) - min((self.today - s["end"]).days / 5, 6),
                                      date=s["end"].isoformat(), author=self.staff.beat.get(self.my) if mine(s) else writer,
                                      facts=facts, teams=[w, l_]))
                prev[w].append(s)
        return out

    def _came_back(self, s, w):
        """Down in the series at some point (and by how much) before winning it."""
        ww = lw = worst = 0
        for g in s["games"]:
            if g["winner"] == w:
                ww += 1
            else:
                lw += 1
            worst = max(worst, lw - ww)
        return worst if worst >= 2 else None

    def _titles_before(self, team):
        """{'count': titles before this one, 'last': year} from the league's history (player pages' 'won the World
        Series' lines), when the save has it."""
        try:
            H = self._history()
            titles = H.get("titles") or {}
        except Exception:
            return None
        yrs = sorted(y for y, t in titles.items() if t == team and y < self.L.season)
        if not titles:
            return None
        return dict(count=len(yrs), last=yrs[-1] if yrs else None, known_since=min(titles))
