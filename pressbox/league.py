"""Read-side view of an imported OOTP league.

OOTP's CSV columns shift a little between versions, so every query here checks what
actually exists and degrades gracefully instead of crashing.
"""
from __future__ import annotations

import re
import sqlite3
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, Optional

from collections.abc import Mapping

import numpy as np
import pandas as pd

from .stats import (BAT_COUNT, HAND, PIT_COUNT, POS, add_batting_rates,
                    add_pitching_rates, ensure, outs_of)


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(s).lower()).strip("-")


class CareerMap(Mapping):
    """{player_id: that player's year-by-year frame}, sliced out of one sorted frame on first use.

    Splitting ~20,000 careers into separate frames up front took several seconds per build."""

    def __init__(self, frame: pd.DataFrame):
        self.frame = frame
        ids = frame.player_id.to_numpy()
        starts = np.flatnonzero(np.r_[True, ids[1:] != ids[:-1]]) if len(ids) else np.array([], dtype=int)
        ends = np.r_[starts[1:], len(ids)] if len(ids) else starts
        self._span = {int(ids[s]): (int(s), int(e)) for s, e in zip(starts, ends)}
        self._memo = {}

    def __getitem__(self, pid):
        pid = int(pid)
        if pid not in self._memo:
            s, e = self._span[pid]
            self._memo[pid] = self.frame.iloc[s:e].drop(columns="player_id")
        return self._memo[pid]

    def __contains__(self, pid):
        try:
            return int(pid) in self._span
        except (TypeError, ValueError):
            return False

    def __iter__(self):
        return iter(self._span)

    def __len__(self):
        return len(self._span)


