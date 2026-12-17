"""Contracts and injuries from a player's record in players.dat.

Contract: team id, player id and league id (int32 each), then a 48-bit mask of which fields follow, each field
only when its bit is set:
  bit 0      no-trade clause (no data)
  bits 1-15  salary for each contract year (int32)
  bit 16     years (uint8)            bit 17  current year, 0 = the first (uint8)
  bit 18     first season (uint16)    bits 19-25  playing-time and award bonuses (uint16 / int32)
  bits 33-41 options, opt-outs and buyouts
Checked against OOTP's own CSV dump: years and every salary agree on 6,165 of 6,173 contracts.

Injury: every injury a player has had is kept in his record:
  01 00, injury id (uint16), 6 bytes, total days (int32), days left (int32), 4 bytes,
  day, month, year (uint8, uint8, uint16) it happened, 7 zero bytes, days since (int32)
The one with days left is the current injury. Checked against the dump: days left agree to the day for 479 of the
547 injured players found, and most of the rest are within a day.
"""
import re
import struct

_CONTRACT_SIZE = {0: 0, **{k: 4 for k in range(1, 16)}, 16: 1, 17: 1, 18: 2, 19: 2, 20: 4, 21: 2, 22: 4, 23: 4,
                  24: 4, 25: 4, 33: 1, 34: 1, 35: 2, 36: 4, 37: 1, 38: 1, 39: 1, 41: 4}
_BONUS = {19: "minimum_pa", 20: "minimum_pa_bonus", 21: "minimum_ip", 22: "minimum_ip_bonus", 23: "mvp_bonus",
          24: "cyyoung_bonus", 25: "allstar_bonus", 39: "opt_out"}
_OPTION = {1: "last_year_player_option", 2: "last_year_team_option", 3: "last_year_vesting_option"}


def _block(rec: bytes, j: int, pid=None):
    """(row, end) for the contract block at rec[j] (team, player, league, mask, fields), or None."""
    if j < 0 or j + 18 > len(rec):
        return None
    team, who, lg = struct.unpack_from("<iii", rec, j)
    m = int.from_bytes(rec[j + 12:j + 18], "little")
    # a minor-league deal can leave the team at 0 (the player's organization's): the player id says it's his
    if not ((0 < team < 10_000 if pid is None else 0 <= team < 10_000) and m & 2
            and (pid is None or (who == pid and (lg == 0 or 100 <= lg < 1000)))):
        return None
    f, p = {}, j + 18
    for b in range(48):
        if m >> b & 1:
            s = _CONTRACT_SIZE.get(b)
            if s is None:
                return None
            f[b] = int.from_bytes(rec[p:p + s], "little", signed=True) if s else 1
            p += s
    years, cur, season = f.get(16, 1), f.get(17, 0), f.get(18, 0)
    sal = [f.get(k, 0) for k in range(1, 16)]
    if not (1 <= years <= 15 and 0 <= cur < years and (not season or 1850 < season < 2300)
            and all(0 <= s < 10 ** 9 for s in sal) and (team or (not any(sal) and years == 1))):
        return None
    row = dict(team_id=team, contract_team_id=team, league_id=lg, contract_league_id=lg, no_trade=f.get(0, 0),
               is_major=int(any(sal)), years=years, current_year=cur, season_year=season or None,
               **{f"salary{k}": (sal[k] if k < years else 0) for k in range(15)})
    row.update({name: f[b] for b, name in _BONUS.items() if b in f})
    opt = _OPTION.get(f.get(33))
    if opt:
        row[opt] = 1
    return row, p


def contract(rec: bytes, pid: int):
    """(contract, extension): the player's contract as a players_contract row (salary0.. for every year, years,
    current_year and season_year = the first season) and an extension signed but not started (same form), each
    None when there is none."""
    pb = struct.pack("<i", pid)
    i = rec.find(pb, 20)
    while i >= 0:
        got = _block(rec, i - 4, pid)
        if got:
            row, end = got
            row["player_id"] = pid
            ext = None
            if rec[end:end + 2] == b"\0\2":  # the extension block follows (team 0: none)
                e = _block(rec, end + 2)
                if e and e[0]["season_year"] and (not row["season_year"] or e[0]["season_year"] > row["season_year"]):
                    ext = dict(e[0], player_id=pid, current_year=0)
            return row, ext
        i = rec.find(pb, i + 1)
    return None, None


_INJURY = re.compile(rb"\x01\x00(..)(....)(..)(....)(....)(?:....)([\x01-\x1f])([\x01-\x0c])([\x00-\xff][\x07\x08])"
                     rb"\x00{7}(....)", re.S)


def injury(rec: bytes, year: int):
    """{'days_left', 'days', 'date', 'injury_id'} of the injury the player is out with, or None."""
    best = None
    for m in _INJURY.finditer(rec):
        y = struct.unpack("<H", m.group(8))[0]
        if not year - 3 <= y <= year:
            continue
        left, total = struct.unpack("<i", m.group(5))[0], struct.unpack("<i", m.group(4))[0]
        if not struct.unpack("<H", m.group(1))[0]:
            continue  # no injury code: real-life history a new OOTP 27 save brings in, not a current injury
        if 0 < left <= 2000 and 0 <= total <= 2000 and (best is None or left > best["days_left"]):
            best = dict(days_left=left, days=total, injury_id=struct.unpack("<H", m.group(1))[0],
                        date=f"{y}-{m.group(7)[0]:02d}-{m.group(6)[0]:02d}")
    return best


