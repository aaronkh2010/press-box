"""Prospect coverage built on Future Value (see fv.py).

  top_prospects     the top 100 prospects in baseball, by value (list, monthly)
  farm_rankings     all 30 farm systems ranked (list, monthly)
  team_prospects    each organization's top 15 (favorite team first; list, monthly)
  prospect_risers   risers and fallers since the last look (needs two builds a few weeks apart)
  draft_board       the big board for the next draft: top 50 amateurs (list, monthly)
  mock_draft        a first-round mock draft for the next draft (list, monthly)
"""
from __future__ import annotations

from .compat import fmt

import re

import json
from datetime import date, timedelta
from pathlib import Path
from typing import List

import pandas as pd

from .fv import AMATEUR_TARGETS, PROSPECT_TARGETS, fit_kappa, fv as fv_one, fv_frame

LEVEL = {1: "MLB", 2: "Triple-A", 3: "Double-A", 4: "High-A", 5: "Single-A", 6: "Rookie ball"}
TYPICAL_AGE = {2: 26.0, 3: 24.5, 4: 23.0, 5: 21.5, 6: 20.0}
PIT = {"SP", "RP", "CL", "P", "MR"}
GROUP = {"C": "Catchers", "1B": "First Basemen", "2B": "Second Basemen", "3B": "Third Basemen", "SS": "Shortstops",
         "LF": "Left Fielders", "CF": "Center Fielders", "RF": "Right Fielders", "SP": "Starting Pitchers",
         "P": "Starting Pitchers", "RP": "Relievers", "CL": "Relievers", "MR": "Relievers"}


def scout_line(r):
    eta = f" · ETA {int(r['eta'])}" if r.get("eta") else ""
    return f"FV {int(r['fv'])} · Ceiling {int(r['ceiling'])} · Now {int(r['oa'])} · Risk: {r['risk']}{eta}"



def _dev_note(L, r) -> str:
    try:
        from .development import short_note
        return short_note(L, int(r.player_id), dict(fv=int(r.fv), ceiling=int(r.ceiling)))
    except Exception:
        return ""


def _profile(L, r) -> dict:
    """The prospect's archetype from his tool grades: {'profile': label, 'profile_line': sentence, 'watch': what to watch}."""
    try:
        from .development import archetype, tools, short_note
        a = archetype(tools(L, int(r.player_id)))
        if not a:
            return {}
        note = short_note(L, int(r.player_id), dict(fv=int(r.fv), ceiling=int(r.ceiling)))
        watch = note[len(a["short"]):].strip() if note.startswith(a["short"]) else note
        return dict(profile=a["label"], profile_line=a["line"], watch=watch)
    except Exception:
        return {}


