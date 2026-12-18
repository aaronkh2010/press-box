"""Bring a Press Box league database up to the save's own date, straight from the save files.

Whatever the base (reports, a CSV dump, an MS Access dump), OOTP only writes it now and then. The save files are
always current. This replaces, for every player in players.dat and retired.dat:
  - season and career batting and pitching lines (all years),
  - this season's game logs,
  - team, organization, league, bats/throws, uniform number, age (and adds players the base doesn't have),
and, from world.dat, this season's schedule and every played game's result (games the base already has a result
for keep it, since that carries errors and line scores). Standings follow from the games. News items the base
doesn't have come from messages.dat and the messages/ folder.

Everything not decoded yet (contracts, ratings, injuries, transactions,
line scores) stay as the base has them.
"""
from __future__ import annotations

import sqlite3
import time
from collections import defaultdict
from pathlib import Path

from .games import read_schedule, with_results
from .messages import read_messages
from .players import load_names, read_players, save_date
from .teams import read_teams

_BIO = ("team_id", "organization_id", "league_id", "bats", "throws", "uniform_number", "age", "weight", "height",
        "retired")
_NEW = ("first_name", "last_name", "date_of_birth", "nation_id", "city_of_birth_id", "experience") + _BIO


def _cols(con, table):
    return [r[1] for r in con.execute(f'pragma table_info("{table}")')]


def _meta(con, key, value=None):
    con.execute("create table if not exists _meta (key text primary key, value text)")
    if value is None:
        r = con.execute("select value from _meta where key=?", (key,)).fetchone()
        return r[0] if r else None
    con.execute("insert or replace into _meta values(?, ?)", (key, str(value)))


def stamp(folder) -> float:
    f = Path(folder)
    return max((f / n).stat().st_mtime for n in ("players.dat", "retired.dat", "world.dat", "messages.dat")
               if (f / n).exists())


def _insert(con, table, rows, cols):
    if not rows:
        return
    use = [c for c in cols if any(c in r for r in rows[:200])]
    sql = f'insert into "{table}" ({",".join(chr(34) + c + chr(34) for c in use)}) values ({",".join("?" * len(use))})'
    con.executemany(sql, [[r.get(c, 0) for c in use] for r in rows])


def _pad(date):
    y, m, d = str(date).split("-")[:3]
    return f"{int(y)}-{int(m):02d}-{int(d):02d}"


def _amount(line, col):
    return line.get("ip", 0) * 3 + line.get("ipf", 0) if col == "outs" else line.get(col, 0)


