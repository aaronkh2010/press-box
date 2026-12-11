"""Weekly player power rankings: the top 15 hitters and top 15 pitchers in baseball right now.

Score = 60% season (WAR plus a rate stat: OPS for hitters, FIP for pitchers) + 40% the last 7 days, each as a z-score
among regulars. Last week's top 15 is saved next to the database, so each list shows who moved up, down, or is new.
"""
from __future__ import annotations

from .compat import fmt

import json
from pathlib import Path
from typing import List

import pandas as pd

from .stats import fmt_era, fmt_rate


def _z(s):
    s = pd.to_numeric(s, errors="coerce")
    sd = s.std()
    return (s - s.mean()) / sd if sd and sd == sd else s * 0


class PlayerRankStories:
    def _pr_hist_path(self):
        dbp = getattr(self.L, "db_path", None)
        return Path(dbp).parent / "player_rank_history.json" if dbp else None

    def player_power_rankings(self) -> List:
        if self.is_offseason():
            return []
        L = self.L
        st = self.standings
        games = int((st.w + st.l).max()) if len(st) else 0
        if games < 10:
            return []
        hist_path = self._pr_hist_path()
        hist = json.loads(hist_path.read_text()) if hist_path and hist_path.exists() else {}
        prev_weeks = sorted(k for k in hist if k < self.week)
        prev = hist.get(prev_weeks[-1]) if prev_weeks else {}
        out, snap = [], {}
        xs = None
        for kind in ("bat", "pit"):
            season = self.bat if kind == "bat" else self.pit
            if not len(season):
                continue
            s = season.copy()
            if kind == "bat":
                s = s[s.pa >= max(40, games * 1.5)]
                s["season_score"] = _z(s.war) * 0.6 + _z(s.ops) * 0.4
            else:
                s = s[s.outs >= max(45, games * 1.0)]
                s["season_score"] = _z(s.war) * 0.6 + _z(-s.fip) * 0.4
            if len(s) < 30:
                continue
            wk = L.stretch(kind, 7, min_pa=8, min_outs=6)
            wk = wk.set_index("player_id") if len(wk) else pd.DataFrame()
            if len(wk):
                if kind == "bat":
                    wk["week_val"] = (wk.ops - wk.ops.median()) * wk.pa.clip(upper=30) / 30
                else:
                    wk["week_val"] = (wk.era.median() - wk.era).clip(-6, 6) * (wk.outs.clip(upper=21) / 21) + (wk.k9 - wk.k9.median()) * 0.1
                wk["week_z"] = _z(wk.week_val)
            s["week_z"] = s.player_id.map(wk.week_z) if len(wk) else 0.0
            s["played"] = s.week_z.notna()
            s["week_z"] = s.week_z.fillna(-0.8)  # didn't play this week (injured, skipped, buried in the pen)
            s["score"] = s.season_score * 0.6 + s.week_z * 0.4
            s = s.sort_values("score", ascending=False).reset_index(drop=True)
            top = s.head(15)
            key = "hit" if kind == "bat" else "pit"
            last = prev.get(key, []) if prev else []
            snap[key] = [int(x) for x in top.player_id]
            ents = []
            for i, r in top.iterrows():
                pid = int(r.player_id)
                was = last.index(pid) + 1 if pid in last else None
                w = wk.loc[pid] if len(wk) and pid in wk.index else None
                if kind == "bat":
                    sline = f"{fmt_rate(r.avg)}/{fmt_rate(r.obp)}/{fmt_rate(r.slg)}, {int(r.hr)} HR, {int(r.rbi)} RBI" + (f", {int(r.sb)} SB" if r.sb >= 10 else "") + f", {r.war:.1f} WAR"
                    wline = (f"{int(w.h)}-for-{int(w.ab)}, {int(w.hr)} HR, {int(w.rbi)} RBI, {fmt_rate(w.ops)} OPS" if w is not None else "")
                else:
                    sline = f"{int(r.w)}-{int(r.l)}, {fmt_era(r.era)} ERA, {r.ipd} IP, {int(r.k)} K" + (f", {int(r.s)} SV" if r.s >= 5 else "") + f", {r.war:.1f} WAR"
                    wline = (f"{w.ipd} IP, {int(w.er)} ER, {int(w.k)} K, {int(w.bb)} BB, {fmt_era(w.era)} ERA" if w is not None else "")
                x = {}
                if hasattr(self, "player_x"):
                    try:
                        x = (self.player_x(pid) or {}).get("bat" if kind == "bat" else "pit") or {}
                    except Exception:
                        x = {}
                pos = str(r.get("pos") or "")
                if kind == "pit":
                    pos = "SP" if r.gs >= max(1, r.g / 2) else "RP"
                ents.append(dict(rank=i + 1, pid=pid, player=r["name"], pos=pos,
                                 team=(L.team(r.team_id) or {}).get("full", ""), team_id=int(r.team_id),
                                 was=was, move=(was - (i + 1)) if was else None, new=bool(last) and was is None,
                                 season_line=sline, week_line=wline, played=bool(r.played),
                                 week_z=round(float(r.week_z), 2), season_z=round(float(r.season_score), 2),
                                 war=float(r.war), luck=x.get("luck"), x=x,
                                 war_rank=int((s.war > r.war).sum()) + 1))
            dropped = [pid for pid in last if pid not in snap[key]]
            dropped_names = [L.pname(p) for p in dropped[:4]]
            out.append(self.Story(id=f"{key}pr-{self.period}", kind="hitter_rankings" if kind == "bat" else "pitcher_rankings",
                                  section="News", priority=6.4, date=self.today.isoformat(),
                                  author=self.staff.national["analyst"],
                                  facts=dict(week=self.week, entries=ents, has_prev=bool(last), dropped=dropped_names,
                                             n_pool=len(s), date=fmt(self.today, "%B %-d")),
                                  teams=sorted({e["team_id"] for e in ents[:5]}), players=[e["pid"] for e in ents[:8]]))
        if hist_path and snap:
            hist[self.week] = snap
            hist = {k: hist[k] for k in sorted(hist)[-30:]}
            try:
                hist_path.write_text(json.dumps(hist))
            except OSError:
                pass
        return out
