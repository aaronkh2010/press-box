"""Layer OOTP's CSV data dump on top of the HTML reports.

The HTML reports (Create Reports) are the base: they have things the dump doesn't, like the full transaction wire,
OOTP's news feed and the 20-80 ratings. But OOTP can write the CSV dump on its own every month, and between report
exports that's the only place new contracts, roster status and injuries show up. So when the dump is newer than the
reports, its contracts, extensions, roster status and team assignments replace the report versions.

Each dump is also compared with the last state we knew (the previous dump, or the reports if those are newer), and
the differences become transaction-wire entries: extensions, free-agent signings, releases, players changing
organizations, and trades. They're dated to the dump (the move happened at some point before it) and are dropped
from the wire once OOTP's own reports list the same move.
"""
from __future__ import annotations

import hashlib
import json
import pickle
import re
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Optional

import pandas as pd

from .importer import _read_csv_chunks

VERSION = 7  # bump when the move detection changes: saved dump moves are then worked out again
PLAYER_COLS = ["player_id", "team_id", "league_id", "organization_id", "retired", "free_agent", "injury_is_injured",
               "injury_left", "injury_dl_left"]
STATUS_COLS = ["player_id", "team_id", "mlb_service_years", "is_active", "is_on_dl", "is_on_dl60"]


def _read(csv_dir: Path, name: str) -> pd.DataFrame:
    f = csv_dir / f"{name}.csv"
    if not f.exists():
        return pd.DataFrame()
    parts = list(_read_csv_chunks(f))
    return pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()


def dump_time(csv_dir: Optional[Path]) -> Optional[float]:
    if not csv_dir:
        return None
    ts = [p.stat().st_mtime for p in (csv_dir / "players_contract.csv", csv_dir / "players.csv") if p.exists()]
    return max(ts) if ts else None


def _fingerprint(csv_dir: Path) -> str:
    h = hashlib.sha1(f"v{VERSION}".encode())
    for n in ("players", "players_contract", "players_contract_extension", "players_roster_status", "trade_history", "leagues"):
        f = csv_dir / f"{n}.csv"
        if f.exists():
            st = f.stat()
            h.update(f"{n}:{st.st_size}:{int(st.st_mtime)}".encode())
    return h.hexdigest()


def _total(r, years=None) -> int:
    n = int(years if years is not None else (r.get("years") or 0))
    return int(sum(float(r.get(f"salary{i}") or 0) for i in range(max(n, 0)) if f"salary{i}" in r and pd.notna(r.get(f"salary{i}"))))


def _left(r) -> int:
    """Years left on a deal, counting this one."""
    y, cur = int(r.get("years") or 0), int(r.get("current_year") or 0)
    return max(y - cur, 0)


def _state(contracts: pd.DataFrame, ext: pd.DataFrame) -> dict:
    def rows(df):
        if not len(df):
            return {}
        df = df.sort_values("is_major", ascending=False) if "is_major" in df.columns else df
        return {int(r["player_id"]): r for r in df.drop_duplicates("player_id").to_dict("records")}
    if len(ext) and "years" in ext.columns:
        ext = ext[pd.to_numeric(ext.years, errors="coerce").fillna(0) > 0]
    return dict(contracts=rows(contracts), ext=rows(ext))


