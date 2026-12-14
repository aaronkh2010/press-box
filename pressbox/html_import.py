"""Import OOTP's online-league HTML reports (news/html) into the same SQLite tables the CSV importer makes.

OOTP rewrites these reports after every sim day when "online league" report generation is on, so this is
what lets the site update itself daily.
"""
from __future__ import annotations

import os
import re
import sqlite3
from collections import defaultdict
from datetime import date, datetime, timedelta
from multiprocessing import Pool
from pathlib import Path
from typing import Dict, List, Optional

import pandas as pd
from lxml import html as LH

POS_CODE = {"P": 1, "SP": 1, "RP": 1, "CL": 1, "MR": 1, "C": 2, "1B": 3, "2B": 4, "3B": 5, "SS": 6, "LF": 7, "CF": 8,
            "RF": 9, "DH": 10, "OF": 8, "IF": 6, "UT": 6}
ROLE_CODE = {"SP": 11, "RP": 12, "MR": 12, "CL": 13}
LEVELS = {"MLB": 1, "AAA": 2, "AA": 3, "A+": 4, "HIGH A": 4, "A": 5, "LOW A": 5, "A-": 5, "SS A": 5, "R": 6, "RK": 6,
          "ROOKIE": 6, "DSL": 6, "INT": 7, "IND": 7}
TWO_WORD_NICKS = {"red sox", "white sox", "blue jays"}
HAND = {"R": 1, "RIGHT": 1, "L": 2, "LEFT": 2, "S": 3, "SWITCH": 3, "B": 3}

ID_RE = re.compile(r"(player|team_year|team|game_box|league)_(\d+)(?:_(\d+))?")
DATE_RE = re.compile(r"(\d{2})/(\d{2})/(\d{4})")
LONG_DATE_RE = re.compile(r"(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d+)\w*\s*,\s*(\d{4})")
MONTHS = {m: i for i, m in enumerate(["January", "February", "March", "April", "May", "June", "July", "August",
                                      "September", "October", "November", "December"], 1)}


# ----------------------------------------------------------------------------- small helpers
def clean(s) -> str:
    return " ".join((s or "").split())


_PARSER = LH.HTMLParser(encoding="utf-8")


def load(p: Path):
    try:
        return LH.parse(str(p), parser=_PARSER).getroot()
    except (OSError, ValueError):
        return None


def link_id(el, kind="player") -> Optional[int]:
    for a in el.iter("a"):
        m = ID_RE.search(a.get("href", ""))
        if m and m.group(1) == kind:
            return int(m.group(2))
    return None


def all_ids(el, kind="player") -> List[int]:
    out = []
    for a in el.iter("a"):
        m = ID_RE.search(a.get("href", ""))
        if m and m.group(1) == kind:
            out.append(int(m.group(2)))
    return out


def data_tables(doc):
    return doc.xpath('//table[contains(concat(" ", normalize-space(@class), " "), " data ")]')


def rows_of(t):
    """[[cell_element, ...], ...] for a leaf table."""
    return [tr.xpath("./td|./th") for tr in t.xpath("./tr|./thead/tr|./tbody/tr")]


def label_before(t) -> str:
    """Nearest heading above a data table (boxtitle cell or a small plain table)."""
    cands = t.xpath('preceding::td[contains(@class,"boxtitle")][1] | preceding::table[not(contains(@class,"data"))][1]')
    best = ""
    for c in cands[-1:]:
        best = clean(c.text_content())
    return best


def num(s, default=0.0):
    s = clean(str(s)).replace(",", "").replace("$", "")
    if s in ("", "-", "--", "---"):
        return default
    try:
        return float(s)
    except ValueError:
        m = re.match(r"-?\d+(\.\d+)?", s)
        return float(m.group(0)) if m else default


def ip_to_outs(s) -> int:
    s = clean(str(s))
    if not s or s == "-":
        return 0
    whole, _, frac = s.partition(".")
    try:
        return int(whole or 0) * 3 + int(frac or 0)
    except ValueError:
        return 0


def money(s) -> float:
    s = clean(s).lower().replace("$", "").replace(",", "")
    m = re.match(r"([\d.]+)\s*([mk]?)", s)
    if not m:
        return 0.0
    v = float(m.group(1))
    return v * 1_000_000 if m.group(2) == "m" else v * 1_000 if m.group(2) == "k" else v


def parse_mdy(s) -> Optional[str]:
    m = DATE_RE.search(s or "")
    return f"{m.group(3)}-{m.group(1)}-{m.group(2)}" if m else None


def parse_long_date(s) -> Optional[str]:
    m = LONG_DATE_RE.search(s or "")
    return f"{m.group(3)}-{MONTHS[m.group(1)]:02d}-{int(m.group(2)):02d}" if m else None


def split_team_name(full: str):
    words = full.split()
    if len(words) >= 3 and " ".join(words[-2:]).lower() in TWO_WORD_NICKS:
        return " ".join(words[:-2]), " ".join(words[-2:])
    if len(words) == 1:
        return "", full
    return " ".join(words[:-1]), words[-1]


def header_map(cells) -> Dict[str, int]:
    """Column name -> index. First occurrence wins (box scores repeat HR/RBI as season totals at the end)."""
    out: Dict[str, int] = {}
    for i, c in enumerate(cells):
        out.setdefault(clean(c.text_content()), i)
    return out


# ----------------------------------------------------------------------------- report folder
def find_report_dir(save_path: Path) -> Optional[Path]:
    d = save_path / "news" / "html"
    if (d / "leagues").is_dir() and any((d / "leagues").glob("league_*_standings.html")):
        return d
    return None


IMPORT_VERSION = 8  # 7, 8: start fresh after early CSV-dump overlays  # bump when the importer starts reading something new, so existing saves re-import


