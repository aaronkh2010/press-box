"""Transactions from the save files, between reports and dumps.

The save files keep no transaction log, but every player's team and organization is in players.dat. So each sync
compares them with the previous sync's and words what changed the way OOTP's own transaction log does: call-ups,
options, promotions and demotions, trades and waiver claims, releases, signings and retirements. Trades are told
apart from waiver claims by OOTP's news feed (messages.dat), which also brings the long injuries it reports on.

A move happened somewhere between the two saves, so it's dated the newer save's date with 'earliest' set to the day
after the older one (the same convention as the moves worked out from data dumps). Moves are kept in
data/<save>/dat_moves.json, so a fresh import from new reports or a dump doesn't lose them; the site's feed skips any
the reports list themselves.
"""
from __future__ import annotations

import json
import re
from datetime import date, timedelta
from pathlib import Path

from .messages import plain

POS = {1: "P", 2: "C", 3: "1B", 4: "2B", 5: "3B", 6: "SS", 7: "LF", 8: "CF", 9: "RF", 10: "DH"}
LEVEL = {2: "Triple A", 3: "Double A", 4: "High-A", 5: "Class A"}


def _teams(con):
    cols = [r[1] for r in con.execute("pragma table_info(teams)")]
    name = "name" if "name" in cols else None
    nick = "nickname" if "nickname" in cols else None
    out = {}
    for r in con.execute(f'select team_id, {name or "null"}, {nick or "null"}, '
                         f'{"level" if "level" in cols else "1"}, {"parent_team_id" if "parent_team_id" in cols else "0"} '
                         f'from teams'):
        full = " ".join(x for x in ((r[1] if r[1] != r[2] else None), r[2]) if x).strip()  # OOTP 27: "Athletics Athletics"
        out[int(r[0])] = dict(full=re.sub(r"^The ", "", full), level=int(r[3] or 1), parent=int(r[4] or 0))
    return out


def _positions(con):
    cols = [r[1] for r in con.execute("pragma table_info(players)")]
    if "pos" in cols:
        return {int(p): str(v or "") for p, v in con.execute("select player_id, pos from players")}
    if "position" in cols:
        return {int(p): POS.get(int(v or 0), "") for p, v in con.execute("select player_id, position from players")}
    return {}


def apply(con, folder, db_path, players, names, year, month, day, log=print) -> int:
    """Work out the moves since the last sync, add them to data/<save>/dat_moves.json and write the whole list to
    the transactions_dat table. Returns how many new moves were found."""
    db_path = Path(db_path)
    snap_f, moves_f = db_path.parent / "dat_roster.json", db_path.parent / "dat_moves.json"
    today = date(year, month, day)
    now = {p["player_id"]: [int(p.get("team_id") or 0), int(p.get("organization_id") or 0), int(p.get("retired") or 0)]
           for p in players}
    try:
        snap = json.loads(snap_f.read_text()) if snap_f.exists() else None
    except ValueError:
        snap = None
    if snap is None:
        snap = _from_autosave(folder, today)
    try:
        moves = json.loads(moves_f.read_text()) if moves_f.exists() else []
    except ValueError:
        moves = []
    new = []
    teams = _teams(con)
    for t in {v["full"] for v in teams.values()}:  # moves saved before team names were fixed
        for m in moves:
            m["text"] = m["text"].replace(f"{t} {t}", t)
    if snap and snap.get("date") and date.fromisoformat(snap["date"]) <= today:
        before = date.fromisoformat(snap["date"])
        if True:  # same game day too: a re-save after more moves
            new = _diff({int(k): v for k, v in snap["players"].items()}, now, teams, _positions(con), names,
                        folder, year, before, today, con)
    elif snap and date.fromisoformat(snap["date"]) > today:
        moves = []  # an older save was loaded (or a new game in the same folder): start over
    moves = _repair(con, folder, year, moves)
    seen = {(m["date"], m["text"]) for m in moves}
    added = [m for m in new if (m["date"], m["text"]) not in seen]
    moves += added
    moves = [m for m in moves if m["date"] >= f"{year - 1}-01-01"]
    moves_f.write_text(json.dumps(moves))
    snap_f.write_text(json.dumps(dict(date=today.isoformat(), players={str(k): v for k, v in now.items()})))
    con.execute('drop table if exists "transactions_dat"')
    con.execute('create table "transactions_dat" (date text, text text, kind text, team_ids text, player_ids text, '
                'source text, earliest text)')
    con.executemany('insert into "transactions_dat" values (?, ?, ?, ?, ?, ?, ?)',
                    [(m["date"], m["text"], m["kind"], m["team_ids"], m["player_ids"], "save-files", m.get("earliest"))
                     for m in moves])
    return len(added)


