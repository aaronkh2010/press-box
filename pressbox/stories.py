"""Find the stories worth writing in the current state of the league.

Each Story carries a `facts` dict: everything the writer is allowed to say. The numbers,
projections and rumor pairings are all computed here in code; Claude only writes prose.
"""
from __future__ import annotations

from .compat import fmt

import hashlib
import os
import re
from pathlib import Path
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import List, Optional

import numpy as np
import pandas as pd

from .stats import batting_line, fmt_era, fmt_money, fmt_rate, pitching_line
from .stories_more import MoreStories
from .stories_history import HistoryStories
from .analysis import Analysis, Enrich, Targets
from .xstats import XStats
from .stories_season import SeasonStories
from .stories_prospects import ProspectStories
from . import box_feats
from .stories_playerpr import PlayerRankStories
from .stories_allstar import AllStarStories
from .stories_postseason import PostseasonStories

MILESTONES = {
    "bat": {"hr": [100, 200, 300, 400, 500, 600], "h": [1000, 1500, 2000, 2500, 3000], "rbi": [1000, 1500, 2000],
            "sb": [200, 300, 400, 500]},
    "pit": {"w": [100, 150, 200, 250, 300], "k": [1000, 1500, 2000, 2500, 3000], "s": [100, 200, 300, 400]},
}
POS_GROUPS = ["C", "1B", "2B", "3B", "SS", "LF", "CF", "RF", "DH", "SP", "RP"]


@dataclass
class Story:
    id: str
    kind: str
    section: str
    priority: float
    date: str
    author: dict
    facts: dict
    teams: List[int] = field(default_factory=list)
    players: List[int] = field(default_factory=list)
    game_id: Optional[int] = None


def _h(text) -> str:
    """Stable short id (Python's hash() changes every run, which would break the article cache)."""
    return hashlib.md5(str(text).encode()).hexdigest()[:10]


def _r(x, n=3):
    if x is None or (isinstance(x, float) and np.isnan(x)):
        return None
    return int(round(float(x))) if n == 0 else round(float(x), n)