def report_stamp(html_dir: Path) -> str:
    """Changes whenever OOTP regenerates the reports."""
    parts = []
    for p in [html_dir / "index.html", *sorted((html_dir / "leagues").glob("league_*_standings.html"))[:3],
              html_dir.parent.parent / "import_export" / "reports_set_online_league_files.txt"]:
        if p.exists():
            st = p.stat()
            parts.append(f"{p.name}:{int(st.st_mtime)}:{st.st_size}")
    parts.append(str(sum(1 for _ in (html_dir / "box_scores").glob("*.html"))) if (html_dir / "box_scores").is_dir() else "0")
    return "|".join(parts)


# ----------------------------------------------------------------------------- leagues, standings, teams
def parse_leagues(H: Path):
    leagues, sub_rows, div_rows, team_rows, record_rows = [], [], [], [], []
    report_date = None
    # "Major League Baseball (MLB): League Home ..." on the reports index page
    idx_abbr = {}
    idx = load(H / "index.html")
    if idx is not None:
        for name, ab in re.findall(r"([A-Z][\w .&'-]+?) \(([A-Z0-9]{2,6})\)", clean(idx.text_content())):
            idx_abbr[name.strip().lower()] = ab
    for f in sorted((H / "leagues").glob("league_*_standings.html")):
        m = re.search(r"league_(\d+)_standings", f.name)
        if not m:
            continue
        lid = int(m.group(1))
        doc = load(f)
        if doc is None:
            continue
        head = clean(doc.xpath("//table")[0].text_content()) if doc.xpath("//table") else ""
        name = head.split(" STANDINGS REPORT")[0].strip().title() if "STANDINGS REPORT" in head else f"League {lid}"
        d = parse_mdy(head)
        report_date = report_date or d
        abbr = idx_abbr.get(name.lower(), "")
        if not abbr:
            for a in doc.iter("a"):
                if re.search(rf"league_{lid}_(home|index)\.html", a.get("href", "")) and 2 <= len(clean(a.text_content())) <= 6:
                    abbr = clean(a.text_content())
                    break
        if name.lower() == "major league baseball":
            abbr = "MLB"
        leagues.append(dict(league_id=lid, name=name, abbr=abbr or "".join(w[0] for w in name.split()).upper(), current_date=d))
        subs, divs = {}, {}
        seen = set()
        for t in data_tables(doc):
            title = label_before(t)
            if "WILD CARD" in title.upper() or "WILDCARD" in title.upper():
                continue
            parts = [p.strip() for p in title.split(",")]
            sub_name, div_name = (parts[0], parts[1]) if len(parts) >= 2 else ("", parts[0] if parts else "")
            sub_name = sub_name.title()
            div_name = re.sub(r"\s*DIVISION$", "", div_name, flags=re.I).title() or "League"
            sid = subs.setdefault(sub_name, len(subs))
            did = divs.setdefault((sid, div_name), len([k for k in divs if k[0] == sid]))
            rows = rows_of(t)
            if not rows:
                continue
            hm = header_map(rows[0])
            for r in rows[1:]:
                tid = link_id(r[0], "team")
                if tid is None or tid in seen:
                    continue
                seen.add(tid)
                full = clean(r[0].text_content())
                city, nick = split_team_name(full)
                team_rows.append(dict(team_id=tid, name=city, nickname=nick, full_name=full, league_id=lid,
                                      sub_league_id=sid, division_id=did, level=1, parent_team_id=0))
                g = lambda k: clean(r[hm[k]].text_content()) if k in hm and hm[k] < len(r) else ""
                record_rows.append(dict(team_id=tid, w=int(num(g("W"))), l=int(num(g("L"))), pct=num(g("PCT")),
                                        streak=g("Streak"), last10=g("Last10"), clinched=g("M#")))
        for sname, sid in subs.items():
            sub_rows.append(dict(league_id=lid, sub_league_id=sid, name=sname))
        for (sid, dname), did in divs.items():
            div_rows.append(dict(league_id=lid, sub_league_id=sid, division_id=did, name=dname))
    return leagues, sub_rows, div_rows, team_rows, record_rows, report_date


def parse_affiliates(H: Path, team_level: dict):
    """Parent org + level for minor league teams, from each MLB team's minor league system report."""
    parent = {}
    for f in (H / "teams").glob("team_*_minor_league_system.html"):
        pid = int(re.search(r"team_(\d+)_", f.name).group(1))
        doc = load(f)
        if doc is None:
            continue
        for t in doc.xpath("//table[not(contains(@class,'data'))]"):
            txt = clean(t.text_content())
            if not (txt.startswith("BATTERS") or " BATTERS " in f" {txt} "):
                continue
            tid = link_id(t, "team")
            if tid is None:
                continue
            if tid == pid:
                continue
            parent[tid] = pid
            m = re.search(r" - ([A-Za-z+\-]+) - \d+-\d+", txt)
            if m:
                team_level[tid] = LEVELS.get(m.group(1).strip().upper(), 5)
    return parent


# ----------------------------------------------------------------------------- rosters & free agents
def parse_rosters(H: Path):
    players = {}
    for f in (H / "teams").glob("team_*_roster_page.html"):
        tid = int(re.search(r"team_(\d+)_", f.name).group(1))
        doc = load(f)
        if doc is None:
            continue
        for t in data_tables(doc):
            rows = rows_of(t)
            if not rows:
                continue
            hm = header_map(rows[0])
            if "Pos" not in hm:
                continue
            for r in rows[1:]:
                pid = link_id(r[0])
                if pid is None or pid in players:
                    continue
                g = lambda k: clean(r[hm[k]].text_content()) if k in hm and hm[k] < len(r) else ""
                last, _, first = clean(r[0].text_content()).partition(", ")
                players[pid] = dict(player_id=pid, first_name=first, last_name=last, pos=g("Pos"),
                                    team_id=link_id(r[hm["Team"]], "team") if "Team" in hm else tid,
                                    age=num(g("Age"), None), date_of_birth=parse_mdy(g("DOB")),
                                    bats=HAND.get(g("Bats").upper(), 0), throws=HAND.get(g("Throws").upper(), 0),
                                    salary=money(g("Salary")), free_agent=0, roster_team=tid)
    return players


