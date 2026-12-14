"""League history stories: award dynasties, Hall of Fame cases, franchise championships.

Built from each player's career timeline (the dated log on OOTP's player pages: awards, voting finishes,
All-Star picks, titles) plus year-by-year career stats. OOTP only exports pages for current players, so
retired players are missing; this is history as seen through the active rosters, plus OOTP's news feed.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from typing import List

import pandas as pd

MAJOR = ["Most Valuable Player", "Cy Young", "Rookie of the Year", "Reliever of the Year"]
AWARD_RX = re.compile(r"Wins the (\d{4}) (?:MLB|Major League Baseball) (AL|NL) (.+?) Award(?: at (\w+))?")
VOTE_RX = re.compile(r"Finished (\d+)\w* in (\d{4}) (?:MLB|Major League Baseball) (AL|NL) (.+?) Award voting")
WS_RX = re.compile(r"Wins the (\d{4}) World Series with the (.+?)[.!]")
AS_RX = re.compile(r"selected to the (\d{4}) Major League Baseball All-Star Game")
NEWS_AWARD_RX = re.compile(r"^(\S+) (.+?) of the (.+?) honored: Wins the (\d{4}) MLB (AL|NL) (.+?) Award(?: at (\w+))?")


class HistoryStories:
    # ------------------------------------------------------------------ data
    def _history(self):
        if hasattr(self, "_hist_cache"):
            return self._hist_cache
        L = self.L
        h = L.q("select * from player_history") if L.has("player_history", "player_id", "text") else pd.DataFrame(columns=["player_id", "date", "text"])
        awards, votes, titles, allstars, crowns = [], [], {}, Counter(), Counter()
        for pid, d, t in zip(h.player_id, h.date, h.text):
            m = AWARD_RX.search(t)
            if m:
                awards.append(dict(year=int(m.group(1)), league=m.group(2), award=m.group(3), pos=m.group(4), player_id=int(pid)))
                continue
            m = VOTE_RX.search(t)
            if m:
                votes.append(dict(place=int(m.group(1)), year=int(m.group(2)), league=m.group(3), award=m.group(4), player_id=int(pid)))
                continue
            m = WS_RX.search(t)
            if m:
                titles.setdefault(int(m.group(1)), m.group(2))
                continue
            if AS_RX.search(t):
                allstars[int(pid)] += 1
            elif "triple-crown" in t.lower() or "triple crown" in t.lower():
                crowns[int(pid)] += 1
        # OOTP's own news feed also announces winners (and covers anyone whose page is gone)
        for _, e in L.events("ootp_news", kinds=["award"]).iterrows():
            m = NEWS_AWARD_RX.match(e.text)
            if m:
                pids = L.find_players_in(m.group(2), 1)
                awards.append(dict(year=int(m.group(4)), league=m.group(5), award=m.group(6), pos=m.group(7),
                                   player_id=pids[0] if pids else None, name=m.group(2), team_name=m.group(3)))
        aw = pd.DataFrame(awards)
        if len(aw):
            aw["name"] = [n if isinstance(n, str) else L.pname(p) for n, p in zip(aw.get("name", [None] * len(aw)), aw.player_id)]
            aw["team_name"] = [tn if isinstance(tn, str) else self._team_in_year(p, y)
                               for tn, p, y in zip(aw.get("team_name", [None] * len(aw)), aw.player_id, aw.year)]
            aw = aw.drop_duplicates(["year", "league", "award", "pos", "name"])
        self._hist_cache = dict(awards=aw, votes=pd.DataFrame(votes), titles=titles, allstars=allstars, crowns=crowns)
        return self._hist_cache

    def _team_in_year(self, pid, year):
        """The major league team a player spent most of a season with."""
        L = self.L
        if pid is None or pd.isna(pid):
            return ""
        best, most = None, -1
        for kind, col in (("bat", "pa"), ("pit", "outs")):
            c = L.careers_all(kind).get(int(pid))
            if c is None:
                continue
            r = c[(c.year == year) & (c.league_id == L.league_id)]
            for _, x in r.iterrows():
                if x[col] > most:
                    best, most = int(x.team_id), x[col]
        t = L.team(best) if best is not None else None
        return t["full"] if t else ""

    def _career_war(self, pid):
        """(career WAR, best-7-seasons WAR, seasons, per-season WAR list) in the main league."""
        allw = getattr(self, "_cw_all", None)
        if allw is None:  # every player's main-league WAR by season, summed once for the whole league
            L = self.L
            allw = defaultdict(lambda: defaultdict(float))
            for kind in ("bat", "pit"):
                c = L.careers_frame(kind)
                if len(c) and "war" in c:
                    c = c[c.league_id == L.league_id]
                    for (p, y), w in c.groupby(["player_id", "year"]).war.sum().items():
                        allw[int(p)][int(y)] += float(w or 0)
            self._cw_all = allw
        by_year = allw.get(int(pid), {})
        seasons = sorted(by_year.items())
        vals = sorted((w for _, w in seasons), reverse=True)
        return sum(by_year.values()), sum(vals[:7]), len(seasons), seasons

    # ------------------------------------------------------------------ award history / dynasties
    def award_history(self) -> List:
        H = self._history()
        aw = H["awards"]
        if not len(aw):
            return []
        out = []
        for (award, league), g in aw[aw.award.isin(MAJOR) & aw.pos.isna()].groupby(["award", "league"]):
            g = g.sort_values("year", ascending=False)
            recent = g[g.year > self.L.season - 10]
            if len(recent) < 3:
                continue
            counts = Counter(recent.team_name)
            repeat = Counter(g.name)
            top_team, top_n = counts.most_common(1)[0]
            multi = [dict(name=n, wins=c, years=sorted(int(y) for y in g[g.name == n].year)) for n, c in repeat.most_common() if c >= 2]
            if top_n < 3 and not multi:
                continue
            tid = self._tid(top_team)
            lg = "American League" if league == "AL" else "National League"
            latest, y0, streak = g.team_name.iloc[0], int(g.year.iloc[0]), 0
            for y, t in zip(g.year, g.team_name):  # newest first: consecutive seasons won by the latest winner's team
                if t == latest and int(y) == y0 - streak:
                    streak += 1
                else:
                    break
            facts = dict(award=award, league=lg, seasons_covered=f"{int(recent.year.min())}-{int(recent.year.max())}",
                         winners=[dict(year=int(r.year), name=r["name"], team=r.team_name) for _, r in g.head(12).iterrows()],
                         team_counts=[dict(team=t, wins=n) for t, n in counts.most_common(5)],
                         leader=dict(team=top_team, wins=top_n, of=len(recent)),
                         current_team_streak=dict(team=g.team_name.iloc[0], years=streak),
                         multiple_winners=multi[:5])
            mine = tid == self.my
            out.append(self.Story(id=f"awardhist-{award}-{league}-{self.L.season}", kind="award_history", section="History",
                                  priority=5.5 + (3 if mine else 0) + (1 if top_n >= 5 else 0), date=self.today.isoformat(),
                                  author=self.staff.national["columnist"], facts=facts,
                                  teams=[t for t in (self._tid(x) for x in counts) if t][:5],
                                  players=[int(p) for p in g.player_id.dropna().head(10)]))
        return out

    # ------------------------------------------------------------------ Hall of Fame watch
    def hof_candidates(self) -> pd.DataFrame:
        if hasattr(self, "_hof"):
            return self._hof
        L = self.L
        H = self._history()
        aw = H["awards"]
        active = L.players[(L.players.retired == 0)]
        active_ids = set(active.player_id)
        rows = []
        cand = set(L.careers_all("bat")) | set(L.careers_all("pit"))
        for pid in cand:
            war, peak, n, seasons = self._career_war(pid)
            if war < 20 and not (n >= 3 and peak >= 18):
                continue
            p = L.player(pid)
            if not p or pid not in active_ids:
                continue
            mine = aw[aw.player_id == pid] if len(aw) else aw
            cnt = Counter(mine.award) if len(mine) else Counter()
            mvp, cy, roy = cnt.get("Most Valuable Player", 0), cnt.get("Cy Young", 0), cnt.get("Rookie of the Year", 0)
            gg, ss = cnt.get("Gold Glove", 0), cnt.get("Silver Slugger", 0)
            asg = H["allstars"].get(pid, 0)
            crowns = H["crowns"].get(pid, 0)
            jaws = (war + peak) / 2
            age = float(p.get("age") or 30)
            recent = [w for y, w in seasons[-3:]]
            rate = max(0.0, sum(recent) / max(1, len(recent)))
            proj = war
            for k in range(max(0, int(39 - age))):
                proj += rate * (0.88 ** (k + max(0, age - 30)))
            score = jaws + 6 * mvp + 5 * cy + 1.0 * asg + 0.4 * gg + 0.3 * ss + 4 * crowns + 1 * roy
            proj_score = (proj + max(peak, min(proj, peak + rate * 2))) / 2 + 6 * mvp + 5 * cy + 1.0 * asg + 4 * crowns
            pitcher = p.get("position") == 1
            tier = ("Lock" if score >= 62 else "Strong case" if score >= 52 else
                    "On track" if proj_score >= 58 and age <= 31 else "Building a case" if proj_score >= 50 else None)
            if not tier:
                continue
            rows.append(dict(player_id=int(pid), name=p["name"], pos=p.get("pos"), age=int(age), team_id=p.get("team_id"),
                             pitcher=pitcher, war=round(war, 1), peak7=round(peak, 1), jaws=round(jaws, 1),
                             seasons=n, mvp=mvp, cy=cy, roy=roy, allstar=asg, gold_gloves=gg, silver_sluggers=ss,
                             triple_crowns=crowns, projected_war=round(proj, 1), score=round(score, 1),
                             projected_score=round(proj_score, 1), tier=tier, best_seasons=sorted(seasons, key=lambda x: -x[1])[:3]))
        df = pd.DataFrame(rows)
        if len(df):
            df["rank_key"] = df.score * 0.7 + df.projected_score * 0.3
            df = df.sort_values("rank_key", ascending=False).reset_index(drop=True)
        self._hof = df
        return df

    def _career_lines(self, pid, pitcher):
        L = self.L
        c = L.careers_all("pit" if pitcher else "bat").get(int(pid))
        if c is None:
            return {}
        c = c[c.league_id == L.league_id]
        s = c.sum(numeric_only=True)
        if pitcher:
            outs = s.get("outs", 0) or 1
            return dict(w=int(s.get("w", 0)), l=int(s.get("l", 0)), era=f"{s.get('er', 0) * 27 / outs:.2f}", k=int(s.get("k", 0)),
                        ip=int(outs // 3), sv=int(s.get("s", 0)))
        ab = s.get("ab", 0) or 1
        return dict(hits=int(s.get("h", 0)), hr=int(s.get("hr", 0)), rbi=int(s.get("rbi", 0)), sb=int(s.get("sb", 0)),
                    avg=f"{s.get('h', 0) / ab:.3f}".lstrip("0"),
                    ops=f"{(s.get('h', 0) + s.get('bb', 0) + s.get('hp', 0)) / max(1, s.get('pa', 0)) + s.get('tb', 0) / ab:.3f}".lstrip("0"))

    def hof_watch(self) -> List:
        L = self.L
        df = self.hof_candidates()
        if not len(df):
            return []
        out = []
        entries = []
        order = {"Lock": 0, "Strong case": 1, "On track": 2}
        top = df.head(int(self.cfg.get("hof_list_size", 20))).reset_index(drop=True)
        top = top.assign(_t=top.tier.map(order).fillna(3), _i=range(len(top))).sort_values(["_t", "_i"]).reset_index(drop=True)
        for i, r in top.iterrows():
            team = L.team(r.team_id) if pd.notna(r.team_id) else None
            entries.append(dict(rank=i + 1, key=r["name"], player=r["name"], position=r.pos, age=r.age,
                                team=team["full"] if team else "Free agent", tier=r.tier, war=r.war, peak7=r.peak7,
                                jaws=r.jaws, projected_war=r.projected_war,
                                hardware=self._hardware(r)))
        out.append(self.Story(id=f"hofwatch-{L.season}", kind="hof_watch", section="History", priority=7, date=self.today.isoformat(),
                              author=self.staff.national["columnist"], facts=dict(season=L.season, entries=entries),
                              players=[int(p) for p in df.player_id.head(20)]))
        picks = df.head(int(self.cfg.get("hof_cases", 10)))
        picks = pd.concat([picks, df[df.team_id == self.my].head(3)]).drop_duplicates("player_id")
        for _, r in picks.iterrows():
            team = L.team(r.team_id) if pd.notna(r.team_id) else None
            facts = dict(player=r["name"], position=r.pos, age=r.age, team=team["full"] if team else "free agent",
                         tier=r.tier, seasons=int(r.seasons), war=r.war, peak7=r.peak7, jaws=r.jaws, projected_war=r.projected_war,
                         hardware=self._hardware(r), best_seasons=[dict(year=y, war=round(w, 1)) for y, w in r.best_seasons],
                         career=self._career_lines(r.player_id, r.pitcher), pitcher=bool(r.pitcher),
                         benchmarks=dict(typical_hall_of_famer_war=60 if not r.pitcher else 65, typical_jaws=55))
            mine = pd.notna(r.team_id) and int(r.team_id) == self.my
            out.append(self.Story(id=f"hofcase-{r.player_id}-{L.season}", kind="hof_case", section="History",
                                  priority=5 + (2.5 if mine else 0) + min(r.score, 90) / 40, date=self.today.isoformat(),
                                  author=self.staff.national["columnist"], facts=facts,
                                  teams=[int(r.team_id)] if pd.notna(r.team_id) and int(r.team_id) in L.team_ids else [],
                                  players=[int(r.player_id)]))
        return out

    @staticmethod
    def _hardware(r):
        bits = []
        for col, one, many in (("mvp", "MVP", "MVPs"), ("cy", "Cy Young", "Cy Youngs"), ("roy", "Rookie of the Year", "Rookie of the Year"),
                               ("allstar", "All-Star selection", "All-Star selections"), ("gold_gloves", "Gold Glove", "Gold Gloves"),
                               ("silver_sluggers", "Silver Slugger", "Silver Sluggers"), ("triple_crowns", "Triple Crown", "Triple Crowns")):
            n = int(r[col])
            if n:
                bits.append(f"{n} {one if n == 1 else many}" if col != "roy" else one)
        return bits

    # ------------------------------------------------------------------ franchise history
    def franchise_history(self) -> List:
        L = self.L
        H = self._history()
        titles = H["titles"]
        aw = H["awards"]
        out = []
        by_team = defaultdict(list)
        for y, t in titles.items():
            by_team[t].append(y)
        teams = {L.team(self.my)["full"]} if self.my else set()
        teams |= {t for t, ys in by_team.items() if len(ys) >= 2}
        for tname in teams:
            tid = self._tid(tname)
            if not tid:
                continue
            ta = aw[(aw.team_name == tname) & aw.award.isin(MAJOR) & aw.pos.isna()] if len(aw) else aw
            hof = self.hof_candidates()
            facts = dict(team=tname, titles=sorted(by_team.get(tname, [])), champions_known=dict(sorted(titles.items())),
                         major_awards=[dict(year=int(r.year), award=r.award, league=r.league, name=r["name"]) for _, r in ta.sort_values("year").iterrows()] if len(ta) and "year" in ta else [],
                         award_counts=dict(Counter(ta.award)) if len(ta) else {},
                         current_standing=self.standing_blurb(tid),
                         hall_of_fame_track=[dict(name=r["name"], tier=r.tier, war=r.war) for _, r in hof[hof.team_id == tid].head(4).iterrows()] if len(hof) else [])
            if not facts["titles"] and len(facts["major_awards"]) < 3:
                continue
            out.append(self.Story(id=f"franchise-{tid}-{L.season}", kind="franchise", section="History",
                                  priority=(8 if tid == self.my else 4.5), date=self.today.isoformat(),
                                  author=self.staff.beat.get(tid) or self.staff.national["columnist"], facts=facts, teams=[tid]))
        if titles:
            ent = [dict(rank=i + 1, key=str(y), team=f"{y}: {t}", champion=t, year=y) for i, (y, t) in enumerate(sorted(titles.items(), reverse=True))]
            out.append(self.Story(id=f"champions-{L.season}", kind="champions", section="History", priority=4, date=self.today.isoformat(),
                                  author=self.staff.national["columnist"], facts=dict(entries=ent),
                                  teams=[t for t in {self._tid(x) for x in titles.values()} if t]))
        return out