class StoryFinder(MoreStories, HistoryStories, Analysis, Enrich, Targets, XStats, SeasonStories, ProspectStories, PlayerRankStories,
                  AllStarStories, PostseasonStories):
    Story = None  # set below, after Story is defined
    _h = staticmethod(lambda t: _h(t))

    def __init__(self, league, staff, config):
        self.L = league
        self.staff = staff
        self.cfg = config
        self.today = league.today
        self.standings = league.standings()
        self.st = self.standings.set_index("team_id") if len(self.standings) else pd.DataFrame()
        self.bat = league.season_stats("bat")
        self.pit = league.season_stats("pit")
        self.week = f"{self.today.isocalendar()[0]}-W{self.today.isocalendar()[1]:02d}"
        self.month = self.today.strftime("%Y-%m")
        # weekly pieces: one a week in season; over the winter, one for the whole offseason (or one a month for trade talk)
        self.period = self.week
        self.period_talk = self.week
        self._more_init()
        if self.is_offseason():
            self.period = f"{league.season}-offseason"
            self.period_talk = self.month

    # ---------------------------------------------------------------- helpers
    def regular_bats(self, tid) -> pd.DataFrame:
        """A club's everyday hitters: no pitchers (unless they really hit, two-way players), and enough plate
        appearances to mean something (40% of the club's leader, 30 at least)."""
        b = self.bat[self.bat.team_id == tid] if len(self.bat) else self.bat
        if not len(b):
            return b
        pit_ids = set(self.pit[self.pit.outs > 0].player_id) if len(self.pit) else set()
        b = b[~b.player_id.isin(pit_ids) | (b.pa >= 100)]
        return b[b.pa >= max(30, 0.4 * (b.pa.max() if len(b) else 0))]

    def team_label(self, tid):
        t = self.L.team(tid) or {}
        rec = ""
        if len(self.st) and tid in self.st.index:
            r = self.st.loc[tid]
            rec = f"{int(r.w)}-{int(r.l)}"
        return {"team": t.get("full", f"Team {tid}"), "abbr": t.get("abbr", ""), "record": rec}

    def standing_blurb(self, tid):
        memo = self.__dict__.setdefault("_sb_memo", {})
        if tid not in memo:
            memo[tid] = self._standing_blurb(tid)
        return dict(memo[tid])

    def _standing_blurb(self, tid):
        if not len(self.st) or tid not in self.st.index:
            return {}
        r = self.st.loc[tid]
        dn = self.L.division_names()
        div = dn["div"].get((int(r.sub_league_id), int(r.division_id)), "division")
        sub = dn["sub"].get(int(r.sub_league_id), "")
        div_rank = int((self.standings[(self.standings.sub_league_id == r.sub_league_id) &
                                       (self.standings.division_id == r.division_id)].pct > r.pct).sum()) + 1
        return dict(record=f"{int(r.w)}-{int(r.l)}", division=f"{sub} {div}".strip(), division_rank=div_rank,
                    games_back=float(r.gb), run_diff=int(r.rd), last10=r.l10, streak=r.streak,
                    games_left=int(r.games_left))

    def _season_streaks(self) -> dict:
        """{tid: (longest winning streak, longest losing streak)} this season so far."""
        if hasattr(self, "_ss"):
            return self._ss
        g = self.L.scored_games(regular_only=True)
        g = g[g.when.dt.year == self.L.season] if len(g) else g
        out = {}
        for tid in self.L.team_ids:
            tg = g[(g.home_team == tid) | (g.away_team == tid)]
            bw = bl = cw = cl = 0
            for won in (tg.winner == tid).values:
                cw, cl = (cw + 1, 0) if won else (0, cl + 1)
                bw, bl = max(bw, cw), max(bl, cl)
            out[int(tid)] = (bw, bl)
        self._ss = out
        return out

    def _streak_note(self, tid) -> str:
        sk = (self.standing_blurb(tid) or {}).get("streak") or ""
        if not sk[1:].isdigit() or int(sk[1:]) < 6:
            return ""
        n, i = int(sk[1:]), 0 if sk[0] == "W" else 1
        ss = self._season_streaks()
        others = max((v[i] for t, v in ss.items() if t != int(tid)), default=0)
        own = ss.get(int(tid), (0, 0))[i]
        kind = "winning" if i == 0 else "losing"
        if n > others:
            return f"it's the longest {kind} streak in baseball this season"
        if n == others:
            return f"that ties the longest {kind} streak in baseball this season"
        if n >= own:
            return f"it's their longest {kind} streak of the season"
        return ""

    def bat_line(self, r):
        return dict(name=r["name"], pos=r.get("pos", ""), team=self.team_label(r["team_id"])["team"],
                    slash=f"{fmt_rate(r['avg'])}/{fmt_rate(r['obp'])}/{fmt_rate(r['slg'])}", hr=int(r["hr"]),
                    rbi=int(r["rbi"]), sb=int(r["sb"]), pa=int(r["pa"]), ops=fmt_rate(r["ops"]),
                    war=_r(r.get("war"), 1) if "war" in r and r.get("war") else None, live=self._live())

    def _live(self):
        """True while this season's games are still being played (stats are a work in progress)."""
        if not hasattr(self, "_live_cache"):
            # regular-season games in the last 10 days (covers the All-Star break), and the playoffs haven't started
            g = self.L.scored_games()
            reg = g[g.game_type == 0] if "game_type" in g.columns else g
            live = len(reg) > 0 and (self.today - reg.when.max().date()).days <= 10
            if live and len(g) > len(reg):
                live = not (g[(g.game_type != 0) & (g.when > reg.when.max())].shape[0] > 0)
            self._live_cache = bool(live)
        return self._live_cache

    def pit_line(self, r):
        return dict(name=r["name"], team=self.team_label(r["team_id"])["team"], ip=r["ipd"], era=fmt_era(r["era"]),
                    whip=_r(r["whip"], 2), k=int(r["k"]), bb=int(r["bb"]), w=int(r["w"]), l=int(r["l"]), sv=int(r["s"]),
                    war=_r(r.get("war"), 1) if "war" in r and r.get("war") else None, live=self._live())

    def is_offseason(self):
        g = self.L.scored_games()
        return not len(g) or (self.today - g.when.max().date()).days > 10

    # ---------------------------------------------------------------- all
    # weekly pieces: in season, each covers games through Sunday and runs Monday (see weekly_editions)
    WEEKLY_FNS = ("beat_notebooks", "power_rankings", "trade_rumors", "races", "hot_cold", "leaders_column",
                  "xstats_report", "player_power_rankings")

    def weekly_editions(self, max_weeks=30) -> List[Story]:
        """One edition of every weekly piece per completed week, as the league stood that Sunday, dated Monday.
        Weeks already in the archive are skipped, so a long sim only costs the weeks it skipped over."""
        import json as _json
        from datetime import timedelta as _td
        from .league import as_of
        L = self.L
        g = L.scored_games(regular_only=True)
        g = g[g.when.dt.year == L.season] if len(g) else g
        if not len(g):
            return []
        first, last = g.when.min().date(), g.when.max().date()
        arch = {}
        f = Path(L.db_path).parent / "articles.json"
        if f.exists():
            try:
                arch = _json.loads(f.read_text())
            except ValueError:
                arch = {}
        sun = first + _td(days=(6 - first.weekday()))
        sundays = []
        while sun < min(self.today, last + _td(days=1)):
            sundays.append(sun)
            sun += _td(days=7)
        out = []
        for s in sundays[-max_weeks:]:
            if (s - first).days < 6:
                continue  # need a full week of games for the first edition
            wk = f"{s.isocalendar()[0]}-W{s.isocalendar()[1]:02d}"
            monday = (s + _td(days=1)).isoformat()
            have = arch.get(f"power-{wk}")
            if have and have.get("date") == monday and have.get("v") == 2:
                continue
            ed = type(self)(as_of(L, s), self.staff, self.cfg)
            stories = []
            for name in self.WEEKLY_FNS:
                try:
                    stories += getattr(ed, name)()
                except Exception as e:
                    print(f"  ! {wk} {name} skipped: {type(e).__name__}: {e}")
            try:
                ed.enrich(stories)
            except Exception:
                pass
            for st in stories:
                st.date = monday
                st.facts["_edition"] = wk
            out += stories
        return out

    def find(self) -> List[Story]:
        out: List[Story] = []
        weekly = not self.is_offseason()
        if weekly:
            try:
                eds = self.weekly_editions()
            except Exception as e:
                import traceback
                print(f"  ! weekly editions skipped: {type(e).__name__}: {e}")
                if os.environ.get("PRESSBOX_DEBUG"):
                    traceback.print_exc()
                eds = []
        for fn in (self.recaps, self.recap_archive, self.beat_notebooks, self.team_outlooks, self.series_preview,
                   self.power_rankings, self.trade_rumors, self.free_agency, self.transaction_backfill,
                   self.awards_watch, self.races, self.hot_cold, self.prospects, self.milestones, self.feats,
                   self.weekly_honors, self.injury_news, self.roster_moves, self.front_office, self.spotlights,
                   self.leaders_column, self.xstats_report, self.payroll_rankings, self.daily_roundup,
                   self.award_history, self.hof_watch, self.franchise_history,
                   self.draft_coverage, self.preseason_coverage, self.projection_check,
                   self.prospect_coverage, self.draft_preview, self.box_feat_stories, self.player_power_rankings,
                   self.allstar_coverage, self.postseason_coverage):
            if weekly and fn.__name__ in self.WEEKLY_FNS:
                continue
            try:
                out += fn()
            except Exception as e:  # one broken story type shouldn't kill the build
                import traceback
                print(f"  ! skipped {fn.__name__}: {type(e).__name__}: {e}")
                if os.environ.get("PRESSBOX_DEBUG"):
                    traceback.print_exc()
        try:
            self._gf_save()
        except Exception as e:
            print(f"  ! couldn't save the game cache: {type(e).__name__}: {e}")
        seen, uniq = set(), []
        for st in out:
            if st.id not in seen:
                seen.add(st.id)
                uniq.append(st)
        try:
            self._tag_fv(uniq)
        except Exception as e:
            print(f"  ! FV tags skipped: {type(e).__name__}: {e}")
        try:
            self.enrich(uniq)
        except Exception as e:
            print(f"  ! analysis skipped: {type(e).__name__}: {e}")
        if weekly:
            uniq += [s for s in eds if s.id not in seen]  # already analyzed as of their own week
        return uniq

    FV_KINDS = {"prospects", "top_prospects", "team_prospects", "prospect_risers", "farm_rankings", "draft_board",
                "mock_draft", "draft", "draft_top_pick", "draft_grades", "draft_class", "draft_steals"}

    def _fv_of(self, pid):
        try:
            f = self.player_fv(int(pid)) if pid else None
        except Exception:
            f = None
        return f.get("fv") if f else None

    def _tag_fv(self, stories):
        """Every prospect and draft story lists FV next to each prospect: on the entry, and on any nested player."""
        for st in stories:
            if st.kind not in self.FV_KINDS:
                continue
            fvmap = {}

            def walk(x):
                if isinstance(x, dict):
                    pid = x.get("pid") or x.get("player_id")
                    nm = x.get("player") or x.get("name")
                    if pid and isinstance(nm, str):
                        if x.get("fv") is None:
                            fv = self._fv_of(pid)
                            if fv is not None:
                                x["fv"] = fv
                        if x.get("fv") is not None:
                            fvmap[nm] = int(x["fv"])
                    for v in x.values():
                        walk(v)
                elif isinstance(x, list):
                    for v in x:
                        walk(v)
            walk(st.facts)
            if fvmap:
                st.facts["fv_names"] = fvmap

    # ---------------------------------------------------------------- game recaps
    # ---------------------------------------------------------------- game facts cache
    # A final game's box score, notes and key moments never change, and working them out for every game in the
    # archive was the slowest part of a build. They're kept on disk between builds (keyed by game, date and score,
    # and thrown away whenever the code that makes them changes). Records and standings are always recomputed.
    _GF_SOURCES = ("stories.py", "box_feats.py", "game_oddities.py", "pbp.py", "stats.py", "league.py", "html_incremental.py")

    def _gf_store(self):
        if getattr(self, "_gf", None) is None:
            import hashlib
            import pickle
            here = Path(__file__).parent
            ver = hashlib.md5(b"".join((here / f).read_bytes() for f in self._GF_SOURCES if (here / f).exists())).hexdigest()
            path = Path(self.L.db_path).parent / "game_facts.cache"
            data = {}
            try:
                saved = pickle.loads(path.read_bytes())
                if saved.get("version") == ver:
                    data = saved["facts"]
            except Exception:
                pass
            self._gf = dict(path=path, version=ver, facts=data, used=set(), dirty=False)
        return self._gf

    def _gf_save(self):
        st = getattr(self, "_gf", None)
        if not st:
            return
        keep = {k: v for k, v in st["facts"].items() if k in st["used"]}
        if not st["dirty"] and len(keep) == len(st["facts"]):
            return
        import pickle
        tmp = st["path"].with_suffix(".tmp")
        tmp.write_bytes(pickle.dumps(dict(version=st["version"], facts=keep)))
        tmp.replace(st["path"])

    def game_facts(self, g) -> dict:
        L = self.L
        import pickle
        st = self._gf_store()
        key = f"{int(g.game_id)}|{g.when.date().isoformat()}|{int(g.away_runs)}-{int(g.home_runs)}|{int(g.innings)}"
        st["used"].add(key)
        blob = st["facts"].get(key)
        if blob is not None:
            f = pickle.loads(blob)
        else:
            f = self._game_facts(g)
            # a game whose play-by-play log hadn't arrived yet gets another try next build
            # (a walk-off with no hitter named yet is never stored: its box-score details may arrive with a later import)
            if f.get("moments") is not None or ((self.today - g.when.date()).days > 2 and "walk-off win" not in f.get("notable", [])):
                st["facts"][key] = pickle.dumps(f)
                st["dirty"] = True
        away, home = int(g.away_team), int(g.home_team)
        f["away"] = dict(f["away"], **self.team_label(away))
        f["home"] = dict(f["home"], **self.team_label(home))
        f["winner_standing"] = self.standing_blurb(int(g.winner))
        f["loser_standing"] = self.standing_blurb(int(g.loser))
        try:
            from . import game_context
            f["context"] = game_context.for_game(L, g)
        except Exception:
            f["context"] = []
        return f

    def _walkoff_from_box(self, g, bb, pb):
        """No play-by-play log (OOTP's online-league mode writes box scores only): the box score's home-run notes
        still say who ended it when a home run in the home team's last at-bat put them ahead."""
        L = self.L
        if "box_hr" not in L.tables:
            return None
        try:
            hrs = L.q("select * from box_hr where game_id = ? and team_id = ?", (int(g.game_id), int(g.home_team)))
        except Exception:
            return None
        last = int(g.innings)
        hrs = hrs[hrs.inning == last] if len(hrs) else hrs
        if not len(hrs):
            return None
        h = hrs.sort_values("outs").iloc[-1]  # the last one hit in the inning ended the game
        runs = int(h.runners_on) + 1
        home_after, away = int(g.home_runs), int(g.away_runs)
        home_before = home_after - runs
        if not (home_before <= away < home_after):
            return None
        name = L.pname(int(h.player_id)) if hasattr(L, "pname") else ""
        if not name and len(bb):
            m = bb[bb.player_id == int(h.player_id)]
            name = str(m["name"].iloc[0]) if len(m) else ""
        if not name:
            return None
        pitcher = str(h.pitcher)
        if len(pb):  # "B. Duensing" -> "Brian Duensing"
            sur = pitcher.split(". ", 1)[-1]
            m = pb[(pb.team_id == int(g.away_team)) & pb["name"].str.endswith(" " + sur)]
            if len(m) == 1:
                pitcher = str(m["name"].iloc[0])
        noun = {1: "solo homer", 2: "two-run homer", 3: "three-run homer", 4: "grand slam"}[min(runs, 4)]
        go = dict(batter=name, batter_id=int(h.player_id), kind="hr", noun=noun,
                  verb="hit a grand slam" if runs >= 4 else f"hit a {noun}", by_batter=True, pitcher=pitcher,
                  inning=last, side="home", two_outs=int(h.outs) == 2, outs_before=int(h.outs),
                  before=dict(away=away, home=home_before), after=dict(away=away, home=home_after))
        return dict(winner="home", loser="away", go_ahead=go, walkoff=True, from_box=True)

    def _game_facts(self, g) -> dict:
        L = self.L
        bb = L.box_batting(g.game_id)
        pb = L.box_pitching(g.game_id)
        ls = L.linescore(g.game_id)
        home, away = int(g.home_team), int(g.away_team)
        winner = int(g.winner)
        notes = []
        if g.innings > 9:
            notes.append(f"extra innings ({int(g.innings)})")
        if min(g.home_runs, g.away_runs) == 0:
            notes.append("shutout")
        if abs(g.home_runs - g.away_runs) >= 8:
            notes.append("blowout")
        if ls.get("home") and ls.get("away") and winner == home:
            h = [x for x in ls["home"] if x != ""]
            a = [x for x in ls["away"] if x != ""]
            if len(h) >= 9 and h[-1] and sum(h[:-1]) <= sum(a):
                notes.append("walk-off win")
        if ls.get("home") and ls.get("away"):
            max_deficit, hs, as_ = 0, 0, 0
            for i in range(min(len(ls["home"]), len(ls["away"]))):
                as_ += ls["away"][i] or 0
                hs += ls["home"][i] or 0
                deficit = (as_ - hs) if winner == home else (hs - as_)
                max_deficit = max(max_deficit, deficit)
            if max_deficit >= 3:
                notes.append(f"comeback from {max_deficit} runs down")
        for side, hits in (("home", g.home_hits), ("away", g.away_hits)):
            if hits == 0:
                pitcher_team = away if side == "home" else home
                notes.append(f"NO-HITTER thrown by the {L.team(pitcher_team)['full']}")
        stars = []
        if len(bb):
            bb = bb.copy()
            bb["gscore"] = bb.h + bb.hr * 2 + bb.rbi + bb.r * 0.5 + bb.bb * 0.3 + bb.sb * 0.5
            for _, r in bb.sort_values("gscore", ascending=False).head(4).iterrows():
                if r.gscore >= 2:
                    stars.append(dict(name=r["name"], team=L.team(r.team_id)["full"], line=batting_line(r)))
        pitchers = []
        if len(pb):
            for _, r in pb.iterrows():
                dec = "W" if r.w else "L" if r.l else "S" if r.s else ""
                if r.gs or dec or r.k >= 8:
                    pitchers.append(dict(name=r["name"], team=L.team(r.team_id)["full"], starter=bool(r.gs),
                                         decision=dec, line=pitching_line(r)))
        feats = box_feats.detect(L, g, bb, pb) if len(bb) or len(pb) else []
        for x in feats:
            x["team"] = (L.team(x["team_id"]) or {}).get("full", "") if x.get("team_id") else ""
        if any(f["kind"] in ("no_hitter", "perfect", "combined_no_hitter") for f in feats):
            notes = [n for n in notes if not n.startswith("NO-HITTER")]
        notes += [f["text"] for f in feats if f["pri"] >= 2.5]
        try:
            from . import pbp
            km = pbp.game_moments(L.db_path, g.game_id, L.team(away)["full"], L.team(home)["full"],
                                  (int(g.away_runs), int(g.home_runs)))
        except Exception:
            km = None
        if km is None and "walk-off win" in notes:
            km = self._walkoff_from_box(g, bb, pb)
        return dict(
            feats=feats, moments=km,
            date=fmt(g.when, "%A, %B %-d, %Y"),
            away=dict(self.team_label(away), runs=int(g.away_runs), hits=int(g.away_hits), errors=int(g.away_err)),
            home=dict(self.team_label(home), runs=int(g.home_runs), hits=int(g.home_hits), errors=int(g.home_err)),
            winner=L.team(winner)["full"], innings=int(g.innings), attendance=int(g.get("attendance", 0) or 0),
            line_score=ls, notable=notes, star_performers=stars, pitchers=pitchers,
            winner_standing=self.standing_blurb(winner), loser_standing=self.standing_blurb(int(g.loser)),
            game_type=("futures game" if "Future" in (L.team(winner) or {}).get("full", "") else "all-star game")
                      if L.is_allstar_game(g) else
                      {0: "regular season", 2: "spring training", 3: "postseason"}.get(int(g.get("game_type", 0) or 0), "exhibition"),
            ootp_wire_story=(str(g.get("recap_title") or "") + ". " + str(g.get("recap_text") or ""))[:1500] if g.get("recap_text") else None,
        )

    def recaps(self) -> List[Story]:
        L = self.L
        days = int(self.cfg.get("recap_days", 3))
        games = L.scored_games(start=self.today - timedelta(days=days), end=self.today)
        out = []
        for _, g in games.iterrows():
            home, away, winner = int(g.home_team), int(g.away_team), int(g.winner)
            facts = self.game_facts(g)
            if int(g.get("game_type", 0) or 0) == 3:
                ps = self.ps_game(g.game_id)
                if ps:
                    facts = dict(facts, ps=ps)
            pri = 2.0 + len(facts["notable"]) * 1.5 - (self.today - g.when.date()).days * 0.5
            pri += max([c["pri"] for c in facts.get("context") or []] + [0]) * 0.4
            mine = L.human_team_id in (home, away)
            if mine:
                pri += 6
            writer_team = L.human_team_id if mine else winner
            out.append(Story(id=f"recap-{g.game_id}", kind="recap", section="Scores", priority=pri,
                             date=g.when.date().isoformat(), author=self.staff.beat.get(writer_team) or self.staff.national["columnist"],
                             facts=facts, teams=[away, home], game_id=int(g.game_id)))
        return out

    # ---------------------------------------------------------------- beat notebooks
    def beat_notebooks(self) -> List[Story]:
        if self.is_offseason():
            return []
        L = self.L
        hot_b = L.stretch("bat", 14, min_pa=20)
        hot_p = L.stretch("pit", 14, min_outs=15)
        inj = L.injuries()
        out = []
        for tid, team in L.teams.iterrows():
            recent = L.scored_games(start=self.today - timedelta(days=7), end=self.today, team_id=tid)
            results = []
            for _, g in recent.iterrows():
                opp = g.away_team if g.home_team == tid else g.home_team
                us = g.home_runs if g.home_team == tid else g.away_runs
                them = g.away_runs if g.home_team == tid else g.home_runs
                results.append(f"{fmt(g.when, '%-m/%-d')} {'vs' if g.home_team == tid else '@'} "
                               f"{L.team(opp)['abbr']}: {'W' if us > them else 'L'} {int(us)}-{int(them)}")
            tb = hot_b[hot_b.team_id == tid] if len(hot_b) else hot_b
            tp = hot_p[hot_p.team_id == tid] if len(hot_p) else hot_p
            hot = [f"{r['name']}: {fmt_rate(r.avg)}/{fmt_rate(r.obp)}/{fmt_rate(r.slg)}, {int(r.hr)} HR, {int(r.rbi)} RBI in last 14 days"
                   for _, r in tb.sort_values("ops", ascending=False).head(2).iterrows()] if len(tb) else []
            cold = [f"{r['name']}: {fmt_rate(r.avg)}/{fmt_rate(r.obp)}/{fmt_rate(r.slg)} in last 14 days ({int(r.pa)} PA)"
                    for _, r in tb.sort_values("ops").head(1).iterrows() if r.ops < 0.600] if len(tb) else []
            arms = [f"{r['name']}: {fmt_era(r.era)} ERA, {r.ipd} IP, {int(r.k)} K in last 14 days"
                    for _, r in tp.sort_values("era").head(2).iterrows()] if len(tp) else []
            ti = inj[inj.org == tid] if len(inj) else inj
            injuries = [f"{r['name']} ({r.pos}) - {r.il}" + (f", about {int(r.days_out)} days left" if pd.notna(r.days_out) and r.days_out > 0 else "")
                        for _, r in ti.iterrows()] if len(ti) else []
            up = L.upcoming_games(7, tid)
            upcoming = [f"{fmt(g.when, '%-m/%-d')} {'vs' if g.home_team == tid else '@'} "
                        f"{L.team(g.away_team if g.home_team == tid else g.home_team)['full']}" for _, g in up.head(7).iterrows()]
            mine = tid == L.human_team_id
            key, watch = [], []
            if self.today.month >= 5 and len(self.bat):  # a month in, the season totals mean something
                pit_ids = set(self.pit[self.pit.outs > 0].player_id) if len(self.pit) else set()
                tb_all = self.bat[(self.bat.team_id == tid) & (~self.bat.player_id.isin(pit_ids) | (self.bat.pa >= 100))]
                tp_all = self.pit[self.pit.team_id == tid] if len(self.pit) else self.pit
                col = "war" if "war" in tb_all and tb_all.war.abs().sum() else "ops"
                key = [self.bat_line(r) for _, r in tb_all.sort_values(col, ascending=False).head(2).iterrows()]
                if len(tp_all):
                    pcol = "war" if "war" in tp_all and tp_all.war.abs().sum() else "outs"
                    key += [self.pit_line(r) for _, r in tp_all.sort_values(pcol, ascending=False).head(2).iterrows()]
                names = {"mvp": "MVP", "cy_young": "Cy Young", "rookie": "Rookie of the Year"}
                for lg, x in self._award_races().items():
                    for award, rows in x.items():
                        for i, r in enumerate(rows):
                            row = r[1] if isinstance(r, tuple) else r
                            if int(row.team_id) == tid:
                                watch.append(dict(name=row["name"], award=names[award], league=lg, rank=i + 1,
                                                  war=round(float(row.war), 1) if "war" in row and row.war == row.war else None))
            out.append(Story(
                id=f"notebook-{team.slug}-{self.week}", kind="notebook", section="Teams",
                priority=(9 if mine else 2.5), date=self.today.isoformat(), author=self.staff.beat[tid],
                facts=dict(team=team.full, standing=self.standing_blurb(tid), streak_note=self._streak_note(tid), last_week=results, hot_hitters=hot,
                           cold_hitters=cold, hot_pitchers=arms, injuries=injuries, upcoming=upcoming,
                           key_contributors=key, awards_watch=watch),
                teams=[int(tid)]))
        return out

    # ---------------------------------------------------------------- power rankings
    def power_rankings(self) -> List[Story]:
        s = self.standings.copy()
        if not len(s) or (s.w + s.l).sum() == 0:
            return []
        l10 = s.l10.str.split("-", expand=True).astype(int)
        s["l10pct"] = l10[0] / (l10[0] + l10[1]).replace(0, 1)
        s["score"] = 0.5 * s.pct + 0.3 * s.xpct + 0.2 * s.l10pct
        s = s.sort_values("score", ascending=False).reset_index(drop=True)
        prev = {} if self.is_offseason() else self._power_ranks_asof(self.today - timedelta(days=7))
        entries = []
        for i, r in s.iterrows():
            tb = self.bat[self.bat.team_id == r.team_id] if len(self.bat) else self.bat
            tp = self.pit[self.pit.team_id == r.team_id] if len(self.pit) else self.pit
            best_b = tb.sort_values("war" if "war" in tb and tb.war.sum() else "ops", ascending=False).head(1)
            best_p = tp[tp.outs >= 60].sort_values("era").head(1) if len(tp) else tp
            entries.append(dict(rank=i + 1, key=r.abbr, team=r.full, record=f"{r.w}-{r.l}", run_diff=int(r.rd),
                                last10=r.l10, streak=r.streak, games_back_in_division=float(r.gb),
                                top_hitter=self.bat_line(best_b.iloc[0]) if len(best_b) else None,
                                top_pitcher=self.pit_line(best_p.iloc[0]) if len(best_p) else None))
            was = prev.get(int(r.team_id))
            entries[-1].update(was=was, move=(was - (i + 1)) if was else None)
        return [Story(id=f"power-{self.period}", kind="power_rankings", section="News", priority=8,
                      date=self.today.isoformat(), author=self.staff.national["columnist"],
                      facts=dict(week=self.week, offseason=self.is_offseason(), entries=entries, has_prev=bool(prev)),
                      teams=[int(t) for t in s.team_id])]

    def _power_ranks_asof(self, asof) -> dict:
        """Last week's power rankings, rebuilt from the games played up to that date (team_id -> rank)."""
        g = self.L.scored_games(end=asof, regular_only=True)
        if not len(g):
            return {}
        g = g[g.when.dt.year == self.L.season]
        rows = []
        for tid in self.standings.team_id:
            tg = g[(g.home_team == tid) | (g.away_team == tid)].sort_values("when")
            if len(tg) < 5:
                return {}
            rf = np.where(tg.home_team == tid, tg.home_runs, tg.away_runs).sum()
            ra = np.where(tg.home_team == tid, tg.away_runs, tg.home_runs).sum()
            won = (tg.winner == tid).values
            xp = rf ** 1.83 / (rf ** 1.83 + ra ** 1.83) if rf + ra else 0.5
            rows.append((int(tid), 0.5 * won.mean() + 0.3 * xp + 0.2 * won[-10:].mean()))
        rows.sort(key=lambda x: -x[1])
        return {tid: i + 1 for i, (tid, _) in enumerate(rows)}

    # ---------------------------------------------------------------- trade rumors
    def _team_needs(self) -> dict:
        """Weakest position group for each team, by WAR (or OPS/ERA when WAR isn't exported)."""
        needs = {}
        bat, pit = self.bat, self.pit
        use_war = len(bat) and "war" in bat and bat.war.abs().sum() > 0
        for tid in self.L.team_ids:
            groups = {}
            tb = bat[bat.team_id == tid] if len(bat) else bat
            for pos in POS_GROUPS[:9]:
                g = tb[tb.pos == pos] if len(tb) else tb
                groups[pos] = (g.war.sum() if use_war else (g.ops.max() if len(g) else 0.5) * 3) if len(g) else -1
            tp = pit[pit.team_id == tid] if len(pit) else pit
            if len(tp):
                sp = tp[tp.gs >= tp.g * 0.5]
                rp = tp[tp.gs < tp.g * 0.5]
                groups["SP"] = sp.war.sum() / 2.5 if use_war else -sp.era.mean() / 2 if len(sp) else -3
                groups["RP"] = rp.war.sum() if use_war else -rp.era.mean() / 2 if len(rp) else -3
            needs[tid] = sorted(groups, key=groups.get)[:3]
        return needs

    def _contender_status(self):
        s = self.standings
        if not len(s):
            return {}, []
        status = {}
        for sub, grp in s.groupby("sub_league_id"):
            grp = grp.sort_values("pct", ascending=False)
            div_leaders = grp.sort_values("pct", ascending=False).groupby("division_id").head(1).team_id.tolist()
            rest = grp[~grp.team_id.isin(div_leaders)]
            wc_line = rest.pct.iloc[min(2, len(rest) - 1)] if len(rest) else 0
            for _, r in grp.iterrows():
                wc_gb = max(0.0, (wc_line - r.pct) * (r.w + r.l))
                if r.team_id in div_leaders or wc_gb <= 3:
                    status[r.team_id] = "buyer"
                elif r.gb >= 10 and wc_gb >= 7:
                    status[r.team_id] = "seller"
                else:
                    status[r.team_id] = "bubble"
        return status, [t for t, v in status.items() if v == "buyer"]

    def trade_window_closed(self) -> bool:
        """Past the trade deadline and the season (playoffs included) still going: no trades until the offseason."""
        if self.is_offseason():
            return False
        dl = self.L.trade_deadline(self.today.year, (int(self.cfg.get("trade_deadline_month", 7)), int(self.cfg.get("trade_deadline_day", 31))))
        return self.today > dl

    def trade_rumors(self) -> List[Story]:
        L = self.L
        if self.trade_window_closed():
            return []
        c = L.contracts()
        if not len(c) or not len(self.st):
            return []
        status, buyers = self._contender_status()
        needs = self._team_needs()
        offseason = self.is_offseason()
        val = {}
        for df in (self.bat, self.pit):
            if len(df):
                col = "war" if "war" in df and df.war.abs().sum() > 0 else None
                for _, r in df.iterrows():
                    v = r[col] if col else ((r.ops - 0.7) * 10 if "ops" in r and pd.notna(r.get("ops")) else (4.2 - r.era) if pd.notna(r.get("era")) else 0)
                    val[r.player_id] = max(val.get(r.player_id, -9), v)
        c = c[c.org.isin(L.team_ids) & (c.is_major == 1)].copy()
        c["value"] = c.player_id.map(val).fillna(-9)
        c["status"] = c.org.map(status)
        block = set()
        for _, e in L.events("ootp_news", days=45, kinds=["trading_block"]).iterrows():
            block.update(L.find_players_in(e.text, 2))
        c["on_block"] = c.player_id.isin(block)
        pool = c[(((c.status == "seller") | offseason) & (c.years_left <= 2) | c.on_block) & (c.value > 0.5) & (c.no_trade == 0)]
        pool = pool.assign(value=pool.value + pool.on_block * 1.5)
        if not len(pool):
            pool = c[(c.status != "buyer") & (c.value > 0.5) & (c.no_trade == 0)]
        pool = pool.sort_values("value", ascending=False).head(int(self.cfg.get("max_rumors", 10)))
        out = []
        board = []
        for _, r in pool.iterrows():
            pos = r.pos if r.pos != "P" else ("SP" if (self.pit[self.pit.player_id == r.player_id].gs.sum() > 5 if len(self.pit) else False) else "RP")
            suitors = [b for b in buyers if b != r.org and pos in needs.get(b, [])]
            if len(suitors) < 2:
                suitors += [b for b in buyers if b != r.org and b not in suitors][: 2 - len(suitors)]
            suitors = suitors[:3]
            stats = self.bat[self.bat.player_id == r.player_id]
            pstats = self.pit[self.pit.player_id == r.player_id]
            line = self.bat_line(stats.iloc[0]) if len(stats) and stats.iloc[0].pa >= 30 else (
                self.pit_line(pstats.iloc[0]) if len(pstats) else {})
            facts = dict(
                player=r["name"], position=pos, age=_r(r.age, 0), team=L.team(r.org)["full"],
                team_situation=dict(status=status.get(r.org), **self.standing_blurb(r.org)),
                contract=dict(salary_this_year=fmt_money(r.salary), years_left_including_this_one=int(r.years_left),
                              remaining_total=fmt_money(r.total_left)),
                season_stats=line,
                suitors=[dict(team=L.team(b)["full"], standing=self.standing_blurb(b), biggest_needs=needs.get(b, []))
                         for b in suitors],
                window="offseason" if offseason else "in-season trade market",
                on_trading_block=bool(r.on_block),
            )
            board.append(dict(key=f"{r['name']}", **facts))
            out.append(Story(id=f"rumor-{r.player_id}-{self.period_talk}", kind="rumor", section="Hot Stove",
                             priority=5.5, date=self.today.isoformat(), author=self.staff.national["insider"],
                             facts=facts, teams=[int(r.org)] + [int(s) for s in suitors], players=[int(r.player_id)]))
        if len(board) >= 3:
            out.append(Story(id=f"tradeboard-{self.period_talk}", kind="trade_board", section="Hot Stove", priority=7,
                             date=self.today.isoformat(), author=self.staff.national["insider"],
                             facts=dict(entries=[dict(rank=i + 1, **b) for i, b in enumerate(board)]),
                             players=[int(p) for p in pool.player_id]))
        return out

    # ---------------------------------------------------------------- free agency
    def fa_projections(self) -> pd.DataFrame:
        """Pending free agents (final contract year) with a projected contract and likely landing spots."""
        if getattr(self, "_fa", None) is None:
            self._fa = self._fa_projections()
        return self._fa

    def _fa_projections(self) -> pd.DataFrame:
        L = self.L
        c = L.contracts()
        if not len(c):
            return pd.DataFrame()
        svc = L.service_time()
        mlb = c[c.org.isin(L.team_ids) & (c.is_major == 1)]
        top_salaries = mlb.salary.sort_values(ascending=False).head(max(10, len(L.team_ids) * 3))
        scale = float(top_salaries.median()) / 20_000_000 if len(top_salaries) and top_salaries.median() > 0 else 1.0
        per_war = self.per_war() if hasattr(self, "per_war") else 8_500_000 * scale
        min_sal = float(mlb.salary[mlb.salary > 0].min()) if (mlb.salary > 0).any() else 740_000 * scale
        fa_ids = L.free_agent_ids() if self.is_offseason() else []
        if fa_ids:
            pl = L.players[L.players.player_id.isin(fa_ids)]
            if "salary" in pl:
                last_sal = pd.to_numeric(pl.salary, errors="coerce").fillna(0).values
            elif L.has("players_salary_history", "salary"):  # a data dump: his salary in the season just played
                sh = L.q("select player_id, salary from players_salary_history where year = ?", (int(L.season),))
                last_sal = pl.player_id.map(dict(zip(sh.player_id, sh.salary))).fillna(0).values
            else:
                last_sal = np.zeros(len(pl))
            exp = pd.DataFrame(dict(player_id=pl.player_id.values, name=pl.name.values, pos=pl.pos.values,
                                    age=pd.to_numeric(pl.age, errors="coerce").values, salary=last_sal))
            exp["org"] = exp.player_id.map(L.last_mlb_team)
            exp = exp[exp.org.notna()]
            exp["is_free_agent"] = True
        else:
            exp = mlb[(mlb.years_left <= 1) & (mlb.last_year_team_option == 0)].copy()
            if len(svc):
                exp = exp[exp.player_id.map(svc).fillna(6) >= 5]
        if not len(exp):
            return exp
        # value: this season's WAR pro-rated to a full season, blended with last year's
        frac = 1.0
        if len(self.st):
            played = (self.standings.w + self.standings.l).mean()
            frac = max(0.15, min(1.0, played / 162))
        cur = {}
        prev = {}
        for kind in ("bat", "pit"):
            s = self.bat if kind == "bat" else self.pit
            ps = L.season_stats(kind, self.L.season - 1)
            for df, dest in ((s, cur), (ps, prev)):
                if len(df) and "war" in df:
                    for pid, w in df.groupby("player_id").war.sum().items():
                        dest[pid] = dest.get(pid, 0) + w
        if not cur:  # no WAR in the export: fall back on a crude OPS/ERA-based value
            for _, r in self.bat.iterrows():
                cur[r.player_id] = (r.ops - 0.680) * r.pa / 60
            for _, r in self.pit.iterrows():
                cur[r.player_id] = cur.get(r.player_id, 0) + (4.40 - r.era) * (r.outs / 3) / 60
        exp["war_now"] = exp.player_id.map(cur).fillna(0)
        exp["war_prev"] = exp.player_id.map(prev)
        full = exp.war_now / frac
        exp["proj_war"] = np.where(exp.war_prev.notna(), full * frac + exp.war_prev * (1 - frac) * 0.8 + full * 0.2 * (1 - frac), full)
        age = pd.to_numeric(exp.age, errors="coerce").fillna(30)
        exp["proj_war"] = exp.proj_war - np.clip(age - 31, 0, None) * 0.4
        exp["years"] = np.select([age <= 27, age <= 29, age <= 31, age <= 33, age <= 35],
                                 [6, 5, 4, 3, 2], 1)
        exp.loc[exp.proj_war < 1.5, "years"] = exp.loc[exp.proj_war < 1.5, "years"].clip(upper=2)
        exp.loc[exp.proj_war < 0.5, "years"] = 1
        exp["aav"] = np.maximum(min_sal, exp.proj_war.clip(lower=0) * per_war * np.where(exp.years >= 4, 0.9, 1.0))
        exp["aav"] = (exp.aav / 250_000).round() * 250_000
        exp["total"] = exp.aav * exp.years
        # landing spots: buyers/bubble teams that need the position, then lowest payroll
        status, buyers = self._contender_status()
        needs = self._team_needs()
        payroll = mlb.groupby("org").salary.sum()
        fits = []
        exp = exp[exp.proj_war > 0.3] if (exp.proj_war > 0.3).sum() >= 10 else exp
        for _, r in exp.iterrows():
            pos = r.pos
            if pos == "P":
                ps = self.pit[self.pit.player_id == r.player_id] if len(self.pit) else self.pit
                pos = "SP" if len(ps) and ps.gs.sum() >= ps.g.sum() * 0.5 else "RP"
            cands = []
            for tid in L.team_ids:
                if tid == r.org:
                    continue
                s = (2 if pos in needs.get(tid, []) else 0) + (1 if status.get(tid) != "seller" else 0)
                s -= payroll.get(tid, 0) / max(payroll.max(), 1)
                cands.append((s, tid))
            cands.sort(reverse=True)
            fits.append([L.team(t)["full"] for _, t in cands[:3]] + [L.team(r.org)["full"] + (" (reunion)" if r.get("is_free_agent") else " (re-sign)")])
        exp["fits"] = fits
        exp["proj_pos"] = exp.pos
        return exp.sort_values("aav", ascending=False)

    def free_agency(self) -> List[Story]:
        fa = self.fa_projections()
        if not len(fa):
            return []
        top = fa.head(int(self.cfg.get("fa_board_size", 20)))
        entries = [dict(rank=i + 1, key=r["name"], player=r["name"], position=r.pos, age=_r(r.age, 0),
                        current_team=self.L.team(r.org)["full"] + (" (now a free agent)" if r.get("is_free_agent") else ""),
                        last_salary=fmt_money(r.salary),
                        projected_war_per_season=_r(r.proj_war, 1),
                        projection=f"{int(r.years)} year{'s' if r.years > 1 else ''}, {fmt_money(r.total)} ({fmt_money(r.aav)} AAV)",
                        best_fits=r.fits)
                   for i, (_, r) in enumerate(top.iterrows())]
        return [Story(id=f"faboard-{self.month}", kind="fa_board", section="Free Agency", priority=7.5,
                      date=self.today.isoformat(), author=self.staff.national["fa"],
                      facts=dict(class_year=self.L.season, offseason=self.is_offseason(), entries=entries),
                      players=[int(p) for p in top.player_id])]

    # ---------------------------------------------------------------- completed trades
    def trades(self) -> List[Story]:
        L = self.L
        t = L.trades()
        if not len(t):
            return []
        t = t[t.when.notna() & (t.when.dt.date >= self.today - timedelta(days=int(self.cfg.get("trade_days", 14))))]
        if not len(t):
            return []
        return self._trade_stories(t)

    def _trade_stories(self, t) -> List[Story]:
        L = self.L
        out = []
        for i, r in t.iterrows():
            pcols = [c for c in t.columns if c.startswith("player_id_") and pd.notna(r[c]) and r[c] > 0]
            tcols = [c for c in t.columns if c.startswith("team_id_") and pd.notna(r[c]) and r[c] > 0]
            day = r.when.date()
            # a deal made in season is told as things stood that day, not with the stats and standings since
            past = day < self.today and day.year == L.season and not self.is_offseason()
            players = []
            for c in pcols:
                pid = int(r[c])
                pitcher = L.ppos(pid) in ("P", "SP", "RP", "CL")
                line = self._line_before(pid, day, pitcher) if past else None
                if line is None and not past:
                    b = self.bat[self.bat.player_id == pid]
                    p = self.pit[self.pit.player_id == pid]
                    if len(b) and not (b.iloc[0].get("ab") or 0) > 0:
                        b = b.iloc[0:0]  # no at-bats: a pitcher's empty batting line
                    line = (self.pit_line(p.iloc[0]) if len(p) and (pitcher or not len(b)) else
                            self.bat_line(b.iloc[0]) if len(b) else None)
                d = dict(name=L.pname(pid), pos=L.ppos(pid), age=(L.player(pid) or {}).get("age"), season=line)
                if not line:
                    d["prospect"] = self._trade_prospect(pid)
                players.append(d)
            teams = [int(r[c]) for c in tcols]
            out.append(Story(id=f"trade-{r.when.date()}-{i}", kind="trade", section="Transactions", priority=6.5,
                             date=r.when.date().isoformat(), author=self.staff.national["insider"],
                             facts=dict(summary=str(r.summary), date=fmt(r.when, "%B %-d, %Y"),
                                        teams=[dict(self.team_label(x), standing=self._standing_before(x, day) if past else self.standing_blurb(x))
                                               for x in teams],
                                        players=players),
                             teams=teams, players=[int(r[c]) for c in pcols]))
        return out

    def _season_logs(self, kind):
        c = self.__dict__.setdefault("_slogs", {})
        if kind not in c:
            g = self.L.game_logs(kind, start=date(self.L.season, 1, 1))
            reg = self.L.scored_games(start=date(self.L.season, 1, 1), regular_only=True)
            c[kind] = g[g.game_id.isin(reg.game_id)] if len(g) and len(reg) else g.iloc[0:0] if len(g) else g
        return c[kind]

    def _line_before(self, pid, day, pitcher):
        """A player's major league line in this season's games before `day`, WAR prorated from his season total."""
        from .stats import add_batting_rates, add_pitching_rates
        kind = "pit" if pitcher else "bat"
        g = self._season_logs(kind)
        if not len(g):
            return None
        g = g[(g.player_id == pid) & (g.when.dt.date < day) & g.team_id.isin(self.L.team_ids)]
        if not len(g):
            return None
        num = g.select_dtypes("number").drop(columns=[c for c in ("player_id", "game_id", "team_id", "split_id", "year", "league_id",
                                                                  "level_id", "position", "stint") if c in g], errors="ignore")
        row = num.sum().to_frame().T
        row = add_pitching_rates(row) if pitcher else add_batting_rates(row)
        row = row.iloc[0].copy()
        full = (self.pit if pitcher else self.bat)
        full = full[full.player_id == pid] if len(full) else full
        den = "outs" if pitcher else "pa"
        if not (row.get(den) or 0):
            return None
        row["name"], row["team_id"] = self.L.pname(pid), int(g.team_id.iloc[-1])
        row["pos"] = self.L.ppos(pid)
        if len(full) and "war" in full and full[den].sum():
            row["war"] = float(full.war.sum()) * min(1.0, float(row[den]) / float(full[den].sum()))
        if not pitcher and (row.get("pa") or 0) < 10:
            return None
        line = self.pit_line(row) if pitcher else self.bat_line(row)
        line["live"], line["asof"] = False, True
        return line

    def _standing_before(self, tid, day):
        """Record, division place and games back from the games before `day`."""
        memo = self.__dict__.setdefault("_sb_before", {})
        if day not in memo:
            g = self.L.scored_games(start=date(day.year, 1, 1), end=day - timedelta(days=1), regular_only=True)
            wl = {}
            for h, a, rh, ra in zip(g.home_team, g.away_team, g.runs1, g.runs0):
                for t, won in ((h, rh > ra), (a, ra > rh)):
                    w, l_ = wl.get(t, (0, 0))
                    wl[t] = (w + won, l_ + (not won))
            memo[day] = wl
        wl = memo[day]
        if tid not in wl or not len(self.st) or tid not in self.st.index:
            return {}
        r = self.st.loc[tid]
        dn = self.L.division_names()
        div = dn["div"].get((int(r.sub_league_id), int(r.division_id)), "division")
        sub = dn["sub"].get(int(r.sub_league_id), "")
        mates = [t for t in self.st.index if self.st.loc[t].sub_league_id == r.sub_league_id and self.st.loc[t].division_id == r.division_id and t in wl]
        w, l_ = wl[tid]
        lead = max(mates, key=lambda t: (wl[t][0] - wl[t][1]))
        gb = ((wl[lead][0] - w) + (l_ - wl[lead][1])) / 2
        pct = lambda t: wl[t][0] / max(1, sum(wl[t]))  # noqa: E731
        rank = sum(pct(t) > pct(tid) for t in mates) + 1
        total = int(r.w + r.l + r.games_left) if "games_left" in r else 162
        return dict(record=f"{w}-{l_}", division=f"{sub} {div}".strip(), division_rank=rank, games_back=float(gb),
                    games_left=max(0, total - w - l_))

    def _trade_prospect(self, pid):
        """For a minor leaguer in a deal: level, FV and where he ranks."""
        p = self.L.player(pid) or {}
        out = {}
        try:
            fv = self.player_fv(pid) if hasattr(self, "player_fv") else None
        except Exception:
            fv = None
        if fv:
            out["fv"] = fv.get("fv")
            if fv.get("mlb_rank") and fv.get("mlb_rank") <= 100:
                out["top100"] = int(fv["mlb_rank"])
            if fv.get("org_rank"):
                out["org_rank"] = int(fv["org_rank"])
        tm = self.L.team(p.get("team_id")) if p.get("team_id") else None
        if tm and p.get("team_id") not in self.L.team_ids:
            out["level"] = tm.get("full")
        return out or None

    # ---------------------------------------------------------------- awards
    def _award_races(self) -> dict:
        """{league name: dict(mvp=[rows], cy_young=[rows], rookie=[(kind, row)])}, best first. Shared by the awards
        column and the notebooks' awards watch."""
        cache = self.__dict__.get("_races_cache")
        if cache is not None:
            return cache
        L = self.L
        has_war = "war" in self.bat and self.bat.war.abs().sum() > 0
        subs = L.division_names()["sub"] or {0: L.name}
        team_sub = L.teams.sub_league_id.to_dict()
        first_year = {}
        for kind in ("bat", "pit"):
            tbl = "players_career_batting_stats" if kind == "bat" else "players_career_pitching_stats"
            if L.has(tbl, "player_id", "year"):
                fy = L.q(f'select player_id, min(year) y from "{tbl}" where league_id = ? group by player_id', (L.league_id,))
                first_year.update(dict(zip(fy.player_id, fy.y)))
        races = {}
        for sid, sname in subs.items():
            b = self.bat[self.bat.team_id.map(team_sub) == sid]
            p = self.pit[self.pit.team_id.map(team_sub) == sid] if len(self.pit) else self.pit
            qual_pa = b.pa.max() * 0.6 if len(b) else 0
            mvp = b[b.pa >= qual_pa].sort_values("war" if has_war else "ops", ascending=False).head(5)
            ps = p[p.outs >= p.outs.max() * 0.6] if len(p) else p
            cy = ps.sort_values("war" if has_war else "era", ascending=not has_war).head(5) if len(ps) else ps
            rb = b[b.player_id.map(first_year) == L.season]
            rp = p[p.player_id.map(first_year) == L.season] if len(p) else p
            roy = [("bat", r) for _, r in rb.sort_values("war" if has_war else "ops", ascending=False).head(3).iterrows()]
            roy += [("pit", r) for _, r in rp.sort_values("war" if has_war else "era", ascending=not has_war).head(2).iterrows()]
            if has_war:
                roy.sort(key=lambda x: -float(x[1].war))
            races[sname] = dict(mvp=[r for _, r in mvp.iterrows()], cy_young=[r for _, r in cy.iterrows()], rookie=roy)
        self._races_cache = races
        return races

    def awards_watch(self) -> List[Story]:
        if self.is_offseason() or not len(self.bat):
            return []
        races = {lg: dict(mvp=[self.bat_line(r) for r in x["mvp"]], cy_young=[self.pit_line(r) for r in x["cy_young"]],
                          rookie=[self.bat_line(r) if k == "bat" else self.pit_line(r) for k, r in x["rookie"]])
                 for lg, x in self._award_races().items()}
        return [Story(id=f"awards-{self.month}", kind="awards", section="News", priority=6,
                      date=self.today.isoformat(), author=self.staff.national["analyst"], facts=dict(races=races))]

    # ---------------------------------------------------------------- pennant races
    def races(self) -> List[Story]:
        s = self.standings
        if not len(s) or self.is_offseason() or s.games_left.mean() > 60:
            return []
        dn = self.L.division_names()
        out = []
        for (sub, div), grp in s.groupby(["sub_league_id", "division_id"]):
            grp = grp.sort_values("pct", ascending=False)
            if len(grp) >= 2 and grp.gb.iloc[1] <= 4:
                name = f"{dn['sub'].get(sub, '')} {dn['div'].get((sub, div), 'Division')}".strip()
                out.append(Story(id=f"race-{sub}-{div}-{self.period}", kind="race", section="News", priority=6.5,
                                 date=self.today.isoformat(), author=self.staff.national["columnist"],
                                 facts=dict(division=name, teams=[dict(self.standing_blurb(t), team=self.L.team(t)["full"],
                                                                       remaining_schedule=[f"{'vs' if g.home_team == t else '@'} {self.L.team(g.away_team if g.home_team == t else g.home_team)['abbr']}"
                                                                                           for _, g in self.L.upcoming_games(10, t).iterrows()])
                                                                  for t in grp.team_id.head(4)]),
                                 teams=[int(t) for t in grp.team_id.head(4)]))
        return out

    # ---------------------------------------------------------------- hot & cold
    def hot_cold(self) -> List[Story]:
        if self.is_offseason():
            return []
        b = self.L.stretch("bat", 14, min_pa=35)
        p = self.L.stretch("pit", 14, min_outs=30)
        if not len(b):
            return []
        sides = dict(
            hottest_hitters=[dict(name=r["name"], team=self.L.team(r.team_id)["full"], line=f"{fmt_rate(r.avg)}/{fmt_rate(r.obp)}/{fmt_rate(r.slg)}, {int(r.hr)} HR, {int(r.rbi)} RBI, {int(r.pa)} PA")
                             for _, r in b.sort_values("ops", ascending=False).head(5).iterrows()],
            coldest_hitters=[dict(name=r["name"], team=self.L.team(r.team_id)["full"], line=f"{fmt_rate(r.avg)}/{fmt_rate(r.obp)}/{fmt_rate(r.slg)}, {int(r.k)} K, {int(r.pa)} PA")
                             for _, r in b.sort_values("ops").head(3).iterrows()],
            hottest_pitchers=[dict(name=r["name"], team=self.L.team(r.team_id)["full"], line=f"{fmt_era(r.era)} ERA, {r.ipd} IP, {int(r.k)} K, {int(r.bb)} BB")
                              for _, r in p.sort_values("era").head(4).iterrows()] if len(p) else [],
        )
        return [Story(id=f"hotcold-{self.period}", kind="hot_cold", section="News", priority=4.5,
                      date=self.today.isoformat(), author=self.staff.national["analyst"], facts=dict(window="last 14 days", **sides))]

    # ---------------------------------------------------------------- prospects
    def prospects(self) -> List[Story]:
        ed = self.prospect_edition()
        if not ed:
            return []
        # ranked by FV, the same yardstick as the Top 100: proximity and probability count, not just raw ceiling,
        # so the list looks like real-life lists (mostly Double-A and up) rather than a list of 17-year-olds
        p = self.prospect_fv() if hasattr(self, "prospect_fv") else self.L.prospects()
        if not len(p):
            return []
        if "line" in p.columns:
            p = p[p.line.fillna("") != ""]
        p = p.head(int(self.cfg.get("prospect_list_size", 25)))
        if len(p) < 5:
            return []
        entries = [dict(rank=i + 1, key=r["name"], name=r["name"], pid=int(r.player_id), pos=r.pos, age=_r(r.age, 0),
                        organization=self.L.team(r.org)["full"], affiliate=r.affiliate, this_season=r.get("line", ""),
                        level=r.get("level_name") or None, fv=int(r["fv"]) if "fv" in r and r["fv"] == r["fv"] else None,
                        eta=int(r["eta"]) if "eta" in r and r["eta"] == r["eta"] and r["eta"] else None)
                   for i, (_, r) in enumerate(p.iterrows())]
        return [Story(id=f"prospects-{ed[0]}", kind="prospects", section="Prospects", priority=5,
                      date=self.today.isoformat(), author=self.staff.national["prospects"],
                      facts=dict(entries=entries), players=[int(x) for x in p.player_id])]

    # ---------------------------------------------------------------- milestones
    def milestones(self) -> List[Story]:
        L = self.L
        out = []
        for kind, marks in MILESTONES.items():
            tbl = "players_career_batting_stats" if kind == "bat" else "players_career_pitching_stats"
            if not L.has(tbl, "player_id"):
                continue
            sp = L._overall_split(tbl)
            w, prm = L._where(tbl, split_id=sp, league_id=L.league_id)
            cols = [c for c in marks if c in L.cols(tbl)]
            if not cols:
                continue
            car = L.q(f'select player_id, {", ".join(f"sum({c}) {c}" for c in cols)} from "{tbl}"{w} group by player_id', prm)
            active = set(L.players[(L.players.retired == 0) & L.players.team_id.isin(L.team_ids)].player_id)
            car = car[car.player_id.isin(active)]
            for c in cols:
                for m in marks[c]:
                    close = car[(car[c] < m) & (car[c] >= m - max(3, m * 0.01))]
                    for _, r in close.iterrows():
                        out.append(Story(id=f"milestone-{r.player_id}-{c}-{m}", kind="milestone", section="News",
                                         priority=4 + m / 1000, date=self.today.isoformat(), author=self.staff.national["analyst"],
                                         facts=dict(player=L.pname(r.player_id), team=L.team(L.player(r.player_id)["team_id"])["full"],
                                                    stat=c.upper(), career_total=int(r[c]), milestone=m, needed=int(m - r[c])),
                                         players=[int(r.player_id)]))
        return out

    # ---------------------------------------------------------------- feeds from OOTP's HTML reports
    def _player_brief(self, pid):
        L = self.L
        p = L.player(pid) or {}
        out = dict(name=p.get("name"), pos=p.get("pos"), age=p.get("age"))
        b = self.bat[self.bat.player_id == pid] if len(self.bat) else self.bat
        q = self.pit[self.pit.player_id == pid] if len(self.pit) else self.pit
        if len(b) and b.iloc[0].pa >= 30:
            out["last_season"] = self.bat_line(b.iloc[0])
        elif len(q):
            out["last_season"] = self.pit_line(q.iloc[0])
        car = L.player_career(pid, "pit" if p.get("position") == 1 else "bat")
        if len(car):
            mlb = car[car.league_id == L.league_id]
            if len(mlb):
                out["mlb_seasons"] = int(mlb.year.nunique())
                if "war" in mlb:
                    out["career_war"] = round(float(mlb.war.sum()), 1)
        return out

    def signings(self) -> List[Story]:
        L = self.L
        ev = L.events("transactions", days=int(self.cfg.get("signing_days", 10)), kinds=["signing", "extension"])
        out = []
        for _, e in ev.iterrows():
            m = re.search(r"(\d+)-year contract(?: extension)? worth a total of \$([\d,]+)", e.text)
            if not m:
                continue
            years, total = int(m.group(1)), float(m.group(2).replace(",", ""))
            pids = L.find_players_in(e.text, 1)
            tids_ = [int(t) for t in str(e.team_ids).split(",") if t.strip().isdigit()]
            if total < float(self.cfg.get("signing_min_total", 8_000_000)):
                # a cheap deal still makes news if the player is a real contributor, or it's your team
                good = pids and (self.player_context(pids[0]).get("recent_avg_war") or 0) >= 1.0
                if not (good or L.human_team_id in tids_) or "minor league" in e.text:
                    continue
            tids = [int(t) for t in str(e.team_ids).split(",") if t]
            earliest = pd.to_datetime(e.get("earliest"), errors="coerce") if isinstance(e.get("earliest"), str) else None
            when_txt = (f"sometime between {fmt(earliest, '%B %-d')} and {fmt(e.when, '%B %-d, %Y')} (the exact day isn't known)"
                        if earliest is not None and pd.notna(earliest) and earliest < e.when else fmt(e.when, "%B %-d, %Y"))
            facts = dict(transaction=e.text, date=when_txt, kind=e.kind, years=years,
                         total=fmt_money(total), aav=fmt_money(total / years),
                         team=dict(self.team_label(tids[0]), standing=self.standing_blurb(tids[0])) if tids else None,
                         player=self._player_brief(pids[0]) if pids else None)
            out.append(Story(id=f"signing-{e.date}-{_h(e.text)}", kind="signing", section="Hot Stove",
                             priority=5 + min(total / 50_000_000, 4) + ((4 if total >= 10_000_000 else 1.5) if L.human_team_id in tids else 0),
                             date=e.date, author=self.staff.national["fa"] if e.kind == "signing" else self.staff.national["insider"],
                             facts=facts, teams=tids, players=pids))
        return out

    def awards_announced(self) -> List[Story]:
        """Major awards get their own story; position awards (Gold Glove, Silver Slugger...) get one story each."""
        L = self.L
        ev = L.events("ootp_news", days=int(self.cfg.get("award_days", 21)), kinds=["award"])
        if not len(ev):
            return []
        groups = {}
        for _, e in ev.iterrows():
            m = re.search(r"(?:Wins the|Finished \w+ in) (.+?)(?: voting)?\.?$", e.text)
            if not m or "of the week" in e.text.lower() or "of the month" in e.text.lower():
                continue
            award = m.group(1).strip()
            if L.abbr and f" {L.abbr} " not in f" {award} ":
                continue  # minor-league awards
            pos = re.search(r" at (\w+)$", award)
            key = re.sub(r" at \w+$", "", award)
            key = re.sub(r"\b(AL|NL)\s", "", key) if pos else key
            groups.setdefault(key, []).append((e, pos.group(1) if pos else None))
        out = []
        for award, items in groups.items():
            winners = [(e, p) for e, p in items if "Wins the" in e.text]
            if not winners:
                continue
            pids, results = [], []
            for e, p in sorted(items, key=lambda x: 0 if "Wins the" in x[0].text else 1):
                ids = L.find_players_in(e.text, 1)
                pids += ids
                results.append(dict(result=e.text, position=p, player=self._player_brief(ids[0]) if ids else None))
            positional = any(p for _, p in items)
            major = any(k in award for k in ("Most Valuable", "Cy Young", "Rookie of the Year"))
            out.append(Story(id=f"award-{_h(award)}", kind="award", section="News",
                             priority=8 if major else 6.5 if not positional else 5,
                             date=max(e.date for e, _ in winners), author=self.staff.national["columnist"],
                             facts=dict(award=award, positional_award=positional, results=results[:20]),
                             players=pids[:20]))
        return out

    def daily_roundup(self) -> List[Story]:
        L = self.L
        ev = L.events("transactions", days=3)
        news = L.events("ootp_news", days=3)
        ev = pd.concat([ev, news]) if len(news) else ev
        skip = {"renewal", "minor_signing", "roster", "other", "activated"}
        ev = ev[~ev.kind.isin(skip)] if "kind" in ev.columns else ev
        if len(ev) < 3:
            return []
        items = [dict(date=r.date, kind=r.get("kind", ""), item=r.text) for _, r in ev.head(30).iterrows()]
        return [Story(id=f"roundup-{self.today.isoformat()}", kind="roundup", section="News", priority=6,
                      date=self.today.isoformat(), author=self.staff.national["insider"],
                      facts=dict(window="the last three days", items=items),
                      teams=sorted({int(t) for x in ev.team_ids for t in str(x).split(",") if t and int(t) in L.team_ids})[:8])]


StoryFinder.Story = Story