def _cols(con, table):
    return [r[1] for r in con.execute(f'pragma table_info("{table}")')]


def apply(con, players) -> tuple:
    """Bring players_contract and the players' injury columns up to the save. Returns (contracts changed,
    players out injured)."""
    have = {r[0] for r in con.execute("select name from sqlite_master where type='table'")}
    n_con = n_inj = 0
    if "players_contract" in have:
        cols = _cols(con, "players_contract")
        sal = [c for c in cols if re.fullmatch(r"salary\d+", c)]
        base = {}
        for r in con.execute(f'select * from players_contract'):
            base.setdefault(r[cols.index("player_id")], []).append(dict(zip(cols, r)))

        def left(c):  # (years to go, this year's salary) the way League reads a contract
            y, cur = int(c.get("years") or 0), int(c.get("current_year") or 0)
            return y - cur, float(c.get(f"salary{cur}") or c.get("salary0") or 0)

        # a report-built base lists major-league deals only: minor-league ones (no salary) stay out of it there
        zero_ok = any(not float(b.get("salary0") or 0) and int(b.get("years") or 0) > 0
                      for rows in base.values() for b in rows)
        put, drop = [], []
        for p in players:
            k, pid = p.get("contract"), p["player_id"]
            if "contract" not in p or p.get("retired"):
                continue
            had = base.get(pid)
            if k and not k["team_id"] and p.get("organization_id"):
                k = dict(k, team_id=p["organization_id"], contract_team_id=p["organization_id"])
            if not k or not k["team_id"]:
                if had and not p.get("organization_id") and any(float(b.get("salary0") or 0) and int(b.get("years") or 0)
                                                                for b in had):  # a free agent now
                    drop.append((pid,))
                continue
            if not zero_ok and not k["is_major"]:
                continue
            if had and len(had) == 1:
                b = had[0]
                (yb, sb), (yk, sk) = left(b), left(k)
                bt = int(b.get("contract_team_id") or 0)
                same_team = k["team_id"] in (bt, int(b.get("team_id") or 0)) \
                    or (not bt and k["team_id"] == p.get("organization_id"))
                # the same deal (a report-built base may also project the arbitration years: keep those)
                if same_team and abs(sb - sk) <= max(60_000, 0.02 * sk) and yb >= yk:
                    continue
            elif had:  # money retained after a trade: OOTP keeps a row for each club, leave those
                continue
            row = dict(had[0]) if had else {}  # keep what the save doesn't hold (position, role ...)
            row.update({c: 0 for c in list(_BONUS.values()) + list(_OPTION.values()) if c in cols})
            row.update({c: k.get(c) for c in cols if c in k})
            if "team_id" in cols and p.get("team_id") and "contract_team_id" in cols:
                row["team_id"] = p["team_id"]  # like the dump: the player's own team, the deal's club apart
            for c in sal:
                row.setdefault(c, 0)
            if "season_year" in cols and not row.get("season_year"):
                row["season_year"] = None
            drop.append((pid,))
            put.append(row)
        con.executemany("delete from players_contract where player_id=?", drop)
        for row in put:
            ks = list(row)
            con.execute(f'insert into players_contract ({", ".join(ks)}) values ({", ".join("?" * len(ks))})',
                        [row[c] for c in ks])
        n_con = len(put) + len(set(drop) - {(r["player_id"],) for r in put})
    # extensions signed but not started
    exts = {p["player_id"]: p["extension"] for p in players if "extension" in p and not p.get("retired")}
    if exts:
        if "players_contract_extension" not in have:
            con.execute("create table players_contract_extension (player_id integer, team_id integer, league_id integer, "
                        "season_year integer, years integer, current_year integer, "
                        + ", ".join(f"salary{k} real" for k in range(15)) + ")")
        ec = _cols(con, "players_contract_extension")
        con.executemany("delete from players_contract_extension where player_id=?", [(pid,) for pid in exts])
        for e in exts.values():
            if e:
                ks = [c for c in ec if c in e]
                con.execute(f'insert into players_contract_extension ({", ".join(ks)}) values ({", ".join("?" * len(ks))})',
                            [e[c] for c in ks])
    if "players" in have:
        pc = _cols(con, "players")
        if "injury_left" in pc:
            now = {p["player_id"]: p["injury"] for p in players if "injury" in p and not p.get("retired")}
            sets = ["injury_left=?"] + [c + "=?" for c in ("injury_is_injured",) if c in pc]
            rows = []
            for pid, inj in now.items():
                d = inj["days_left"] if inj else 0
                rows.append([d] + ([int(d > 0)] if "injury_is_injured" in pc else []) + [pid])
            con.executemany(f"update players set {', '.join(sets)} where player_id=?", rows)
            if "injury_text" in pc:  # healed: the old note goes; still out: OOTP's note stays
                con.executemany("update players set injury_text='' where player_id=?",
                                [(pid,) for pid, inj in now.items() if not inj])
            n_inj = sum(1 for v in now.values() if v)
    return n_con, n_inj