def parse_fa_reports(H: Path, lid: int):
    fa, upcoming, abbrs = {}, {}, {}
    for kind, store in (("free_agents_report", fa), ("upcoming_free_agents_report", upcoming)):
        for f in sorted((H / "leagues").glob(f"league_{lid}_{kind}_*.html"))[:2]:  # _0 batters, _1 pitchers
            doc = load(f)
            if doc is None:
                continue
            for t in data_tables(doc):
                rows = rows_of(t)
                if not rows:
                    continue
                hm = header_map(rows[0])
                for r in rows[1:]:
                    pid = link_id(r[0])
                    if pid is None:
                        continue
                    name = clean(r[0].text_content())
                    minor = name.endswith("*")
                    tid = link_id(r[hm["Team"]], "team") if "Team" in hm else None
                    if tid and "Team" in hm:
                        ab = clean(r[hm["Team"]].text_content())
                        if 2 <= len(ab) <= 4 and ab.isupper():
                            abbrs[tid] = ab
                    pos = clean(r[hm["Pos"]].text_content()) if "Pos" in hm else (clean(r[hm["Role"]].text_content()) if "Role" in hm else "P")
                    store[pid] = dict(player_id=pid, name=name.rstrip(" *"), team_id=tid or 0,
                                      age=num(clean(r[hm["Age"]].text_content()), None) if "Age" in hm else None,
                                      pos=pos, minor_league_fa=int(minor))
    return fa, upcoming, abbrs


# ----------------------------------------------------------------------------- player pages (run in a pool)
BAT_MAP = {"G": "g", "GS": "gs", "PA": "pa", "AB": "ab", "H": "h", "2B": "d", "3B": "t", "HR": "hr", "RBI": "rbi",
           "R": "r", "BB": "bb", "IBB": "ibb", "HP": "hp", "SF": "sf", "SH": "sh", "K": "k", "SO": "k", "SB": "sb",
           "CS": "cs", "GIDP": "gdp", "WAR": "war"}
PIT_MAP = {"G": "g", "GS": "gs", "W": "w", "L": "l", "SV": "s", "HA": "ha", "R": "r", "ER": "er", "HR": "hra",
           "BB": "bb", "K": "k", "SO": "k", "CG": "cg", "SHO": "sho", "HLD": "hld", "BS": "bs", "WAR": "war", "QS": "qs"}


def parse_player_page(path: str) -> Optional[dict]:
    doc = load(Path(path))
    if doc is None:
        return None
    pid = int(re.search(r"player_(\d+)", path).group(1))
    out = dict(player_id=pid, careers=[], abbrs={})
    title = clean(doc.findtext(".//title") or "")
    m = re.search(r"#(\d+)", title)
    out["uniform_number"] = int(m.group(1)) if m else None
    m = re.search(r"'([^']+)'", title)
    out["nick_name"] = m.group(1) if m else ""
    tables = doc.xpath("//table")
    head = clean(tables[0].text_content()) if tables else ""
    for key, rx in (("age", r"Age:\s*(\d+)"), ("oa", r"OA:\s*(\d+)"), ("pot", r"POT:\s*(\d+)")):
        mm = re.search(rx, head)
        out[key] = int(mm.group(1)) if mm else None
    mm = re.search(r"Bats:\s*(\w)", head)
    out["bats"] = HAND.get(mm.group(1).upper(), 0) if mm else 0
    mm = re.search(r"Throws:\s*(\w)", head)
    out["throws"] = HAND.get(mm.group(1).upper(), 0) if mm else 0
    out["pos"] = head.split(" ")[0] if head else ""
    out["team_id"] = link_id(tables[0], "team") if tables else None
    out["injured"] = "injur" in head.lower()
    name = re.sub(r"^Player Report for\s*(#\d+\s*)?", "", title)
    name = re.sub(r"\s*'[^']*'\s*", " ", name).strip()
    out["first_name"], _, out["last_name"] = name.partition(" ")
    for t in data_tables(doc):
        rows = rows_of(t)
        if not rows:
            continue
        first = clean(rows[0][0].text_content()) if rows[0] else ""
        label = label_before(t).upper()
        # key: value tables (bio, status)
        if len(rows[0]) == 2 and first.endswith(":") or first in ("STATUS",):
            for r in rows:
                if len(r) >= 2:
                    k = clean(r[0].text_content()).rstrip(":")
                    v = clean(r[1].text_content())
                    out.setdefault("info", {})[k] = v
            continue
        if first.startswith("Date") and "Vs." in [clean(c.text_content()) for c in rows[0]]:  # last-10 game log
            for r in rows[1:]:
                if len(r) > 1:
                    tid = link_id(r[1], "team")
                    ab = clean(r[1].text_content()).replace("@", "").strip()
                    if tid and 2 <= len(ab) <= 4:
                        out["abbrs"][tid] = ab
            continue
        if not first.startswith("Year/Team/League"):
            continue
        if "POSTSEASON" in label or "FIELDING" in label:
            continue
        kind = "pit" if "PITCHING" in label else "bat" if "BATTING" in label else None
        if kind is None:
            hdr = [clean(c.text_content()) for c in rows[0]]
            kind = "pit" if "ERA" in hdr else "bat"
        hm = header_map(rows[0])
        mp = PIT_MAP if kind == "pit" else BAT_MAP
        for r in rows[1:]:
            c0 = r[0]
            txt = clean(c0.text_content())
            ty = None
            for a in c0.iter("a"):
                mm = ID_RE.search(a.get("href", ""))
                if mm and mm.group(1) == "team_year":
                    ty = (int(mm.group(2)), int(mm.group(3) or 0))
            if ty is None or "Total" in txt:
                continue
            lvl = txt.rsplit(" - ", 1)[-1].strip() if " - " in txt else ""
            row = dict(player_id=pid, team_id=ty[0], year=ty[1], level=lvl, kind=kind)
            for h, i in hm.items():
                if h in mp and i < len(r):
                    row[mp[h]] = num(r[i].text_content())
            if kind == "pit" and "IP" in hm:
                row["outs"] = ip_to_outs(r[hm["IP"]].text_content())
            out["careers"].append(row)
    out["history"] = _career_timeline(doc, pid)
    return out