def _repair(con, folder, year, moves):
    """Moves saved by earlier versions: a trade OOTP's news called a 'swap' was taken for a waiver claim, and moves
    only had the save's date. Relabel those trades and date moves by the news where it names them."""
    if not moves:
        return moves
    try:
        from .messages import read_messages
        news = read_messages(folder, year)
    except Exception:
        news = []
    tdates = trade_dates(con, news)
    for m in moves:
        lo, hi = m.get("earliest") or m["date"], m["date"]
        try:
            pid = int(str(m.get("player_ids") or "0").split(",")[0])
        except ValueError:
            continue
        if m.get("kind") == "waiver_claim":
            hit = [d for d in tdates.get(pid, []) if lo <= d <= hi]
            mm = re.match(r"(.+?): Claimed (.+?) off waivers from the (.+)\.$", m["text"])
            if hit and mm:
                m["text"] = f"{mm.group(1)}: Acquired {mm.group(2)} from the {mm.group(3)} in a trade."
                m["kind"], m["date"] = "trade", max(hit)
                m.pop("earliest", None)
                continue
        if m.get("earliest") and m.get("kind") != "injury":
            d = max(tdates.get(pid, []), default=None) if m.get("kind") == "trade" else _news_date(news, pid, m.get("kind"), lo, hi)
            if m.get("kind") == "trade" and not (d and lo <= d <= hi):
                d = None
            if d:
                m["date"] = d
                m.pop("earliest", None)
    return moves


def _from_autosave(folder, today):
    """First run: OOTP's own auto-save (folder/auto-save) is the previous state, when it's older than the save."""
    a = Path(folder) / "auto-save"
    if not (a / "players.dat").exists():
        return None
    try:
        from .players import load_names, read_players, save_date
        from .teams import read_teams
        y, m, d = save_date((a / "players.dat").read_bytes()[:0x100])
        if not date(y, m, d) < today:
            return None
        teams = set(read_teams(folder)) | {0}
        ps = read_players(a, teams, names=load_names(folder))
        return dict(date=date(y, m, d).isoformat(), players={str(p["player_id"]): [int(p.get("team_id") or 0),
                    int(p.get("organization_id") or 0), int(p.get("retired") or 0)] for p in ps})
    except Exception:
        return None


TRADE_RX = re.compile(r"\btrad(?:e|ed|es|ing)\b|\bdeal\b|\bswap|\bacquir|\bexchange|\bsent\b.*\bto\b", re.I)
# what a news item says happened to a player, to date a move by it
NEWS_KIND = [("signing", re.compile(r"\bsign|\binks?\b|\bagree|\bdeal\b", re.I)), ("waiver_claim", re.compile(r"\bclaim|\bwaiver", re.I)),
             ("release", re.compile(r"\breleas|\bcut\b|\bpart ways", re.I)), ("retirement", re.compile(r"\bretir", re.I)),
             ("roster", re.compile(r"\brecall|\bcall(?:ed)? up|\bcall-up|\boption|\bpromot|\bdemot|\bsent down", re.I))]


def _news_players(m):
    ids = {m[f"player_id_{k}"] for k in range(10) if m.get(f"player_id_{k}", 0) > 0}
    return ids | {int(x) for x in re.findall(r"player#(\d+)", m.get("body", ""))}


def trade_dates(con, news) -> dict:
    """{player_id: [trade dates]} from OOTP's trade history (dump) and its trade news."""
    out = {}
    try:
        cols = [r[1] for r in con.execute("pragma table_info(trade_history)")]
    except Exception:
        cols = []
    pc = [c for c in cols if re.fullmatch(r"player_id_\d+_\d+", c)]
    if pc and "date" in cols:
        for row in con.execute(f"select date, {', '.join(pc)} from trade_history"):
            d = _iso(row[0])
            for pid in row[1:]:
                if d and pid and int(pid) > 0:
                    out.setdefault(int(pid), []).append(d)
    for m in news:
        if m["message_type"] == 1 and TRADE_RX.search(m.get("subject", "") + " " + m.get("body", "")):
            for pid in _news_players(m):
                out.setdefault(pid, []).append(m["date"])
    return out


def _iso(d):
    try:
        y, mo, da = (int(x) for x in str(d)[:10].split("-"))
        return date(y, mo, da).isoformat()
    except (ValueError, TypeError):
        return None


def _news_date(news, pid, kind, lo, hi):
    """The date of a news item in [lo, hi] that names the player and says this kind of thing happened."""
    rx = dict(NEWS_KIND).get(kind)
    best = None
    for m in news:
        if not (lo <= m["date"] <= hi) or pid not in _news_players(m):
            continue
        if rx is None or rx.search(m.get("subject", "") + " " + m.get("body", "")):
            best = m["date"] if best is None or m["date"] > best else best
    return best


