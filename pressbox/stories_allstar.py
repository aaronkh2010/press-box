"""All-Star coverage from OOTP's own news: the weekly fan-vote updates, the elected starters, the rosters and the
prospects (Futures) game rosters. These come from the save files' news feed (table dat_news), which has the full text.
The game itself is covered by the regular recap."""
from __future__ import annotations

import re
from collections import Counter
from typing import List

import pandas as pd

from .compat import fmt

TAG = re.compile(r"<([^:<>]+):(player|team)#(\d+)>")
POS_HEAD = re.compile(r"<([A-Z][A-Z ]+):value_bold#\d+>")
VOTE = re.compile(r"^\s*(\d+)\.\s*<([^:<>]+):player#(\d+)>,\s*<([^:<>]+):team#(\d+)>:\s*([\d,]+)")
ROSTER = re.compile(r"^\s*([A-Z0-9]{1,3})\s+<([^:<>]+):player#(\d+)>\s+\(([^)]*)\)(\*?)\s*-\s*(.+?)\s*$")  # * = voted in
POS_NAME = {"CATCHER": "C", "FIRST BASE": "1B", "SECOND BASE": "2B", "THIRD BASE": "3B", "SHORTSTOP": "SS",
            "LEFT FIELD": "LF", "CENTER FIELD": "CF", "RIGHT FIELD": "RF", "DESIGNATED HITTER": "DH",
            "STARTING PITCHER": "SP", "RELIEF PITCHER": "RP", "RELIEVER": "RP", "CLOSER": "RP"}


LEVELS = {"AAA": "Triple-A", "AA": "Double-A", "A+": "High-A", "HA": "High-A", "A": "Single-A", "A-": "Short-season A",
          "R": "rookie ball", "BC": "rookie ball"}


def _level(club: str) -> str:
    """'CHC-AA/MEX' -> 'Double-A'."""
    m = re.match(r"[A-Z]+-([A-Z+\-]+)", club or "")
    return LEVELS.get(m.group(1), m.group(1)) if m else ""


def _league_of(subject: str) -> str:
    s = subject or ""
    if re.search(r"\bAmerican League\b|\bAL\b", s):
        return "American League"
    if re.search(r"\bNational League\b|\bNL\b", s):
        return "National League"
    return ""