HIST_KEEP = re.compile(r"Wins the|Finished \w+ in .* voting|All-Star|prospect in|World Series|Hall of Fame|Traded|"
                       r"[Ss]igned|[Dd]rafted|Selected|Named|Player of the|career|no-hitter|NO-HITTER|perfect|cycle|retire|"
                       r"Pennant|Championship|Silver Slugger|Gold Glove|Rookie|record")
TL_DATE_RE = re.compile(r"^\d{2}/\d{2}/\d{4}$")


def _career_timeline(doc, pid) -> list:
    """The dated career log at the bottom of a player page: awards, All-Star picks, titles, trades, signings ..."""
    rows = []
    for tr in doc.iter("tr"):
        tds = tr.findall("td")
        if len(tds) != 2 or "dl" not in (tds[0].get("class") or ""):
            continue
        d = clean(tds[0].text_content())
        if not TL_DATE_RE.match(d):
            continue
        txt = clean(tds[1].text_content())
        if HIST_KEEP.search(txt) and not txt.startswith("OSA scouting"):
            rows.append(dict(player_id=pid, date=parse_mdy(d), text=txt))
    return rows


# ----------------------------------------------------------------------------- box scores (run in a pool)
HR_NOTE = re.compile(r"\(\s*\d+,\s*(\d+)\w*\s+Inning\s+off\s+([^,]+),\s*(\d)\s+on,\s*(\d)\s+outs?\)", re.I)


def _notes(td, batters: dict, hrs: list = None):
    """Doubles/triples/HR/SB/etc. from a box score's notes cell. Returns {player_id: {stat: n}}.
    hrs, if given, collects each home run's inning, runners on, outs and pitcher ("(2, 9th Inning off B. Duensing, 0 on, 0 outs)")."""
    labels = {"doubles": "d", "triples": "t", "home runs": "hr", "stolen bases": "sb", "caught stealing": "cs",
              "sac fly": "sf", "sac flies": "sf", "sacrifice flies": "sf", "sac bunt": "sh", "sacrifice hits": "sh",
              "sac bunts": "sh", "hit by pitch": "hp", "gidp": "gdp", "intentional walks": "ibb"}
    stats = defaultdict(lambda: defaultdict(int))
    cur = None
    for el in td.iter():
        if el.tag == "b":
            cur = labels.get(clean(el.text_content()).rstrip(":").strip().lower())
        elif el.tag == "a" and cur:
            m = ID_RE.search(el.get("href", ""))
            if m and m.group(1) == "player":
                mm = re.match(r"\s*(\d+)\b", el.tail or "")
                stats[int(m.group(2))][cur] += int(mm.group(1)) if mm else 1
                if cur == "hr" and hrs is not None:
                    for h in HR_NOTE.finditer(el.tail or ""):
                        hrs.append(dict(player_id=int(m.group(2)), inning=int(h.group(1)), pitcher=clean(h.group(2)),
                                        runners_on=int(h.group(3)), outs=int(h.group(4))))
    return stats


