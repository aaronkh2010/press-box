"""Read OOTP's 'MS Access' data dump (import_export/ms_access/*.access.sql).

Each file is plain SQL: DROP TABLE, CREATE TABLE, then one `insert into [t] ([col], ...) VALUES (...);` per row, with
strings in double quotes. We only need a few tables for the CSV overlay, so this turns those into CSV files in the
same shape as OOTP's CSV dump, and csv_overlay handles the rest. The MySQL dump OOTP writes is skipped on purpose:
it leaves out the player and contract tables.
"""
from __future__ import annotations

import csv
import re
from pathlib import Path
from typing import Optional

TABLES = ("players", "players_contract", "players_contract_extension", "players_roster_status", "leagues",
          "trade_history", "teams", "messages", "players_salary_history",
          "players_batting", "players_pitching", "players_fielding")
# players.access.sql is huge (every player ever): keep only the columns the overlay reads
KEEP = {"players": ["player_id", "team_id", "league_id", "first_name", "last_name", "retired", "free_agent",
                    "organization_id", "injury_is_injured", "injury_left", "injury_dl_left", "acquired", "acquired_date",
                    "draft_year", "draft_round", "draft_supplemental", "draft_pick", "draft_overall_pick", "draft_team_id",
                    "draft_league_id", "college"],
        "messages": ["message_id", "subject", "player_id_0", "team_id_0", "date"],
        "players_batting": ['player_id', 'batting_ratings_overall_contact', 'batting_ratings_overall_gap', 'batting_ratings_overall_eye', 'batting_ratings_overall_strikeouts', 'batting_ratings_overall_power', 'batting_ratings_overall_babip', 'batting_ratings_talent_contact', 'batting_ratings_talent_gap', 'batting_ratings_talent_eye', 'batting_ratings_talent_strikeouts', 'batting_ratings_talent_power', 'batting_ratings_talent_babip', 'running_ratings_speed', 'running_ratings_stealing', 'running_ratings_baserunning'],
        "players_pitching": ['player_id', 'pitching_ratings_overall_stuff', 'pitching_ratings_overall_movement', 'pitching_ratings_overall_control', 'pitching_ratings_talent_stuff', 'pitching_ratings_talent_movement', 'pitching_ratings_talent_control', 'pitching_ratings_pitches_fastball', 'pitching_ratings_pitches_slider', 'pitching_ratings_pitches_curveball', 'pitching_ratings_pitches_screwball', 'pitching_ratings_pitches_forkball', 'pitching_ratings_pitches_changeup', 'pitching_ratings_pitches_sinker', 'pitching_ratings_pitches_splitter', 'pitching_ratings_pitches_knuckleball', 'pitching_ratings_pitches_cutter', 'pitching_ratings_pitches_circlechange', 'pitching_ratings_pitches_knucklecurve', 'pitching_ratings_pitches_talent_fastball', 'pitching_ratings_pitches_talent_slider', 'pitching_ratings_pitches_talent_curveball', 'pitching_ratings_pitches_talent_screwball', 'pitching_ratings_pitches_talent_forkball', 'pitching_ratings_pitches_talent_changeup', 'pitching_ratings_pitches_talent_sinker', 'pitching_ratings_pitches_talent_splitter', 'pitching_ratings_pitches_talent_knuckleball', 'pitching_ratings_pitches_talent_cutter', 'pitching_ratings_pitches_talent_circlechange', 'pitching_ratings_pitches_talent_knucklecurve', 'pitching_ratings_misc_velocity', 'pitching_ratings_misc_stamina', 'pitching_ratings_misc_ground_fly'],
        "players_fielding": ['player_id', 'fielding_rating_pos1', 'fielding_rating_pos2', 'fielding_rating_pos3', 'fielding_rating_pos4', 'fielding_rating_pos5', 'fielding_rating_pos6', 'fielding_rating_pos7', 'fielding_rating_pos8', 'fielding_rating_pos9', 'fielding_rating_pos1_pot', 'fielding_rating_pos2_pot', 'fielding_rating_pos3_pot', 'fielding_rating_pos4_pot', 'fielding_rating_pos5_pot', 'fielding_rating_pos6_pot', 'fielding_rating_pos7_pot', 'fielding_rating_pos8_pot', 'fielding_rating_pos9_pot']}
_TAG = re.compile(r"<([^:<>]+):(?:team|player|league)#\d*>?")  # OOTP cuts long summaries mid-tag


def find_dir(save_path: Path) -> Optional[Path]:
    d = save_path / "import_export" / "ms_access"
    return d if (d / "players_contract.access.sql").is_file() and (d / "players.access.sql").is_file() else None


def stamp(access_dir: Optional[Path]) -> Optional[float]:
    if not access_dir:
        return None
    ts = [(access_dir / f"{t}.access.sql").stat().st_mtime for t in TABLES if (access_dir / f"{t}.access.sql").exists()]
    return max(ts) if ts else None


def _rows(path: Path):
    cols = None
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if not line.startswith("insert"):
                continue
            head, _, vals = line.partition(" VALUES (")
            if cols is None:
                cols = re.findall(r"\[([^\]]+)\]", head)[1:]
                yield cols
            vals = vals.rstrip().rstrip(";")
            if vals.endswith(")"):
                vals = vals[:-1]
            yield next(csv.reader([vals], skipinitialspace=True))