class League:
    def __init__(self, db_path: Path, league_id: Optional[int] = None, my_team: Optional[str] = None):
        self.my_team = my_team
        self.db_path = Path(db_path)
        self.con = sqlite3.connect(db_path)
        self.tables = {r[0] for r in self.con.execute("select name from sqlite_master where type='table'")}
        self._cols: Dict[str, set] = {}
        self._pick_league(league_id)
        self._load_teams()
        self._load_players()
        self._detect_dates()
        self._detect_home_side()
        self.ootp_version = self._meta_value("ootp_version")

    def trade_deadline(self, year=None, default=(7, 31)):
        """The non-waiver trade deadline for a season: OOTP's own date (leagues.trade_deadline_date, OOTP 26+ dumps)
        moved to that year, or July 31."""
        year = int(year or self.season or self.today.year)
        m, d = default
        r = self._league_row
        v = r.get("trade_deadline_date") if hasattr(r, "get") else None
        if v is not None and str(v) not in ("", "nan", "None"):
            t = pd.to_datetime(str(v), errors="coerce")
            if pd.notna(t):
                m, d = t.month, t.day
        try:
            return date(year, m, d)
        except ValueError:
            return date(year, 7, 31)

    def _meta_value(self, key):
        try:
            r = self.con.execute("select value from _meta where key=?", (key,)).fetchone()
        except sqlite3.Error:
            return None
        return r[0] if r else None

    @staticmethod
    def match_team(teams: pd.DataFrame, text) -> Optional[int]:
        """Find a team from free text: a team id, abbreviation, nickname ("Red Sox"), or full name, inside
        a longer string like a save name ("Angels Rebuild"). Major league clubs win ties."""
        if text is None or not len(teams):
            return None
        text = str(text).strip()
        if text.isdigit() and int(text) in set(teams.team_id):
            return int(text)
        low = f" {re.sub(r'[^a-z0-9 ]', ' ', text.lower())} "
        words = set(low.split())
        t = teams.copy()
        for c in ("nickname", "abbr", "name"):
            if c not in t.columns:
                t[c] = ""
            t[c] = t[c].fillna("").astype(str)
        full = (t.name + " " + t.nickname).str.lower()
        score = (full.map(lambda f: 3 if f" {f} " in low else 0)
                 + t.nickname.str.lower().map(lambda n: 2 if n and f" {n} " in low else 0)
                 + t.abbr.str.lower().map(lambda a: 1 if a and a in words else 0))
        t = t.assign(score=score)
        t = t[t.score > 0]
        if not len(t):
            return None
        t["child"] = (t.parent_team_id.fillna(0) > 0).astype(int) if "parent_team_id" in t.columns else 0
        t["lvl"] = t.level.fillna(9) if "level" in t.columns else 0
        t = t.sort_values(["score", "child", "lvl"], ascending=[False, True, True])
        return int(t.team_id.iloc[0])

    # ------------------------------------------------------------------ basics
    def cols(self, table: str) -> set:
        if table not in self._cols:
            self._cols[table] = ({r[1] for r in self.con.execute(f'pragma table_info("{table}")')}
                                 if table in self.tables else set())
        return self._cols[table]

    def has(self, table: str, *cols: str) -> bool:
        return table in self.tables and all(c in self.cols(table) for c in cols)

    def q(self, sql: str, params=()) -> pd.DataFrame:
        return pd.read_sql_query(sql, self.con, params=params)

    def _where(self, table: str, **conds) -> tuple:
        """Build a WHERE clause using only the columns this table really has."""
        parts, params = [], []
        for col, val in conds.items():
            if val is None or col not in self.cols(table):
                continue
            if isinstance(val, (list, tuple, set)):
                val = list(val)
                parts.append(f'"{col}" in ({",".join("?" * len(val))})')
                params += val
            else:
                parts.append(f'"{col}" = ?')
                params.append(val)
        return (" where " + " and ".join(parts)) if parts else "", params

    def _overall_split(self, table: str) -> Optional[int]:
        cache = self.__dict__.setdefault("_split_cache", {})
        if table in cache:
            return cache[table]
        res = None
        if self.has(table, "split_id"):
            # the overall line is split 1 in some sources and 0 in others; when both turn up, the one with more
            # lines is it (a stray line of the other must not empty every box score)
            n = {int(r[0]): r[1] for r in self.con.execute(f'select split_id, count(*) from "{table}" group by split_id')
                 if r[0] is not None}
            both = [v for v in (1, 0) if v in n]
            res = max(both, key=lambda v: n[v]) if both else (min(n) if n else None)
        cache[table] = res
        return res

    # ------------------------------------------------------------------ league + teams
    def _pick_league(self, league_id):
        self.leagues = self.q("select * from leagues") if "leagues" in self.tables else pd.DataFrame()
        teams = self.q("select * from teams") if "teams" in self.tables else pd.DataFrame()
        no_fav = str(self.my_team or "").strip().lower() in ("none", "no", "-")
        self.human_team_id = self.match_team(teams, self.my_team) if self.my_team and not no_fav else None
        if no_fav:
            pass
        elif self.human_team_id is None and self.has("human_managers", "team_id"):
            ht = self.q("select team_id from human_managers where team_id > 0")
            if len(ht):
                self.human_team_id = int(ht.team_id.iloc[0])
        elif self.human_team_id is None and "human_team" in teams.columns:
            ht = teams[teams.human_team == 1]
            if len(ht):
                self.human_team_id = int(ht.team_id.iloc[0])
        if league_id is None:
            if self.human_team_id is not None and len(teams):
                row = teams[teams.team_id == self.human_team_id]
                if len(row):
                    parent = row.get("parent_team_id", pd.Series([0])).iloc[0]
                    if parent and parent > 0 and parent in set(teams.team_id):
                        row = teams[teams.team_id == parent]
                    league_id = int(row.league_id.iloc[0])
            if league_id is None and len(teams):
                lvl = teams[teams.get("level", 1) == 1] if "level" in teams.columns else teams
                league_id = int((lvl if len(lvl) else teams).league_id.value_counts().idxmax())
        self.league_id = int(league_id) if league_id is not None else 0

        row = self.leagues[self.leagues.league_id == self.league_id] if len(self.leagues) else pd.DataFrame()
        r = row.iloc[0].to_dict() if len(row) else {}
        self.name = str(r.get("name") or "League")
        self.abbr = str(r.get("abbr") or "".join(w[0] for w in self.name.split()).upper())
        self._league_row = r

    def _load_teams(self):
        t = self.q("select * from teams") if "teams" in self.tables else pd.DataFrame(columns=["team_id"])
        for c, d in (("name", ""), ("nickname", ""), ("abbr", ""), ("league_id", 0), ("sub_league_id", 0),
                     ("division_id", 0), ("level", 1), ("parent_team_id", 0)):
            if c not in t.columns:
                t[c] = d
        t["city"] = t["name"].fillna("").astype(str)
        t["nickname"] = t["nickname"].fillna("").astype(str)
        t.loc[t.city == t.nickname, "city"] = ""  # OOTP 27 gives the Athletics "Athletics" as a city name, too
        t["full"] = (t["city"] + " " + t["nickname"]).str.strip().str.replace(r"^The ", "", regex=True)  # "the The United States ..."
        t["abbr"] = t["abbr"].fillna("").astype(str)
        t.loc[t.abbr == "", "abbr"] = t["full"].str[:3].str.upper()
        slugs, used = [], set()
        for _, row in t.iterrows():
            s = _slug(row.abbr) or f"t{row.team_id}"
            if s in used:
                s = f"{s}-{row.team_id}"
            used.add(s)
            slugs.append(s)
        t["slug"] = slugs
        self.all_teams = t.set_index("team_id", drop=False)
        real = t[pd.to_numeric(t["allstar_team"], errors="coerce").fillna(0) == 0] if "allstar_team" in t else t  # not the All-Star / Futures squads
        self.allstar_ids = set(t.team_id) - set(real.team_id)
        self.teams = real[real.league_id == self.league_id].set_index("team_id", drop=False)
        self.team_ids = list(self.teams.team_id)
        # minor league affiliates whose parent is one of our teams
        self.affiliates = t[t.parent_team_id.isin(self.team_ids) & ~t.team_id.isin(self.team_ids)].set_index("team_id", drop=False)
        if self.human_team_id is not None and self.human_team_id not in self.team_ids:
            row = self.all_teams.loc[self.human_team_id] if self.human_team_id in self.all_teams.index else None
            self.human_team_id = int(row.parent_team_id) if row is not None and row.parent_team_id in self.team_ids else None

    def team(self, team_id) -> Optional[dict]:
        try:
            return self.all_teams.loc[int(team_id)].to_dict()
        except (KeyError, ValueError, TypeError):
            return None

    def org_of(self, team_id) -> Optional[int]:
        """MLB-level organization that a team (or affiliate) belongs to."""
        if team_id in self.team_ids:
            return int(team_id)
        if team_id in self.affiliates.index:
            return int(self.affiliates.loc[team_id].parent_team_id)
        return None

    def division_names(self) -> dict:
        sub, div = {}, {}
        if self.has("sub_leagues", "sub_league_id", "name"):
            s = self.q("select * from sub_leagues" + self._where("sub_leagues", league_id=self.league_id)[0],
                       self._where("sub_leagues", league_id=self.league_id)[1])
            sub = {int(r.sub_league_id): str(r["name"]) for _, r in s.iterrows()}
        if self.has("divisions", "division_id", "name"):
            w, p = self._where("divisions", league_id=self.league_id)
            d = self.q("select * from divisions" + w, p)
            for _, r in d.iterrows():
                div[(int(r.get("sub_league_id", 0)), int(r.division_id))] = str(r["name"])
        return {"sub": sub, "div": div}

    # ------------------------------------------------------------------ players
    def _load_players(self):
        if "players" not in self.tables:
            self.players = pd.DataFrame(columns=["player_id", "name"]).set_index("player_id", drop=False)
            return
        p = self.q("select * from players")
        for c, d in (("first_name", ""), ("last_name", ""), ("nick_name", ""), ("position", 0), ("team_id", 0),
                     ("age", np.nan), ("bats", 0), ("throws", 0), ("retired", 0), ("organization_id", 0),
                     ("uniform_number", np.nan), ("role", 0)):
            if c not in p.columns:
                p[c] = d
        p["name"] = (p.first_name.fillna("").astype(str) + " " + p.last_name.fillna("").astype(str)).str.strip()
        p["pos"] = p.position.map(lambda x: POS.get(int(x), "") if pd.notna(x) else "")
        p["bt"] = p.bats.map(lambda x: HAND.get(int(x), "?") if pd.notna(x) else "?") + "/" + \
            p.throws.map(lambda x: HAND.get(int(x), "?") if pd.notna(x) else "?")
        self.players = p.set_index("player_id", drop=False)

    def _player_rows(self) -> dict:
        """player_id -> row dict, built once (row lookups in pandas are slow and this is called ~10^6 times a build)."""
        rows = getattr(self, "_prow", None)
        if rows is None or getattr(self, "_prow_src", None) is not self.players:
            p = self.players[~self.players.index.duplicated()]
            rows = p.to_dict("index")
            self._prow, self._prow_src = rows, self.players
        return rows

    def player(self, pid) -> Optional[dict]:
        try:
            r = self._player_rows().get(int(pid))
        except (ValueError, TypeError):
            return None
        return dict(r) if r is not None else None

    def pname(self, pid) -> str:
        try:
            r = self._player_rows().get(int(pid))
        except (ValueError, TypeError):
            r = None
        return r["name"] if r is not None else f"Player #{pid}"

    def ppos(self, pid) -> str:
        try:
            r = self._player_rows().get(int(pid))
        except (ValueError, TypeError):
            r = None
        return r["pos"] if r is not None else ""

    # ------------------------------------------------------------------ dates
    def _detect_dates(self):
        r = self._league_row
        self.season = None
        self.today = None
        cd = r.get("current_date")
        if cd is not None and str(cd) not in ("", "nan"):
            d = pd.to_datetime(cd, errors="coerce")
            if pd.notna(d):
                self.today = d.date()
        if r.get("season_year") and str(r.get("season_year")) != "nan":
            self.season = int(r["season_year"])
        g = self.games_df()
        played = g[g.played == 1] if len(g) else g
        if len(played) and (self.today is None or played.when.max().date() > self.today):
            self.today = played.when.max().date()  # box scores keep coming in after the last full report
        if self.today is None:
            self.today = date.today()
        if self.season is None:
            if len(played):
                self.season = int(played.when.max().year)
            else:
                self.season = self.today.year

    def _detect_home_side(self):
        """Work out whether runs0/hits0 belong to the home or away team by checking box scores."""
        self.home_idx = 1
        if not (self.has("games", "runs0", "runs1") and self.has("players_game_batting", "game_id", "team_id", "r")):
            return
        sample = self.q("""select g.game_id, g.home_team, g.away_team, g.runs0, g.runs1,
                              sum(case when b.team_id = g.home_team then b.r else 0 end) hr_
                       from games g join players_game_batting b on b.game_id = g.game_id
                       where g.played = 1 group by g.game_id limit 300""")
        if len(sample):
            home_is_1 = (sample.runs1 == sample.hr_).sum()
            home_is_0 = (sample.runs0 == sample.hr_).sum()
            self.home_idx = 0 if home_is_0 > home_is_1 else 1

    # ------------------------------------------------------------------ games
    @lru_cache(maxsize=None)
    def games_df(self) -> pd.DataFrame:
        if "games" not in self.tables:
            return pd.DataFrame(columns=["game_id", "when", "played", "home_team", "away_team"])
        w, p = self._where("games", league_id=self.league_id)
        g = self.q(f"select * from games{w}", p)
        g = ensure(g, ["played", "runs0", "runs1", "hits0", "hits1", "errors0", "errors1", "innings", "game_type",
                       "attendance", "winning_pitcher", "losing_pitcher", "save_pitcher", "starter0", "starter1"])
        g["when"] = pd.to_datetime(g.get("date"), errors="coerce")
        g = g[g.when.notna()].copy()
        return g

    def postseason_games(self) -> pd.DataFrame:
        """This season's playoff games between the league's own clubs (not the All-Star or Futures games, which
        a data dump files under the same game type)."""
        g = self.scored_games()
        if not len(g) or "game_type" not in g.columns:
            return g.iloc[0:0]
        return g[(g.game_type == 3) & (g.when.dt.year == self.season) & g.home_team.isin(self.team_ids)
                 & g.away_team.isin(self.team_ids)]

    def is_allstar_game(self, g) -> bool:
        return int(g.home_team) in self.allstar_ids or int(g.away_team) in self.allstar_ids

    def scored_games(self, start: Optional[date] = None, end: Optional[date] = None,
                     team_id=None, regular_only=False) -> pd.DataFrame:
        g = self.games_df()
        g = g[g.played == 1].copy()
        if start:
            g = g[g.when.dt.date >= start]
        if end:
            g = g[g.when.dt.date <= end]
        if team_id is not None:
            g = g[(g.home_team == team_id) | (g.away_team == team_id)]
        if regular_only and "game_type" in g.columns:
            g = g[g.game_type == 0]
        h, a = self.home_idx, 1 - self.home_idx
        g["home_runs"], g["away_runs"] = g[f"runs{h}"], g[f"runs{a}"]
        g["home_hits"], g["away_hits"] = g[f"hits{h}"], g[f"hits{a}"]
        g["home_err"], g["away_err"] = g[f"errors{h}"], g[f"errors{a}"]
        g["home_sp"], g["away_sp"] = g[f"starter{h}"], g[f"starter{a}"]
        g["winner"] = np.where(g.home_runs > g.away_runs, g.home_team, g.away_team)
        g["loser"] = np.where(g.home_runs > g.away_runs, g.away_team, g.home_team)
        return g.sort_values(["when", "game_id"])

    def upcoming_games(self, days=7, team_id=None) -> pd.DataFrame:
        g = self.games_df()
        g = g[(g.played == 0) & (g.when.dt.date >= self.today) & (g.when.dt.date <= self.today + timedelta(days=days))]
        if team_id is not None:
            g = g[(g.home_team == team_id) | (g.away_team == team_id)]
        return g.sort_values(["when", "game_id"])

    def linescore(self, game_id) -> dict:
        """{'away': [runs by inning], 'home': [...]}"""
        if not self.has("games_score", "game_id", "inning", "score"):
            return {}
        s = self.q("select * from games_score where game_id = ? order by inning", (int(game_id),))
        if not len(s):
            return {}
        team_col = "team" if "team" in s.columns else ("team_id" if "team_id" in s.columns else None)
        if team_col is None:
            return {}
        out = {}
        g = self.games_df().set_index("game_id").loc[int(game_id)]
        for side_val, grp in s.groupby(team_col):
            if team_col == "team":
                side = "home" if int(side_val) == self.home_idx else "away"
            else:
                side = "home" if int(side_val) == int(g.home_team) else "away"
            innings = int(grp.inning.max())
            arr = [""] * innings
            for _, r in grp.iterrows():
                arr[int(r.inning) - 1] = int(r.score) if pd.notna(r.score) else ""
            out[side] = arr
        return out

    def linescores_all(self) -> dict:
        """{game_id: {'away': [...], 'home': [...]}} for every game, in one query."""
        if not self.has("games_score", "game_id", "inning", "score", "team"):
            return {}
        s = self.q("select game_id, team, inning, score from games_score")
        out = {}
        for (gid, side_val), grp in s.groupby(["game_id", "team"]):
            side = "home" if int(side_val) == self.home_idx else "away"
            arr = [""] * int(grp.inning.max())
            for inn, sc in zip(grp.inning, grp.score):
                arr[int(inn) - 1] = int(sc) if pd.notna(sc) else ""
            out.setdefault(int(gid), {})[side] = arr
        return out

    def preload_boxes(self):
        """Load every box score line in two queries (instead of two per game) for bulk work like season recaps."""
        if getattr(self, "_box_cache", None) is not None:
            return
        cache = {}
        for kind, table in (("bat", "players_game_batting"), ("pit", "players_game_pitching_stats")):
            if not self.has(table, "game_id"):
                cache[kind] = {}
                continue
            sp = self._overall_split(table)
            w, p = self._where(table, split_id=sp)
            df = self.q(f"select * from {table}{w}", p)
            df = add_batting_rates(df) if kind == "bat" else add_pitching_rates(df)
            df["name"] = df.player_id.map(self.pname)
            if kind == "bat":
                df["pos"] = (df.position.map(lambda x: POS.get(int(x), "") if pd.notna(x) else "") if "position" in df.columns
                             else df.player_id.map(self.ppos))
                df = df.sort_values(["game_id", "team_id", "gs", "pa"], ascending=[True, True, False, False])
            else:
                df = df.sort_values(["game_id", "team_id", "gs", "outs"], ascending=[True, True, False, False])
            cache[kind] = {int(g): d for g, d in df.groupby("game_id", sort=False)}
        self._box_cache = cache

    def box_batting(self, game_id) -> pd.DataFrame:
        bc = getattr(self, "_box_cache", None)
        if bc is not None:
            return bc["bat"].get(int(game_id), pd.DataFrame()).copy()
        if not self.has("players_game_batting", "game_id"):
            return pd.DataFrame()
        sp = self._overall_split("players_game_batting")
        w, p = self._where("players_game_batting", game_id=int(game_id), split_id=sp)
        b = add_batting_rates(self.q(f"select * from players_game_batting{w}", p))
        if not len(b):
            return b
        b["name"] = b.player_id.map(self.pname)
        if "position" in b.columns:
            b["pos"] = b.position.map(lambda x: POS.get(int(x), "") if pd.notna(x) else "")
        else:
            b["pos"] = b.player_id.map(self.ppos)
        order = ["team_id", "gs", "pa"]
        return b.sort_values(order, ascending=[True, False, False])

    def box_pitching(self, game_id) -> pd.DataFrame:
        bc = getattr(self, "_box_cache", None)
        if bc is not None:
            return bc["pit"].get(int(game_id), pd.DataFrame()).copy()
        if not self.has("players_game_pitching_stats", "game_id"):
            return pd.DataFrame()
        sp = self._overall_split("players_game_pitching_stats")
        w, p = self._where("players_game_pitching_stats", game_id=int(game_id), split_id=sp)
        d = add_pitching_rates(self.q(f"select * from players_game_pitching_stats{w}", p))
        if not len(d):
            return d
        d["name"] = d.player_id.map(self.pname)
        return d.sort_values(["team_id", "gs", "outs"], ascending=[True, False, False])

    # ------------------------------------------------------------------ game logs (streaks)
    def game_logs(self, kind: str, start: Optional[date] = None, end: Optional[date] = None, player_id=None) -> pd.DataFrame:
        table = "players_game_batting" if kind == "bat" else "players_game_pitching_stats"
        if not self.has(table, "game_id", "player_id"):
            return pd.DataFrame()
        sp = self._overall_split(table)
        conds = ["g.league_id = ?"] if self.has("games", "league_id") else []
        params: list = [self.league_id] if conds else []
        if sp is not None:
            conds.append("x.split_id = ?")
            params.append(sp)
        if player_id is not None:
            conds.append("x.player_id = ?")
            params.append(int(player_id))
        where = (" where " + " and ".join(conds)) if conds else ""
        df = self.q(f"select x.*, g.date as gdate from {table} x join games g on g.game_id = x.game_id{where}", params)
        df["when"] = pd.to_datetime(df.gdate, errors="coerce")
        if start:
            df = df[df.when.dt.date >= start]
        if end:
            df = df[df.when.dt.date <= end]
        return add_batting_rates(df) if kind == "bat" else add_pitching_rates(df)

    def stretch(self, kind: str, days: int, min_pa=25, min_outs=24) -> pd.DataFrame:
        """Aggregated stats over the last `days` days (for hot/cold streaks)."""
        logs = self.game_logs(kind, start=self.today - timedelta(days=days), end=self.today)
        if not len(logs):
            return logs
        cnt = BAT_COUNT if kind == "bat" else PIT_COUNT
        cnt = [c for c in cnt if c in logs.columns and c != "war"]
        agg = logs.groupby("player_id")[cnt].sum().reset_index()
        agg["team_id"] = logs.groupby("player_id")["team_id"].last().values if "team_id" in logs.columns else 0
        agg["games"] = logs.groupby("player_id")["game_id"].nunique().values
        if kind == "bat":
            agg = add_batting_rates(agg)
            agg = agg[agg.pa >= min_pa]
        else:
            agg = add_pitching_rates(agg)
            agg = agg[agg.outs >= min_outs]
        agg["name"] = agg.player_id.map(self.pname)
        return agg

    # ------------------------------------------------------------------ season stats
    def _season_table(self, kind: str, year=None, league_only=True, level_one=True) -> pd.DataFrame:
        table = "players_career_batting_stats" if kind == "bat" else "players_career_pitching_stats"
        if table not in self.tables:
            return pd.DataFrame()
        sp = self._overall_split(table)
        conds = {"split_id": sp}
        if year is not None:
            conds["year"] = int(year)
        if league_only:
            conds["league_id"] = self.league_id
        if level_one and self.has(table, "level_id"):
            lv = self.q(f'select level_id, count(*) n from "{table}" where league_id = ? group by level_id order by n desc',
                        (self.league_id,)) if self.has(table, "league_id") else pd.DataFrame()
            if len(lv):
                conds["level_id"] = int(lv.level_id.iloc[0])
        w, p = self._where(table, **conds)
        return self.q(f'select * from "{table}"{w}', p)

    def season_stats(self, kind: str, year=None, by_team=False) -> pd.DataFrame:
        year = self.season if year is None else year
        raw = self._season_table(kind, year)
        if not len(raw):
            return self._season_from_logs(kind, year, by_team)
        cnt = [c for c in (BAT_COUNT if kind == "bat" else PIT_COUNT) if c in raw.columns]
        raw = ensure(raw, cnt)
        keys = ["player_id", "team_id"] if by_team else ["player_id"]
        agg = raw.groupby(keys)[cnt].sum().reset_index()
        if not by_team:
            last = raw.sort_values([c for c in ("stint",) if c in raw.columns] or ["player_id"]).groupby("player_id")["team_id"].last()
            agg["team_id"] = agg.player_id.map(last)
        agg = add_batting_rates(agg) if kind == "bat" else add_pitching_rates(agg)
        agg["name"] = agg.player_id.map(self.pname)
        agg["pos"] = agg.player_id.map(self.ppos)
        return agg

    def _season_from_logs(self, kind, year, by_team):
        logs = self.game_logs(kind)
        if not len(logs):
            return logs
        logs = logs[logs.when.dt.year == year]
        cnt = [c for c in (BAT_COUNT if kind == "bat" else PIT_COUNT) if c in logs.columns and c != "war"]
        keys = ["player_id", "team_id"] if by_team else ["player_id"]
        agg = logs.groupby(keys)[cnt].sum().reset_index()
        if not by_team:
            agg["team_id"] = agg.player_id.map(logs.groupby("player_id")["team_id"].last())
        agg = add_batting_rates(agg) if kind == "bat" else add_pitching_rates(agg)
        agg["name"] = agg.player_id.map(self.pname)
        agg["pos"] = agg.player_id.map(self.ppos)
        return agg

    def careers_all(self, kind: str) -> dict:
        """Every player's year-by-year stats in one query: {player_id: DataFrame}."""
        cache = self.__dict__.setdefault("_career_cache", {})
        if kind in cache:
            return cache[kind]
        table = "players_career_batting_stats" if kind == "bat" else "players_career_pitching_stats"
        out = {}
        if self.has(table, "player_id"):
            sp = self._overall_split(table)
            w, p = self._where(table, split_id=sp)
            raw = self.q(f'select * from "{table}"{w}', p)
            if len(raw):
                cnt = [c for c in (BAT_COUNT if kind == "bat" else PIT_COUNT) if c in raw.columns]
                raw = ensure(raw, cnt + ["level_id", "league_id"])
                agg = raw.groupby(["player_id", "year", "team_id", "league_id", "level_id"])[cnt].sum().reset_index()
                agg = add_batting_rates(agg) if kind == "bat" else add_pitching_rates(agg)
                abbr = self.all_teams.abbr.to_dict()
                agg["team"] = agg.team_id.map(abbr).fillna("-")
                lg = dict(zip(self.leagues.league_id, self.leagues.abbr)) if len(self.leagues) and "abbr" in self.leagues else {}
                agg["lg"] = agg.league_id.map(lg).fillna("")
                agg = agg.sort_values(["player_id", "year", "level_id"]).reset_index(drop=True)
                out = CareerMap(agg)
        cache[kind] = out
        return out

    def careers_frame(self, kind: str) -> pd.DataFrame:
        """All players' year-by-year stats in one frame (with player_id)."""
        m = self.careers_all(kind)
        return m.frame if isinstance(m, CareerMap) else pd.DataFrame()

    def career_records(self, kind: str) -> dict:
        """{player_id: [row dicts]}: careers_all() as plain rows, converted in one pass."""
        cache = self.__dict__.setdefault("_career_rec_cache", {})
        if kind not in cache:
            out = {}
            big = self.careers_frame(kind)
            if len(big):
                for r in big.to_dict("records"):
                    pid = r.pop("player_id")
                    out.setdefault(int(pid), []).append(r)
            cache[kind] = out
        return cache[kind]

    def player_career(self, pid, kind: str) -> pd.DataFrame:
        try:
            return self.careers_all(kind).get(int(pid), pd.DataFrame())
        except (TypeError, ValueError):
            return pd.DataFrame()

    def _league_abbr(self, lid) -> str:
        if not len(self.leagues):
            return ""
        r = self.leagues[self.leagues.league_id == lid]
        return str(r.abbr.iloc[0]) if len(r) and "abbr" in r.columns else ""

    # ------------------------------------------------------------------ standings
    def standings(self) -> pd.DataFrame:
        t = self.teams.copy()
        g = self.scored_games(regular_only=True)
        g = g[g.when.dt.year == self.season] if len(g) else g
        rec = None
        if self.has("team_record", "team_id", "w", "l"):
            rec = self.q("select * from team_record").set_index("team_id")
        rows = []
        for tid, team in t.iterrows():
            tg = g[(g.home_team == tid) | (g.away_team == tid)]
            rf = np.where(tg.home_team == tid, tg.home_runs, tg.away_runs).sum()
            ra = np.where(tg.home_team == tid, tg.away_runs, tg.home_runs).sum()
            won = (tg.winner == tid).values
            w, l = int(won.sum()), int(len(won) - won.sum())
            if rec is not None and tid in rec.index and int(rec.loc[tid, "w"]) + int(rec.loc[tid, "l"]) > w + l:
                # the reports' record covers games we don't have box scores for; box scores win once they catch up
                w, l = int(rec.loc[tid, "w"]), int(rec.loc[tid, "l"])
            last10 = won[-10:]
            streak = ""
            if len(won):
                kind = won[-1]
                n = 0
                for x in won[::-1]:
                    if x != kind:
                        break
                    n += 1
                streak = f"{'W' if kind else 'L'}{n}"
            home = tg[tg.home_team == tid]
            away = tg[tg.away_team == tid]
            rows.append(dict(
                team_id=tid, abbr=team.abbr, full=team.full, slug=team.slug, city=team.city, nickname=team.nickname,
                sub_league_id=int(team.sub_league_id or 0), division_id=int(team.division_id or 0),
                w=w, l=l, pct=w / (w + l) if w + l else 0.0, rf=int(rf), ra=int(ra), rd=int(rf - ra),
                l10=f"{int(last10.sum())}-{int(len(last10) - last10.sum())}", streak=streak,
                home=f"{int((home.winner == tid).sum())}-{int((home.winner != tid).sum())}",
                away=f"{int((away.winner == tid).sum())}-{int((away.winner != tid).sum())}",
                xpct=(rf ** 1.83 / (rf ** 1.83 + ra ** 1.83)) if rf + ra else 0.5,
            ))
        s = pd.DataFrame(rows)
        if not len(s):
            return s
        s["gb"] = 0.0
        for _, grp in s.groupby(["sub_league_id", "division_id"]):
            lead = grp.sort_values("pct", ascending=False).iloc[0]
            s.loc[grp.index, "gb"] = ((lead.w - grp.w) + (grp.l - lead.l)) / 2
        s["games_left"] = 162 - (s.w + s.l)
        if len(g):
            sched = self.games_df()
            sched = sched[sched.get("game_type", 0) == 0] if "game_type" in sched.columns else sched
            total = pd.concat([sched.home_team, sched.away_team]).value_counts()
            s["games_left"] = s.team_id.map(lambda t: int(total.get(t, 162))) - (s.w + s.l)
        return s.sort_values(["sub_league_id", "division_id", "pct"], ascending=[True, True, False])

    # ------------------------------------------------------------------ contracts
    def contracts(self, split: bool = False) -> pd.DataFrame:
        """One row per player (salary = everything still owed him, org = his current club).

        After a trade with money retained, OOTP lists the player on both clubs' payrolls; pass
        split=True to keep those rows apart (for team payroll totals)."""
        cache = self.__dict__.setdefault("_contracts_cache", {})
        if split not in cache:
            cache[split] = self._contracts(split)
        return cache[split].copy()

    def _contracts(self, split: bool = False) -> pd.DataFrame:
        if not self.has("players_contract", "player_id"):
            return pd.DataFrame()
        c = self.q("select * from players_contract")
        c = ensure(c, ["years", "current_year", "is_major", "no_trade", "team_id",
                       "last_year_team_option", "last_year_player_option", "last_year_vesting_option"])
        zero_based = (c.current_year == 0).any()
        idx = c.current_year if zero_based else (c.current_year - 1).clip(lower=0)
        if "season_year" in c.columns and self.season:
            # OOTP moves contracts on to next season right after the playoffs, while the site still covers the season
            # just played. Read them as of that season: a deal signed for next season has an index of -1 (it hasn't
            # started, so it isn't expiring) and every other deal is one year earlier.
            sy = pd.to_numeric(c.season_year, errors="coerce").fillna(0)
            rolled = (sy > 0) & (sy + idx == int(self.season) + 1)
            if rolled.mean() > 0.5:
                idx = idx - rolled.astype(int)
        at = idx.clip(lower=0)
        sal_cols = [f"salary{i}" for i in range(20) if f"salary{i}" in c.columns]

        def cur_sal(r):
            col = f"salary{int(at.loc[r.name])}"
            return r[col] if col in r and pd.notna(r[col]) else (r[sal_cols[0]] if sal_cols else 0)

        c["salary"] = c.apply(cur_sal, axis=1) if sal_cols else 0
        c["years_left"] = (c.years - idx).clip(lower=0).astype(int)  # including this season
        c["total_left"] = c.apply(lambda r: sum(float(r.get(f"salary{i}", 0) or 0)
                                                for i in range(int(at.loc[r.name]), int(r.years))), axis=1) if sal_cols else 0
        c["name"] = c.player_id.map(self.pname)
        c["pos"] = c.player_id.map(self.ppos)
        c["age"] = c.player_id.map(lambda p: (self.player(p) or {}).get("age"))
        c["org"] = c.team_id.map(self.org_of)
        c = c[c.org.notna()]
        if split or not c.player_id.duplicated().any():
            return c
        pl = self.players.set_index("player_id")
        now = pl.get("organization_id", pl.get("team_id"))
        cur = c.player_id.map(lambda p: self.org_of(int(now.get(p))) if pd.notna(now.get(p)) else None)
        c = c.assign(_home=(c.org == cur).astype(int))
        tot = c.groupby("player_id")[["salary", "total_left"]].sum()
        c = c.sort_values(["_home", "salary"], ascending=False).drop_duplicates("player_id").drop(columns="_home")
        c["salary"] = c.player_id.map(tot.salary)
        c["total_left"] = c.player_id.map(tot.total_left)
        return c.sort_index()

    def extensions(self) -> dict:
        """{player_id: {years, total, starts}} for extensions signed but not started (from the CSV dump)."""
        if getattr(self, "_ext_cache", None) is not None:
            return self._ext_cache
        out = {}
        if self.has("players_contract_extension", "player_id", "years"):
            e = self.q("select * from players_contract_extension")
            for r in e.to_dict("records"):
                y = int(r.get("years") or 0)
                if y <= 0:
                    continue  # the dump has a row for every player; an empty one means no extension
                tot = sum(float(r.get(f"salary{i}") or 0) for i in range(y) if r.get(f"salary{i}") == r.get(f"salary{i}"))
                out[int(r["player_id"])] = dict(years=y, total=tot, starts=int(r["season_year"]) if r.get("season_year") == r.get("season_year") and r.get("season_year") else None)
        self._ext_cache = out
        return out

    def service_time(self) -> pd.Series:
        if self.has("players_roster_status", "player_id", "mlb_service_years"):
            s = self.q("select player_id, mlb_service_years from players_roster_status")
            return s.groupby("player_id").mlb_service_years.max()
        return pd.Series(dtype=float)

    # ------------------------------------------------------------------ injuries
    def injuries(self) -> pd.DataFrame:
        p = self.players
        out = pd.DataFrame()
        if "injury_is_injured" in p.columns or "injury_left" in p.columns or "injury_dl_left" in p.columns:
            p = ensure(p.copy(), ["injury_is_injured", "injury_left", "injury_dl_left", "injury_career_ending"])
            out = p[(p.injury_is_injured == 1) | (p.injury_left > 0)].copy()
            out["days_out"] = out[["injury_left", "injury_dl_left"]].max(axis=1)
        if self.has("players_roster_status", "player_id", "is_on_dl"):
            rs = ensure(self.q("select * from players_roster_status"), ["is_on_dl", "is_on_dl60"])
            dl = rs[(rs.is_on_dl == 1) | (rs.is_on_dl60 == 1)]
            extra = self.players[self.players.player_id.isin(dl.player_id) & ~self.players.player_id.isin(out.get("player_id", []))].copy()
            extra["days_out"] = np.nan
            extra["il"] = extra.player_id.map(dl.set_index("player_id").is_on_dl60.map(lambda x: "60-day IL" if x else "IL"))
            out = pd.concat([out, extra])
        if not len(out):
            return out
        out["org"] = out.team_id.map(self.org_of)
        out = out[out.org.notna()]
        if "il" not in out.columns:
            out["il"] = "Injured"
        out["il"] = out["il"].fillna("Injured")
        return out

    # ------------------------------------------------------------------ trades
    def trades(self) -> pd.DataFrame:
        if not self.has("trade_history", "summary"):
            return pd.DataFrame()
        t = self.q("select * from trade_history")
        t["when"] = pd.to_datetime(t.get("date"), errors="coerce")
        tcols = [c for c in t.columns if re.fullmatch(r"team_id_\d+", c)]
        if tcols:
            t = t[t[tcols].isin(self.team_ids).any(axis=1)]
        if {"team_id_0", "team_id_1", "player_id_0_0"} <= set(t.columns):  # OOTP 27: tagged, often cut-off summaries
            t["summary"] = [self._trade_summary(r) for _, r in t.iterrows()]
        if not any(c.startswith("player_id_") for c in t.columns):
            ids = t.summary.map(lambda s: self.find_players_in(str(s)))
            for i in range(4):
                t[f"player_id_{i}"] = ids.map(lambda x: x[i] if len(x) > i else 0)
        return t.sort_values("when", ascending=False)

    _TRADE_DESC = re.compile(r"((?:\d+-year old )?(?:minor league )?(?:[A-Z0-9]{1,3} )?)<([^:<>]+):player#(\d+)>?(\s*\(retaining \d+%\))?")

    def _trade_summary(self, r) -> str:
        """OOTP 27 writes trade summaries with link tags (<Name:player#id>), in the present tense ("The Cubs trade"), and
        cuts long ones off mid-word. Write them again from the trade's own team and player ids, in OOTP 26's form:
        "The Chicago Cubs traded ... to the San Francisco Giants, getting ... in return." Each player keeps the
        description OOTP gave him ("25-year old minor league RHP") where the summary still has it."""
        text = str(r.get("summary") or "")
        desc = {int(m.group(3)): (m.group(1) + m.group(2) + (m.group(4) or "")).strip() for m in self._TRADE_DESC.finditer(text)
                if text.find(">", m.start()) >= 0}

        def who(pid):
            if pid in desc:
                return desc[pid]
            p = self.player(pid) or {}
            pos = p.get("pos") or ""
            if pos in ("P", "SP", "RP"):
                pos = {1: "RHP", 2: "LHP"}.get(p.get("throws"), "P")
            minor = "" if p.get("team_id") in self.team_ids else "minor league "
            age = f"{int(p['age'])}-year old " if p.get("age") else ""
            return f"{age}{minor}{pos} {self.pname(pid)}".strip()

        def side(k):
            items = [who(int(r[c])) for c in sorted((c for c in r.index if re.fullmatch(fr"player_id_{k}_\d+", c)),
                                                     key=lambda c: int(c.rsplit("_", 1)[1]))
                     if pd.notna(r[c]) and int(r[c]) > 0]
            cash = r.get(f"cash_{k}")
            if pd.notna(cash) and cash and int(cash) > 0:
                items.append(f"${int(cash):,} in cash")
            if not items:
                return "future considerations"
            return items[0] if len(items) == 1 else (" and ".join(items) if len(items) == 2 else ", ".join(items[:-1]) + ", and " + items[-1])

        try:
            a, b = int(r["team_id_0"]), int(r["team_id_1"])
        except (TypeError, ValueError):
            return re.sub(r"<([^:<>]+):(?:team|player|league)#\d*>?", r"\1", text)
        return f"The {self.team(a)['full']} traded {side(0)} to the {self.team(b)['full']}, getting {side(1)} in return."

    def news_messages(self, limit=40) -> pd.DataFrame:
        """OOTP's own in-game news (if exported) -- useful context for the writers."""
        if not self.has("messages", "subject"):
            return pd.DataFrame()
        m = self.q("select * from messages")
        m["when"] = pd.to_datetime(m.get("date"), errors="coerce")
        return m.sort_values("when", ascending=False).head(limit)

    # ------------------------------------------------------------------ prospects
    def draft_date(self):
        """The amateur draft's date this season (from OOTP's data dump), or None."""
        try:
            r = self.q("select value from _meta where key=?", (f"draft_date_{self.league_id}",))
        except Exception:
            return None
        if not len(r):
            return None
        from datetime import date as _d
        try:
            return _d.fromisoformat(r.value.iloc[0][:10])
        except ValueError:
            return None

    def graduated(self, before_year=None) -> set:
        """Players past rookie limits (130 career MLB at-bats or 50 innings), so no longer prospects.
        before_year: count only seasons before that year (for judging an old prospect list)."""
        key = before_year or 0
        cache = self.__dict__.setdefault("_grad", {})
        if key in cache:
            return cache[key]
        ab, outs = {}, {}
        for kind, col, acc in (("bat", "ab", ab), ("pit", "outs", outs)):
            t = self._season_table(kind)
            years = set()
            if len(t) and col in t:
                if before_year:
                    t = t[t.year < before_year]
                years = set(t.year.unique())
                for pid, v in t.groupby("player_id")[col].sum().items():
                    acc[int(pid)] = acc.get(int(pid), 0) + float(v)
            if not before_year and self.season not in years:  # this season only in the game logs so far
                s = self.season_stats(kind)
                if len(s) and col in s:
                    for pid, v in zip(s.player_id, s[col]):
                        acc[int(pid)] = acc.get(int(pid), 0) + float(v or 0)
        out = {p for p, v in ab.items() if v >= 130} | {p for p, v in outs.items() if v >= 150}
        cache[key] = out
        return out

    def prospects(self, max_age=24) -> pd.DataFrame:
        """Young players in our organizations who are currently in the minors and still have rookie status."""
        p = self.players
        minors = p[p.team_id.isin(self.affiliates.index) & (pd.to_numeric(p.age, errors="coerce") <= max_age)
                   & ~p.player_id.isin(self.graduated())].copy()
        if not len(minors):
            return minors
        minors["org"] = minors.team_id.map(self.org_of)
        minors["level"] = minors.team_id.map(lambda t: (self.team(t) or {}).get("level", 0))
        minors["affiliate"] = minors.team_id.map(lambda t: (self.team(t) or {}).get("full", ""))
        # optional OOTP ratings
        for table, oa, pot in (("players_value", "oa_rating", "pot_rating"), ("players", "oa", "pot")):
            if self.has(table, "player_id", oa, pot):
                r = self.q(f'select player_id, "{oa}" oa, "{pot}" pot from "{table}"').groupby("player_id").max()
                minors["oa"] = minors.player_id.map(r.oa)
                minors["pot"] = minors.player_id.map(r.pot)
                break
        bat = self._season_table("bat", self.season, league_only=False, level_one=False)
        pit = self._season_table("pit", self.season, league_only=False, level_one=False)
        score = {}
        line = {}
        if len(bat):
            b = add_batting_rates(ensure(bat, BAT_COUNT).groupby("player_id")[BAT_COUNT].sum().reset_index())
            b = b[b.player_id.isin(minors.player_id) & (b.pa >= 60)]
            for _, r in b.iterrows():
                score[r.player_id] = (r.ops - 0.700) * min(r.pa, 400) / 100
                line[r.player_id] = f"{r.avg:.3f}/{r.obp:.3f}/{r.slg:.3f}, {int(r.hr)} HR, {int(r.sb)} SB in {int(r.pa)} PA".replace("0.", ".")
        if len(pit):
            q = add_pitching_rates(ensure(pit, PIT_COUNT).groupby("player_id")[PIT_COUNT].sum().reset_index())
            q = q[q.player_id.isin(minors.player_id) & (q.outs >= 60)]
            for _, r in q.iterrows():
                s = (4.30 - r.era) * min(r.outs / 3, 120) / 40 + (r.k9 - 8) * 0.3
                if s > score.get(r.player_id, -99):
                    score[r.player_id] = s
                    line[r.player_id] = f"{r.era:.2f} ERA, {r.k9:.1f} K/9, {r.ipd} IP"
        minors["perf"] = minors.player_id.map(score).fillna(-1.0)
        minors["line"] = minors.player_id.map(line).fillna("")
        age_bonus = (25 - pd.to_numeric(minors.age, errors="coerce").fillna(25)) * 0.5
        lvl_bonus = (6 - pd.to_numeric(minors.level, errors="coerce").fillna(6)).clip(lower=0) * 0.3
        minors["score"] = minors.perf + age_bonus + lvl_bonus
        if "pot" in minors.columns and minors.pot.notna().any():
            minors["score"] = minors.score + pd.to_numeric(minors.pot, errors="coerce").fillna(0) / 10
        return minors.sort_values("score", ascending=False)

    # ------------------------------------------------------------------ dated feeds (HTML reports)
    def events(self, table: str, days: Optional[int] = None, kinds=None) -> pd.DataFrame:
        """Transactions / OOTP news items, newest first. Only exists when imported from HTML reports."""
        if not self.has(table, "date", "text"):
            if table in ("transactions", "transactions_all") and (self.has("transactions_csv", "date", "text")
                                                                  or self.has("transactions_dat", "date", "text")):
                # no reports, only data dumps: the moves worked out from the dumps are the whole feed
                e = pd.DataFrame(columns=["date", "text", "kind", "team_ids", "player_ids"])
                e["when"] = pd.to_datetime(e.date)
                e = self._with_dump_moves(e)
                if days is not None:
                    e = e[e.when.dt.date > self.today - timedelta(days=days)]
                if kinds and "kind" in e.columns:
                    e = e[e.kind.isin(list(kinds))]
                e["team_ids"] = e.get("team_ids", "").fillna("").astype(str)
                return e.sort_values("when", ascending=False)
            return pd.DataFrame(columns=["date", "text", "kind", "when", "team_ids"])
        e = self.q(f'select * from "{table}"')
        e["when"] = pd.to_datetime(e.date, errors="coerce")
        if table in ("transactions", "transactions_all"):
            e = self._with_dump_moves(e)
        if days is not None:
            e = e[e.when.dt.date > self.today - timedelta(days=days)]
        if kinds and "kind" in e.columns:
            e = e[e.kind.isin(list(kinds))]
        e["team_ids"] = e.get("team_ids", "").fillna("").astype(str)
        return e.sort_values("when", ascending=False)

    def _with_dump_moves(self, ev: pd.DataFrame) -> pd.DataFrame:
        """Add moves worked out from OOTP's data dump (csv_overlay) that the reports don't list yet."""
        ev = ev.assign(via="")
        parts = [self.q(f'select * from "{t}"').assign(via=v) for t, v in (("transactions_csv", "dump"), ("transactions_dat", "save"))
                 if self.has(t, "date", "text")]
        cx = pd.concat([p for p in parts if len(p)], ignore_index=True) if any(len(p) for p in parts) else pd.DataFrame()
        if not len(cx):
            return ev
        cx["when"] = pd.to_datetime(cx.date, errors="coerce")
        first_org = lambda ids: next((self.org_of(int(x)) for x in str(ids or "").split(",") if x.strip().isdigit()), None)  # noqa: E731
        seen = {}
        for pids, kind, tids, when in zip(ev.get("player_ids", pd.Series("", index=ev.index)), ev.kind, ev.team_ids.astype(str), ev.when):
            o = first_org(tids)
            for p in str(pids or "").split(","):
                if p.strip().isdigit():
                    seen.setdefault((int(p), str(kind), o), []).append(when)
        texts = set(ev.text)

        def reported(r):
            pid = str(r.player_ids or "").split(",")[0]
            if not pid.strip().isdigit():
                return r.text in texts
            o = first_org(r.team_ids)
            hits = seen.get((int(pid), r.kind, o), []) + seen.get((int(pid), "trade", o), [])
            if getattr(r, "via", "") == "save":  # dated to the day (or a short range): the same move only if it's then
                lo = pd.to_datetime(getattr(r, "earliest", None) or r.when, errors="coerce")
                lo = r.when if pd.isna(lo) else lo
                return any(lo - pd.Timedelta(days=1) <= h <= r.when + pd.Timedelta(days=1) for h in hits if pd.notna(h))
            return any(abs((h - r.when).days) <= 45 for h in hits if pd.notna(h))
        cx = cx[~cx.apply(reported, axis=1)]
        # the same move worked out from both a dump and the save files: keep the dump's
        if len(cx) and (cx.via == "save").any() and (cx.via == "dump").any():
            d = cx[cx.via == "dump"]
            dk = {}
            for k in zip(d.player_ids.astype(str), d.kind, d.team_ids.astype(str), d.when):
                dk.setdefault(k[:3], []).append(k[3])
            dup = cx.apply(lambda r: r.via == "save" and any(abs((w - r.when).days) <= 45 for w in
                                                             dk.get((str(r.player_ids), r.kind, str(r.team_ids)), []) if pd.notna(w)), axis=1)
            cx = cx[~dup]
        return pd.concat([ev, cx], ignore_index=True) if len(cx) else ev

    def find_players_in(self, text: str, limit=6) -> List[int]:
        """Player ids whose full name appears in a piece of text (for feeds that only name players)."""
        if not hasattr(self, "_name_lookup"):
            p = self.players[self.players.name.str.len() > 4]
            self._name_lookup = {}
            for pid, n, tid in zip(p.player_id, p.name, p.team_id):
                self._name_lookup.setdefault(n.split()[-1], []).append((n, int(pid), tid))
        found = []
        for word in set(re.findall(r"[A-Z][\w'\-.]+", text)):
            for n, pid, tid in self._name_lookup.get(word, []):
                if n in text and pid not in found:
                    found.append(pid)
        return found[:limit]

    def free_agent_ids(self) -> list:
        if self.has("free_agents", "player_id"):
            return list(self.q("select player_id from free_agents").player_id)
        pl = self.players  # a data dump has no free-agent list, but flags each player
        if "free_agent" in pl:
            fa = (pd.to_numeric(pl.free_agent, errors="coerce") == 1) & (pd.to_numeric(pl.get("retired", 0), errors="coerce").fillna(0) == 0)
            return [int(x) for x in pl[fa].player_id]
        return []

    def last_mlb_team(self, pid) -> Optional[int]:
        c = self.player_career(pid, "bat")
        p = self.player_career(pid, "pit")
        rows = pd.concat([x for x in (c, p) if len(x)]) if len(c) or len(p) else pd.DataFrame()
        if not len(rows):
            return None
        rows = rows[rows.league_id == self.league_id]
        return int(rows.sort_values("year").team_id.iloc[-1]) if len(rows) else None