class AllStarStories:
    def _dat_news(self):
        L = self.L
        if not L.has("dat_news", "subject", "body"):
            return None
        n = L.q("select * from dat_news where date like ?", (f"{L.season}-%",))
        n = n[n.subject.str.contains("All-Star|Prospects Game|Futures Game", regex=True, na=False)]
        return n.sort_values(["date", "message_id"]) if len(n) else None

    def _mlb_share(self, pids) -> float:
        L = self.L
        """Share of these players on the league's own (big-league) clubs, not their affiliates."""
        ids = set(L.team_ids)
        return sum(int((L.player(p) or {}).get("team_id") or 0) in ids for p in pids) / max(1, len(pids))

    @staticmethod
    def _votes(body: str) -> list:
        out, pos = [], None
        for line in body.splitlines():
            h = POS_HEAD.search(line)
            if h and not VOTE.match(line):
                pos = POS_NAME.get(h.group(1).strip(), h.group(1).strip().title())
                continue
            m = VOTE.match(line)
            if m and pos:
                out.append(dict(pos=pos, rank=int(m.group(1)), player=m.group(2), pid=int(m.group(3)),
                                team=m.group(4), team_id=int(m.group(5)), votes=int(m.group(6).replace(",", ""))))
        return out

    @staticmethod
    def _roster(body: str) -> dict:
        """{side: [{pos, player, pid, club, line}]} from a rosters-announced item."""
        out, side = {}, None
        for line in body.splitlines():
            t = line.strip()
            m = ROSTER.match(t)
            if m:
                if side is None:
                    side = "All-Stars"
                out.setdefault(side, []).append(dict(pos=m.group(1), player=m.group(2), pid=int(m.group(3)),
                                                     club=m.group(4), starter=bool(m.group(5)),
                                                     line=TAG.sub(lambda x: x.group(1), m.group(6))))
            elif t.endswith(":") and len(t) < 140 and "<" not in t:
                head = t[:-1]
                lg = re.search(r"\b(American|National|AL|NL)\b", head)
                side = ({"American": "American League", "AL": "American League", "National": "National League",
                         "NL": "National League"}[lg.group(1)] if lg
                        else re.sub(r"^(And\s+)?(Representing|The|Here are the \w+ stars on the|Leading the way for the)\s+|\s+(roster|will be)$",
                                    "", head).strip() or head)
        return out

    def allstar_coverage(self) -> List:
        L = self.L
        n = self._dat_news()
        if n is None:
            return []
        my = self.my
        team_name = lambda tid: (L.team(tid) or {}).get("full", "")
        writer = self.staff.national.get("columnist") or self.staff.national["insider"]
        out = []

        # weekly ballot updates and the final vote (both leagues on a date go in one piece)
        votes = n[n.subject.str.contains("Fan Voting", na=False)]
        for d, grp in votes.groupby("date"):
            final = grp.subject.str.contains("Final", na=False).any()
            leagues = []
            for _, m in grp.iterrows():
                v = [x for x in self._votes(m.body) if x["team_id"] in set(L.team_ids)]
                if not v:
                    continue
                lg = _league_of(m.subject) or "All-Star"
                leaders = []
                for pos in dict.fromkeys(x["pos"] for x in v):
                    row = sorted([x for x in v if x["pos"] == pos], key=lambda x: x["rank"])
                    top = row[0]
                    leaders.append(dict(pos=pos, player=top["player"], pid=top["pid"], team=team_name(top["team_id"]) or top["team"],
                                        team_id=top["team_id"], votes=f"{top['votes']:,}",
                                        margin=(f"{top['votes'] - row[1]['votes']:,}" if len(row) > 1 else None),
                                        runner_up=(row[1]["player"] if len(row) > 1 else None),
                                        runner_up_team=(team_name(row[1]["team_id"]) or row[1]["team"]) if len(row) > 1 else None,
                                        close=len(row) > 1 and row[1]["votes"] >= 0.93 * top["votes"]))
                ours = [x for x in v if x["team_id"] == my]
                top = max(v, key=lambda x: x["votes"])
                leagues.append(dict(league=lg, leaders=leaders, top=dict(player=top["player"], team=team_name(top["team_id"]),
                                                                         votes=f"{top['votes']:,}"),
                                    ours=[dict(pos=x["pos"], player=x["player"], rank=x["rank"], votes=f"{x['votes']:,}") for x in ours]))
            if not leagues:
                continue
            mine = [x for lg in leagues for x in lg["ours"]]
            mine_lead = [x for x in mine if x["rank"] == 1]
            pids = [x["pid"] for lg in leagues for x in lg["leaders"]]
            out.append(self.Story(
                id=f"asg-{'starters' if final else 'ballot'}-{d}", kind="allstar_starters" if final else "allstar_ballot",
                section="News", priority=(6.5 if final else 4.2) + (1.5 if mine_lead else 0.5 if mine else 0),
                date=d, author=writer,
                facts=dict(date=fmt(pd.Timestamp(d), "%B %-d"), season=L.season, leagues=leagues, my_team=team_name(my),
                           my_leaders=mine_lead, my_players=mine, final=bool(final)),
                teams=sorted({x["team_id"] for lg in leagues for x in lg["leaders"]})[:8], players=pids[:12]))

        # rosters announced (the big-league game) and the prospects game
        for _, m in n[n.subject.str.contains("Rosters Have Been Announced", na=False)].iterrows():
            ros = self._roster(m.body)
            allp = [x["pid"] for side in ros.values() for x in side]
            if not allp:
                continue
            prospects = bool(re.search(r"Prospects Game|Futures Game", m.subject))
            # OOTP heads each league's items with its abbreviation ("MLB News Flash: ...", "PCL News: ...")
            ours_lg = rf"\b({re.escape(str(getattr(L, 'abbr', 'MLB')))}|{re.escape(str(getattr(L, 'name', 'Major League Baseball')))})\b"
            if not re.search(ours_lg, m.subject) or (not prospects and self._mlb_share(allp) < 0.6):
                continue  # a minor league's game
            org_of = lambda pid: L.org_of(int((L.player(pid) or {}).get("team_id") or 0))
            sides = []
            for side, lst in ros.items():
                ents = [dict(x, team=team_name(org_of(x["pid"])) if org_of(x["pid"]) else x["club"]) for x in lst]
                sides.append(dict(side=side, players=ents))
            per_team = Counter(org_of(p) for p in allp if org_of(p))
            ours = [dict(x, side=s["side"], level=_level(x["club"])) for s in sides for x in s["players"] if org_of(x["pid"]) == my]
            most = [(team_name(t), c) for t, c in per_team.most_common(3)]
            kind = "futures_rosters" if prospects else "allstar_rosters"
            out.append(self.Story(
                id=f"asg-{'futures' if prospects else 'rosters'}-{L.season}", kind=kind, section="News",
                priority=(4.5 if prospects else 7.5) + (1.5 if ours else 0), date=m.date, author=writer,
                facts=dict(season=L.season, date=fmt(pd.Timestamp(m.date), "%B %-d"), sides=sides, my_team=team_name(my), ours=ours,
                           my_count=len(ours), most=most, n=len(allp),
                           teams_without=sorted(team_name(t) for t in L.team_ids if not per_team.get(t))),
                teams=[my] if ours else [], players=[x["pid"] for x in ours][:6] or allp[:6]))
            if ours and not prospects:
                beat = self.staff.beat.get(my) or writer
                out.append(self.Story(
                    id=f"asg-ours-{L.season}", kind="allstar_team", section="News", priority=8.2, date=m.date,
                    author=beat, facts=dict(season=L.season, team=team_name(my), players=ours,
                                            starters=[x["player"] for x in ours if x.get("starter") or self._is_starter(x["pid"])],
                                            date=fmt(pd.Timestamp(m.date), "%B %-d")),
                    teams=[my], players=[x["pid"] for x in ours][:8]))
        return out

    def _is_starter(self, pid) -> bool:
        n = self._dat_news()
        if n is None:
            return False
        fin = n[n.subject.str.contains("Fan Voting Final", na=False)]
        for _, m in fin.iterrows():
            for x in self._votes(m.body):
                if x["pid"] == pid and x["rank"] == 1 and x["pos"] not in ("SP", "RP"):
                    return True
        return False
