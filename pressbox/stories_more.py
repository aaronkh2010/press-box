"""More story types, plus season-long backfill so a new site starts with a full archive.

Mixed into StoryFinder. Everything here reads the same League object and produces Story objects
whose facts are computed in code; the writer (templates or Claude) only turns them into prose.
"""
from __future__ import annotations

from .compat import fmt

import re
from collections import defaultdict
from datetime import date, timedelta
from typing import List

import pandas as pd

from .stats import fmt_money, fmt_rate, fmt_era
from . import box_feats

FEATS = [
    ("five_hit", re.compile(r"^(?P<team>[^:]+): (?P<name>.+?) goes (?P<h>[5-9])-(?P<ab>\d+) against the (?P<opp>.+?), with (?P<rest>.+?)\.$")),
    ("streak_ext", re.compile(r"^(?P<team>[^:]+): (?P<name>.+?) goes (?P<h>\d)-(?P<ab>\d+) against the (?P<opp>.+?), extending his hitting streak to (?P<n>\d+) games")),
    ("streak_end", re.compile(r"^(?P<team>[^:]+): (?P<name>.+?) goes (?P<h>\d)-(?P<ab>\d+) against the (?P<opp>.+?), ending his hitting streak at (?P<n>\d+) games")),
    ("no_hitter", re.compile(r"^(?P<team>[^:]+): (?P<name>.+?) (?:pitches|throws) a (?P<what>NO-HITTER|PERFECT GAME|perfect game|no-hitter) against the (?P<opp>.+?)(?: with (?P<rest>.+?))?[.!]*$")),
    ("milestone_reached", re.compile(r"^(?P<team>[^:]+): (?P<name>.+?) (?:gets|launches|records|collects|steals|earns|notches) his (?P<n>\d+)(?:st|nd|rd|th) career (?P<stat>[a-z ]+?)!?$")),
    ("cycle", re.compile(r"^(?P<team>[^:]+): (?P<name>.+?) hits for the cycle.*?against the (?P<opp>.+?)[.!]")),
]