def parse_box(path: str, name_to_team: dict) -> Optional[dict]:
    doc = load(Path(path))
    if doc is None:
        return None
    gid = int(re.search(r"game_box_(\d+)", path).group(1))
    title = clean(doc.findtext(".//title") or "")
    m = re.match(r"(.+?) Box Score, (.+) at (.+), (\d{2}/\d{2}/\d{4})", title)
    if not m:
        return None
    lg_abbr, away_name, home_name, d = m.group(1), m.group(2), m.group(3), parse_mdy(m.group(4))
    away, home = name_to_team.get((lg_abbr, away_name)), name_to_team.get((lg_abbr, home_name))
    if away is None or home is None:
        return None  # all-star games etc.
    tables = data_tables(doc)
    if not tables:
        return None
    ls_rows = rows_of(tables[0])
    hdr = [clean(c.text_content()) for c in ls_rows[0]]
    innings = [h for h in hdr if h.isdigit()]
    line = {}
    regular = False
    for r, side in zip(ls_rows[1:3], ("away", "home")):
        cells = [clean(c.text_content()) for c in r]
        if re.search(r"\(\d+-\d+\)", cells[0]):
            regular = True
        line[side] = dict(innings=[c for c in cells[1:1 + len(innings)]], R=int(num(cells[-3])), H=int(num(cells[-2])),
                          E=int(num(cells[-1])))
    recap_title, recap_body = "", ""
    plain = tables[0].xpath("following::table[not(contains(@class,'data'))][1]")
    if plain:
        rr = rows_of(plain[0])
        if len(rr) >= 2:
            recap_title = clean(rr[0][0].text_content()) if rr[0] else ""
            recap_body = clean(rr[1][0].text_content()) if rr[1] else ""
    bat_tables = [t for t in tables if rows_of(t) and "AB" in [clean(c.text_content()) for c in rows_of(t)[0]]]
    pit_tables = [t for t in tables if rows_of(t) and "IP" in [clean(c.text_content()) for c in rows_of(t)[0]]]
    bat, pit = [], []
    hrs = []
    names = {}
    for t in bat_tables[:2] + pit_tables[:2]:
        for a in t.xpath(".//a[contains(@href,'player_')]"):
            m = re.search(r"player_(\d+)\.html", a.get("href", ""))
            if m:
                names.setdefault(int(m.group(1)), clean(a.text_content()))
    for t, tid in zip(bat_tables[:2], (away, home)):
        rows = rows_of(t)
        hm = header_map(rows[0])
        lines = {}
        for r in rows[1:]:
            pid = link_id(r[0])
            if pid is None:
                continue
            cell = clean(r[0].text_content())
            sub = bool(re.match(r"^[a-z]+-", cell))
            pos_txt = cell.split(clean(r[0].xpath(".//a")[0].text_content()), 1)[-1] if r[0].xpath(".//a") else ""
            poss = [p.strip() for p in pos_txt.split(",") if p.strip()]
            field = [p for p in poss if p not in ("PH", "PR")]
            g = lambda k: num(r[hm[k]].text_content()) if k in hm and hm[k] < len(r) else 0
            ab, h, bb = g("AB"), g("H"), g("BB")
            lines[pid] = dict(player_id=pid, team_id=tid, game_id=gid, position=POS_CODE.get(field[0] if field else (poss[0] if poss else ""), 0),
                              ab=ab, r=g("R"), h=h, rbi=g("RBI"), bb=bb, k=g("K"), g=1, gs=0 if sub else 1,
                              d=0, t=0, hr=0, sb=0, cs=0, sf=0, sh=0, hp=0, gdp=0, ibb=0)
        notes = t.xpath("following::table[not(contains(@class,'data'))][1]")
        if notes:
            hr_here = []
            for pid, st in _notes(notes[0], lines, hr_here).items():
                if pid in lines:
                    lines[pid].update(st)
            hrs += [dict(h, game_id=gid, team_id=tid) for h in hr_here]
        for l in lines.values():
            l["pa"] = l["ab"] + l["bb"] + l["hp"] + l["sf"] + l["sh"]
        bat += lines.values()
    dec = {}
    starters = {}
    for t, tid in zip(pit_tables[:2], (away, home)):
        rows = rows_of(t)
        hm = header_map(rows[0])
        first = True
        for r in rows[1:]:
            pid = link_id(r[0])
            if pid is None:
                continue
            cell = clean(r[0].text_content())
            g = lambda k: num(r[hm[k]].text_content()) if k in hm and hm[k] < len(r) else 0
            outs = ip_to_outs(r[hm["IP"]].text_content()) if "IP" in hm else 0
            w = int(bool(re.search(r"\sW \(", cell)))
            l_ = int(bool(re.search(r"\sL \(", cell)))
            s = int(bool(re.search(r"\sS \(", cell)))
            bs = int(bool(re.search(r"\sBS \(", cell)))
            hld = int(bool(re.search(r"\sH \(", cell)))
            if w:
                dec["winning_pitcher"] = pid
            if l_:
                dec["losing_pitcher"] = pid
            if s:
                dec["save_pitcher"] = pid
            if first:
                starters[tid] = pid
            pit.append(dict(player_id=pid, team_id=tid, game_id=gid, outs=outs, ip=outs // 3, ipf=outs % 3, ha=g("H"),
                            r=g("R"), er=g("ER"), bb=g("BB"), k=g("K"), hra=g("HR"), pi=g("PI"), g=1, gs=int(first),
                            w=w, l=l_, s=s, bs=bs, hld=hld, svo=int(s or bs), cg=0, sho=0, qs=0))
            first = False
    by_team = defaultdict(list)
    for p in pit:
        by_team[p["team_id"]].append(p)
    for tid, ps in by_team.items():
        if len(ps) == 1 and ps[0]["outs"] >= 24:
            ps[0]["cg"] = 1
            opp = line["home" if tid == away else "away"]["R"]
            ps[0]["sho"] = int(opp == 0)
        st = ps[0]
        st["qs"] = int(st["outs"] >= 18 and st["er"] <= 3)
    return dict(
        game=dict(game_id=gid, league_abbr=lg_abbr, home_team=home, away_team=away, date=d, played=1,
                  innings=max(len([x for x in line["away"]["innings"]]), 9),
                  runs0=line["away"]["R"], runs1=line["home"]["R"], hits0=line["away"]["H"], hits1=line["home"]["H"],
                  errors0=line["away"]["E"], errors1=line["home"]["E"], regular=int(regular),
                  starter0=starters.get(away, 0), starter1=starters.get(home, 0),
                  winning_pitcher=dec.get("winning_pitcher", 0), losing_pitcher=dec.get("losing_pitcher", 0),
                  save_pitcher=dec.get("save_pitcher", 0), recap_title=recap_title, recap_text=recap_body),
        score=[dict(game_id=gid, team=side_i, inning=i + 1, score=(int(x) if x.isdigit() else None))
               for side_i, side in ((0, "away"), (1, "home")) for i, x in enumerate(line[side]["innings"]) if x != ""],
        bat=bat, pit=pit, names=names, hrs=hrs,
    )


def _box_worker(args):
    path, name_to_team = args
    try:
        return parse_box(path, name_to_team)
    except Exception:
        return None


def _player_worker(path):
    try:
        return parse_player_page(path)
    except Exception:
        return None


# ----------------------------------------------------------------------------- dated event feeds
EVENT_NAMES = {}  # full names seen in transaction/news links, for players without a player page
def parse_event_pages(H: Path, pattern: str, folder: str = "leagues"):
    """Transactions / news / injuries pages: tables headed by a long date, one event per row."""
    events = []
    for f in sorted((H / folder).glob(pattern)):
        doc = load(f)
        if doc is None:
            continue
        for t in data_tables(doc):
            rows = rows_of(t)
            if not rows:
                continue
            d = parse_long_date(clean(rows[0][0].text_content())) if rows[0] else None
            if not d:
                continue
            for r in rows[1:]:
                if not r:
                    continue
                for a in r[0].xpath(".//a[contains(@href,'player_')]"):
                    m = re.search(r"player_(\d+)\.html", a.get("href", ""))
                    nm = clean(a.text_content())
                    if m and nm and " " in nm and not re.match(r"^[A-Z]\. ", nm):
                        EVENT_NAMES.setdefault(int(m.group(1)), nm)
                cell = r[0]
                text = clean(" ".join(c.text_content() for c in r))
                events.append(dict(date=d, text=text, team_ids=",".join(map(str, all_ids(cell, "team"))),
                                   player_ids=",".join(map(str, all_ids(cell, "player"))), source=f.name))
    return events