def to_csv(access_dir: Path, out_dir: Path, log=print) -> Path:
    """Convert the tables we need, skipping ones already converted from the same dump."""
    out_dir.mkdir(parents=True, exist_ok=True)
    import hashlib
    shape = hashlib.sha1(repr((TABLES, sorted(KEEP.items()))).encode()).hexdigest()
    vf = out_dir / ".shape"
    if not vf.exists() or vf.read_text() != shape:  # we keep different columns now: convert everything again
        for f in out_dir.glob("*.csv"):
            f.unlink()
        vf.write_text(shape)
    for t in TABLES:
        src, dst = access_dir / f"{t}.access.sql", out_dir / f"{t}.csv"
        if not src.exists():
            dst.unlink(missing_ok=True)
            continue
        if dst.exists() and dst.stat().st_mtime >= src.stat().st_mtime:
            continue
        tmp = dst.with_suffix(".tmp")
        it = _rows(src)
        cols = next(it, None)
        if cols is None:
            continue
        keep = KEEP.get(t)
        idx = [cols.index(c) for c in keep if c in cols] if keep else list(range(len(cols)))
        si = cols.index("summary") if "summary" in cols else None
        with open(tmp, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow([cols[i] for i in idx])
            for r in it:
                if len(r) != len(cols):
                    continue
                if si is not None:
                    r[si] = _TAG.sub(r"\1", r[si])
                w.writerow(["" if r[i] == "NULL" else r[i] for i in idx])
        tmp.replace(dst)
    # keep each file's time = the dump's, so the overlay dates it to the dump, not to this conversion
    import os
    for t in TABLES:
        src, dst = access_dir / f"{t}.access.sql", out_dir / f"{t}.csv"
        if src.exists() and dst.exists():
            os.utime(dst, (src.stat().st_mtime, src.stat().st_mtime))
    return out_dir


# season values the box scores can't give us: WAR and friends come only from OOTP's own numbers
SEASON_FILL = {"players_career_batting_stats": ["war", "wpa", "ubr"],
               "players_career_pitching_stats": ["war", "ra9war", "wpa", "li"]}


def _year_rows(path: Path, year: int):
    """_rows, but only the rows for one season. These files are hundreds of MB, so lines are checked as bytes
    and only the season's rows are decoded and parsed."""
    y = str(int(year)).encode()
    cols = None
    with open(path, "rb") as fh:
        for line in fh:
            i = line.find(b" VALUES (", 0, 4000)
            if i < 0:
                continue
            if cols is None:
                cols = re.findall(r"\[([^\]]+)\]", line[:i].decode("utf-8", "replace"))[1:]
                yield cols
            j = line.find(b",", i + 9)
            k = line.find(b",", j + 1)
            if line[j + 1:k].strip() != y:
                continue
            vals = line[i + 9:].decode("utf-8", "replace").rstrip().rstrip(";")
            if vals.endswith(")"):
                vals = vals[:-1]
            yield next(csv.reader([vals], skipinitialspace=True))


def fill_season_values(access_dir: Optional[Path], db_path: Path, year: int, log=print) -> int:
    """A save built from box scores has no WAR for the current season. Take it (and WPA, UBR, RA9-WAR) from the
    MS Access dump's season stats. Box-score counting stats are left alone; done once per dump."""
    import sqlite3
    if not access_dir:
        return 0
    srcs = {t: access_dir / f"{t}.access.sql" for t in SEASON_FILL}
    if not all(p.exists() for p in srcs.values()):
        return 0
    key = repr((year, [round(p.stat().st_mtime) for p in srcs.values()]))
    con = sqlite3.connect(db_path)
    n = 0
    try:
        con.execute("create table if not exists pressbox_meta (k text primary key, v text)")
        if (con.execute("select v from pressbox_meta where k='season_fill'").fetchone() or [None])[0] == key:
            return 0
        for t, want in SEASON_FILL.items():
            have = {r[1] for r in con.execute(f'pragma table_info("{t}")')}
            it = _year_rows(srcs[t], year)
            cols = next(it, None)
            if not cols:
                continue
            want = [c for c in want if c in cols and c in have]
            if not want or not {"player_id", "year", "team_id", "split_id"} <= set(cols):
                continue
            ix = {c: cols.index(c) for c in ["player_id", "year", "team_id", "split_id", *want]}
            tot = {}
            for r in it:
                if len(r) != len(cols) or r[ix["year"]] != str(year) or r[ix["split_id"]] != "1":
                    continue
                k = (int(r[ix["player_id"]]), int(r[ix["team_id"]]))
                acc = tot.setdefault(k, dict.fromkeys(want, 0.0))
                for c in want:
                    try:
                        acc[c] += float(r[ix[c]])
                    except ValueError:
                        pass
            con.execute(f'create index if not exists "{t}_pyr" on "{t}" (player_id, year)')
            sets = ", ".join(f'"{c}" = ?' for c in want)
            for (pid, tid), v in tot.items():
                cur = con.execute(f'update "{t}" set {sets} where player_id=? and team_id=? and year=? and split_id=1',
                                  [v[c] for c in want] + [pid, tid, int(year)])
                n += cur.rowcount
        con.execute("insert or replace into pressbox_meta values ('season_fill', ?)", (key,))
        con.commit()
    finally:
        con.close()
    if n:
        log(f"  Filled in {year} WAR from the MS Access dump ({n:,} player seasons).")
    return n
