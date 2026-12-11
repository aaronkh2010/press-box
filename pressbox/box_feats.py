"""Find notable feats straight from a game's box score.

OOTP's news feed only announces some of these (and sometimes misses a cycle or a combined no-hitter entirely), so
recaps and feat stories are built from the box score itself:

  batting   cycle, 3- and 4-homer games, 5+ hits, 6+ RBI, 4+ extra-base hits, 2+ triples, 5+ runs, 3+ steals,
            multi-homer games, 4+ walks, golden sombreros (4+ strikeouts, no hits)
  pitching  perfect games, no-hitters (solo and combined), one-hit complete games, Maddux games (a shutout in under
            100 pitches), complete-game shutouts, 12+/15+ strikeouts, position players pitching
  team      20+ runs, 6+ homers, 25+ hits
  game      big innings, comebacks, routs, marathons and other odd line scores, with history (see game_oddities)

Each feat: kind, pri (how big a deal), pid, name, team_id, opp_id, text (a short phrase for recaps), detail.
"""
from __future__ import annotations

PITCH_POS = {"P", "SP", "RP", "CL", "MR"}


def _i(v):
    try:
        return int(v or 0)
    except (TypeError, ValueError):
        return 0


def detect(L, g, bb, pb):
    home, away = int(g.home_team), int(g.away_team)
    other = {home: away, away: home}
    err = {home: _i(g.get("home_err")), away: _i(g.get("away_err"))}
    out = []

    def add(kind, pri, row, text, **detail):
        tid = _i(row["team_id"]) if row is not None else None
        out.append(dict(kind=kind, pri=pri, pid=_i(row["player_id"]) or None if row is not None else None,
                        name=row["name"] if row is not None else None, team_id=tid, opp_id=other.get(tid), text=text, detail=detail))

    if len(bb):
        for _, r in bb.iterrows():
            n = r["name"]
            if str(n).startswith("#"):
                continue
            h, d, t, hr = _i(r.h), _i(r.get("d")), _i(r.get("t")), _i(r.hr)
            ab, rbi, runs, sb = _i(r.ab), _i(r.rbi), _i(r.r), _i(r.get("sb"))
            k, walks = _i(r.get("k")), _i(r.bb)
            single = h - d - t - hr
            line = dict(h=h, ab=ab, d=d, t=t, hr=hr, rbi=rbi, r=runs, sb=sb, bb=walks, k=k)
            if single >= 1 and d >= 1 and t >= 1 and hr >= 1:
                add("cycle", 9.5, r, f"{n} hit for the cycle", **line)
            if hr >= 4:
                add("four_hr", 10, r, f"{n} homered four times", **line)
            elif hr == 3:
                add("three_hr", 8, r, f"{n} hit three home runs", **line)
            elif hr == 2:
                add("multi_hr", 3, r, f"{n} homered twice", **line)
            if h >= 6:
                add("six_hit", 8.5, r, f"{n} collected six hits", **line)
            elif h == 5:
                add("five_hit", 6, r, f"{n} had five hits", **line)
            if rbi >= 8:
                add("big_rbi", 8, r, f"{n} drove in {rbi} runs", **line)
            elif rbi >= 6:
                add("big_rbi", 6, r, f"{n} drove in {rbi}", **line)
            if d + t + hr >= 4:
                add("xbh", 6, r, f"{n} had {d + t + hr} extra-base hits", **line)
            if t >= 2:
                add("triples", 5, r, f"{n} tripled twice", **line)
            if runs >= 5:
                add("runs", 5, r, f"{n} scored {runs} times", **line)
            if sb >= 3:
                add("steals", 4 + (sb >= 4), r, f"{n} stole {sb} bases", **line)
            if walks >= 4:
                add("walks", 2.5, r, f"{n} walked {walks} times", **line)
            if k >= 4 and h == 0:
                add("sombrero", 1.5, r, f"{n} struck out {k} times" + (" (a golden sombrero)" if k == 4 else ""), **line)

    if len(pb):
        pos = {}
        pl = L.players
        if "pos" in pl.columns:
            pos = dict(zip(pl.player_id.astype(int), pl.pos.astype(str)))
        for tid in (home, away):
            mine = pb[pb.team_id == tid]
            if not len(mine):
                continue
            opp_b = bb[bb.team_id == other[tid]] if len(bb) else bb
            outs = sum(_i(x) for x in mine.outs)
            opp_h = sum(_i(x) for x in opp_b.h) if len(opp_b) else _i(g.get("away_hits" if tid == home else "home_hits"))
            opp_bb = sum(_i(x) for x in opp_b.bb) if len(opp_b) else 0
            opp_hp = sum(_i(x) for x in opp_b.get("hp", [])) if len(opp_b) and "hp" in opp_b.columns else 0
            solo = len(mine) == 1
            lead = mine.iloc[0]
            if outs >= 27 and opp_h == 0:
                if opp_bb + opp_hp == 0 and err[tid] == 0 and solo:
                    add("perfect", 11, lead, f"{lead['name']} threw a perfect game", k=_i(lead.k), pi=_i(lead.get("pi")))
                elif solo:
                    add("no_hitter", 10, lead, f"{lead['name']} threw a no-hitter", k=_i(lead.k), bb=_i(lead.bb), pi=_i(lead.get("pi")))
                else:
                    names = [r["name"] for _, r in mine.iterrows()]
                    add("combined_no_hitter", 9, lead, f"{', '.join(names[:-1])} and {names[-1]} combined on a no-hitter",
                        pitchers=names, k=sum(_i(x) for x in mine.k))
            for _, r in mine.iterrows():
                o, ha, runs, k, pi = _i(r.outs), _i(r.ha), _i(r.r), _i(r.k), _i(r.get("pi"))
                cg = o >= 27 and _i(r.get("gs"))
                line = dict(outs=o, ha=ha, r=runs, er=_i(r.er), bb=_i(r.bb), k=k, pi=pi)
                if cg and ha == 1:
                    add("one_hitter", 6, r, f"{r['name']} threw a one-hitter", **line)
                if cg and runs == 0 and 0 < pi < 100:
                    add("maddux", 6.5, r, f"{r['name']} threw a shutout on {pi} pitches", **line)
                elif cg and runs == 0 and ha > 0:
                    add("cg_shutout", 4, r, f"{r['name']} threw a complete-game shutout", **line)
                if k >= 18:
                    add("strikeouts", 9, r, f"{r['name']} struck out {k}", **line)
                elif k >= 15:
                    add("strikeouts", 7, r, f"{r['name']} struck out {k}", **line)
                elif k >= 12:
                    add("strikeouts", 4, r, f"{r['name']} struck out {k}", **line)
                elif k >= 10:
                    add("strikeouts", 2.5, r, f"{r['name']} struck out {k}", **line)
                p = pos.get(_i(r.player_id))
                if p and p not in PITCH_POS and o > 0:
                    add("position_pitcher", 2, r, f"{p} {r['name']} took the mound", **line)

    if len(bb):
        for tid in (home, away):
            mine = bb[bb.team_id == tid]
            runs = _i(g.home_runs if tid == home else g.away_runs)
            hrs = sum(_i(x) for x in mine.hr)
            hits = sum(_i(x) for x in mine.h)
            team = (L.team(tid) or {}).get("full", "")
            t = dict(team_id=tid, player_id=0, name=None)
            if runs >= 20:
                add("team_runs", 6, t, f"the {team} scored {runs} runs", runs=runs)
            if hrs >= 6:
                add("team_hr", 5, t, f"the {team} hit {hrs} home runs", hr=hrs)
            if hits >= 25:
                add("team_hits", 5, t, f"the {team} pounded out {hits} hits", hits=hits)
    try:
        from . import game_oddities
        out += game_oddities.detect(L, g)
    except Exception:
        pass
    out.sort(key=lambda x: -x["pri"])
    return out