def _diff(old: dict, new: dict, names: dict, pos: dict, org_of, team_name, first_run: bool, known_ext: set, when: str,
          was_fa=None, now_fa=None, now_org=None, old_org=None, season=None) -> list:
    """Moves implied by going from one contract state to the next, worded like OOTP's own transaction lines."""
    moves = []

    def add(tid, text, kind, pid, others=()):
        moves.append(dict(date=when, text=f"{team_name(tid)}: {text}", kind=kind, team_ids=",".join(str(t) for t in (tid, *others) if t),
                          player_ids=str(pid), source="csv-dump"))

    oc, nc = old["contracts"], new["contracts"]
    oe, ne = old["ext"], new["ext"]
    for pid, r in ne.items():
        o = oe.get(pid)
        if o is not None and int(o.get("years") or 0) == int(r.get("years") or 0) and _total(o) == _total(r):
            continue
        if first_run and pid in known_ext:
            continue  # the reports already have this one
        if first_run and season and int(r.get("season_year") or 0) > season + 1:
            continue  # OOTP keeps the far end of long existing deals here; not a new extension
        tid = org_of(r.get("team_id"))
        if not tid:
            continue
        add(tid, f"Signed {pos.get(pid, '')} {names.get(pid, 'a player')} to a {int(r['years'])}-year contract extension worth a total of ${_total(r):,}.".replace("  ", " "),
            "extension", pid)
    for pid, r in nc.items():
        if not int(r.get("is_major") or 0):
            continue
        tid = org_of(r.get("team_id"))
        if not tid:
            continue
        o = oc.get(pid)
        otid = org_of(o.get("team_id")) if o is not None else None
        if old_org and old_org.get(pid):
            otid = old_org[pid]  # where the player actually was, not the team on his contract
        nm, p = names.get(pid, "a player"), pos.get(pid, "")
        if o is None or not int(o.get("is_major") or 0):
            if pid in ne and pid not in oe:
                continue
            if was_fa is not None and pid not in was_fa:
                continue  # not a free agent before: a call-up or a contract the reports just didn't list
            add(tid, f"Signed free agent {p} {nm} to a {int(r['years'])}-year contract worth a total of ${_total(r):,}.".replace("  ", " "), "signing", pid)
        elif otid and otid != tid:
            if now_org is not None and now_org.get(pid) not in (None, tid):
                continue
            # changed teams; if the trade log doesn't explain it below, it was a waiver claim
            add(tid, f"Claimed {p} {nm} off waivers from the {team_name(otid)}.".replace("  ", " "), "waiver_claim", pid, (otid,))
        elif not first_run and _left(r) > _left(o) and int(r.get("years") or 0) > 1 and pid not in ne:
            add(tid, f"Signed {p} {nm} to a {int(r['years'])}-year contract extension worth a total of ${_total(r):,}.".replace("  ", " "),
                "extension", pid)
    for pid, o in oc.items():
        if not int(o.get("is_major") or 0) or pid in nc:
            continue
        otid = org_of(o.get("team_id"))
        if now_fa is not None and pid not in now_fa and (now_org or {}).get(pid) == otid:
            continue  # still with the club, just no major-league deal listed
        if otid:
            add(otid, f"Released {pos.get(pid, '')} {names.get(pid, 'a player')}.".replace("  ", " "), "release", pid)
    return moves