def classify(text: str) -> str:
    t = text.lower()
    rules = [
        ("trade", ("traded", "in a trade", "acquired")),
        ("minor_signing", ("minor league contract",)),
        ("renewal", ("automatic renewal",)),
        ("extension", ("contract extension",)),
        ("signing", ("signed free agent", "signed")),
        ("option", ("option year", "buyout", "exercised", "declined the")),
        ("waiver_claim", ("off waivers",)),
        ("activated", ("activated",)),
        ("injury", ("injured list", "disabled list", "was injured", "injury")),
        ("release", ("released",)),
        ("dfa", ("designated for assignment",)),
        ("trading_block", ("trading block",)),
        ("award", ("honored", "award", "player of the week", "player of the month")),
        ("retirement", ("retire",)),
        ("roster", ("promoted", "recalled", "called up", "optioned", "active roster", "sent", "assigned", "demoted")),
        ("draft", ("draft",)),
    ]
    t = re.sub(r"\bassigned\b", "sent", t)  # "assigned" contains "signed"
    for kind, keys in rules:
        if any(k in t for k in keys):
            return kind
    return "other"


def injury_days(text: str) -> Optional[int]:
    t = text.lower()
    m = re.search(r"(?:last|another)\s+(?:about\s+)?(\d+|one|two|three|four|five|six)(?:-(\d+))?\s+(day|week|month)", t)
    if not m:
        return None
    words = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6}
    n = int(m.group(2) or 0) or (int(m.group(1)) if m.group(1).isdigit() else words[m.group(1)])
    return n * {"day": 1, "week": 7, "month": 30}[m.group(3)]


