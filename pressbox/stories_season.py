"""Draft and preseason coverage.

Draft (from OOTP's draft log, scouting ratings and positional strength report):
  draft            first-round tracker: every first-round pick with value and fit analysis (list)
  draft_top_pick   the No. 1 pick
  draft_grades     every team's draft graded (list)
  draft_class      each team's draft class in depth (favorite team first)
  draft_steals     best late-round finds on current major league rosters (list)

Preseason (from OOTP's preseason prediction report, last season's numbers and the positional strength report):
  predictions          the projections, division by division, risers and fallers, award picks
  season_preview       a preview for every team
  preseason_rankings   preseason power rankings (list)
  projection_check     in season and after: who's beating or missing their projection (list)
"""
from __future__ import annotations

import re
from datetime import date, timedelta
from typing import List

import numpy as np
import pandas as pd

from .stats import fmt_era, fmt_money, fmt_rate

POS_GROUP = {"C": "Catchers", "1B": "First Basemen", "2B": "Second Basemen", "3B": "Third Basemen", "SS": "Shortstops",
             "LF": "Left Fielders", "CF": "Center Fielders", "RF": "Right Fielders", "SP": "Starting Pitchers",
             "P": "Starting Pitchers", "RP": "Relievers", "CL": "Closers", "MR": "Relievers"}
GROUP_POS = {"Catchers": "C", "First Basemen": "1B", "Second Basemen": "2B", "Third Basemen": "3B", "Shortstops": "SS",
             "Left Fielders": "LF", "Center Fielders": "CF", "Right Fielders": "RF", "Starting Pitchers": "SP",
             "Relievers": "RP", "Closers": "CL"}


def pot_tier(pot):
    if pot is None or pd.isna(pot):
        return None
    pot = float(pot)
    if pot >= 75:
        return "superstar"
    if pot >= 65:
        return "star"
    if pot >= 57:
        return "allstar"
    if pot >= 48:
        return "regular"
    if pot >= 42:
        return "role"
    return "longshot"