class AsOfLeague(League):
    """The league as it stood at the end of a past day: later games unplayed, later logs and moves hidden, and
    this season's stats rebuilt from game logs (WAR scaled from the season totals by playing time)."""

    def games_df(self):
        if getattr(self, "_asof_games", None) is None:
            g = League.games_df.__wrapped__(self).copy()
            g.loc[g.when.dt.date > self._cutoff, "played"] = 0
            self._asof_games = g
        return self._asof_games

    def has(self, table, *cols):
        if table == "team_record":  # season-to-date records from the reports: not as of this day
            return False
        return super().has(table, *cols)

    def game_logs(self, kind, start=None, end=None, player_id=None):
        end = min(end, self._cutoff) if end else self._cutoff
        return super().game_logs(kind, start, end, player_id)

    def _season_table(self, kind, year=None, league_only=True, level_one=True):
        if year is None or int(year) >= self.season:
            return pd.DataFrame()  # forces season stats to come from the (cut-off) game logs
        return super()._season_table(kind, year, league_only, level_one)

    def season_stats(self, kind, year=None, by_team=False):
        year = self.season if year is None else year
        s = super().season_stats(kind, year, by_team)
        if int(year) == self.season and len(s):
            full = League._season_table(self, kind, year)
            den = "pa" if kind == "bat" else "outs"
            if len(full) and "war" in full and den in full and den in s:
                f = full.groupby("player_id")[["war", den]].sum()
                share = (s[den] / s.player_id.map(f[den]).replace(0, np.nan)).clip(upper=1).fillna(0)
                s["war"] = s.player_id.map(f.war).fillna(0) * share
        return s

    def events(self, table, days=None, kinds=None):
        e = super().events(table, days, kinds)
        return e[e.when.dt.date <= self._cutoff] if len(e) else e


def as_of(league: League, cutoff) -> AsOfLeague:
    import copy
    A = copy.copy(league)
    A.__class__ = AsOfLeague
    A._cutoff = cutoff
    A.today = cutoff
    for k in ("_asof_games", "_market"):
        A.__dict__.pop(k, None)
    return A