def apply(csv_dir: Optional[Path], db_path: Path, state_dir: Path, html_time: Optional[float], log=print) -> bool:
    """Bring the dump into the database if it's newer than the reports. Returns True if anything changed."""
    moves_file = state_dir / "csv_moves.json"
    snap_file = state_dir / "csv_state.pkl"
    saved = json.loads(moves_file.read_text()) if moves_file.exists() else []
    if snap_file.exists() and pickle.loads(snap_file.read_bytes()).get("version") != VERSION:
        saved = []
        snap_file.unlink()
    t = dump_time(csv_dir)
    con = sqlite3.connect(db_path)
    try:
        meta = dict(con.execute("select key, value from _meta").fetchall()) if con.execute(
            "select name from sqlite_master where name='_meta'").fetchone() else {}
        fp = _fingerprint(csv_dir) if t else None
        newer = bool(t and (not html_time or t > html_time))
        if t and not _has(con, "players_salary_history"):
            # past salaries don't go stale: always worth having (market.py prices wins with them)
            sh = _read(csv_dir, "players_salary_history")
            if len(sh) and {"player_id", "year", "salary"} <= set(sh.columns):
                _replace(con, "players_salary_history", sh[sh.year > 0])
                con.commit()
        if t and (meta.get("ratings_fp") != fp or not _has(con, "dump_draft")):
            # tool-by-tool ratings (now and potential): the reports only carry overall grades
            for src, dst in (("players_batting", "ratings_batting"), ("players_pitching", "ratings_pitching"),
                             ("players_fielding", "ratings_fielding")):
                df = _read(csv_dir, src)
                if len(df) and "player_id" in df.columns:
                    _replace(con, dst, df.drop_duplicates("player_id"))
            con.execute("create table if not exists _meta(key text primary key, value text)")
            # the amateur draft: its date, and every pick made (OOTP's draft log in the reports lags until Create Reports)
            lg = _read(csv_dir, "leagues")
            if len(lg) and "draft_date" in lg.columns:
                for lid, dd, yr in zip(lg.league_id, lg.draft_date, lg.get("season_year", lg.league_id * 0)):
                    d = _iso(dd)
                    if d:
                        con.execute("insert or replace into _meta values(?, ?)", (f"draft_date_{int(lid)}", d))
            pl = _read(csv_dir, "players")
            if len(pl) and {"draft_year", "draft_team_id", "draft_overall_pick"} <= set(pl.columns):
                dp = pl[(pd.to_numeric(pl.draft_year, errors="coerce") > 0) & (pd.to_numeric(pl.draft_team_id, errors="coerce") > 0)]
                cols = [c for c in ("player_id", "first_name", "last_name", "draft_year", "draft_round", "draft_supplemental", "draft_pick",
                                    "draft_overall_pick", "draft_team_id", "draft_league_id", "college") if c in dp.columns]
                _replace(con, "dump_draft", dp[cols].copy())
            con.execute("insert or replace into _meta values('ratings_fp', ?)", (fp,))
            con.execute("insert or replace into _meta values('ratings_date', ?)", (datetime.fromtimestamp(t).date().isoformat(),))
            con.commit()
        if not newer:
            _write_moves(con, saved)
            con.commit()
            return False
        if meta.get("csv_overlay") == fp:
            return False
        log(f"  Layering the CSV data dump ({datetime.fromtimestamp(t):%Y-%m-%d %H:%M}) over the reports ...")
        contracts = _read(csv_dir, "players_contract")
        ext = _read(csv_dir, "players_contract_extension")
        players = _read(csv_dir, "players")
        status = _read(csv_dir, "players_roster_status")
        leagues = _read(csv_dir, "leagues")
        trades = _read(csv_dir, "trade_history")
        if not len(contracts) or not len(players):
            log("  (the dump has no players or contracts; skipping it)")
            return False

        # keep the reports' own versions, so a later dump is still compared with what the reports said
        fresh_import = not _has(con, "players_contract_reports")
        if fresh_import:  # first overlay since the reports were imported: compare with them, start the move list over
            saved = []
            snap_file.unlink(missing_ok=True)
            con.execute('create table "players_contract_reports" as select * from "players_contract"')
            if _has(con, "players_contract_extension"):
                con.execute('create table "players_contract_extension_reports" as select * from "players_contract_extension"')
            else:
                con.execute('create table "players_contract_extension_reports" (player_id integer, years integer)')
        if not _has(con, "players_reports"):
            con.execute("create table players_reports as select * from players")
        # what we knew before this dump: the last dump, or the reports if they came after it
        snap = pickle.loads(snap_file.read_bytes()) if snap_file.exists() else None
        first_run = not snap or (html_time and snap.get("time", 0) < html_time)
        if first_run:
            base_c = pd.read_sql("select * from players_contract_reports", con) if _has(con, "players_contract_reports") else pd.DataFrame()
            base_e = pd.read_sql("select * from players_contract_extension_reports", con) if _has(con, "players_contract_extension_reports") else pd.DataFrame()
            old = _state(base_c, base_e)
        else:
            old = snap["state"]
        new = _state(contracts, ext)

        # names, positions, organizations
        pcols = {r[1] for r in con.execute('pragma table_info("players")')}
        if "pos" in pcols:  # imported from the reports: "SS", "RP" ...
            db_pl = pd.read_sql("select player_id, first_name, last_name, pos from players", con)
        else:  # imported from a CSV dump: OOTP's position numbers
            db_pl = pd.read_sql("select player_id, first_name, last_name, position from players", con)
            from .stats import POS
            db_pl["pos"] = db_pl.position.map(lambda v: POS.get(int(float(v)), "") if v == v and v is not None and str(v).strip() else "")
        names = {int(r.player_id): f"{r.first_name} {r.last_name}".strip() for r in db_pl.itertuples()}
        pos = {int(r.player_id): r.pos for r in db_pl.itertuples() if isinstance(r.pos, str)}
        if {"first_name", "last_name"} <= set(players.columns):
            for r in players[["player_id", "first_name", "last_name"]].itertuples():
                names.setdefault(int(r.player_id), f"{r.first_name} {r.last_name}".strip())
        teams = pd.read_sql("select * from teams", con)
        full = {int(r.team_id): f"{r.name or ''} {r.nickname or ''}".strip() for r in teams.itertuples()}
        parent = {int(r.team_id): int(r.parent_team_id or 0) for r in teams.itertuples()}
        main = set(int(x) for x in teams[teams.level == 1].team_id) if "level" in teams else set(full)

        def org_of(tid):
            try:
                tid = int(tid)
            except (TypeError, ValueError):
                return None
            if tid in main:
                return tid
            p = parent.get(tid)
            return p if p in main else None

        when = None
        if len(leagues) and "current_date" in leagues.columns:
            d = pd.to_datetime(leagues.current_date, errors="coerce").dropna()
            when = d.max().date().isoformat() if len(d) else None  # parsed, so 2027-7-3 becomes 2027-07-03
        when = when or datetime.fromtimestamp(t).date().isoformat()
        known_ext = set()
        if _has(con, "transactions_all"):
            tx = pd.read_sql("select text, player_ids from transactions_all where kind='extension'", con)
            for r in tx.itertuples():
                known_ext |= {int(x) for x in str(r.player_ids or "").split(",") if x.strip().isdigit()}
        # free agency and organization, before (reports or last dump) and now (this dump)
        db_all = pd.read_sql("select * from players_reports", con)
        was_fa = set(int(x) for x in db_all.player_id[db_all.get("free_agent", pd.Series(0, index=db_all.index)).fillna(0).astype(int) == 1])
        if not first_run and snap.get("fa") is not None:
            was_fa = snap["fa"]
        now_fa = set(int(x) for x in players.player_id[players.free_agent.fillna(0).astype(int) == 1]) if "free_agent" in players else None
        oc = "organization_id" if "organization_id" in players else "team_id"
        now_org = {int(r.player_id): org_of(getattr(r, oc)) for r in players[["player_id", oc]].itertuples()} if oc in players else None
        old_org = None
        if first_run:
            oc_db = "organization_id" if "organization_id" in db_all else "team_id"
            old_org = {int(r.player_id): org_of(getattr(r, oc_db)) for r in db_all[["player_id", oc_db]].itertuples()}
        elif snap.get("org"):
            old_org = snap["org"]
        moves = _diff(old, new, names, pos, org_of, lambda tid: full.get(tid, ""), first_run, known_ext, when,
                      was_fa=was_fa, now_fa=now_fa, now_org=now_org, old_org=old_org, season=int(when[:4]))
        # trades straight from the dump's trade log, when it has one
        if len(trades) and {"date", "summary"} <= set(trades.columns):
            since = snap.get("date") if snap and not first_run else None
            last_html = _last_html_date(con)
            for r in trades.to_dict("records"):
                d = _iso(r.get("date"))
                if not d:
                    continue
                if (since and d <= since) or (last_html and d <= last_html):
                    continue
                tids = [int(r[c]) for c in ("team_id_0", "team_id_1") if c in r and pd.notna(r[c])]
                text = re.sub(r"<([^:<>]+):(?:team|player|league)#\d*>?", r"\1", str(r["summary"]).strip())
                text = re.sub(r"^(The .+?) trade ", r"\1 traded ", text).rstrip()
                text = text if text.endswith(".") else text + "."  # match the reports' wording
                moves.append(dict(date=d, text=text, kind="trade", team_ids=",".join(map(str, tids)),
                                  player_ids="", source="csv-dump"))
            # a trade line already explains the players who changed teams in it
            lines = " ".join(m["text"] for m in moves if m["kind"] == "trade" and not m["player_ids"])
            moves = [m for m in moves if not (m["kind"] == "waiver_claim" and m["player_ids"]
                                               and names.get(int(m["player_ids"]), "~") in lines)]
        _date_moves(moves, players, _read(csv_dir, "messages"), names,
                    since=(snap.get("date") if snap and not first_run else _last_html_date(con)), when=when)
        keep = {(m["date"], m["text"]) for m in saved}
        saved += [m for m in moves if (m["date"], m["text"]) not in keep]
        state_dir.mkdir(parents=True, exist_ok=True)
        moves_file.write_text(json.dumps(saved, indent=1))
        snap_file.write_bytes(pickle.dumps(dict(version=VERSION, time=t, state=new, date=when, fa=now_fa, org=now_org)))
        log(f"  Found {len(moves)} moves in the dump that the reports don't have yet.")

        # layer the fresher data over the reports
        _replace(con, "players_contract", contracts)
        if len(ext):
            _replace(con, "players_contract_extension", ext)
        if len(status):
            keep_cols = [c for c in STATUS_COLS if c in status.columns]
            _replace(con, "players_roster_status", status[keep_cols])
        cols = [c for c in PLAYER_COLS if c in players.columns]
        db_cols = [r[1] for r in con.execute("pragma table_info(players)")]
        upd = [c for c in cols if c in db_cols and c != "player_id"]
        if upd:
            cur = pd.read_sql("select * from players", con)
            fresh = players[["player_id"] + upd].drop_duplicates("player_id").set_index("player_id")
            cur = cur.set_index("player_id")
            both = cur.index.intersection(fresh.index)
            for c in upd:
                cur.loc[both, c] = fresh.loc[both, c]
            _replace(con, "players", cur.reset_index())
        _write_moves(con, saved)
        _add_trades(con, saved)
        # the league's date moves up to the dump's
        if _has(con, "leagues") and "current_date" in [r[1] for r in con.execute("pragma table_info(leagues)")]:
            for lid, cd in con.execute("select league_id, current_date from leagues").fetchall():
                if not _iso(cd) or _iso(cd) < when:
                    con.execute("update leagues set current_date=? where league_id=?", (when, lid))
        con.execute("create table if not exists _meta(key text primary key, value text)")
        con.execute("insert or replace into _meta values('csv_overlay', ?)", (fp,))
        con.execute("insert or replace into _meta values('csv_date', ?)", (when,))
        con.commit()
        return True
    finally:
        con.close()