# ----------------------------------------------------------------------------- main entry
def import_html_reports(H: Path, db_path: Path, force=False, log=print) -> bool:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    stamp = report_stamp(H) + f"|v{IMPORT_VERSION}"
    if db_path.exists() and not force:
        try:
            con = sqlite3.connect(db_path)
            old = con.execute("select value from _meta where key='fingerprint'").fetchone()
            con.close()
            if old and old[0] == stamp:
                log("  Reports unchanged since last import, reusing database.")
                return False
        except sqlite3.Error:
            pass
    t0 = datetime.now()
    log(f"  Reading OOTP HTML reports from {H} ...")
    leagues, subs, divs, teams, records, report_date = parse_leagues(H)
    team_level = {}
    parent = parse_affiliates(H, team_level)
    teams_df = pd.DataFrame(teams)
    if not len(teams_df):
        raise SystemExit("Couldn't read any standings pages from the reports.")
    lg_abbr = {l["league_id"]: l["abbr"] for l in leagues}
    main_lid = teams_df.league_id.value_counts().idxmax() if len(teams_df) else None
    mlb_like = [l["league_id"] for l in leagues if l["name"].lower() == "major league baseball"] or \
               [l["league_id"] for l in leagues if l["abbr"] == "MLB"]
    if mlb_like:
        main_lid = mlb_like[0]
    teams_df["level"] = teams_df.apply(lambda r: 1 if r.league_id == main_lid else team_level.get(r.team_id, 5), axis=1)
    teams_df["parent_team_id"] = teams_df.team_id.map(parent).fillna(0).astype(int)

    players = parse_rosters(H)
    log(f"    {len(teams_df)} teams in {len(leagues)} leagues, {len(players)} rostered players")
    fa, upcoming, abbrs = parse_fa_reports(H, main_lid)

    # box scores
    name_to_team = {(lg_abbr[r.league_id], r.full_name): int(r.team_id) for r in teams_df.itertuples()}
    box_files = sorted(str(p) for p in (H / "box_scores").glob("game_box_*.html"))
    ppaths = sorted(str(p) for p in (H / "players").glob("player_*.html"))
    with Pool(max(2, (os.cpu_count() or 4) - 1)) as pool:
        boxes = [b for b in pool.imap_unordered(_box_worker, [(p, name_to_team) for p in box_files], chunksize=32) if b]
        log(f"    {len(boxes)} box scores")
        pages = [p for p in pool.imap_unordered(_player_worker, ppaths, chunksize=64) if p]
        log(f"    {len(pages)} player pages")

    games = pd.DataFrame([b["game"] for b in boxes])
    if len(games):
        abbr_to_lid = {v: k for k, v in lg_abbr.items()}
        games["league_id"] = games.league_abbr.map(abbr_to_lid)
        games["dt_"] = pd.to_datetime(games.date)
        # game types: regular season shows team records in the line score; before that is spring training, after is postseason
        games["game_type"] = 0
        for lid, g in games.groupby("league_id"):
            reg = g[g.regular == 1]
            if len(reg):
                for season, gs in g.groupby(g.dt_.dt.year):
                    rs = reg[reg.dt_.dt.year == season]
                    if not len(rs):
                        continue
                    first, last = rs.dt_.min(), rs.dt_.max()
                    idx = gs.index
                    games.loc[idx[(gs.regular == 0) & (gs.dt_ < first)], "game_type"] = 2
                    games.loc[idx[(gs.regular == 0) & (gs.dt_ > last)], "game_type"] = 3
        games = games.drop(columns=["dt_", "regular", "league_abbr"])
    game_lid = dict(zip(games.game_id, games.league_id)) if len(games) else {}
    game_year = dict(zip(games.game_id, pd.to_datetime(games.date).dt.year)) if len(games) else {}
    bat = pd.DataFrame([r for b in boxes for r in b["bat"]])
    pit = pd.DataFrame([r for b in boxes for r in b["pit"]])
    for df in (bat, pit):
        if len(df):
            df["league_id"] = df.game_id.map(game_lid)
            df["year"] = df.game_id.map(game_year)
            df["level_id"] = 1
            df["split_id"] = 1
    scores = pd.DataFrame([r for b in boxes for r in b["score"]])
    box_hr = pd.DataFrame([r for b in boxes for r in b.get("hrs", [])],
                          columns=["game_id", "team_id", "player_id", "inning", "runners_on", "outs", "pitcher"])

    # player pages -> players + career stats + status
    team_lid = dict(zip(teams_df.team_id, teams_df.league_id))
    careers = []
    status_rows = []
    for p in pages:
        abbrs.update(p.get("abbrs", {}))
        pid = p["player_id"]
        base = players.get(pid, {})
        info = p.get("info", {})
        rec = dict(base)
        rec.update(player_id=pid, first_name=p.get("first_name") or base.get("first_name", ""),
                   last_name=p.get("last_name") or base.get("last_name", ""), nick_name=p.get("nick_name", ""),
                   uniform_number=p.get("uniform_number"), oa=p.get("oa"), pot=p.get("pot"))
        for k in ("age", "bats", "throws"):
            if not rec.get(k) and p.get(k):
                rec[k] = p[k]
        if not rec.get("pos"):
            rec["pos"] = p.get("pos", "")
        if not rec.get("team_id"):
            rec["team_id"] = p.get("team_id") or 0
        if pid in fa:
            rec["team_id"] = 0
            rec["free_agent"] = 1
        rec["salary"] = money(info.get("Salary", "")) or base.get("salary", 0)
        rec["contract_type"] = info.get("Contract", "")
        rec["signed_through"] = int(num(info.get("Signed Through", ""), 0)) or None
        rec["arbitration"] = info.get("Arbitration Eligibility", "")
        rec["drafted"] = info.get("Drafted", "")
        rec["born"] = info.get("Born in", "")
        sv = re.match(r"(\d+) Years?", info.get("Major Service", ""))
        status_rows.append(dict(player_id=pid, team_id=rec.get("team_id"), mlb_service_years=int(sv.group(1)) if sv else 0,
                                is_active=int(bool(base)), is_on_dl=0, is_on_dl60=0))
        players[pid] = rec
        for c in p["careers"]:
            c["league_id"] = team_lid.get(c["team_id"], 0)
            c["level_id"] = LEVELS.get(c["level"].upper(), 1 if c["league_id"] == main_lid else 5) if c["level"] else 1
            careers.append(c)
    for pid, f in list(fa.items()) + list(upcoming.items()):
        if pid not in players:
            first, _, last = f["name"].partition(" ")
            players[pid] = dict(player_id=pid, first_name=first, last_name=last, pos=f["pos"], age=f["age"],
                                team_id=0 if pid in fa else f["team_id"], free_agent=int(pid in fa))
    EVENT_NAMES.clear()
    tx = parse_event_pages(H, f"league_{main_lid}_transactions_*_*.html")
    # the full wire: every move at every level (options, recalls, minor-league signings, rehab assignments ...)
    alltx = parse_event_pages(H, f"league_{main_lid}_all_transactions_*_*.html")
    # options, recalls and call-ups only show up on each club's own page (no "Team:" prefix there; add it so the
    # same move from the league page and the team page collapses into one)
    for t in teams:
        if t.get("league_id") != main_lid:
            continue
        full = f"{t.get('name') or ''} {t.get('nickname') or ''}".strip()
        for e in parse_event_pages(H, f"team_{t['team_id']}_all_transactions_*_*.html", folder="teams"):
            if classify(e["text"]) in ("trade", "waiver_claim"):
                continue  # the league page has these, worded from both sides; the club page words them its own way
            if not e["text"].startswith(full + ":"):
                e["text"] = f"{full}: {e['text']}"
            ids = [x for x in e["team_ids"].split(",") if x]
            if str(t["team_id"]) not in ids:
                e["team_ids"] = ",".join([str(t["team_id"])] + ids)
            alltx.append(e)
    news = parse_event_pages(H, f"league_{main_lid}_news*.html")
    inj = parse_event_pages(H, f"league_{main_lid}_injuries.html")
    # players seen only in box scores: name them from transaction links (full name) or the box score ("G. Whitlock")
    box_names = {}
    for b in boxes:
        box_names.update(b.get("names") or {})
    for df in (bat, pit):
        for pid, tid in (zip(df.player_id, df.team_id) if len(df) else []):
            pid = int(pid)
            if pid in players:
                continue
            nm = EVENT_NAMES.get(pid) or box_names.get(pid) or ""
            first, _, last = nm.partition(" ")
            players[pid] = dict(player_id=pid, first_name=first if last else "", last_name=last or first or f"Player {pid}",
                                team_id=int(tid), pos="")

    pl = pd.DataFrame(list(players.values()))
    pl["position"] = pl.pos.map(lambda p: POS_CODE.get(str(p).upper(), 0))
    pl["role"] = pl.pos.map(lambda p: ROLE_CODE.get(str(p).upper(), 0))
    pl["retired"] = 0
    pl["league_id"] = pl.team_id.map(team_lid).fillna(0)
    pl["organization_id"] = pl.team_id.map(lambda t: parent.get(t, t))

    car = pd.DataFrame(careers)
    cbat = car[car.kind == "bat"].drop(columns=["kind", "level"]) if len(car) else pd.DataFrame()
    cpit = car[car.kind == "pit"].drop(columns=["kind", "level"]) if len(car) else pd.DataFrame()
    for df in (cbat, cpit):
        if len(df):
            df["split_id"] = 1
            df["stint"] = df.groupby(["player_id", "year"]).cumcount() + 1
    if len(cbat):
        cbat["pa"] = cbat[[c for c in ("ab", "bb", "hp", "sf", "sh") if c in cbat]].sum(axis=1)

    # contracts from team salary reports
    contracts = []
    for f in (H / "teams").glob("team_*_player_salary_report.html"):
        tid = int(re.search(r"team_(\d+)_", f.name).group(1))
        doc = load(f)
        if doc is None:
            continue
        for t in data_tables(doc):
            rows = rows_of(t)
            if not rows:
                continue
            hdr = [clean(c.text_content()) for c in rows[0]]
            years = [(i, int(h)) for i, h in enumerate(hdr) if re.fullmatch(r"\d{4}", h)]
            if not years:
                continue
            for r in rows[1:]:
                pid = link_id(r[1]) if len(r) > 1 else None
                if pid is None:
                    continue
                sal = [clean(r[i].text_content()) for i, _ in years if i < len(r)]
                sal = [s for s in sal if s]
                if not sal:
                    continue
                row = dict(player_id=pid, team_id=tid, league_id=main_lid, is_major=1, no_trade=0,
                           season_year=years[0][1], years=len(sal), current_year=0,
                           last_year_team_option=int("(o)" in sal[-1].lower()), last_year_player_option=int("(p)" in sal[-1].lower()),
                           last_year_vesting_option=0)
                for i, s in enumerate(sal):
                    row[f"salary{i}"] = money(s)
                contracts.append(row)

    # transactions, news, injuries
    for e in tx + news:
        e["kind"] = classify(e["text"])
    txdf = pd.DataFrame(tx).drop_duplicates(subset=["date", "text"]) if tx else pd.DataFrame()
    for e in alltx:
        e["kind"] = classify(e["text"])
    wire = pd.DataFrame(tx + alltx) if tx or alltx else pd.DataFrame()
    if len(wire):
        # one move can be on the league page and on both clubs' pages: compare without the "Team Name: " prefix
        fulls = {f"{t.get('name') or ''} {t.get('nickname') or ''}".strip() for t in teams}
        wire["_k"] = wire.text.map(lambda x: x.split(": ", 1)[1] if ": " in x[:60] and x.split(": ", 1)[0] in fulls else x)
        wire = wire.drop_duplicates(subset=["date", "_k"]).drop(columns="_k")
    newsdf = pd.DataFrame(news).drop_duplicates(subset=["date", "text"]) if news else pd.DataFrame()
    trades = txdf[txdf.kind == "trade"].copy() if len(txdf) else pd.DataFrame()
    if len(trades):
        trades["summary"] = trades.text
        tids = trades.team_ids.str.split(",")
        trades["team_id_0"] = tids.map(lambda x: int(x[0]) if x and x[0] else 0)
        trades["team_id_1"] = tids.map(lambda x: int(x[1]) if len(x) > 1 and x[1] else 0)
        trades = trades[["date", "summary", "team_id_0", "team_id_1", "player_ids"]]

    # current injuries: newest report per player, still within its expected length
    today = datetime.fromisoformat(report_date).date() if report_date else date.today()
    name_index = {}
    for r in pl.itertuples():
        name_index[(f"{r.first_name} {r.last_name}".strip().lower(), int(r.team_id or 0))] = r.player_id
    injuries = {}
    for e in sorted(inj, key=lambda e: e["date"]):
        days = injury_days(e["text"])
        tid = int(e["team_ids"].split(",")[0]) if e["team_ids"] else 0
        m = re.search(r":\s*(?:[A-Z0-9]{1,2}\s)?([A-Z][\w.'\- ]+?) (?:was injured|has suffered|is out|left the game|will miss)", e["text"])
        if not m or days is None:
            continue
        pname = m.group(1).strip().lower()
        pid = name_index.get((pname, tid))
        if pid is None:
            cand = [v for (n, t), v in name_index.items() if n == pname and parent.get(t, t) == tid]
            pid = cand[0] if cand else None
        if pid is None:
            continue
        until = datetime.fromisoformat(e["date"]).date() + timedelta(days=days)
        injuries[pid] = dict(until=until, text=e["text"])
    pl["injury_left"] = pl.player_id.map(lambda p: max(0, (injuries[p]["until"] - today).days) if p in injuries else 0)
    pl["injury_is_injured"] = (pl.injury_left > 0).astype(int)
    pl["injury_text"] = pl.player_id.map(lambda p: injuries[p]["text"] if p in injuries and injuries[p]["until"] > today else "")

    teams_df["abbr"] = teams_df.team_id.map(abbrs)
    teams_df = teams_df.drop(columns=["full_name"])
    season = None
    if len(games):
        reg = games[(games.game_type == 0) & (games.league_id == main_lid)]
        if len(reg):
            season = int(pd.to_datetime(reg.date).dt.year.max())
    lg = pd.DataFrame(leagues)
    lg["season_year"] = season or (today.year)

    from .html_extra import extra_tables
    full_to_tid = {r.full_name: int(r.team_id) for r in teams_df.itertuples()} if "full_name" in teams_df else {}
    if not full_to_tid:
        full_to_tid = {k[1]: v for k, v in name_to_team.items() if isinstance(k, tuple)}
    extras = extra_tables(H, main_lid, full_to_tid)

    tmp = db_path.with_suffix(".tmp")
    tmp.unlink(missing_ok=True)
    con = sqlite3.connect(tmp)
    tables = dict(leagues=lg, sub_leagues=pd.DataFrame(subs), divisions=pd.DataFrame(divs), teams=teams_df,
                  team_record=pd.DataFrame(records), players=pl, games=games, games_score=scores, box_hr=box_hr,
                  players_game_batting=bat, players_game_pitching_stats=pit, players_career_batting_stats=cbat,
                  players_career_pitching_stats=cpit, players_contract=pd.DataFrame(contracts),
                  players_roster_status=pd.DataFrame(status_rows), trade_history=trades, transactions=txdf, transactions_all=wire,
                  ootp_news=newsdf, free_agents=pd.DataFrame(list(fa.values())),
                  upcoming_free_agents=pd.DataFrame(list(upcoming.values())),
                  player_history=pd.DataFrame([h for p in pages for h in p.get("history", [])]), **extras)
    for name, df in tables.items():
        if df is not None and len(df):
            df.to_sql(name, con, index=False)
            cols = set(df.columns)
            for c in ("player_id", "team_id", "game_id", "year", "league_id", "date"):
                if c in cols:
                    con.execute(f'create index "ix_{name}_{c}" on "{name}"("{c}")')
    con.execute("create table _meta(key text primary key, value text)")
    con.execute("insert into _meta values('fingerprint', ?)", (stamp,))
    con.execute("insert into _meta values('source', ?)", (str(H),))
    con.execute("insert into _meta values('source_kind', 'html')")
    con.commit()
    con.close()
    tmp.replace(db_path)
    log(f"  Imported in {(datetime.now() - t0).seconds}s: {len(games)} games, {len(pl)} players, "
        f"{len(txdf)} transactions, {len(newsdf)} news items, report date {report_date}")
    return True