def _diff(old, now, teams, pos, names, folder, year, before, today, con=None):
    from .messages import read_messages
    news = [m for m in read_messages(folder, year) if before.isoformat() <= m["date"] <= today.isoformat()]
    tdates = trade_dates(con, news) if con is not None else {}
    traded = {pid: max(ds) for pid, ds in tdates.items() if any(before.isoformat() <= x <= today.isoformat() for x in ds)}
    when, earliest = today.isoformat(), (before + timedelta(days=1)).isoformat()
    full = lambda t: teams.get(t, {}).get("full", "")  # noqa: E731
    org_of = lambda t: t if teams.get(t, {}).get("level", 1) == 1 else teams.get(t, {}).get("parent") or t  # noqa: E731

    def lvl(t):
        lv = teams.get(t, {}).get("level", 1)
        return f"{LEVEL[lv]} {full(t)}" if lv in LEVEL else full(t)

    out = []

    def add(org, text, pid, kind, others=()):
        if not full(org):
            return
        exact = traded.get(pid) if kind == "trade" else _news_date(news, pid, kind, earliest, when)
        d = dict(date=exact or when, text=f"{full(org)}: {text}", kind=kind, team_ids=",".join(str(t) for t in (org, *others) if t),
                 player_ids=str(pid))
        if not exact and earliest < when:
            d["earliest"] = earliest
        out.append(d)

    for pid, (team, org, ret) in now.items():
        o = old.get(pid)
        if o is None:
            continue
        oteam, oorg, oret = o
        if (team, org, ret) == (oteam, oorg, oret):
            continue
        who = " ".join(x for x in (pos.get(pid, ""), names.get(pid, "")) if x)
        if not names.get(pid):
            continue
        org, oorg = org or (org_of(team) if team else 0), oorg or (org_of(oteam) if oteam else 0)
        if ret and not oret:
            if oorg:
                add(oorg, f"{who} retired.", pid, "retirement")
        elif org and oorg and org != oorg:
            if pid in traded:
                add(org, f"Acquired {who} from the {full(oorg)} in a trade.", pid, "trade", (oorg,))
            else:
                add(org, f"Claimed {who} off waivers from the {full(oorg)}.", pid, "waiver_claim", (oorg,))
        elif oorg and not org and not ret:
            add(oorg, f"Released {who}.", pid, "release")
        elif org and not oorg:
            if teams.get(team, {}).get("level", 1) == 1:
                add(org, f"Signed free agent {who}.", pid, "signing")
            else:
                add(org, f"Signed free agent {who} to a minor league contract ({lvl(team)}).", pid, "minor_signing")
        elif org and org == oorg and team != oteam and team and oteam:
            nl, ol = teams.get(team, {}).get("level", 1), teams.get(oteam, {}).get("level", 1)
            if nl == 1 and ol > 1:
                add(org, f"Recalled {who} from {lvl(oteam)}.", pid, "roster")
            elif ol == 1 and nl > 1:
                add(org, f"Optioned {who} to {lvl(team)}.", pid, "roster")
            elif nl < ol:
                add(org, f"Promoted {who} from {lvl(oteam)} to {lvl(team)}.", pid, "roster")
            elif nl > ol:
                add(org, f"Demoted {who} from {lvl(oteam)} to {lvl(team)}.", pid, "roster")
            else:
                add(org, f"Moved {who} from {lvl(oteam)} to {lvl(team)}.", pid, "roster")
    # long injuries OOTP's news reports on (the save files' injury fields aren't decoded yet)
    for m in news:
        if m["message_type"] != 8 or not m["player_id_0"] or not m.get("body"):
            continue
        pid, team = m["player_id_0"], m["team_id_0"]
        org = org_of(team) if team else (now.get(pid, [0, 0, 0])[1])
        # the sentence that says what happened (not "He had hoped for the best ..."), with the player named
        sents = [x.strip() for x in re.split(r"(?<!\bJr\.)(?<!\bSr\.)(?<!\bSt\.)(?<!\bDr\.)(?<=[.!?])\s+", plain(m["body"]).strip()) if x.strip()]
        key = re.compile(r"injur|\bmiss|out for|out of|\btorn\b|\btear\b|strain|sprain|fractur|\bbroken?\b|surgery|setback|disabled|season", re.I)
        pick = next((x for x in sents if key.search(x)), plain(m.get("subject", "")).strip())
        who = names.get(pid, "")
        if who and who not in pick:
            pick = f"{who}: {pick}"
        if org and full(org) and pick:
            out.append(dict(date=m["date"], text=f"{full(org)}: {pick}", kind="injury", team_ids=str(org), player_ids=str(pid)))
    return out
