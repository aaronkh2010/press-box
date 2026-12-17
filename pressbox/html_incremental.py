"""Catch up between full report exports.

OOTP only rewrites the whole HTML report set (standings, player pages, rosters) when you press Create Reports.
While it sims, though, it does write each day's box scores. This adds those new games to the existing database:
the games themselves, every batting and pitching line, the season totals on the player pages, and the team
records. Rosters, contracts, injuries and transactions catch up at the next full export.
"""
from __future__ import annotations

import os
import sqlite3
from pathlib import Path

import pandas as pd

from .html_import import parse_box

BAT_ADD = ["ab", "r", "h", "d", "t", "hr", "rbi", "bb", "k", "sb", "cs", "sf", "sh", "hp", "pa", "g", "gs"]
PIT_ADD = ["outs", "ha", "r", "er", "bb", "k", "hra", "g", "gs", "w", "l", "s", "cg", "sho"]


def newest_box(html_dir: Path) -> float:
    """Newest box-score write time (OOTP rewrites the day's box scores while it sims)."""
    d = Path(html_dir) / "box_scores"
    best = 0.0
    try:
        with os.scandir(d) as it:
            for e in it:
                if e.name.startswith("game_box_"):
                    m = e.stat().st_mtime
                    if m > best:
                        best = m
    except OSError:
        pass
    return best


def _meta(con, key):
    try:
        r = con.execute("select value from _meta where key=?", (key,)).fetchone()
        return r[0] if r else None
    except sqlite3.Error:
        return None


def _set_meta(con, key, value):
    con.execute("insert or replace into _meta values(?, ?)", (key, str(value)))


def mark_full_import(db_path: Path, html_dir: Path):
    con = sqlite3.connect(db_path)
    _set_meta(con, "box_mtime", newest_box(html_dir))
    con.commit()
    con.close()


def start_after(db_path: Path, when: float):
    """After a fresh CSV import: box scores written after the dump (when) are the ones still to add."""
    con = sqlite3.connect(db_path)
    _set_meta(con, "box_mtime", when)
    con.commit()
    con.close()