class SeasonStories:
    # ------------------------------------------------------------------ data
    def _tbl(self, name):
        L = self.L
        if name not in L.tables:
            return pd.DataFrame()
        cache = self.__dict__.setdefault("_tbls", {})
        if name not in cache:
            cache[name] = L.q(f'select * from "{name}"')
        return cache[name]

    def _ratings(self):
        if not hasattr(self, "_rt"):
            pl = self.L.players
            self._rt = {int(p): (o, q) for p, o, q in zip(pl.player_id, pd.to_numeric(pl.get("oa"), errors="coerce"),
                                                          pd.to_numeric(pl.get("pot"), errors="coerce"))}
        return self._rt

    def _strength(self):
        ps = self._tbl("positional_strength")
        return {(int(r.team_id), r.position): r for r in ps.itertuples()} if len(ps) else {}

    def _draft_date(self, year, picks):
        """Draft day isn't in the reports. Use mid-July (OOTP's usual draft), or the first draftee signing if earlier."""
        real = self.L.draft_date()
        if real and real.year == year:
            return min(self.today, real)
        d = date(year, 7, 20)
        tx = self.L.events("transactions")
        if len(tx):
            hit = tx[(tx.when.dt.year == year) & tx.text.str.contains("Signed", na=False)]
            names = set(picks.name.astype(str))
            hit = hit[hit.text.map(lambda t: any(n in t for n in names if len(n) > 5))] if len(hit) else hit
            if len(hit):
                d = min(d, hit.when.min().date())
        return min(self.today, d)

    # ------------------------------------------------------------------ draft
    def draft_log_year(self):
        """The year of the draft in OOTP's draft log.

        The log page is headed with the current season ("2027 Draft Log") even
        when it still lists last year's picks, so trust the drafted players'
        own "drafted" field ("2026, 1st Pick in Round 1") over the header."""
        dp = self._tbl("draft_picks")
        if len(self._dump_draft(self.L.season)) >= 30 or len(self._file_draft(self.L.season)) >= 30:
            return self.L.season  # the data dump or the draft-screen export already has this year's picks
        if not len(dp):
            return None
        head = int(dp.year.max()) if dp.year.notna().any() else None
        pl = self.L.players
        if "drafted" in pl:
            ids = set(pd.to_numeric(dp.player_id, errors="coerce").dropna().astype(int))
            d = pl[pl.player_id.isin(ids)].drafted.fillna("").astype(str).str.extract(r"^(\d{4})")[0].dropna()
            if len(d):
                return int(d.astype(int).mode().max())
        return head

    def _official(self):
        """OOTP's exported draft order (with comp picks and any picks made so far), if it's for this year's draft."""
        if hasattr(self, "_off"):
            return self._off
        from pathlib import Path as _P
        from . import draft_files
        dd = _P(self.L.db_path).parent
        o = draft_files.order(dd)
        ok = False
        if len(o):
            made = set(o.player_id[o.player_id > 0])
            old = set(self._dump_draft(self.L.season - 1).get("player_id", pd.Series(dtype=int)))
            elig = draft_files.eligible(dd)
            pool = set(self.draft_pool().player_id) if len(self.draft_pool()) else set()
            ok = (made and not (made & old)) or (elig and len(elig & pool) >= 0.3 * len(elig))
        self._off = o if ok else pd.DataFrame()
        self._sign = draft_files.signability(dd) if ok else {}
        return self._off

    def _file_draft(self, year) -> pd.DataFrame:
        """Picks made so far, from the draft-screen export, shaped like the draft log."""
        o = self._official()
        if not len(o) or year != self.L.season:
            return pd.DataFrame()
        o = o[o.player_id > 0]
        rows = []
        pl = self.L.players.set_index("player_id")
        for r in o.itertuples():
            pid = int(r.player_id)
            p = pl.loc[pid] if pid in pl.index else None
            age = int(p["age"]) if p is not None and pd.notna(p.get("age")) else 21
            rows.append(dict(year=int(year), round=int(r.round), supplemental=int(r.supplemental), round_label=r.label,
                             pick=int(r.pick), overall=int(r.overall), team_id=int(r.team_id), player_id=pid,
                             name=(p["name"] if p is not None else str(pid)), pos=(p["pos"] if p is not None else "") or "",
                             age=age, school="", hometown="", source="high school" if age <= 18 else "college"))
        return pd.DataFrame(rows)

    def _dump_draft(self, year) -> pd.DataFrame:
        """This year's picks from OOTP's data dump, shaped like the reports' draft log."""
        cache = self.__dict__.setdefault("_ddump", {})
        if year in cache:
            return cache[year]
        L = self.L
        out = pd.DataFrame()
        if L.has("dump_draft", "draft_year", "draft_team_id"):
            d = L.q("select * from dump_draft where draft_year = ?", (int(year),))
            d = d[d.draft_team_id.isin(list(L.team_ids))]
            if "draft_league_id" in d:
                d = d[d.draft_league_id.isin([L.league_id, 0])]
            if len(d):
                pl = L.players.set_index("player_id")
                rows = []
                for r in d.itertuples():
                    pid = int(r.player_id)
                    p = pl.loc[pid] if pid in pl.index else None
                    name = (p["name"] if p is not None and "name" in pl else f"{r.first_name} {r.last_name}").strip()
                    age = int(p["age"]) if p is not None and pd.notna(p.get("age")) else 21
                    rnd = int(r.draft_round)
                    sup = int(getattr(r, "draft_supplemental", 0) or 0)
                    rows.append(dict(year=int(year), round=rnd, supplemental=sup,
                                     round_label=f"Round {rnd}" + (" (supplemental)" if sup else ""),
                                     pick=int(r.draft_pick), overall=int(r.draft_overall_pick), team_id=int(r.draft_team_id),
                                     player_id=pid, name=name, pos=(p["pos"] if p is not None and "pos" in pl else "") or "",
                                     age=age, school="", hometown="",
                                     source=("college" if int(getattr(r, "college", 0) or 0) else "high school")
                                     if hasattr(r, "college") else ("high school" if age <= 18 else "college")))
                out = pd.DataFrame(rows).sort_values("overall").reset_index(drop=True)
        cache[year] = out
        return out

    def _current_draft_picks(self, year):
        """This year's draft log: the reports' when they've caught up, otherwise the data dump's."""
        dp = self._tbl("draft_picks")
        dump = self._dump_draft(year)
        fl = self._file_draft(year)
        if len(fl) > len(dump):
            src = {int(p): s for p, s in zip(dump.player_id, dump.source)} if len(dump) else {}
            fl = fl.copy()
            fl["source"] = [src.get(int(p), s) for p, s in zip(fl.player_id, fl.source)]
            dump = fl
        if len(dp) and "year" in dp and (dp.year == year).sum() >= len(dump) and self._html_log_year() == year:
            return dp[dp.year == year]
        return dump if len(dump) else dp

    def _pick_scout(self, pid, tid=None):
        """The scouting side of a pick: FV, risk, ETA, and the archetype from his tool grades."""
        out = {}
        try:
            v = self.player_fv(pid) if hasattr(self, "player_fv") else None
        except Exception:
            v = None
        if v:
            out.update(fv=int(v["fv"]), ceiling=int(v["ceiling"]), risk=v.get("risk"),
                       eta=int(v["eta"]) if v.get("eta") == v.get("eta") and v.get("eta") else None,
                       p_regular=v.get("p_regular"), role=v.get("role"))
            try:
                from .development import archetype, tools, short_note
                a = archetype(tools(self.L, pid))
                if a:
                    note = short_note(self.L, pid, dict(fv=int(v["fv"]), ceiling=int(v["ceiling"])))
                    watch = note[len(a["short"]):].strip() if note.startswith(a["short"]) else note
                    out.update(profile=a["label"], profile_line=a["line"], watch=watch)
            except Exception:
                pass
        sign = getattr(self, "_sign", None)
        if sign is None:
            try:
                self._official()
                sign = getattr(self, "_sign", {}) or {}
            except Exception:
                sign = {}
        sv = sign.get((pid, tid)) if isinstance(sign, dict) and tid is not None else None
        if sv and sv[0]:
            from .draft_files import SIGN_WORDS
            out.update(sign_level=sv[0], sign=SIGN_WORDS.get(sv[0]), demand=sv[1] or None)
        return out

    def _html_log_year(self):
        dp = self._tbl("draft_picks")
        if not len(dp):
            return None
        pl = self.L.players
        if "drafted" in pl:
            ids = set(pd.to_numeric(dp.player_id, errors="coerce").dropna().astype(int))
            d = pl[pl.player_id.isin(ids)].drafted.fillna("").astype(str).str.extract(r"^(\d{4})")[0].dropna()
            if len(d):
                return int(d.astype(int).mode().max())
        return int(dp.year.max()) if dp.year.notna().any() else None

    def draft_coverage(self) -> List:
        L = self.L
        year = self.draft_log_year()
        if year is None or year < L.season:
            return []  # the report still shows last year's draft; this year's hasn't happened
        dp = self._current_draft_picks(year)
        if not len(dp):
            return []
        dp = dp.copy()
        rt = self._ratings()
        dp["oa"] = dp.player_id.map(lambda p: rt.get(int(p), (None, None))[0])
        dp["pot"] = dp.player_id.map(lambda p: rt.get(int(p), (None, None))[1])
        have_pot = dp.pot.notna().sum() >= len(dp) * 0.5
        if have_pot:
            dp["pot_rank"] = dp.pot.fillna(0).rank(ascending=False, method="min").astype(int)
            # what a pick at each slot usually brings in this draft: a rolling median of potential by overall pick
            dp = dp.sort_values("overall")
            dp["slot_norm"] = dp.pot.rolling(41, center=True, min_periods=5).median().bfill().ffill()
            dp["surplus"] = dp.pot - dp.slot_norm
        strength = self._strength()
        when = self._draft_date(year, dp)
        d_iso = when.isoformat()
        tname = lambda t: (L.team(int(t)) or {}).get("full", "")
        tx = L.events("transactions")
        unsigned = tx[(tx.when.dt.year == year) & tx.text.str.contains("Failed to sign", na=False)] if len(tx) else tx

        def entry(r):
            g = POS_GROUP.get(r.pos)
            st = strength.get((int(r.team_id), g)) if g else None
            org_rank = getattr(st, "org_rank", None) if st is not None else None
            mlb_rank = getattr(st, "team_rank", None) if st is not None else None
            verdict = None
            if have_pot and pd.notna(r.pot):
                if r.overall >= 6 and (r.surplus >= 10 or r.pot_rank <= max(1, r.overall * 0.5)):
                    verdict = "steal"
                elif r.surplus <= -10 or r.pot_rank >= r.overall * 2 + 6:
                    verdict = "reach"
            return dict(rank=int(r.overall), key=r["name"], player=r["name"], pid=int(r.player_id), position=r.pos, age=int(r.age),
                        team=tname(r.team_id), team_id=int(r.team_id), pick=int(r.pick), round=int(r["round"]),
                        round_label=r.round_label, source=r.source, school=r.school, hometown=r.hometown,
                        oa=None if pd.isna(r.oa) else int(r.oa), pot=None if pd.isna(r.pot) else int(r.pot),
                        tier=pot_tier(r.pot), pot_rank=int(r.pot_rank) if have_pot else None, verdict=verdict,
                        slot_norm=round(float(r.slot_norm)) if have_pot and pd.notna(r.get("slot_norm")) else None,
                        surplus=round(float(r.surplus)) if have_pot and pd.notna(r.get("surplus")) else None,
                        org_rank_at_pos=org_rank, mlb_rank_at_pos=mlb_rank,
                        unsigned=bool(len(unsigned) and unsigned.text.str.contains(re.escape(r["name"]), na=False).any()),
                        **self._pick_scout(int(r.player_id), int(r.team_id)))
        first = dp[dp["round"] == 1].sort_values("overall")
        out = []
        ents = [entry(r) for _, r in first.iterrows()]
        teams_first = sorted({e["team_id"] for e in ents})
        out.append(self.Story(id=f"draft-r1-{year}", kind="draft", section="Draft", priority=8, date=d_iso,
                              author=self.staff.national["insider"],
                              facts=dict(year=year, entries=ents, n_picks=len(dp), have_pot=bool(have_pot),
                                         hs=int((first.source == "high school").sum()), college=int((first.source == "college").sum()),
                                         pitchers=int(first.pos.isin(["SP", "RP", "CL", "P"]).sum())),
                              teams=teams_first, players=[e["pid"] for e in ents]))
        if ents:
            top = ents[0]
            out.append(self.Story(id=f"draft-top-{year}", kind="draft_top_pick", section="Draft", priority=8.5, date=d_iso,
                                  author=self.staff.beat.get(top["team_id"], self.staff.national["insider"]),
                                  facts=dict(year=year, pick=top, team_record=self.standing_blurb(top["team_id"]) if top["team_id"] in L.team_ids else {},
                                             next=[e for e in ents[1:4]]),
                                  teams=[top["team_id"]], players=[top["pid"]]))
        # team classes and grades
        classes = []
        for tid, g in dp.groupby("team_id"):
            tid = int(tid)
            if tid not in L.team_ids:
                continue
            g = g.sort_values("overall")
            top5 = g.sort_values("pot", ascending=False).head(5) if have_pot else g.head(5)
            if have_pot:
                # graded against draft position: potential above what each slot usually brings, earlier picks weighted more
                w = 1 / (1 + (g.overall - 1) / 100)
                score = float((g.surplus.fillna(0) * w).sum())
            else:
                score = float(-g.overall.head(3).sum())
            picks = [entry(r) for _, r in g.iterrows()]
            classes.append(dict(team_id=tid, team=tname(tid), score=score, picks=picks, n=len(g),
                                hs=int((g.source == "high school").sum()), college=int((g.source == "college").sum()),
                                pitchers=int(g.pos.isin(["SP", "RP", "CL", "P"]).sum()),
                                best=max(picks, key=lambda e: (e["pot"] or 0, -e["rank"])) if picks else None,
                                first=picks[0] if picks else None,
                                steals=[e for e in picks if e["verdict"] == "steal"][:3],
                                unsigned=[e["player"] for e in picks if e["unsigned"]],
                                top5_pot=round(float(top5.pot.mean()), 1) if have_pot and len(top5) else None,
                                first_slot=int(g.overall.min()),
                                best_value=max(picks, key=lambda e: e.get("surplus") or -99) if have_pot and picks else None,
                                worst_value=min(picks[:5], key=lambda e: e.get("surplus") or 99) if have_pot and picks else None))
        if classes:
            sc = np.array([c["score"] for c in classes])
            z = (sc - sc.mean()) / (sc.std() or 1)
            for c, zz in zip(classes, z):
                c["grade"] = ("A" if zz >= 1.2 else "A-" if zz >= 0.8 else "B+" if zz >= 0.4 else "B" if zz >= 0 else
                              "B-" if zz >= -0.4 else "C+" if zz >= -0.8 else "C" if zz >= -1.2 else "D")
            classes.sort(key=lambda c: -c["score"])
            ents = [dict(rank=i + 1, key=c["team"], team=c["team"], grade=c["grade"], n=c["n"], hs=c["hs"], college=c["college"],
                         pitchers=c["pitchers"], best=c["best"], first=c["first"], steals=c["steals"], top5_pot=c["top5_pot"],
                         first_slot=c["first_slot"], best_value=c["best_value"], worst_value=c["worst_value"])
                    for i, c in enumerate(classes)]
            out.append(self.Story(id=f"draft-grades-{year}", kind="draft_grades", section="Draft", priority=7, date=min(when + timedelta(days=1), self.today).isoformat(),
                                  author=self.staff.national["analyst"], facts=dict(year=year, entries=ents, have_pot=bool(have_pot)),
                                  teams=[c["team_id"] for c in classes]))
            for i, c in enumerate(classes):
                tid = c["team_id"]
                needs = sorted([(getattr(v, "org_rank", 0) or 0, GROUP_POS.get(k[1], k[1])) for k, v in strength.items() if k[0] == tid],
                               reverse=True)[:3]
                out.append(self.Story(id=f"draft-class-{tid}-{year}", kind="draft_class", section="Draft",
                                      priority=7.5 if tid == self.my else 2.5, date=min(when + timedelta(days=1), self.today).isoformat(),
                                      author=self.staff.beat.get(tid, self.staff.national["insider"]),
                                      facts=dict(year=year, team=c["team"], grade=c["grade"], grade_rank=i + 1, n_teams=len(classes),
                                                 picks=c["picks"][:12], cards=self._class_cards(c["picks"]), n=c["n"], hs=c["hs"], college=c["college"], pitchers=c["pitchers"],
                                                 best=c["best"], first=c["first"], steals=c["steals"], unsigned=c["unsigned"],
                                                 first_slot=c["first_slot"], best_value=c["best_value"], worst_value=c["worst_value"],
                                                 thin_spots=[dict(pos=p, org_rank=r) for r, p in needs if r and r >= 20],
                                                 have_pot=bool(have_pot)),
                                      teams=[tid], players=[e["pid"] for e in self._class_cards(c["picks"])]))
        out += self._draft_steals()
        return out

    @staticmethod
    def _class_cards(picks):
        """The picks worth a card in a class review: the first ten, plus any later pick with real upside."""
        out = list(picks[:10])
        out += [e for e in picks[10:] if (e.get("fv") or 0) >= 45 or (e.get("pot") or 0) >= 60][:6]
        return out

    def _draft_steals(self) -> List:
        """Active major leaguers who were drafted late, by this season's WAR."""
        L = self.L
        pl = L.players
        if "drafted" not in pl or not len(self.bat):
            return []
        vm = self._value_map()
        rows = []
        for pid, txt in zip(pl.player_id, pl.drafted.fillna("")):
            m = re.match(r"(\d{4}), (\d+)\w\w Pick in Round (\d+)", str(txt))
            if not m or int(pid) not in vm:
                continue
            rnd = int(m.group(3))
            war = vm[int(pid)]
            if rnd >= 4 and war >= 2.0:
                p = L.player(pid) or {}
                tid = int(p.get("team_id") or 0)
                if tid not in L.team_ids:
                    continue
                rows.append(dict(player=L.pname(pid), pid=int(pid), position=L.ppos(pid), age=p.get("age"), team=L.team(tid)["full"],
                                 team_id=tid, draft_year=int(m.group(1)), round=rnd, pick=int(m.group(2)), war=round(war, 1)))
        if len(rows) < 5:
            return []
        rows.sort(key=lambda r: -r["war"])
        ents = [dict(rank=i + 1, key=r["player"], **r) for i, r in enumerate(rows[:15])]
        return [self.Story(id=f"draft-steals-{L.season}", kind="draft_steals", section="Draft", priority=4,
                           date=self.today.isoformat(), author=self.staff.national["analyst"],
                           facts=dict(season=L.season, entries=ents, total=len(rows)),
                           teams=sorted({e["team_id"] for e in ents}), players=[e["pid"] for e in ents])]

    # ------------------------------------------------------------------ preseason
    def _pred(self):
        pp = self._tbl("preseason_pred")
        return pp[pp.year == pp.year.max()] if len(pp) else pp

    def is_preseason(self) -> bool:
        pp = self._pred()
        year = int(pp.year.max()) if len(pp) else self.today.year
        games = self.L.scored_games()
        played_this_year = len(games) and (games.when.dt.year == year).any() and \
            len(games[(games.when.dt.year == year)]) >= len(self.L.team_ids) * 3
        return bool(len(pp)) and year >= self.today.year and not played_this_year

    def _last_year(self, year):
        """Last season's record per team: real if the games are in the save, else estimated from runs."""
        L = self.L
        g = L.scored_games()
        g = g[g.when.dt.year == year] if len(g) else g
        out = {}
        if len(g) >= len(L.team_ids) * 60:
            for tid in L.team_ids:
                h = g[g.home_team == tid]
                a = g[g.away_team == tid]
                w = int((h.runs1 > h.runs0).sum() + (a.runs0 > a.runs1).sum())
                l = int((h.runs1 < h.runs0).sum() + (a.runs0 < a.runs1).sum())
                out[tid] = dict(w=w, l=l, actual=True)
            return out
        b, p = L.season_stats("bat", year, by_team=True), L.season_stats("pit", year, by_team=True)
        if not len(b) or not len(p):
            return out
        rs = b.groupby("team_id").r.sum()
        ra = p.groupby("team_id").r.sum()
        for tid in L.team_ids:
            if tid in rs and tid in ra and 520 <= rs[tid] <= 1000 and 520 <= ra[tid] <= 1000:  # only full, believable seasons
                pct = rs[tid] ** 1.83 / (rs[tid] ** 1.83 + ra[tid] ** 1.83)
                out[tid] = dict(w=int(round(pct * 162)), l=162 - int(round(pct * 162)), actual=False,
                                rs=int(rs[tid]), ra=int(ra[tid]))
        return out

    def _offseason_moves(self, tid, start, end):
        L = self.L
        tx = L.events("transactions")
        if not len(tx):
            return dict(added=[], lost=[])
        tx = tx[(tx.when.dt.date >= start) & (tx.when.dt.date <= end)]
        vm = self._last_war_map()
        added, lost = [], []
        for _, e in tx.iterrows():
            ids = [int(x) for x in str(e.team_ids or "").split(",") if x.strip().isdigit()]
            if tid not in ids:
                continue
            for pid in [int(x) for x in str(e.player_ids or "").split(",") if x.strip().isdigit()][:4]:
                p = L.player(pid) or {}
                war = vm.get(pid)
                if war is None or war < 1.0:
                    continue
                cur = int(p.get("team_id") or 0)
                cur_org = L.org_of(cur) if cur else 0
                item = dict(name=L.pname(pid), pos=L.ppos(pid), war=round(war, 1), how=e.kind)
                if cur_org == tid and not any(a["name"] == item["name"] for a in added):
                    added.append(item)
                elif cur_org != tid and not any(x["name"] == item["name"] for x in lost):
                    lost.append(item)
        added.sort(key=lambda x: -x["war"])
        lost.sort(key=lambda x: -x["war"])
        return dict(added=added[:5], lost=lost[:5])

    def _last_war_map(self):
        if not hasattr(self, "_lwm"):
            year = self._season_year() - 1
            m = {}
            for kind in ("bat", "pit"):
                s = self.L.season_stats(kind, year)
                if len(s) and "war" in s:
                    for pid, w in s.groupby("player_id").war.sum().items():
                        m[int(pid)] = m.get(int(pid), 0) + float(w)
            self._lwm = m
        return self._lwm

    def _season_year(self):
        pp = self._pred()
        return int(pp.year.max()) if len(pp) else self.today.year

    def preseason_coverage(self) -> List:
        L = self.L
        if not self.is_preseason():
            return []
        pp = self._pred().copy()
        year = int(pp.year.max())
        last = self._last_year(year - 1)
        strength = self._strength()
        lead = self._tbl("preseason_leaders")
        lead = lead[lead.year == year] if len(lead) else lead
        pp["team"] = pp.team_id.map(lambda t: (L.team(int(t)) or {}).get("full", ""))
        pp["last_w"] = pp.team_id.map(lambda t: last.get(int(t), {}).get("w"))
        pp["delta"] = pp.w - pp.last_w
        pp["rs_rank"] = pp.rs.rank(ascending=False, method="min").astype(int)
        pp["ra_rank"] = pp.ra.rank(method="min").astype(int)
        pp["w_rank"] = pp.w.rank(ascending=False, method="first").astype(int)
        pp["div_rank"] = pp.groupby("division").w.rank(ascending=False, method="first").astype(int)
        d = self.today.isoformat()
        n = len(pp)
        start = date(year - 1, 10, 1)
        moves = {int(t): self._offseason_moves(int(t), start, self.today) for t in pp.team_id}

        def strengths(tid):
            items = [(getattr(v, "team_rank", None), k[1], getattr(v, "top_player", "")) for k, v in strength.items() if k[0] == tid]
            items = [x for x in items if x[0]]
            best = [dict(pos=GROUP_POS.get(g, g), rank=r, player=p) for r, g, p in sorted(items)[:3] if r <= 6]
            worst = [dict(pos=GROUP_POS.get(g, g), rank=r, player=p) for r, g, p in sorted(items, reverse=True)[:3] if r >= n - 6]
            prospects = sorted([(getattr(v, "overall_rank", 99) or 99, getattr(v, "top_prospect", ""), GROUP_POS.get(k[1], k[1]))
                                for k, v in strength.items() if k[0] == tid])
            return best, worst, [dict(name=x[1], pos=x[2], rank=x[0]) for x in prospects[:2] if x[1]]

        def team_facts(r):
            tid = int(r.team_id)
            best, worst, pros = strengths(tid)
            lastrec = last.get(tid, {})
            bounce = []
            for nm_kind in ("bat", "pit"):
                pass
            x = self.team_x(tid) if hasattr(self, "team_x") else {}
            return dict(team=r.team, team_id=tid, year=year, w=int(r.w), l=int(r.l), division=r.division, div_rank=int(r.div_rank),
                        w_rank=int(r.w_rank), n_teams=n, rs=int(r.rs), ra=int(r.ra), rs_rank=int(r.rs_rank), ra_rank=int(r.ra_rank),
                        era=f"{r.era:.2f}", avg=fmt_rate(r.avg), hr=int(r.hr), sb=int(r.sb), gb=float(r.gb),
                        last=dict(w=lastrec.get("w"), l=lastrec.get("l"), actual=lastrec.get("actual")) if lastrec else None,
                        delta=None if pd.isna(r.delta) else int(r.delta), strengths=best, weaknesses=worst, prospects=pros,
                        moves=moves.get(tid, {}), bounce_back=[e for e in (x.get("unlucky") or [])][:2],
                        regress=[e for e in (x.get("lucky") or [])][:2],
                        division_rivals=[dict(team=o.team, w=int(o.w), l=int(o.l)) for o in
                                         pp[pp.division == r.division].sort_values("w", ascending=False).itertuples()])
        out = []
        facts_by = {}
        for r in pp.itertuples():
            f = team_facts(r)
            facts_by[f["team_id"]] = f
            out.append(self.Story(id=f"preview-{f['team_id']}-{year}", kind="season_preview", section="Teams",
                                  priority=8.5 if f["team_id"] == self.my else 4, date=d,
                                  author=self.staff.beat.get(f["team_id"], self.staff.national["columnist"]), facts=f,
                                  teams=[f["team_id"]]))
        # league-wide predictions
        divs = []
        for div, g in pp.groupby("division", sort=False):
            g = g.sort_values("w", ascending=False)
            divs.append(dict(division=div, teams=[dict(team=t.team, w=int(t.w), l=int(t.l), last_w=None if pd.isna(t.last_w) else int(t.last_w))
                                                  for t in g.itertuples()]))
        risers = pp.dropna(subset=["delta"]).sort_values("delta", ascending=False)
        def lead_rows(kind, cols):
            if not len(lead):
                return []
            q = lead[lead.kind == kind]
            return [dict(name=r["name"], pos=r.get("pos"), team=r.team_abbr, **{c: r.get(c) for c in cols}) for _, r in q.head(6).iterrows()]
        facts = dict(year=year, divisions=divs,
                     risers=[dict(team=t.team, w=int(t.w), last_w=int(t.last_w), delta=int(t.delta)) for t in risers.head(3).itertuples() if t.delta >= 5],
                     fallers=[dict(team=t.team, w=int(t.w), last_w=int(t.last_w), delta=int(t.delta)) for t in risers.tail(3).iloc[::-1].itertuples() if t.delta <= -5],
                     best_offense=dict(team=pp.sort_values("rs", ascending=False).iloc[0].team, rs=int(pp.rs.max())),
                     best_pitching=dict(team=pp.sort_values("ra").iloc[0].team, ra=int(pp.ra.min()),
                                        era=f"{pp.sort_values('ra').iloc[0].era:.2f}"),
                     top=dict(team=pp.sort_values("w", ascending=False).iloc[0].team, w=int(pp.w.max())),
                     bottom=dict(team=pp.sort_values("w").iloc[0].team, w=int(pp.w.min())),
                     hitters=lead_rows("bat", ["hr", "rbi", "sb", "avg", "obp", "slg"]),
                     pitchers=lead_rows("pit", ["w", "l", "era", "ip", "k", "s"]),
                     my_team=facts_by.get(self.my))
        out.append(self.Story(id=f"predictions-{year}", kind="predictions", section="News", priority=9, date=d,
                              author=self.staff.national["columnist"], facts=facts, teams=[int(t) for t in pp.team_id]))
        ents = []
        for i, r in enumerate(pp.sort_values(["w", "rs"], ascending=False).itertuples()):
            f = facts_by[int(r.team_id)]
            ents.append(dict(rank=i + 1, key=r.team, team=r.team, record=f"{int(r.w)}-{int(r.l)}", projection=None,
                             strengths=f["strengths"], weaknesses=f["weaknesses"], moves=f["moves"], last=f["last"],
                             delta=f["delta"], rs_rank=f["rs_rank"], ra_rank=f["ra_rank"], division=f["division"], div_rank=f["div_rank"]))
        out.append(self.Story(id=f"preseason-rank-{year}", kind="preseason_rankings", section="News", priority=8, date=d,
                              author=self.staff.national["columnist"], facts=dict(year=year, entries=ents),
                              teams=[int(t) for t in pp.team_id]))
        return out

    def projection_check(self) -> List:
        """Once games are played: who's beating OOTP's preseason projection and who's falling short."""
        L = self.L
        pp = self._pred()
        if not len(pp) or self.is_preseason() or int(pp.year.max()) != L.season or not len(self.standings):
            return []
        st = self.standings.set_index("team_id")
        played = int((st.w + st.l).max() or 0)
        if played < 30:
            return []
        rows = []
        for r in pp.itertuples():
            tid = int(r.team_id)
            if tid not in st.index:
                continue
            s = st.loc[tid]
            g = int(s.w + s.l)
            pace = round(s.w / g * 162) if g else 0
            proj = int(r.w)
            rows.append(dict(team=(L.team(tid) or {}).get("full", ""), team_id=tid, proj_w=proj, proj_l=int(r.l), w=int(s.w), l=int(s.l),
                             pace=int(pace), diff=int(pace - proj) if g < 160 else int(s.w - proj),
                             proj_rs=int(r.rs), proj_ra=int(r.ra), final=g >= 160))
        rows.sort(key=lambda x: -x["diff"])
        final = all(x["final"] for x in rows)
        ents = [dict(rank=i + 1, key=x["team"], **x) for i, x in enumerate(rows)]
        tag = str(L.season) if final or self.is_offseason() else self.week
        prof = self.team_profiles() if hasattr(self, "team_profiles") else {}
        for e in ents:
            p = prof.get(e["team_id"]) or {}
            e["rs"], e["ra"] = p.get("rs"), p.get("ra")
            g = e["w"] + e["l"]
            if not e["final"] and g and e["rs"] is not None:  # compare a 162-game pace, not a partial season
                e["rs"], e["ra"] = round(e["rs"] * 162 / g), round(e["ra"] * 162 / g)
        return [self.Story(id=f"projcheck-{tag}", kind="projection_check", section="News", priority=6.5,
                           date=self.today.isoformat(), author=self.staff.national["analyst"],
                           facts=dict(season=L.season, final=final, games=played, entries=ents,
                                      pred_date=str(pp.date.iloc[0]) if "date" in pp else ""),
                           teams=[e["team_id"] for e in ents[:3] + ents[-3:]])]
