"""Load an OOTP CSV dump into a SQLite database (one table per CSV file)."""
from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path

import pandas as pd

INDEX_COLS = ["player_id", "team_id", "game_id", "year", "league_id", "level_id", "split_id", "date"]

# Tables the site uses. Anything missing just switches that feature off.
EXPECTED = {
    "players": "names, ages, positions",
    "teams": "team names",
    "leagues": "league name, current date, season",
    "team_record": "standings",
    "games": "schedule, scores",
    "games_score": "line scores",
    "players_game_batting": "box scores, hot/cold streaks",
    "players_game_pitching_stats": "box scores, pitching lines",
    "players_career_batting_stats": "season and career batting",
    "players_career_pitching_stats": "season and career pitching",
    "players_contract": "contracts, free agency, trade rumors",
    "players_roster_status": "injuries, service time",
    "trade_history": "trades",
    "sub_leagues": "league names in standings",
    "divisions": "division names in standings",
}


def _fingerprint(csv_dir: Path) -> str:
    h = hashlib.sha1()
    for f in sorted(csv_dir.glob("*.csv")):
        st = f.stat()
        h.update(f"{f.name}:{st.st_size}:{int(st.st_mtime)}".encode())
    return h.hexdigest()


def _read_csv_chunks(path: Path, chunksize=250_000):
    for enc in ("utf-8", "latin-1"):
        try:
            for chunk in pd.read_csv(path, chunksize=chunksize, encoding=enc, low_memory=False,
                                     on_bad_lines="skip", skipinitialspace=True):
                chunk.columns = [str(c).strip().strip('"').lower().replace(" ", "_") for c in chunk.columns]
                yield chunk
            return
        except UnicodeDecodeError:
            continue


def import_csv_dir(csv_dir: Path, db_path: Path, force=False, log=print) -> bool:
    """Returns True if a (re)import happened."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    fp = _fingerprint(csv_dir)
    if db_path.exists() and not force:
        try:
            con = sqlite3.connect(db_path)
            old = con.execute("select value from _meta where key='fingerprint'").fetchone()
            con.close()
            if old and old[0] == fp:
                log("  Data unchanged since last import, reusing database.")
                return False
        except sqlite3.Error:
            pass

    tmp = db_path.with_suffix(".tmp")
    tmp.unlink(missing_ok=True)
    con = sqlite3.connect(tmp)
    files = sorted(csv_dir.glob("*.csv"))
    log(f"  Importing {len(files)} CSV files from {csv_dir} ...")
    for f in files:
        table = f.stem.lower()
        rows = 0
        first = True
        try:
            for chunk in _read_csv_chunks(f):
                chunk.to_sql(table, con, if_exists="replace" if first else "append", index=False)
                first = False
                rows += len(chunk)
        except (pd.errors.EmptyDataError, pd.errors.ParserError) as e:
            log(f"    skipped {f.name}: {e}")
            continue
        cols = {r[1] for r in con.execute(f'pragma table_info("{table}")')}
        for c in INDEX_COLS:
            if c in cols:
                con.execute(f'create index if not exists "ix_{table}_{c}" on "{table}"("{c}")')
    con.execute("create table _meta(key text primary key, value text)")
    con.execute("insert into _meta values('fingerprint', ?)", (fp,))
    con.execute("insert into _meta values('source', ?)", (str(csv_dir),))
    con.commit()
    con.close()
    tmp.replace(db_path)

    con = sqlite3.connect(db_path)
    have = {r[0] for r in con.execute("select name from sqlite_master where type='table'")}
    con.close()
    missing = [f"{t} ({why})" for t, why in EXPECTED.items() if t not in have]
    if missing:
        log("  Note: these tables weren't in the dump, so those features are off:\n    - " + "\n    - ".join(missing))
    return True