def _date_moves(moves, players, messages, names, since, when):
    """Put each move on the day it happened, where the dump says: a player's 'acquired' date covers signings,
    claims and trades; OOTP's inbox has your own team's contract signings. Otherwise it's between the last
    known date and the dump, and the move says so."""
    acq = {}
    if len(players) and "acquired_date" in players.columns:
        for pid, d in zip(players.player_id, players.acquired_date):
            d = _iso(d)
            if d:
                acq[int(pid)] = d
    signed = {}
    if len(messages) and "subject" in messages.columns:
        for subj, d in zip(messages.subject.astype(str), messages.date):
            m = re.match(r"^(?:[A-Z0-9]{1,3} )?(.+?): Contract (?:Signed|Extension)", subj) or re.match(r"^Fan Reaction to Extension for (.+)$", subj)
            d = _iso(d)
            if m and d:
                signed.setdefault(m.group(1).strip(), d)
    for m in moves:
        if m["kind"] == "trade" and not m["player_ids"]:
            continue  # dated by the trade log
        pid = int(m["player_ids"]) if str(m["player_ids"]).isdigit() else None
        d = None
        if m["kind"] in ("signing", "waiver_claim") and pid:
            d = acq.get(pid)
        elif m["kind"] == "extension" and pid:
            d = signed.get(names.get(pid, "~"))
        if d and (not since or d > since) and d <= when:
            m["date"] = d
        elif since and since < when:
            m["earliest"] = (pd.Timestamp(since) + pd.Timedelta(days=1)).date().isoformat()