class ProspectStories:
    # ------------------------------------------------------------------ data
    def prospect_fv(self) -> pd.DataFrame:
        """Every minor leaguer 25 and under in an MLB organization, with FV, sorted by value."""
        if hasattr(self, "_pfv"):
            return self._pfv
        L = self.L
        p = L.prospects(max_age=25)
        if not len(p) or "oa" not in p.columns or p.oa.isna().all():
            self._pfv = pd.DataFrame()
            return self._pfv
        p = p[p.oa.notna() & p.pot.notna()].copy()
        p["level"] = pd.to_numeric(p.level, errors="coerce")
        self.kappa = fit_kappa(p, PROSPECT_TARGETS, scale=len(L.team_ids) / 30)
        p = fv_frame(p, season=self._eta_base(), kappa=self.kappa)
        p["level_name"] = p.level.map(lambda v: LEVEL.get(int(v), "") if pd.notna(v) else "")
        p["young_for_level"] = [(TYPICAL_AGE.get(int(lv), 99) - float(a)) if pd.notna(lv) else 0 for lv, a in zip(p.level, p.age)]
        # within an FV tier, order like real-life lists do: by the blend of likely outcome and upside, not by how soon he
        # arrives (sorting ties by discounted value filled the top with Triple-A 24-year-olds)
        p["list_score"] = 0.5 * p["median"] + 0.5 * p["upside"]
        p = p.sort_values(["fv", "list_score", "pot"], ascending=False).reset_index(drop=True)
        p["mlb_rank"] = range(1, len(p) + 1)
        p["org_rank"] = p.groupby("org").cumcount() + 1
        self._pfv = p
        return p

    def _eta_base(self):
        L = self.L
        return L.season + 1 if self.is_offseason() or self.today.year > L.season else L.season

    def player_fv(self, pid):
        """FV profile for a player page: prospects, draft-pool amateurs, and young big leaguers still growing."""
        if not hasattr(self, "_fv_all"):
            allfv = {}
            pl = self.L.players
            if {"oa", "pot", "age"} <= set(pl.columns):
                age = pd.to_numeric(pl.age, errors="coerce")
                oa = pd.to_numeric(pl.oa, errors="coerce")
                pot = pd.to_numeric(pl.pot, errors="coerce")
                young = pl[(age <= 27) & (pot > oa) & ~pl.player_id.isin(self.L.graduated())]
                base = self._eta_base()
                self.prospect_fv()
                kap = getattr(self, "kappa", 1.0)
                for r in young.itertuples():
                    v = fv_one(r.oa, r.pot, r.age, str(getattr(r, "pos", "") or ""), 1, base, kappa=kap)
                    if v:
                        v["kind"] = "young"
                        allfv[int(r.player_id)] = v
            # this year's draftees: graded like amateurs (they haven't played a pro game), with the clock starting now
            pool = self.draft_pool()
            kam = getattr(self, "kappa_am", 1.0)
            for dpid, d in self.draft_info().items():
                p = self.L.player(dpid)
                if not p or p.get("oa") is None or p.get("pot") is None:
                    continue
                try:
                    v = fv_one(p["oa"], p["pot"], p["age"], str(p.get("pos") or ""), None, self.L.season, amateur=True, kappa=kam)
                except Exception:
                    v = None
                if v:
                    v["kind"] = "draftee"
                    v["draft"] = d
                    allfv[int(dpid)] = v
            for frame, kind, rank in ((pool, "amateur", "board_rank"), (self.prospect_fv(), "prospect", "mlb_rank")):
                if len(frame):
                    grad = self.L.graduated() if kind == "prospect" else set()
                    for r in frame.to_dict("records"):
                        if int(r["player_id"]) in grad:
                            continue
                        r["kind"] = kind
                        r["rank"] = r.get(rank)
                        allfv[int(r["player_id"])] = r
            self._fv_all = allfv
        return self._fv_all.get(int(pid))

    def draft_info(self):
        """{player_id: dict(year, team_id, team, round, overall, pick)} for this season's draft picks, once the draft is in."""
        if hasattr(self, "_draft_info"):
            return self._draft_info
        out = {}
        try:
            year = self.draft_log_year()
            if year is not None and year >= self.L.season:
                dp = self._current_draft_picks(year)
                for r in dp.to_dict("records"):
                    t = self.L.team(int(r["team_id"])) or {}
                    out[int(r["player_id"])] = dict(year=int(year), team_id=int(r["team_id"]), team=t.get("full", ""),
                                                    round=int(r["round"]), overall=int(r["overall"]), pick=int(r["pick"]))
        except Exception:
            out = {}
        self._draft_info = out
        return out

    def draft_year(self):
        done = self.draft_log_year() if hasattr(self, "draft_log_year") else None
        if done is not None and done >= self.L.season:
            return done + 1
        return self.L.season if self.today.year == self.L.season else self.today.year

    def draft_pool(self) -> pd.DataFrame:
        """Unsigned amateurs with scouting grades: the next draft class."""
        if hasattr(self, "_pool"):
            return self._pool
        pl = self.L.players.copy()
        need = {"oa", "pot", "age", "team_id"}
        if not need <= set(pl.columns):
            self._pool = pd.DataFrame()
            return self._pool
        age = pd.to_numeric(pl.age, errors="coerce")
        org = pd.to_numeric(pl.get("organization_id", 0), errors="coerce").fillna(0)
        tid = pd.to_numeric(pl.team_id, errors="coerce").fillna(0)
        fa = pd.to_numeric(pl.get("free_agent", 0), errors="coerce").fillna(0)
        ret = pd.to_numeric(pl.get("retired", 0), errors="coerce").fillna(0)
        drafted = pl.get("drafted", pd.Series("-", index=pl.index)).fillna("-").astype(str)
        # OOTP flags the whole draft pool as free agents, so tell amateurs from released pros by pro playing time
        pros = set()
        for kind in ("bat", "pit"):
            t = self.L._season_table(kind, None, league_only=False, level_one=False)
            if len(t):
                pros |= set(t.player_id.astype(int))
        del fa
        m = ((tid == 0) & (org == 0) & (ret == 0) & age.between(17, 23) & pl.oa.notna() & pl.pot.notna()
             & drafted.isin(["-", "", "None"]) & ~pl.player_id.isin(pros))
        if self.L.has("draft_picks", "player_id"):  # just drafted: the reports' player records lag behind the draft log
            m &= ~pl.player_id.isin(set(self.L.q("select player_id from draft_picks").player_id.dropna().astype(int)))
        pool = pl[m].copy()
        if len(pool) < 60:
            self._pool = pd.DataFrame()
            return self._pool
        pool["level"] = None
        self.kappa_am = fit_kappa(pool, AMATEUR_TARGETS, amateur=True)
        pool = fv_frame(pool, season=self.draft_year(), amateur=True, kappa=self.kappa_am)
        pool = pool.sort_values(["fv", "value", "pot"], ascending=False).reset_index(drop=True)
        pool["board_rank"] = range(1, len(pool) + 1)
        self._pool = pool
        return pool

    def _draft_order(self, year):
        """The first round in order (team ids, a team can appear twice) and {tid: (pct, record)}. Uses OOTP's own
        exported order, comp picks included, when there is one; otherwise worst record first."""
        order, recs = self._draft_order_est(year)
        self._slots = None
        o = self._official() if hasattr(self, "_official") and year == self.L.season else pd.DataFrame()
        if len(o):
            r1 = o[o["round"] == 1]
            if len(r1) >= 20:
                self._slots = r1.reset_index(drop=True)
                for t in r1.team_id:
                    recs.setdefault(int(t), (0.5, ""))
                return [int(t) for t in r1.team_id], recs
        return order, recs

    def _draft_order_est(self, year):
        """Worst record picks first (no lottery or compensation picks: a mock-draft simplification)."""
        L = self.L
        recs = {}
        if year == L.season + 1 or self.today.year > L.season:
            for r in self.standings.itertuples():
                g = r.w + r.l
                recs[int(r.team_id)] = (r.w / g if g else 0.5, f"{int(r.w)}-{int(r.l)}")
        else:
            last = self._last_year(year - 1) if hasattr(self, "_last_year") else {}
            for tid, v in last.items():
                g = v["w"] + v["l"]
                recs[int(tid)] = (v["w"] / g if g else 0.5, f"{v['w']}-{v['l']}")
            if len(recs) < len(L.team_ids):
                for r in self.standings.itertuples():
                    g = r.w + r.l
                    recs.setdefault(int(r.team_id), (r.w / g if g else 0.5, f"{int(r.w)}-{int(r.l)}"))
        return sorted(recs, key=lambda t: recs[t][0]), recs

    # ------------------------------------------------------------------ editions
    def prospect_edition(self):
        """Prospect and farm rankings come out four times a year: at the start of the season (spring training),
        after the draft, after the trade deadline, and at the end of the regular season. Returns (id key, label)
        for the edition due now, or None between editions. An edition is only written in the three weeks after its
        date, so a save picked up mid-season doesn't get a "preseason" list in July."""
        if hasattr(self, "_pros_ed"):
            return self._pros_ed
        L = self.L
        s = L.season
        g = L.scored_games()
        g = g[g.when.dt.year == s]
        reg = g[g.game_type == 0] if "game_type" in g.columns else g
        spring = g[g.game_type == 2] if "game_type" in g.columns else g.iloc[:0]
        marks = []
        if len(spring) or len(reg):
            marks.append(("preseason", "Preseason", (spring if len(spring) else reg).when.min().date()))
        try:
            if (self.draft_log_year() or 0) >= s:
                dp = self._tbl("draft_picks")
                marks.append(("draft", "Post-Draft", self._draft_date(s, dp)))
        except Exception:
            pass
        deadline = date(s, int(self.cfg.get("trade_deadline_month", 7)), int(self.cfg.get("trade_deadline_day", 31)))
        if len(reg) and reg.when.max().date() > deadline:
            marks.append(("deadline", "Trade Deadline", deadline + timedelta(days=1)))
        if len(reg) and (self.is_offseason() or (len(g) and "game_type" in g.columns and (g.game_type == 3).any())):
            marks.append(("final", "Season-End", reg.when.max().date()))
        marks = [m for m in marks if m[2] <= self.today]
        ed = None
        if marks:
            key, label, when = max(marks, key=lambda m: m[2])
            if (self.today - when).days <= 21:
                ed = (f"{s}-{key}", f"{label} {s}")
        self._pros_ed = ed
        return ed

    # ------------------------------------------------------------------ stories
    def prospect_coverage(self) -> List:
        ed = self.prospect_edition()
        if not ed:
            return []
        p = self.prospect_fv()
        if len(p) < 100:
            return []
        L = self.L
        out = []
        d = self.today.isoformat()
        edition, label = ed
        author = self.staff.national.get("prospects") or self.staff.national["insider"]
        top = p.head(100)

        def entry(r, rank):
            return dict(rank=rank, pid=int(r.player_id), player=r["name"], pos=r.pos, age=int(r.age),
                        team=(L.team(r.org) or {}).get("full", ""), team_id=int(r.org), affiliate=r.affiliate,
                        level=r.level_name, fv=int(r.fv), median=float(r["median"]), ceiling=int(r.ceiling), floor=float(r.floor),
                        oa=int(r.oa), pot=int(r.pot), risk=r.risk, role=r.role, ceiling_role=r.ceiling_role,
                        p_regular=int(r.p_regular), p_plus=int(r.p_plus), p_star=int(r.p_star),
                        eta=None if pd.isna(r.eta) else int(r.eta), line=r.line, young=float(r.young_for_level),
                        org_rank=int(r.org_rank), value=float(r.value), develop=_dev_note(L, r), **_profile(L, r))
        ents = [entry(r, i + 1) for i, (_, r) in enumerate(top.iterrows())]
        by_org = top.groupby("org").size()
        out.append(self.Story(id=f"top100-{edition}", kind="top_prospects", section="Prospects", priority=7.2, date=d,
                              author=author, facts=dict(entries=ents, month=label,
                                                        most_org=(L.team(int(by_org.idxmax())) or {}).get("full", ""),
                                                        most_n=int(by_org.max()),
                                                        pitchers=sum(e["pos"] in PIT for e in ents),
                                                        fv_counts={k: sum(e["fv"] >= k for e in ents) for k in (70, 65, 60, 55, 50)}),
                              teams=sorted({e["team_id"] for e in ents[:10]}), players=[e["pid"] for e in ents[:10]]))

        # farm systems
        farms = []
        for tid in L.team_ids:
            sub = p[p.org == tid]
            if not len(sub):
                continue
            t30 = sub.head(30)
            groups = t30.assign(g=t30.pos.map(lambda x: "pitching" if x in PIT else "hitting")).groupby("g").value.sum()
            farms.append(dict(team=(L.team(tid) or {}).get("full", ""), team_id=int(tid), score=float(t30.value.sum()),
                              n100=int((top.org == tid).sum()), n50=int((sub.fv >= 50).sum()), n45=int((sub.fv >= 45).sum()),
                              best=entry(sub.iloc[0], int(sub.iloc[0].mlb_rank)),
                              next=[entry(r, int(r.mlb_rank)) for _, r in sub.iloc[1:3].iterrows()],
                              lean="pitching" if groups.get("pitching", 0) > groups.get("hitting", 0) * 1.3 else
                                   "hitting" if groups.get("hitting", 0) > groups.get("pitching", 0) * 1.3 else "balanced",
                              upper=int(((sub.level <= 3) & (sub.fv >= 45)).sum()), lower=int(((sub.level >= 4) & (sub.fv >= 45)).sum())))
        # most graded prospects anywhere sit in Double-A/Triple-A, so a system only "leans" upper or lower relative to the league
        tu, tl = sum(f["upper"] for f in farms), sum(f["lower"] for f in farms)
        lg_share = tu / (tu + tl) if tu + tl else 0.5
        for f in farms:
            n = f["upper"] + f["lower"]
            f["upper_share"] = round(f["upper"] / n, 3) if n else None
            f["league_upper_share"] = round(lg_share, 3)
            f["depth_lean"] = (None if n < 5 else "upper" if f["upper"] / n >= lg_share + 0.12
                               else "lower" if f["upper"] / n <= lg_share - 0.15 else None)
        farms.sort(key=lambda f: -f["score"])
        for i, f in enumerate(farms):
            f["rank"] = i + 1
        if farms:
            out.append(self.Story(id=f"farms-{edition}", kind="farm_rankings", section="Prospects", priority=6.8, date=d,
                                  author=author, facts=dict(entries=farms, month=label),
                                  teams=[f["team_id"] for f in farms[:3] + farms[-2:]]))
        farm_rank = {f["team_id"]: f for f in farms}

        # each organization's top 15
        for tid in L.team_ids:
            sub = p[p.org == tid].head(15)
            if len(sub) < 5:
                continue
            ents_t = [entry(r, i + 1) for i, (_, r) in enumerate(sub.iterrows())]
            f = farm_rank.get(int(tid), {})
            out.append(self.Story(id=f"orgtop-{tid}-{edition}", kind="team_prospects", section="Prospects",
                                  priority=7.0 if tid == self.my else 2.0, date=d,
                                  author=self.staff.beat.get(int(tid)) or author,
                                  facts=dict(team=(L.team(tid) or {}).get("full", ""), team_id=int(tid), entries=ents_t,
                                             farm_rank=f.get("rank"), n_teams=len(farms), n100=f.get("n100", 0),
                                             n45=f.get("n45", 0), lean=f.get("lean"), month=label),
                                  teams=[int(tid)], players=[e["pid"] for e in ents_t[:5]]))
        out += self._risers(p, entry)
        return out

    # ---------------------------------------------------------------- risers / fallers (snapshots between builds)
    def _snap_path(self):
        dbp = getattr(self.L, "db_path", None)
        return Path(dbp).parent / "prospect_history.json" if dbp else None

    def _risers(self, p, entry):
        path = self._snap_path()
        if path is None:
            return []
        hist = json.loads(path.read_text()) if path.exists() else {}
        today = self.today.isoformat()
        hist[today] = {str(int(r.player_id)): [int(r.oa), int(r.pot), float(r["median"])] for _, r in p.iterrows()}
        keep = sorted(hist)[-26:]
        hist = {k: hist[k] for k in keep}
        try:
            path.write_text(json.dumps(hist))
        except OSError:
            pass
        older = [k for k in hist if (self.today - date.fromisoformat(k)).days >= 21]
        if not older:
            return []
        base_day = max(older)
        base = hist[base_day]
        rows = []
        for _, r in p.iterrows():
            b = base.get(str(int(r.player_id)))
            if not b:
                continue
            ch = float(r["median"]) - b[2]
            if abs(ch) >= 3:
                e = entry(r, int(r.mlb_rank))
                e.update(change=round(ch, 1), was_oa=b[0], was_pot=b[1], was_median=b[2])
                rows.append(e)
        up = sorted([x for x in rows if x["change"] > 0], key=lambda x: -x["change"])[:10]
        down = sorted([x for x in rows if x["change"] < 0], key=lambda x: x["change"])[:6]
        if len(up) + len(down) < 4:
            return []
        return [self.Story(id=f"pros-risers-{self.period}", kind="prospect_risers", section="Prospects", priority=5.5,
                           date=self.today.isoformat(), author=self.staff.national.get("prospects") or self.staff.national["insider"],
                           facts=dict(since=base_day, up=up, down=down),
                           teams=sorted({x["team_id"] for x in up[:5] + down[:3]}), players=[x["pid"] for x in up[:5] + down[:3]])]

    # ---------------------------------------------------------------- draft board and mock draft
    def draft_preview(self) -> List:
        pool = self.draft_pool()
        if not len(pool):
            return []
        L = self.L
        year = self.draft_year()
        d = self.today.isoformat()
        author = self.staff.national.get("prospects") or self.staff.national["insider"]

        def amateur(r, rank):
            return dict(rank=rank, pid=int(r.player_id), player=r["name"], pos=r.pos, age=int(r.age), born=str(r.get("born") or ""),
                        fv=int(r.fv), median=float(r["median"]), ceiling=int(r.ceiling), oa=int(r.oa), pot=int(r.pot), risk=r.risk,
                        role=r.role, ceiling_role=r.ceiling_role, p_regular=int(r.p_regular), p_plus=int(r.p_plus),
                        p_star=int(r.p_star), eta=None if pd.isna(r.eta) else int(r.eta), value=float(r.value),
                        develop=_dev_note(L, r), **_profile(L, r))
        board = [amateur(r, i + 1) for i, (_, r) in enumerate(pool.head(50).iterrows())]
        top30 = pool.head(30)
        out = [self.Story(id=f"board-{year}-{self.month}", kind="draft_board", section="Draft", priority=6.0, date=d, author=author,
                          facts=dict(year=year, entries=board, n_pool=len(pool), month=self.today.strftime("%B %Y"),
                                     pitchers=int(top30.pos.isin(PIT).sum()), young=int((top30.age <= 19).sum()),
                                     n55=int((pool.fv >= 55).sum()), n50=int((pool.fv >= 50).sum())),
                          players=[e["pid"] for e in board[:10]])]

        order, recs = self._draft_order(year)
        if len(order) < 10:
            return out
        strength = {}
        ps = self._tbl("positional_strength") if hasattr(self, "_tbl") else pd.DataFrame()
        for r in ps.itertuples() if len(ps) else []:
            strength[(int(r.team_id), r.position)] = (r.org_rank, r.team_rank)
        avail = pool.head(120).copy()
        picks = []
        at_my_pick = None
        my_picks = []
        slots = getattr(self, "_slots", None)
        sign = getattr(self, "_sign", {}) or {}
        from .draft_files import SIGN_WORDS
        for n, tid in enumerate(order, start=1):
            slot = slots.iloc[n - 1] if slots is not None else None
            made = int(slot.player_id) if slot is not None else 0
            if made and made in set(avail.player_id):
                avail = pd.concat([avail[avail.player_id == made], avail[avail.player_id != made]])  # already picked: lock it in
            cand = avail.head(1) if made and made == int(avail.iloc[0].player_id) else avail.head(8)
            if int(tid) == self.my:
                if at_my_pick is None:
                    at_my_pick = (n, avail.head(10).copy())
                my_picks.append(n)
            best_val = float(cand.value.iloc[0])
            scored = []
            for _, r in cand.iterrows():
                grp = GROUP.get(r.pos)
                org_rank, mlb_rank = strength.get((int(tid), grp), (None, None))
                need = 0.0
                if org_rank and org_rank >= 20:
                    need += 0.06
                if mlb_rank and mlb_rank >= 22:
                    need += 0.04
                scored.append((float(r.value) * (1 + need), need, r))
            scored.sort(key=lambda x: -x[0])
            _, need, r = scored[0]
            why = "bpa"
            if int(r.player_id) != int(cand.iloc[0].player_id):
                why = "need" if need > 0 else "upside"
            grp = GROUP.get(r.pos)
            org_rank, mlb_rank = strength.get((int(tid), grp), (None, None))
            e = amateur(r, n)
            e.update(team=(L.team(tid) or {}).get("full", ""), team_id=int(tid), team_record=recs[tid][1], why=why,
                     board_rank=int(r.board_rank), need_org=None if org_rank is None or pd.isna(org_rank) else int(org_rank),
                     need_mlb=None if mlb_rank is None or pd.isna(mlb_rank) else int(mlb_rank), pos_group=grp,
                     passed=dict(player=cand.iloc[0]["name"], pos=cand.iloc[0].pos, fv=int(cand.iloc[0].fv)) if why != "bpa" else None)
            if slot is not None:
                e["slot"] = "Comp. round" if slot.supplemental else ""
            if made and made == int(r.player_id):
                e["why"] = "made"
            g, dm = sign.get((int(r.player_id), int(tid)), (0, 0))
            e["sign"] = SIGN_WORDS.get(g)
            e["sign_level"] = g
            e["demand"] = dm
            picks.append(e)
            avail = avail[avail.player_id != r.player_id]
        mine = next((x for x in picks if x["team_id"] == self.my), None)
        # draft week: a final mock and a preview of our club's pick, dated the days right before the draft
        dd = L.draft_date()
        eve = bool(dd and dd.year == year and 0 <= (dd - self.today).days <= 3)
        out.append(self.Story(id=f"mock-{year}-final" if eve else f"mock-{year}-{self.month}", kind="mock_draft", section="Draft",
                              priority=8.2 if eve else 6.6, date=d, author=author,
                              facts=dict(year=year, entries=picks, month=self.today.strftime("%B %Y"), my_pick=mine,
                                         order_basis="current standings" if year == L.season + 1 else "last season's records",
                                         official=slots is not None, n_made=int(sum(1 for x in picks if x.get("why") == "made")),
                                         version="Final" if eve else self.today.strftime("%B"), final=eve,
                                         draft_date=fmt(dd, "%A, %B %-d") if dd else None),
                              teams=[x["team_id"] for x in picks[:5]], players=[x["pid"] for x in picks[:10]]))
        if eve and mine and at_my_pick and self.my in L.team_ids:
            n, avail_then = at_my_pick
            cands = [amateur(r, int(r.board_rank)) for _, r in avail_then.head(6).iterrows()]
            for c in cands:
                c["key"] = c["player"]
                g, dm = sign.get((c["pid"], self.my), (0, 0))
                c["sign"], c["sign_level"], c["demand"] = SIGN_WORDS.get(g), g, dm
            # every pick the club holds, and why rounds are missing or extra (from the front-office inbox)
            all_picks, missing, comp_notes = [], [], []
            o = self._official() if hasattr(self, "_official") else pd.DataFrame()
            if len(o):
                mine_o = o[o.team_id == self.my]
                all_picks = [dict(overall=int(r.overall), label=r.label, round=int(r["round"]), supplemental=int(r.supplemental))
                             for _, r in mine_o.head(6).iterrows()]
                held = set(mine_o["round"][mine_o.supplemental == 0])
                missing = [r for r in range(1, 6) if r not in held]
            try:
                from pathlib import Path as _P
                msg = pd.read_csv(_P(L.db_path).parent / "dump_csv" / "messages.csv")
                msg = msg[msg.subject.astype(str).str.contains("Compensation For Signing", na=False)]
                md = pd.to_datetime(msg.date, errors="coerce")
                msg = msg[(md > pd.Timestamp(year - 1, 8, 1)) & (md <= pd.Timestamp(year, 7, 31))]  # since last year's draft
                for sub in msg.subject.astype(str):
                    m = re.match(r"Compensation For Signing of (.+?)( Received!)?$", sub.strip())
                    if m:
                        comp_notes.append(dict(player=m.group(1), received=bool(m.group(2))))
            except Exception:
                pass
            mock_mine = [x for x in picks if x["team_id"] == self.my]
            needs = sorted([(int(v[0]), k[1]) for k, v in strength.items() if k[0] == self.my and v[0] and not pd.isna(v[0])], reverse=True)
            farm = self.prospect_fv()
            farm = farm[farm.org == self.my].head(5) if len(farm) else farm
            last = self._dump_draft(year - 1) if hasattr(self, "_dump_draft") else pd.DataFrame()
            if not len(last) and hasattr(self, "_tbl"):
                last = self._tbl("draft_picks")
            prev = []
            if len(last) and "team_id" in last:
                lp = last[(last.team_id == self.my) & (last.year < year)].sort_values("overall").head(2)
                prev = [dict(player=r["name"], pos=r.pos, year=int(r.year), overall=int(r.overall)) for _, r in lp.iterrows()]
            out.append(self.Story(id=f"draft-preview-{self.my}-{year}", kind="draft_team_preview", section="Draft", priority=8.0, date=d,
                                  author=self.staff.beat.get(self.my, author),
                                  facts=dict(year=year, team=(L.team(self.my) or {}).get("full", ""), pick=n, record=recs[self.my][1],
                                             draft_date=fmt(dd, "%A, %B %-d"), mock=mine, candidates=cands,
                                             thin=[dict(pos=str(p).lower(), org_rank=r) for r, p in needs if r >= 20][:3],
                                             deep=[dict(pos=str(p).lower(), org_rank=r) for r, p in sorted(needs)[:2] if r <= 8],
                                             farm=[dict(player=r["name"], pos=r.pos, fv=int(r.fv), level=r.level_name) for _, r in farm.iterrows()],
                                             previous=prev, n_teams=len(order), official=slots is not None,
                                             all_picks=all_picks, missing=missing, comp_notes=comp_notes,
                                             mock_picks=mock_mine),
                                  teams=[self.my], players=[c["pid"] for c in cands]))
        return out