def apply(folder, db_path, log=print, force=False) -> bool:
    folder, db_path = Path(folder), Path(db_path)
    if not (folder / "players.dat").exists() or not db_path.exists():
        return False
    con = sqlite3.connect(db_path)
    try:
        st = stamp(folder)
        if not force and (_meta(con, "dat_sync") or "") == str(st):
            return False
        t0 = time.time()
        year, month, day = save_date((folder / "players.dat").read_bytes()[:0x100])
        teams = set(read_teams(folder)) | {0}
        names = load_names(folder)
        players = list(read_players(folder, teams, names=names))
        if (folder / "retired.dat").exists():
            players += read_players(folder, teams, "retired.dat", names)
        seen_p = set()  # a player can be in both files for a moment (just retired or un-retired): active wins
        players = [p for p in players if not (p["player_id"] in seen_p or seen_p.add(p["player_id"]))]
        schedule = with_results(read_schedule(folder, year), players, f"{year}-{month:02d}-{day:02d}")
        for g in schedule:  # All-Star and Futures teams aren't in teams.dat
            if g["home_team"] not in teams or g["away_team"] not in teams:
                g["game_type"] = 4
        have = {r[0] for r in con.execute("select name from sqlite_master where type='table'")}
        if "players" in have:  # retired players the base never listed (a report-built save has only some) stay out
            known = {r[0] for r in con.execute("select player_id from players")}
            players = [p for p in players if p["player_id"] in known or not p["retired"]]
        for table in ("games", "messages"):  # earlier versions wrote dates without leading zeros
            if table in have:
                fix = [(_pad(d), d) for (d,) in con.execute(f"select distinct date from {table} where date like '%-_-%' or date like '%-_'")]
                con.executemany(f"update {table} set date=? where date=?", fix)
        # this season's level comes from the base's teams (a save can file a whole league's lines under another level)
        # and lines for teams the base doesn't cover (leagues a report-built save leaves out) are left out
        level, known_teams = {}, None
        if "teams" in have:
            known_teams = {t for (t,) in con.execute("select team_id from teams")} | {0} or None
            if "level" in _cols(con, "teams"):
                level = {t: lv for t, lv in con.execute("select team_id, level from teams where level > 0")}
        # and levels the base has no stats for at all (college and high school, in a report-built save) stay out too
        levels = {}
        for key, table in (("batting", "players_career_batting_stats"), ("pitching", "players_career_pitching_stats")):
            if table in have:
                levels[key] = {lv for (lv,) in con.execute(f'select distinct level_id from "{table}"')}
        for p in players:
            for key in ("batting", "pitching", "batting_games", "pitching_games"):
                if known_teams and len(known_teams) > 1:
                    p[key] = [x for x in p[key] if x.get("team_id", 0) in known_teams]
                lv = levels.get(key.split("_")[0])
                if lv:
                    p[key] = [x for x in p[key] if x.get("level_id") in lv]
                for x in p[key]:
                    if x["year"] == year and x.get("team_id") in level:
                        x["level_id"] = level[x["team_id"]]
        pids = [p["player_id"] for p in players]
        con.execute("create temp table _pids (player_id integer primary key)")
        con.executemany("insert into _pids values (?)", [(p,) for p in pids])

        # players: update what moves, add who's missing
        if "players" in have:
            pc = _cols(con, "players")
            known = {r[0] for r in con.execute("select player_id from players")}
            upd = [c for c in _BIO if c in pc]
            con.executemany(f"update players set {', '.join(c + '=?' for c in upd)} where player_id=?",
                            [[p[c] for c in upd] + [p["player_id"]] for p in players if p["player_id"] in known])
            _insert(con, "players", [{c: p[c] for c in ("player_id",) + _NEW} for p in players
                                     if p["player_id"] not in known], pc)

        # transactions: what changed since the last sync (call-ups, trades, releases ...), see moves.py
        n_moves = 0
        try:
            from . import moves as dat_moves
            pnames = {p["player_id"]: " ".join(str(p.get(k) or "") for k in ("first_name", "last_name")).strip()
                      for p in players}
            n_moves = dat_moves.apply(con, folder, db_path, players, pnames, year, month, day)
        except Exception as e:  # never let this stop the rest
            log(f"  ! couldn't work out moves from the save files: {type(e).__name__}: {e}")

        # contracts and injuries (see status.py)
        n_con = n_inj = 0
        try:
            from . import status as dat_status
            n_con, n_inj = dat_status.apply(con, players)
        except Exception as e:
            log(f"  ! couldn't read contracts and injuries from the save files: {type(e).__name__}: {e}")

        # career lines: replace, keeping WAR (not stored in the save) from the base where the line matches. Past
        # seasons are replaced only when the decoded list agrees with the base on them (a few early-1900s and
        # Negro-league players' lists aren't picked out right yet); otherwise just this season's lines are.
        try:  # the base's own season: its lines for that year may be partial, so they don't count as a check
            base_season = int(con.execute("select max(season_year) from leagues").fetchone()[0] or year)
        except (sqlite3.Error, TypeError, ValueError):
            base_season = year
        n_lines = n_kept = 0
        for table, key, amt in (("players_career_batting_stats", "batting", "ab"),
                                ("players_career_pitching_stats", "pitching", "ip")):
            if table not in have:
                continue
            cols = _cols(con, table)
            if amt not in cols:  # databases built from the HTML reports keep outs, not innings
                amt = "outs" if "outs" in cols else None
            if not amt:
                continue
            keep = [c for c in ("war", "ra9war") if c in cols]
            old, base, loose = {}, defaultdict(set), defaultdict(list)
            for r in con.execute(f'select player_id, year, team_id, split_id, coalesce(stint, 0), {amt}, level_id'
                                 f'{"".join(", " + c for c in keep)} from "{table}" '
                                 f'where player_id in (select player_id from _pids)'):
                old[r[:5]] = r[7:]
                loose[r[:4]].append(r[4])
                if (r[5] or 0) > 0 and r[1] < min(year, base_season) and r[3] == 1:
                    base[r[0]].add((r[1], r[2], r[6], int(r[5])))
            rows, whole, partial = [], [], []
            for p in players:
                pid = p["player_id"]
                had = base.get(pid, set())
                got = {(x["year"], x["team_id"], x["level_id"], _amount(x, amt)) for x in p[key]
                       if _amount(x, amt) > 0 and x.get("split_id", 1) == 1 and x["year"] < min(year, base_season)}
                full = not had or had == got
                (whole if full else partial).append((pid,))
                for x in p[key]:
                    if not full and x["year"] != year:
                        continue
                    r = dict(x, player_id=pid, split_id=x.get("split_id", 1), game_id=0)
                    r.pop("team_code", None)
                    if key == "pitching":
                        r["outs"] = r.get("ip", 0) * 3 + r.get("ipf", 0)
                    k = (pid, r["year"], r["team_id"], r["split_id"], r.get("stint", 0))
                    if k not in old and len(loose.get(k[:4], ())) == 1:  # the base numbers stints its own way
                        r["stint"] = loose[k[:4]][0]
                        k = k[:4] + (r["stint"],)
                    if k in old:
                        r.update(zip(keep, old[k]))
                    rows.append(r)
            con.executemany(f'delete from "{table}" where player_id=?', whole)
            con.executemany(f'delete from "{table}" where player_id=? and year={int(year)}', partial)
            _insert(con, table, rows, cols)
            n_lines += len(rows)
            n_kept += len(partial)

        # this season's game logs
        n_games = 0
        for table, key in (("players_game_batting", "batting_games"), ("players_game_pitching_stats", "pitching_games")):
            if table not in have:
                continue
            rows = []
            # the save files mark ordinary game-log lines split 0 (batting) and spring, postseason and All-Star
            # pitching lines with their own splits; a database built from the reports files every line under 1, and
            # the box scores read only that. So the save's usual split becomes the base's usual one, and when the
            # base has only that one, every line does
            splits = con.execute(f'select split_id from "{table}" group by split_id order by count(*) desc').fetchall()
            top = splits[0] if splits else None
            single = len(splits) == 1
            seen = defaultdict(int)
            for p in players:
                for x in p[key]:
                    seen[x.get("split_id", 1)] += 1
            usual = max(seen, key=seen.get) if seen else None
            # lines the base already has stay as they are: box scores show them in the order they were stored
            # (batting order, order of appearance), which the save files don't record. Only games it lacks are added.
            con.execute(f'delete from "{table}" where game_id = 0 or game_id is null')  # misread lines, earlier versions
            have_lines = set(con.execute(f'select player_id, game_id from "{table}" where year=?', (year,)))
            for p in players:
                for x in p[key]:
                    if not x.get("game_id") or x["year"] != year or (p["player_id"], x["game_id"]) in have_lines:
                        continue
                    sp = x.get("split_id", 1)
                    r = dict(x, player_id=p["player_id"], split_id=top[0] if top is not None and (single or sp == usual) else sp)
                    r.pop("team_code", None)
                    if "ip" in r or key == "pitching_games":
                        r["outs"] = r.get("ip", 0) * 3 + r.get("ipf", 0)
                    rows.append(r)
            # starters first, then by playing time (batting) or innings (pitching)
            rows.sort(key=lambda r: (r["game_id"], r.get("team_id", 0), -r.get("gs", 0),
                                     -(r.get("pa", 0) if key == "batting_games" else r.get("outs", 0))))
            _insert(con, table, rows, _cols(con, table))
            n_games += len(rows)

        # schedule and results; a result the base already has wins (it has errors and the line score)
        if "games" in have:
            gc = _cols(con, "games")
            # earlier versions marked future games played from another game's lines (ids get reused)
            con.execute("update games set played=0 where played=1 and date>? and innings=0 and runs0=0 and runs1=0",
                        (f"{year}-{month:02d}-{day:02d}",))
            played = {r[0] for r in con.execute("select game_id from games where played=1")}
            fresh = [g for g in schedule if g["game_id"] not in played
                     and (not known_teams or len(known_teams) < 2
                          or (g["home_team"] in known_teams and g["away_team"] in known_teams))]
            if known_teams and len(known_teams) > 1:  # earlier versions added games between teams the site can't name
                con.execute("delete from games where home_team not in (select team_id from teams) "
                            "or away_team not in (select team_id from teams)")
            con.executemany("delete from games where game_id=?", [(g["game_id"],) for g in fresh])
            _insert(con, "games", fresh, gc)

        # standings: season records from the games (League recomputes the rest)
        if "team_record" in have and "games" in have:
            wl = defaultdict(lambda: [0, 0])
            for h, a, r1, r0 in con.execute("select home_team, away_team, runs1, runs0 from games where played=1 and "
                                            "game_type=0 and date like ?", (f"{year}-%",)):
                if r1 == r0:
                    continue
                wl[h][0 if r1 > r0 else 1] += 1
                wl[a][0 if r0 > r1 else 1] += 1
            g = ", g=?" if "g" in _cols(con, "team_record") else ""
            con.executemany(f"update team_record set w=?, l=?{g}, pct=? where team_id=? and w + l <= ?",
                            [(w, l, *([w + l] if g else []), round(w / (w + l), 3) if w + l else 0, t, w + l)
                             for t, (w, l) in wl.items()])

        # news: messages the base doesn't have yet
        news = read_messages(folder, year)
        if "messages" in have and news:
            known = {r[0] for r in con.execute("select message_id from messages")}
            _insert(con, "messages", [m for m in news if m["message_id"] not in known], _cols(con, "messages"))

        # the news in full (a dump's messages table has subjects only, a report-built save has none): All-Star
        # ballots and rosters come from these
        con.execute("create table if not exists dat_news (message_id integer, date text, message_type integer, "
                    "subject text, body text, player_ids text, team_ids text)")
        con.execute("delete from dat_news")  # messages.dat holds the last couple of years: it's all rewritten
        con.executemany("insert into dat_news values (?, ?, ?, ?, ?, ?, ?)",
                        [(m["message_id"], m["date"], m.get("message_type"), m.get("subject") or "", m.get("body") or "",
                          ",".join(str(m[f"player_id_{i}"]) for i in range(10) if m.get(f"player_id_{i}")),
                          ",".join(str(m[f"team_id_{i}"]) for i in range(5) if m.get(f"team_id_{i}")))
                         for m in news])

        if "leagues" in have and "current_date" in _cols(con, "leagues"):
            con.execute('update leagues set "current_date"=? where season_year=?', (f"{year}-{month:02d}-{day:02d}", year))
        _meta(con, "dat_sync", st)
        _meta(con, "dat_date", f"{year}-{month:02d}-{day:02d}")
        con.commit()
        log(f"  Save files: {len(players):,} players (active and retired), {n_lines:,} season lines, {n_games:,} new game lines, "
            f"{sum(g['played'] for g in schedule):,} of {len(schedule):,} games played, {len(news):,} news items, {n_moves:,} new moves, {n_con:,} contract changes, {n_inj:,} injured "
            f"({n_kept:,} older careers kept from the base), as of "
            f"{year}-{month:02d}-{day:02d} ({time.time() - t0:.0f}s)")
        return True
    finally:
        con.close()