def catch_up(html_dir: Path, db_path: Path, log=print) -> int:
    """Add box scores written since the last import. Returns how many games were added or updated."""
    H = Path(html_dir)
    con = sqlite3.connect(db_path)
    try:
        since = _meta(con, "box_mtime")
        since = float(since) if since else os.path.getmtime(db_path)
        files = []
        with os.scandir(H / "box_scores") as it:
            for e in it:
                if e.name.startswith("game_box_") and e.stat().st_mtime > since:
                    files.append(e.path)
        if not files:
            return 0
        newest = max(os.path.getmtime(f) for f in files)
        teams = pd.read_sql("select * from teams", con)
        leagues = pd.read_sql("select * from leagues", con)
        lg_abbr = dict(zip(leagues.league_id, leagues.abbr))
        name_to_team = {}
        for r in teams.itertuples():
            full = f"{r.name} {r.nickname}".strip()
            name_to_team[(lg_abbr.get(r.league_id), full)] = int(r.team_id)
        boxes = [b for b in (parse_box(f, name_to_team) for f in sorted(files)) if b]
        if not boxes:
            _set_meta(con, "box_mtime", newest)
            con.commit()
            return 0
        abbr_to_lid = {v: k for k, v in lg_abbr.items()}
        old_games = pd.read_sql("select game_id, played, date, league_id, game_type from games", con)
        known = old_games.set_index("game_id")
        # first/last regular-season date per league and year, to type new non-regular games
        og = old_games.assign(dt=pd.to_datetime(old_games.date, errors="coerce"))
        games, bat, pit, score, hrs = [], [], [], [], []
        # box lines take the split the table already uses for overall lines: 1 from the reports, but a CSV dump
        # writes batting game logs as 0, and mixing the two empties one kind of box score or the other
        usual = {}
        for t in ("players_game_batting", "players_game_pitching_stats"):
            try:
                r = con.execute(f'select split_id from "{t}" where split_id in (0, 1) group by split_id '
                                f'order by count(*) desc limit 1').fetchone()
            except Exception:
                r = None
            usual[t] = int(r[0]) if r and r[0] is not None else 1
        fresh = set()  # games that weren't already counted as played
        for b in boxes:
            g = dict(b["game"])
            gid = int(g["game_id"])
            lid = abbr_to_lid.get(g.pop("league_abbr"), None)
            reg = g.pop("regular", 0)
            g["league_id"] = lid
            dt = pd.to_datetime(g["date"])
            if reg:
                g["game_type"] = 0
            else:
                rs = og[(og.league_id == lid) & (og.game_type == 0) & (og.dt.dt.year == dt.year)]
                g["game_type"] = 2 if len(rs) and dt < rs.dt.min() else 3 if len(rs) else 0
            prev = known.loc[[gid]].iloc[0] if gid in known.index else None
            if prev is None or int(prev.played or 0) != 1 or str(prev.date)[:10] != str(g["date"])[:10]:  # ids get reused across seasons
                fresh.add(gid)
            games.append(g)
            for r in b["bat"]:
                bat.append(dict(r, league_id=lid, year=dt.year, level_id=1, split_id=usual["players_game_batting"]))
            for r in b["pit"]:
                pit.append(dict(r, league_id=lid, year=dt.year, level_id=1, split_id=usual["players_game_pitching_stats"]))
            score += b["score"]
            hrs += b.get("hrs", [])
        ids = [int(g["game_id"]) for g in games]
        q = ",".join("?" * len(ids))
        has_hr = con.execute("select 1 from sqlite_master where name='box_hr'").fetchone()
        for t in ("games", "games_score", "players_game_batting", "players_game_pitching_stats") + (("box_hr",) if has_hr else ()):
            con.execute(f'delete from "{t}" where game_id in ({q})', ids)
        if hrs and not has_hr:  # saves imported before home-run details were kept (or from a CSV dump)
            pd.DataFrame(hrs).head(0).to_sql("box_hr", con, index=False)
        for name, rows in (("games", games), ("games_score", score), ("players_game_batting", bat),
                           ("players_game_pitching_stats", pit), ("box_hr", hrs)):
            if rows:
                df = pd.DataFrame(rows)
                cols = [c[1] for c in con.execute(f'pragma table_info("{name}")')]
                df = df[[c for c in df.columns if c in cols]]
                # a CSV dump writes these tables with headers only, so every column was created as text:
                # an empty table is recreated from the real rows, which gives the columns their proper types
                empty = cols and con.execute(f'select count(*) from "{name}"').fetchone()[0] == 0
                df.to_sql(name, con, index=False, if_exists="replace" if empty else "append")
        # season totals (the player pages' career tables) and team records: only for games not counted before
        level = dict(zip(teams.team_id, teams.level))
        team_lid = dict(zip(teams.team_id, teams.league_id))
        new_bat = pd.DataFrame([r for r in bat if r["game_id"] in fresh])
        new_pit = pd.DataFrame([r for r in pit if r["game_id"] in fresh])
        _add_career(con, "players_career_batting_stats", new_bat, BAT_ADD, level, team_lid)
        _add_career(con, "players_career_pitching_stats", new_pit, PIT_ADD, level, team_lid)
        _add_records(con, [g for g in games if g["game_id"] in fresh and g.get("game_type") == 0])
        # the league date moves to the day after the newest game
        last = max(pd.to_datetime(g["date"]) for g in games)
        nxt = (last + pd.Timedelta(days=1)).date().isoformat()
        con.execute('update leagues set "current_date" = ? where "current_date" is null or "current_date" < ?', (nxt, nxt))
        _set_meta(con, "caught_up_to", nxt)
        _set_meta(con, "box_mtime", newest)
        con.commit()
        log(f"  Added {len(fresh)} new games from today's box scores (full reports from OOTP's Create Reports fill in rosters and transactions).")
        return len(fresh)
    finally:
        con.close()


