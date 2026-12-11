"""Extra OOTP reports: the draft log, the preseason prediction report and the positional strength overview.

Each parser returns a DataFrame (possibly empty) that the importer writes as its own table:
  draft_picks            year, round, round_label, pick, overall, team_id, player_id, name, pos, age, source, school, hometown
  preseason_pred         year, date, team_id, w, l, pct, gb, rs, avg, hr, sb, ra, era, k, bb, division
  preseason_leaders      year, kind (bat/pit), player_id, name, team_abbr, plus the projected stat line
  positional_strength    team_id, position, top_player_id, top_player, team_rank, top_prospect_id, top_prospect,
                         org_rank, overall_rank
"""
from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

import pandas as pd

from .html_import import all_ids, clean, data_tables, link_id, load, num, rows_of

ORD = re.compile(r"(\d+)(?:st|nd|rd|th)")
DATE = re.compile(r"(\d{2})/(\d{2})/(\d{4})")


def _rank(s):
    m = ORD.search(s or "")
    return int(m.group(1)) if m else None


def _title_before(t):
    prev = t.xpath("preceding::*[contains(@class,'title') or self::th or self::h1 or self::h2][1]")
    return clean(prev[0].text_content()) if prev else ""


def _page_date(doc):
    m = DATE.search(clean(doc.text_content())[:2000])
    if not m:
        return None
    try:
        return datetime(int(m.group(3)), int(m.group(1)), int(m.group(2))).date()
    except ValueError:
        return None


DRAFT_RX = re.compile(r"Round (\d+)( \(Suppl\.\))?, Pick (\d+) - (.+?): (\w+) (.+?), age (\d+)\s+out of (high school|college)?\s*(?:\((.*?)\))?\s*$")


def draft_picks(H: Path, lid) -> pd.DataFrame:
    rows = []
    for f in sorted((H / "leagues").glob(f"league_{lid}_draft_log_*.html")):
        doc = load(f)
        if doc is None:
            continue
        head = clean(doc.text_content())[:300]
        ym = re.search(r"(\d{4}) Draft Log", head)
        year = int(ym.group(1)) if ym else None
        overall = 0
        for t in data_tables(doc):
            for r in rows_of(t)[1:]:
                if not r:
                    continue
                txt = clean(r[0].text_content())
                m = DRAFT_RX.match(txt)
                if not m:
                    continue
                overall += 1
                school, _, home = (m.group(9) or "").partition(";")
                rows.append(dict(year=year, round=int(m.group(1)), supplemental=int(bool(m.group(2))),
                                 round_label=f"Round {m.group(1)}" + (" (supplemental)" if m.group(2) else ""),
                                 pick=int(m.group(3)), overall=overall, team_id=link_id(r[0], "team") or 0,
                                 player_id=link_id(r[0], "player") or 0, name=m.group(6).strip(), pos=m.group(5),
                                 age=int(m.group(7)), source=m.group(8) or "", school=school.strip(), hometown=home.strip()))
    df = pd.DataFrame(rows)
    if len(df):  # the log spans several pages: number picks across all of them (comp picks follow their round)
        df = df.sort_values(["round", "supplemental", "pick"]).reset_index(drop=True)
        df["overall"] = range(1, len(df) + 1)
    return df


def preseason(H: Path, lid):
    f = H / "leagues" / f"league_{lid}_preseason_prediction_report.html"
    doc = load(f) if f.exists() else None
    if doc is None:
        return pd.DataFrame(), pd.DataFrame()
    d = _page_date(doc)
    year = d.year if d else None
    teams, leaders = [], []
    for t in data_tables(doc):
        rows = rows_of(t)
        if not rows:
            continue
        hdr = [clean(c.text_content()) for c in rows[0]]
        if hdr[:3] == ["Team", "W", "L"]:
            div = re.sub(r"\s+", " ", _title_before(t).replace("PREDICTED STANDINGS", "").replace("DIVISION", "")).strip()
            for r in rows[1:]:
                tid = link_id(r[0], "team")
                if not tid:
                    continue
                v = {h: clean(c.text_content()) for h, c in zip(hdr, r)}
                teams.append(dict(year=year, date=str(d) if d else "", team_id=tid, w=int(num(v["W"])), l=int(num(v["L"])),
                                  pct=num(v["PCT"]), gb=num(v.get("GB", "0")) if v.get("GB") not in ("-", "") else 0.0,
                                  rs=int(num(v["Runs"])), avg=num(v["AVG"]), hr=int(num(v["HR"])), sb=int(num(v["SB"])),
                                  ra=int(num(v["Runs against"])), era=num(v["ERA"]), k=int(num(v["K"])), bb=int(num(v["BB"])),
                                  division=div.title()))
        elif hdr[:2] == ["Player", "Team"]:
            kind = "pit" if "ERA" in hdr else "bat"
            for r in rows[1:]:
                v = {h: clean(c.text_content()) for h, c in zip(hdr, r)}
                nm, _, pos = v["Player"].partition(", ")
                row = dict(year=year, kind=kind, player_id=link_id(r[0], "player") or 0, name=nm, pos=pos, team_abbr=v["Team"])
                for h in hdr[2:]:
                    row[h.lower().replace("/", "")] = num(v[h]) if h != "IP" else v[h]
                leaders.append(row)
    return pd.DataFrame(teams), pd.DataFrame(leaders)


def positional_strength(H: Path, lid, name_to_team: dict) -> pd.DataFrame:
    f = H / "leagues" / f"league_{lid}_positional_strength_overview_teams.html"
    doc = load(f) if f.exists() else None
    if doc is None:
        return pd.DataFrame()
    upper = {str(k).upper(): v for k, v in name_to_team.items()}
    rows = []
    for t in data_tables(doc):
        rs = rows_of(t)
        if not rs or clean(rs[0][0].text_content()) != "Position":
            continue
        title = DATE.sub("", _title_before(t)).strip().upper()
        tid = upper.get(title)
        if tid is None:
            continue
        for r in rs[1:]:
            if len(r) < 6:
                continue
            rows.append(dict(team_id=tid, position=clean(r[0].text_content()),
                             top_player_id=link_id(r[1], "player") or 0, top_player=clean(r[1].text_content()),
                             team_rank=_rank(clean(r[2].text_content())),
                             top_prospect_id=link_id(r[3], "player") or 0, top_prospect=clean(r[3].text_content()),
                             org_rank=_rank(clean(r[4].text_content())), overall_rank=_rank(clean(r[5].text_content()))))
    return pd.DataFrame(rows)


def extra_tables(H: Path, lid, name_to_team: dict) -> dict:
    out = {}
    for name, fn in (("draft_picks", lambda: draft_picks(H, lid)),
                     ("positional_strength", lambda: positional_strength(H, lid, name_to_team))):
        try:
            out[name] = fn()
        except Exception as e:  # a bonus report should never break an import
            print(f"  (skipped {name}: {type(e).__name__}: {e})")
    try:
        out["preseason_pred"], out["preseason_leaders"] = preseason(H, lid)
    except Exception as e:
        print(f"  (skipped preseason predictions: {type(e).__name__}: {e})")
    return out