class MoreStories:
    # ------------------------------------------------------------------ setup
    def _more_init(self):
        L = self.L
        days = self.cfg.get("history_days")
        start = date(L.season, 1, 1)
        if days:
            start = max(start, self.today - timedelta(days=int(days)))
        self.hist_start = start
        self.hist_days = max(1, (self.today - start).days + 1)
        self.my = L.human_team_id
        self.team_by_name = {t.full: int(tid) for tid, t in L.teams.iterrows()}
        self._records = None

    def _tid(self, name):
        return self.team_by_name.get((name or "").strip())

    def _hist(self, table, kinds=None):
        e = self.L.events(table, days=self.hist_days, kinds=kinds)
        return e[e.when.notna()]

    def _mlb_tids(self, team_ids) -> list:
        return [int(t) for t in str(team_ids).split(",") if t.strip().isdigit() and int(t) in self.L.team_ids]

    def _value_map(self):
        if not hasattr(self, "_vmap"):
            v = {}
            for df in (self.bat, self.pit):
                if len(df) and "war" in df:
                    for pid, w in zip(df.player_id, df.war.fillna(0)):
                        v[int(pid)] = max(v.get(int(pid), -9), float(w))
            self._vmap = v
        return self._vmap

    def records_through(self):
        """{game_id: {team_id: 'W-L'}}: each team's regular-season record right after that game."""
        if self._records is None:
            g = self.L.scored_games(regular_only=True)
            g = g[g.when.dt.year == self.L.season].sort_values(["when", "game_id"])
            wl = defaultdict(lambda: [0, 0])
            out = {}
            for gid, h, a, w in zip(g.game_id, g.home_team, g.away_team, g.winner):
                for t in (h, a):
                    wl[t][0 if t == w else 1] += 1
                out[int(gid)] = {int(h): "{}-{}".format(*wl[h]), int(a): "{}-{}".format(*wl[a])}
            self._records = out
        return self._records

    # ------------------------------------------------------------------ recap archive
    def recap_archive(self) -> List:
        """Every game your team played this season, plus every postseason game, as recaps."""
        L = self.L
        g = L.scored_games(start=self.hist_start, end=self.today)
        recent = self.today - timedelta(days=int(self.cfg.get("recap_days", 3)))
        keep = g[((g.home_team == self.my) | (g.away_team == self.my) | (g.game_type == 3)) & (g.game_type != 2) & (g.when.dt.date < recent)]
        if self.cfg.get("recap_all_teams", True):
            keep = g[(g.game_type != 2) & (g.when.dt.date < recent)]
        recs = self.records_through()
        if len(keep) > 50:
            L.preload_boxes()
        out = []
        for _, row in keep.iterrows():
            facts = self.game_facts(row)
            gid = int(row.game_id)
            if gid in recs and int(row.get("game_type", 0) or 0) == 0:
                for side, key in (("winner", "winner_standing"), ("loser", "loser_standing")):
                    tid = int(row[side])
                    facts[key] = {"record": recs[gid].get(tid)}
            age = (self.today - row.when.date()).days
            mine = self.my in (int(row.home_team), int(row.away_team))
            pri = 1.5 + (3 if mine else 0) + (2 if int(row.get("game_type", 0) or 0) == 3 else 0) - min(age / 30, 3)
            writer = self.my if mine else int(row.winner)
            out.append(self.Story(id=f"recap-{gid}", kind="recap", section="Scores", priority=pri,
                                  date=row.when.date().isoformat(),
                                  author=self.staff.beat.get(writer) or self.staff.national["columnist"],
                                  facts=facts, teams=[int(row.away_team), int(row.home_team)], game_id=gid))
        return out

    # ------------------------------------------------------------------ feats from OOTP's news feed
    def feats(self) -> List:
        L = self.L
        out = []
        ev = self._hist("ootp_news", kinds=["other"])
        # cycles, no-hitters and 5-hit games come from the box scores when we have them (box_feat_stories)
        boxed = L.has("players_game_batting", "game_id", "d", "t") and L.has("players_game_pitching_stats", "game_id")
        for _, e in ev.iterrows():
            for kind, rx in FEATS:
                m = rx.match(e.text.strip())
                if not m:
                    continue
                if boxed and kind in ("cycle", "no_hitter", "five_hit"):
                    break
                d = m.groupdict()
                tid = self._tid(d.get("team")) or (self._mlb_tids(e.team_ids) or [None])[0]
                if tid not in L.team_ids:
                    break
                pids = L.find_players_in(d["name"], 1)
                opp = self._tid(d.get("opp"))
                facts = dict(feat=kind, player=d["name"], team=L.team(tid)["full"], opponent=d.get("opp"),
                             date=fmt(e.when, "%B %-d, %Y"), detail=d, wire=e.text,
                             player_info=self._player_brief(pids[0]) if pids else None)
                pri = {"no_hitter": 8, "cycle": 7, "milestone_reached": 6, "five_hit": 4.5, "streak_ext": 4, "streak_end": 3.5}[kind]
                pri += 3 if tid == self.my else 0
                pri -= min((self.today - e.when.date()).days / 30, 3)
                out.append(self.Story(id=f"feat-{e.date}-{self._h(e.text)}", kind="feat", section="News", priority=pri,
                                      date=e.date, author=self.staff.beat.get(tid) or self.staff.national["columnist"],
                                      facts=facts, teams=[tid] + ([opp] if opp else []), players=pids))
                break
        return out

    def _box_feats_cached(self, row) -> list:
        """box_feats.detect() for one final game, kept in the on-disk game cache (see StoryFinder.game_facts)."""
        import pickle
        st = self._gf_store()
        key = f"feats|{int(row.game_id)}|{row.when.date().isoformat()}|{int(row.away_runs)}-{int(row.home_runs)}|{int(row.innings)}"
        st["used"].add(key)
        blob = st["facts"].get(key)
        if blob is not None:
            return pickle.loads(blob)
        L = self.L
        if not getattr(L, "_box_cache", None):
            L.preload_boxes()
        gid = int(row.game_id)
        found = box_feats.detect(L, row, L.box_batting(gid), L.box_pitching(gid))
        st["facts"][key] = pickle.dumps(found)
        st["dirty"] = True
        return found

    def box_feat_stories(self) -> List:
        """Feat stories found in the box scores: cycles, no-hitters, 3-homer games, 15-strikeout games and more."""
        L = self.L
        if not (L.has("players_game_batting", "game_id", "d", "t") and L.has("players_game_pitching_stats", "game_id")):
            return []
        g = L.scored_games(start=self.hist_start, end=self.today)
        if "game_type" in g.columns:
            g = g[g.game_type != 2]
        out = []
        for _, row in g.iterrows():
            gid = int(row.game_id)
            found = self._box_feats_cached(row)
            mine = self.my in (int(row.home_team), int(row.away_team))
            for f in found:
                if f["pri"] < (4.5 if mine else 5) or f["kind"].startswith("team_") or f["team_id"] not in L.team_ids:
                    continue
                tid, opp = f["team_id"], f["opp_id"]
                hr, ar = int(row.home_runs), int(row.away_runs)
                won = (tid == int(row.home_team) and hr > ar) or (tid == int(row.away_team) and ar > hr)
                pri = f["pri"] + (3 if tid == self.my else 0) - min((self.today - row.when.date()).days / 30, 3)
                facts = dict(feat=f["kind"], player=f["name"], team=L.team(tid)["full"], opponent=(L.team(opp) or {}).get("full", ""),
                             date=fmt(row.when, "%B %-d, %Y"), detail=f["detail"], text=f["text"], won=won,
                             score=f"{max(hr, ar)}-{min(hr, ar)}", innings=int(row.innings), game_id=gid,
                             others=[x["text"] for x in found if x["name"] != f["name"] and x["pri"] >= 3][:2],
                             player_info=self._player_brief(f["pid"]) if f.get("pid") else None, box=True)
                try:
                    from . import game_context
                    facts["context"] = game_context.for_game(L, row)
                except Exception:
                    facts["context"] = []
                if f["kind"].startswith("odd_"):
                    facts.update(line_score=L.linescore(gid), side="home" if tid == int(row.home_team) else "away",
                                 others=[x["text"] for x in found if x is not f and x["pri"] >= 3 and not x["kind"].startswith("odd_")][:2])
                out.append(self.Story(id=f"feat-box-{gid}-{f['pid'] or tid}-{f['kind']}", kind="feat", section="News", priority=pri,
                                      date=row.when.date().isoformat(), author=self.staff.beat.get(tid) or self.staff.national["columnist"],
                                      facts=facts, teams=[tid] + ([opp] if opp else []), players=[f["pid"]] if f.get("pid") else [],
                                      game_id=gid))
        return out

    # ------------------------------------------------------------------ weekly / monthly honors
    def weekly_honors(self) -> List:
        L = self.L
        ev = self._hist("ootp_news", kinds=["award"])
        ev = ev[ev.text.str.contains(r"Player of the Week|of the Month", regex=True) & ev.text.str.contains(r"\bMLB\b")]
        out = []
        for d, grp in ev.groupby("date"):
            winners = []
            for _, e in grp.iterrows():
                m = re.match(r"(\S+) (.+?) of the (.+?) honored: Wins the MLB (AL|NL) (.+?) Award", e.text)
                if not m:
                    continue
                pos, name, team, lg, award = m.groups()
                pids = L.find_players_in(name, 1)
                winners.append(dict(name=name, pos=pos, team=team, league=lg, award=award,
                                    season_so_far=(self._player_brief(pids[0]) or {}).get("last_season") if pids else None,
                                    pid=pids[0] if pids else None))
            if not winners:
                continue
            monthly = any("Month" in w["award"] for w in winners)
            tids = [t for t in (self._tid(w["team"]) for w in winners) if t]
            out.append(self.Story(id=f"honors-{d}", kind="honors", section="News",
                                  priority=3.5 + (3 if self.my in tids else 0) + (1 if monthly else 0) - min((self.today - pd.Timestamp(d).date()).days / 30, 2),
                                  date=d, author=self.staff.national["analyst"],
                                  facts=dict(period="month" if monthly else "week", date=fmt(pd.Timestamp(d), "%B %-d, %Y"), winners=winners),
                                  teams=tids, players=[w["pid"] for w in winners if w["pid"]]))
        return out

    # ------------------------------------------------------------------ injuries
    def injury_news(self) -> List:
        L = self.L
        ev = self._hist("transactions", kinds=["injury", "activated"])
        vm = self._value_map()
        out = []
        for _, e in ev.iterrows():
            tids = self._mlb_tids(e.team_ids)
            if not tids:
                continue
            pids = L.find_players_in(e.text, 1)
            if not pids:
                continue
            pid = pids[0]
            val = vm.get(pid, -9)
            mine = tids[0] == self.my
            if not (mine or val >= 1.0):  # every club's regulars, not just stars
                continue
            placed = e.kind == "injury"
            m = re.search(r"(\d+)-day injured list|(\d+)-day IL", e.text)
            p = L.player(pid) or {}
            facts = dict(player=L.pname(pid), team=L.team(tids[0])["full"], placed=placed, text=e.text,
                         il_days=int(m.group(1) or m.group(2)) if m else None, date=fmt(e.when, "%B %-d, %Y"),
                         injury=p.get("injury_text") if placed and p.get("injury_is_injured") else None,
                         player_info=self._player_brief(pid))
            out.append(self.Story(id=f"injury-{e.date}-{self._h(e.text)}", kind="injury", section="Injuries",
                                  priority=(3.5 if placed else 2.5) + min(val, 6) * 0.4 + (3 if mine else 0) - min((self.today - e.when.date()).days / 20, 3),
                                  date=e.date, author=self.staff.beat.get(tids[0]) or self.staff.national["insider"],
                                  facts=facts, teams=tids[:1], players=[pid]))
        return out

    # ------------------------------------------------------------------ roster moves (DFA, waivers, releases, arbitration, free agency)
    def roster_moves(self) -> List:
        L = self.L
        vm = self._value_map()
        out = []
        ev = self._hist("transactions", kinds=["dfa", "waiver_claim", "release", "option", "other"])
        ev = ev[~((ev.kind == "other") & ~ev.text.str.contains("arbitration|becomes a free-agent|opt-out|restricted list", regex=True))]
        byteam = defaultdict(list)
        for _, e in ev.iterrows():
            tids = self._mlb_tids(e.team_ids)
            if not tids:
                continue
            pids = L.find_players_in(e.text, 1)
            val = vm.get(pids[0], -9) if pids else -9
            if tids[0] == self.my or val >= 1.5:
                byteam[(tids[0], e.date)].append(dict(text=e.text, kind=e.kind, pid=pids[0] if pids else None, value=val))
        for (tid, d), items in byteam.items():
            mine = tid == self.my
            top = max(items, key=lambda x: x["value"])
            out.append(self.Story(id=f"moves-{tid}-{d}", kind="moves", section="Transactions",
                                  priority=2 + (3 if mine else 0) + max(top["value"], 0) * 0.4 - min((self.today - pd.Timestamp(d).date()).days / 20, 3),
                                  date=d, author=self.staff.beat.get(tid) or self.staff.national["insider"],
                                  facts=dict(team=L.team(tid)["full"], date=fmt(pd.Timestamp(d), "%B %-d, %Y"),
                                             moves=[dict(text=x["text"], kind=x["kind"],
                                                         player=self._player_brief(x["pid"]) if x["pid"] and x["value"] > 0 else None)
                                                    for x in items[:10]]),
                                  teams=[tid], players=[x["pid"] for x in items if x["pid"]][:6]))
        return out

    # ------------------------------------------------------------------ front office, suspensions, retirements
    def front_office(self) -> List:
        L = self.L
        out = []
        tr = self._hist("transactions", kinds=["other", "retirement", "signing"])
        nw = self._hist("ootp_news", kinds=["other"])
        ev = pd.concat([x for x in (tr, nw) if len(x)]) if len(tr) or len(nw) else tr
        rx = re.compile(r"General Manager|Manager [A-Z]|team focus|suspended|retires|Hitting Coach|Pitching Coach|Bench Coach")
        for _, e in ev.iterrows():
            if not rx.search(e.text):
                continue
            tids = self._mlb_tids(e.team_ids)
            if not tids:
                continue
            t = e.text
            if "team focus" in t:
                sub = "focus"
            elif "suspended" in t:
                sub = "suspension"
            elif re.search(r"Coach", t):
                sub = "coach"
            elif re.search(r"retires", t) and not re.search(r"Manager|Coach|Scout|Trainer", t):
                sub = "player_retirement"
            else:
                sub = "front_office"
            if sub == "coach" and tids[0] != self.my:
                continue
            pids = L.find_players_in(t, 1) if sub in ("suspension", "player_retirement") else []
            career = None
            if sub == "player_retirement" and pids:
                career = self._career_summary(pids[0])
            pri = {"focus": 4, "front_office": 4, "suspension": 2.5, "player_retirement": 5, "coach": 2}[sub]
            pri += (3 if tids[0] == self.my else 0) - min((self.today - e.when.date()).days / 30, 3)
            out.append(self.Story(id=f"fo-{e.date}-{self._h(t)}", kind="front_office", section="News", priority=pri,
                                  date=e.date, author=self.staff.beat.get(tids[0]) or self.staff.national["insider"],
                                  facts=dict(sub=sub, text=t, team=L.team(tids[0])["full"], date=fmt(e.when, "%B %-d, %Y"),
                                             standing=self.standing_blurb(tids[0]), career=career,
                                             player=self._player_brief(pids[0]) if pids else None),
                                  teams=tids[:1], players=pids))
        return out

    def _career_summary(self, pid):
        L = self.L
        p = L.player(pid) or {}
        kind = "pit" if p.get("position") == 1 else "bat"
        car = L.player_career(pid, kind)
        if not len(car):
            return None
        mlb = car[car.league_id == L.league_id] if "league_id" in car else car
        if not len(mlb):
            return None
        s = mlb.sum(numeric_only=True)
        out = dict(seasons=int(mlb.year.nunique()) if "year" in mlb else len(mlb),
                   war=round(float(s.get("war", 0) or 0), 1))
        if kind == "bat":
            ab = s.get("ab", 0) or 1
            out.update(hits=int(s.get("h", 0)), hr=int(s.get("hr", 0)), rbi=int(s.get("rbi", 0)), avg=fmt_rate(s.get("h", 0) / ab))
        else:
            outs = s.get("outs", 0) or 1
            out.update(w=int(s.get("w", 0)), l=int(s.get("l", 0)), k=int(s.get("k", 0)), sv=int(s.get("s", 0)),
                       era=fmt_era(s.get("er", 0) * 27 / outs))
        return out

    # ------------------------------------------------------------------ team features
    def team_outlooks(self) -> List:
        """Offseason: a season-in-review / what's-next piece for every club. In-season notebooks cover this."""
        if not self.is_offseason() or not len(self.L.scored_games()):  # no games yet: it's the preseason, not a season to review
            return []
        L = self.L
        c = L.contracts()
        needs = self._team_needs()
        fa = set(L.free_agent_ids())
        pros = L.prospects()
        out = []
        for tid, team in L.teams.iterrows():
            tid = int(tid)
            st = self.standing_blurb(tid)
            tb = self.bat[self.bat.team_id == tid] if len(self.bat) else self.bat
            tp = self.pit[self.pit.team_id == tid] if len(self.pit) else self.pit
            best_b = [self.bat_line(r) for _, r in tb.sort_values("war", ascending=False).head(3).iterrows()] if len(tb) else []
            best_p = [self.pit_line(r) for _, r in tp.sort_values("war", ascending=False).head(2).iterrows()] if len(tp) else []
            tc = c[(c.org == tid) & (c.is_major == 1)] if len(c) else c
            payroll = float(tc.salary.sum()) if len(tc) else 0
            next_year = 0.0
            if len(tc):
                for _, r in tc.iterrows():
                    if r.years_left >= 2:
                        idx = int(r.years - r.years_left + 1)
                        next_year += float(r.get(f"salary{idx}", 0) or 0)
            expiring = [dict(name=r["name"], pos=r.pos) for _, r in tc[tc.years_left <= 1].sort_values("salary", ascending=False).head(5).iterrows()] if len(tc) else []
            lost = []
            for pid in fa:
                if self._last_team_cached(pid) == tid:
                    v = self._value_map().get(pid, -9)
                    if v > 0.5:
                        lost.append((v, L.pname(pid), L.ppos(pid)))
            lost = [dict(name=n, pos=p, war=round(v, 1)) for v, n, p in sorted(lost, reverse=True)[:4]]
            tpros = pros[pros.org == tid].head(3) if len(pros) and "org" in pros else pros.head(0)
            facts = dict(team=team.full, season=L.season, standing=st,
                         best_hitters=best_b, best_pitchers=best_p, payroll=fmt_money(payroll),
                         committed_next_year=fmt_money(next_year), expiring=expiring, free_agents_lost=lost,
                         needs=needs.get(tid, [])[:3],
                         top_prospects=[dict(name=r["name"], pos=r.pos, age=int(r.age), level=str(r.get("affiliate") or "")) for _, r in tpros.iterrows()])
            out.append(self.Story(id=f"outlook-{team.slug}-{L.season}", kind="outlook", section="Teams",
                                  priority=8 if tid == self.my else 3, date=self.today.isoformat(),
                                  author=self.staff.beat[tid], facts=facts, teams=[tid]))
        return out

    def _last_team_cached(self, pid):
        if not hasattr(self, "_lmt"):
            self._lmt = {}
        if pid not in self._lmt:
            self._lmt[pid] = self.L.last_mlb_team(pid)
        return self._lmt[pid]

    def spotlights(self) -> List:
        """Player features, only for seasons worth one: an All-Star pace or better league-wide (MVP/Cy Young pace
        for the very top), and a strong season on your own team. In season they wait until a month of games is in."""
        L = self.L
        off = self.is_offseason()
        st = getattr(self, "standings", None)
        games = int((st.w + st.l).max()) if st is not None and len(st) else 0
        if not off and games < 25:
            return []
        scale = 162 / max(games, 1) if not off else 162 / max(games, 162)
        n = int(self.cfg.get("spotlights", 8))
        pit_ids = set(self.pit[self.pit.outs > 0].player_id) if len(self.pit) and "outs" in self.pit else set()
        rows = []
        for kind, df in (("bat", self.bat), ("pit", self.pit)):
            if not len(df) or "war" not in df:
                continue
            d = df[df.team_id.isin(L.team_ids)]
            if kind == "bat" and pit_ids:  # pitchers who bat in NL parks are featured for their pitching
                d = d[~d.player_id.isin(pit_ids) | (d.pa >= 100)]
            d = d.assign(pace=d.war * scale)
            for _, r in d[d.pace >= 5.0].sort_values("war", ascending=False).head(n).iterrows():
                rows.append((float(r.war), kind, r))
            for _, r in d[(d.team_id == self.my) & (d.pace >= 3.5)].sort_values("war", ascending=False).head(2).iterrows():
                rows.append((float(r.war) + 100, kind, r))
        seen, out = set(), []
        league_wide = 0
        for war, kind, r in sorted(rows, key=lambda x: -x[0]):
            pid = int(r.player_id)
            if pid in seen:
                continue
            if war < 100:  # not your team's: only the handful of best seasons
                if league_wide >= int(self.cfg.get("spotlights_league", 5)):
                    continue
                league_wide += 1
            seen.add(pid)
            line = self.bat_line(r) if kind == "bat" else self.pit_line(r)
            p = L.player(pid) or {}
            facts = dict(player=r["name"], team=L.team(int(r.team_id))["full"], kind=kind, season=L.season,
                         offseason=off, line=line, age=p.get("age"), bats=p.get("bats"), throws=p.get("throws"),
                         career=self._career_summary(pid), rank_in_league=None)
            mine = int(r.team_id) == self.my
            out.append(self.Story(id=f"spotlight-{pid}-{L.season}" + ("" if off else f"-{self.month}"), kind="spotlight",
                                  section="Features", priority=(4.5 if mine else 3) + min(war % 100, 10) * 0.2,
                                  date=self.today.isoformat(), author=self.staff.national["columnist"],
                                  facts=facts, teams=[int(r.team_id)], players=[pid]))
        return out

    def leaders_column(self) -> List:
        L = self.L
        if not len(self.bat) or not len(self.pit):
            return []
        sub = {int(tid): int(t.sub_league_id) for tid, t in L.teams.iterrows()}
        names = L.division_names()["sub"]
        groups = {}
        qual_pa = 3.1 * max(1, int(self.standings[["w", "l"]].sum(axis=1).max() or 1))
        qual_outs = 3 * max(1, int(self.standings[["w", "l"]].sum(axis=1).max() or 1))
        for sid in sorted(set(sub.values())):
            b = self.bat[self.bat.team_id.map(sub) == sid]
            p = self.pit[self.pit.team_id.map(sub) == sid]
            qb, qp = b[b.pa >= qual_pa], p[p.outs >= qual_outs]
            cat = {}
            for col, lab, df, asc, fmt in (("avg", "Batting average", qb, False, fmt_rate), ("hr", "Home runs", b, False, int),
                                           ("rbi", "RBI", b, False, int), ("sb", "Stolen bases", b, False, int),
                                           ("ops", "OPS", qb, False, fmt_rate), ("era", "ERA", qp, True, fmt_era),
                                           ("k", "Strikeouts", p, False, int), ("w", "Wins", p, False, int), ("s", "Saves", p, False, int)):
                if len(df) and col in df:
                    top = df.sort_values(col, ascending=asc).head(3)
                    cat[lab] = [dict(name=r["name"], team=L.team(int(r.team_id))["abbr"], value=fmt(r[col])) for _, r in top.iterrows()]
            groups[names.get(sid, f"League {sid}")] = cat
        tag = str(L.season) if self.is_offseason() else self.week
        return [self.Story(id=f"leaders-{tag}", kind="leaders", section="Stats", priority=4.5, date=self.today.isoformat(),
                           author=self.staff.national["analyst"], facts=dict(final=self.is_offseason(), season=L.season, groups=groups))]

    def payroll_rankings(self) -> List:
        L = self.L
        c = L.contracts(split=True)
        if not len(c):
            return []
        c = c[(c.is_major == 1) & c.org.isin(L.team_ids)]
        tot = c.groupby("org").salary.sum().sort_values(ascending=False)
        entries = []
        for i, (tid, pay) in enumerate(tot.items()):
            tc = c[c.org == tid].sort_values("salary", ascending=False)
            st = self.standing_blurb(int(tid))
            entries.append(dict(rank=i + 1, key=L.team(int(tid))["abbr"], team=L.team(int(tid))["full"],
                                payroll=fmt_money(pay), record=st.get("record", ""),
                                biggest_contract=f"{tc.iloc[0]['name']} ({fmt_money(tc.iloc[0].salary)})" if len(tc) else ""))
        tag = str(L.season) if self.is_offseason() else self.month
        return [self.Story(id=f"payroll-{tag}", kind="payroll", section="Features", priority=3.5, date=self.today.isoformat(),
                           author=self.staff.national["fa"], facts=dict(entries=entries, season=L.season))]

    def series_preview(self) -> List:
        """Your team's next opponent, in season."""
        L = self.L
        if not self.my or self.is_offseason():
            return []
        up = L.upcoming_games(7, self.my)
        if not len(up):
            return []
        g = up.iloc[0]
        opp = int(g.away_team if g.home_team == self.my else g.home_team)
        n = 0
        for _, x in up.iterrows():
            if opp in (int(x.home_team), int(x.away_team)):
                n += 1
            else:
                break
        hit = lambda tid: [self.bat_line(r) for _, r in self.bat[self.bat.team_id == tid].sort_values("ops", ascending=False).head(2).iterrows()] if len(self.bat) else []
        facts = dict(team=L.team(self.my)["full"], opponent=L.team(opp)["full"], games=n, home=bool(g.home_team == self.my),
                     starts=fmt(g.when, "%A, %B %-d"), team_standing=self.standing_blurb(self.my),
                     opp_standing=self.standing_blurb(opp), team_hitters=hit(self.my), opp_hitters=hit(opp))
        return [self.Story(id=f"preview-{opp}-{g.when.date()}", kind="preview", section="Teams", priority=7,
                           date=self.today.isoformat(), author=self.staff.beat[self.my], facts=facts, teams=[self.my, opp])]

    def transaction_backfill(self) -> List:
        """Trades and big signings from the whole season, not just the last two weeks."""
        out = []
        saved = dict(self.cfg)
        try:
            self.cfg["trade_days"] = self.hist_days
            self.cfg["signing_days"] = self.hist_days
            self.cfg["award_days"] = self.hist_days
            self.cfg.setdefault("signing_min_total", 3_000_000)
            for fn in (self.trades, self.signings, self.awards_announced):
                for s in fn():
                    s.priority -= min((self.today - pd.Timestamp(s.date).date()).days / 30, 4)
                    out.append(s)
        finally:
            self.cfg.clear()
            self.cfg.update(saved)
        return out