def _add_career(con, table, rows, cols, level, team_lid):
    if not len(rows):
        return
    have = [c[1] for c in con.execute(f'pragma table_info("{table}")')]
    if not have:
        return
    cols = [c for c in cols if c in rows.columns and c in have]
    if "pa" in have and "pa" not in rows.columns and table.endswith("batting_stats"):
        rows = rows.assign(pa=rows[[c for c in ("ab", "bb", "hp", "sf", "sh") if c in rows]].sum(axis=1))
        cols.append("pa")
    rows = rows.copy()
    for c in cols:
        rows[c] = pd.to_numeric(rows[c], errors="coerce").fillna(0)
    agg = rows.groupby(["player_id", "team_id", "year"])[cols].sum().reset_index()
    for r in agg.itertuples(index=False):
        d = r._asdict()
        pid, tid, yr = int(d["player_id"]), int(d["team_id"]), int(d["year"])
        hit = con.execute(f'select rowid from "{table}" where player_id=? and team_id=? and year=? and split_id=1 '
                          f'order by stint desc limit 1', (pid, tid, yr)).fetchone()
        if hit:
            sets = ", ".join(f'"{c}" = coalesce("{c}", 0) + ?' for c in cols)
            con.execute(f'update "{table}" set {sets} where rowid=?', [float(d[c]) for c in cols] + [hit[0]])
        else:
            stint = (con.execute(f'select max(stint) from "{table}" where player_id=? and year=?', (pid, yr)).fetchone()[0] or 0) + 1
            lv = level.get(tid, 1)
            vals = dict(player_id=pid, team_id=tid, year=yr, league_id=team_lid.get(tid, 0),
                        level_id=1 if lv == 1 else int(lv or 5), split_id=1, stint=stint)
            vals.update({c: float(d[c]) for c in cols})
            vals = {k: v for k, v in vals.items() if k in have}
            con.execute(f'insert into "{table}" ({", ".join(chr(34) + k + chr(34) for k in vals)}) values ({",".join("?" * len(vals))})',
                        list(vals.values()))


def _add_records(con, games):
    if not games:
        return
    try:
        rec = pd.read_sql("select * from team_record", con).set_index("team_id")
    except Exception:
        return
    rec["streak"] = rec["streak"].astype(object)  # a CSV dump stores it as a number; reports as "W2"
    for g in sorted(games, key=lambda g: g["date"]):
        h, a = int(g["home_team"]), int(g["away_team"])
        hr, ar = int(g.get("runs1") or 0), int(g.get("runs0") or 0)
        for tid, won in ((h, hr > ar), (a, ar > hr)):
            if tid not in rec.index:
                continue
            rec.loc[tid, "w" if won else "l"] += 1
            w, l = rec.loc[tid, "w"], rec.loc[tid, "l"]
            rec.loc[tid, "pct"] = round(w / (w + l), 3) if w + l else 0
            s = str(rec.loc[tid, "streak"] or "")
            k = "W" if won else "L"
            rec.loc[tid, "streak"] = f"{k}{int(s[1:]) + 1}" if s[:1] == k and s[1:].isdigit() else f"{k}1"
    for tid, r in rec.iterrows():
        con.execute("update team_record set w=?, l=?, pct=?, streak=? where team_id=?",
                    (int(r.w), int(r.l), float(r.pct), r.streak, int(tid)))


def refresh_draft_log(html_dir: Path, db_path: Path, log=print) -> bool:
    """OOTP rewrites the draft log page whenever it's viewed in the game, without a full Create Reports. Re-read it
    on its own when it changes, so draft results show up right after the draft."""
    H = Path(html_dir)
    files = sorted((H / "leagues").glob("league_*_draft_log_*.html"))
    if not files or not Path(db_path).exists():
        return False
    newest = max(f.stat().st_mtime for f in files)
    con = sqlite3.connect(db_path)
    try:
        seen = _meta(con, "draft_log_mtime")
        if seen and float(seen) >= newest:
            return False
        lg = pd.read_sql("select * from leagues", con)
        mlb = lg[(lg.get("abbr") == "MLB") | (lg.name.str.lower() == "major league baseball")] if len(lg) else lg
        if len(mlb):
            lid = int(mlb.league_id.iloc[0])
        else:
            lid = int(pd.read_sql("select league_id, count(*) n from teams group by league_id order by n desc limit 1", con).league_id.iloc[0])
        from .html_extra import draft_picks
        dp = draft_picks(H, lid)
        if len(dp):
            dp.to_sql("draft_picks", con, if_exists="replace", index=False)
            log(f"  Read the updated draft log ({len(dp)} picks).")
        con.execute("create table if not exists _meta(key text primary key, value text)")
        _set_meta(con, "draft_log_mtime", newest)
        con.commit()
        return bool(len(dp))
    finally:
        con.close()