def _add_trades(con, moves):
    """Dump trades go in the trade log too, so they get trade stories like reported ones."""
    tr = [m for m in moves if m["kind"] == "trade" and not m["player_ids"]]
    if not tr or not _has(con, "trade_history"):
        return
    cols = [r[1] for r in con.execute("pragma table_info(trade_history)")]
    con.execute("delete from trade_history where summary like '%<%#%' or (rowid in (select rowid from trade_history "
                "where summary not like '%.' and summary like '% for %'))")  # rows saved by earlier versions of this
    have = {(d, s) for d, s in con.execute("select date, summary from trade_history").fetchall()}
    for m in tr:
        if (m["date"], m["text"]) in have:
            continue
        ids = m["team_ids"].split(",")
        row = dict(date=m["date"], summary=m["text"], team_id_0=ids[0] if ids else None, team_id_1=ids[1] if len(ids) > 1 else None)
        row = {k: v for k, v in row.items() if k in cols}
        con.execute(f'insert into trade_history ({",".join(row)}) values ({",".join("?" * len(row))})', tuple(row.values()))


def _iso(v) -> Optional[str]:
    d = pd.to_datetime(str(v), errors="coerce")
    return None if pd.isna(d) else d.date().isoformat()


def _has(con, table) -> bool:
    return bool(con.execute("select name from sqlite_master where type='table' and name=?", (table,)).fetchone())


def _last_html_date(con) -> Optional[str]:
    if not _has(con, "transactions_all"):
        return None
    r = con.execute("select max(date) from transactions_all").fetchone()
    return r[0] if r else None


def _replace(con, table, df):
    con.execute(f'drop table if exists "{table}"')
    df.to_sql(table, con, index=False)
    if "player_id" in df.columns:
        con.execute(f'create index if not exists "ix_{table}_player_id" on "{table}"(player_id)')


def _write_moves(con, moves):
    con.execute('drop table if exists "transactions_csv"')
    df = pd.DataFrame(moves, columns=["date", "text", "kind", "team_ids", "player_ids", "source", "earliest"])
    df.to_sql("transactions_csv", con, index=False)
