"""Writers for prospect rankings, farm systems, risers and fallers, the draft board and mock drafts."""
from __future__ import annotations

from .fv import scale_note
from .prose import Prose, a_an, join, nick, ordinal, surname
from .stories_prospects import scout_line


class ProspectProse:
    def _pros_blurb(self, e, amateur=False):
        pk = self.pick
        Ln = surname(e["player"])
        bits = []
        if e.get("profile_line"):
            bits.append(f"**{e['profile']}.** {e['profile_line']}")
        if e["ceiling"] - e["fv"] >= 8:
            bits.append(pk(f"The median outcome is {a_an(e['role'])}; if it all clicks, {a_an(e['ceiling_role'])}.",
                           f"FV {e['fv']} says {e['role']}, with {a_an(e['ceiling_role'])} ceiling.",
                           f"Most likely {a_an(e['role'])}; the {e['ceiling']} potential grade is the {e['ceiling_role']} version."))
        else:
            bits.append(pk(f"Projects as {a_an(e['role'])}, and there isn't much daylight between that and his ceiling.",
                           f"A safe bet to be {a_an(e['role'])}: the median and the ceiling are close together."))
        def pct(v):
            return "near-certain" if v >= 99 else f"{max(v, 1)}%"
        if e["p_regular"] >= 5:
            odds = (f"{pct(e['p_regular'])} to be at least an average regular" if e["p_regular"] >= 99
                    else f"{pct(e['p_regular'])} chance to be at least an average regular")
            if e["p_star"] >= 10:
                odds += f", {pct(e['p_star'])} to become a star (70-grade, fringe MVP candidate)"
            elif e["p_plus"] >= 10:
                odds += f", {pct(e['p_plus'])} to reach borderline All-Star level"
            bits.append(pk(f"By our model: {odds}.", f"The odds: {odds}."))
        else:
            bits.append(pk("Profiles as a role player rather than an everyday regular.", "The everyday-regular path is narrow; the value is in a role."))
        gap = e["pot"] - e["oa"]
        pl_ = e.get("profile_line") or ""
        if "mostly projection" in pl_ or "close to his potential" in pl_ or "close to what you get" in pl_:
            pass
        elif gap >= 25:
            bits.append(pk(f"He's a {e['oa']} today, a long way from the {e['pot']}; that's where the {e['risk'].lower()} risk comes from.",
                           f"Today's {e['oa']} is a long way from the {e['pot']} ceiling, so this is a bet on development."))
        elif gap <= 5 and not amateur:
            bits.append(pk(f"What you see is close to what you get ({e['oa']} now, {e['pot']} potential).",
                           f"Mostly finished: {e['oa']} now against a {e['pot']} ceiling."))
        if not amateur:
            yg = e.get("young", 0)
            if yg >= 2 and e.get("level"):
                bits.append(pk(f"At {e['age']}, he's about {int(round(yg))} years young for {e['level']}, a good sign.",
                               f"Young for {e['level']} by roughly {int(round(yg))} years."))
            elif yg <= -2 and e.get("level"):
                bits.append(pk(f"At {e['age']} he's old for {e['level']}, so take the numbers with some salt.",
                               f"Old for the level ({e['age']} in {e['level']})."))
            if e.get("line"):
                bits.append(f"This season: {e['line']}.")
        if e.get("profile_line"):
            if e.get("watch"):
                bits.append(e["watch"])
        elif e.get("develop"):
            bits.append(e["develop"])
        if e.get("eta"):
            bits.append(pk(f"ETA: {e['eta']}.", f"Look for {Ln} in the majors around {e['eta']}."))
        return " ".join(bits)

    def k_top_prospects(self):
        f = self.f
        pk = self.pick
        ents = f["entries"]
        c = f["fv_counts"]
        t = ents[0]
        intro = pk(f"Our {f['month']} top 100 ranks every prospect in baseball by future value: the most likely big-league outcome, weighed against the risk and the wait.",
                   f"The {f['month']} edition of the top 100 is here. Rankings are by future value, the median outcome, not the ceiling.",
                   f"Who are the best prospects in the game? Here's the {f['month']} top 100, ranked by future value.")
        intro += " " + scale_note()
        intro += "\n\n" + pk(f"**No. 1:** {t['player']} ({t['pos']}, {t['team']}), FV {t['fv']}, ceiling {t['ceiling']}.",
                             f"{t['player']} of the {nick(t['team'])} tops the list at FV {t['fv']}.")
        intro += " " + pk(f"The list has {c[60]} prospects at FV 60 or better and {c[50]} at FV 50 or better.",
                          f"Depth check: {c[60]} FV 60+ prospects, {c[50]} at 50+.")
        intro += " " + pk(f"The {f['most_org']} lead all organizations with {f['most_n']} on the list.",
                          f"Most represented: the {nick(f['most_org'])}, with {f['most_n']}.")
        intro += " " + f"{f['pitchers']} of the 100 are pitchers."
        return dict(headline=pk(f"Top 100 prospects: {f['month']} update", f"The top 100 prospects in baseball ({f['month']})",
                                f"Ranking the game's best prospects: {f['month']}"),
                    dek="Ranked by future value: the median outcome on the 20-80 scale.", body=intro,
                    entries=[dict(e, scout=scout_line(e), blurb=self._pros_blurb(e), current_team=f"{e['team']} · {e['level']}") for e in ents])

    def k_farm_rankings(self):
        f = self.f
        pk = self.pick
        ents = f["entries"]
        top, bot = ents[0], ents[-1]
        intro = pk(f"Every farm system, ranked. Each organization is scored on the combined value of its top 30 prospects (future value, discounted for risk and time to the majors).",
                   f"Which organization has the best pipeline? We ranked all {len(ents)} by the total value of their top 30 prospects.")
        intro += "\n\n" + pk(f"The {top['team']} come out on top, led by {top['best']['player']} (FV {top['best']['fv']}) and {top['n100']} top-100 prospects. "
                             f"The {bot['team']} rank last.",
                             f"No. 1 belongs to the {top['team']}: {top['n100']} top-100 names and {top['n45']} prospects at FV 45 or better. "
                             f"At the bottom: the {bot['team']}.")

        def blurb(e):
            pkk = self.pick
            b = e["best"]
            s = pkk(f"**Best prospect:** {b['player']} ({b['pos']}, FV {b['fv']}, No. {b['rank']} overall).",
                    f"Led by {b['player']}, {a_an(b['role'])} type at FV {b['fv']}.")
            if e["next"]:
                s += " " + pkk("Also: ", "Next up: ") + join(f"{x['player']} (FV {x['fv']})" for x in e["next"]) + "."
            s += " " + pkk(f"{e['n100']} in the top 100; {e['n45']} at FV 45+.", f"Top-100 prospects: {e['n100']}. FV 45+ depth: {e['n45']}.")
            lean = {"pitching": pkk("The strength is on the mound.", "Pitching-heavy."),
                    "hitting": pkk("Built around bats.", "The strength is in the position players."),
                    "balanced": ""}[e["lean"]]
            if lean:
                s += " " + lean
            dl = e.get("depth_lean")
            n = e["upper"] + e["lower"]
            if dl == "upper":
                s += " " + pkk(f"Help is close: {e['upper']} of its {n} FV 45+ prospects are already in Double-A or Triple-A, more than most systems.",
                               "More upper-minors heavy than most, so reinforcements are near.",
                               f"Unusually close to the majors: {e['upper']} of {n} FV 45+ prospects are at Double-A or above.")
            elif dl == "lower":
                s += " " + pkk(f"Younger than most: {e['lower']} of its {n} FV 45+ prospects are still in A-ball or below, so the payoff is a few years out.",
                               "A young system by league standards; much of the talent is in the low minors, years away.",
                               f"Bottom-heavy for now: {e['lower']} of {n} FV 45+ prospects are below Double-A.")
            return s
        return dict(headline=pk(f"Farm system rankings: {f['month']}", "Ranking all 30 farm systems", f"Best farm systems in baseball, {f['month']}"),
                    dek="Every organization's pipeline, ranked by prospect value.", body=intro,
                    entries=[dict(e, blurb=blurb(e)) for e in ents])

    def k_team_prospects(self):
        f = self.f
        pk = self.pick
        T = nick(f["team"])
        ents = f["entries"]
        b = ents[0]
        intro = pk(f"The {f['team']}' top {len(ents)} prospects for {f['month']}, ranked by future value.",
                   f"Here's how we rank the {T}' prospects as of {f['month']}.")
        if f.get("farm_rank"):
            intro += " " + pk(f"The system ranks {ordinal(f['farm_rank'])} of {f['n_teams']} in our farm rankings, with {f['n100']} top-100 prospects.",
                              f"Overall the farm ranks {ordinal(f['farm_rank'])} in baseball ({f['n100']} in the top 100, {f['n45']} at FV 45+).")
        intro += "\n\n" + pk((f"**The headliner:** {b['player']} ({b['pos']}, {b['age']}), FV {b['fv']}, {a_an(b['role'])} with {a_an(b['ceiling_role'])} ceiling."
                              if b['role'] != b['ceiling_role'] else f"**The headliner:** {b['player']} ({b['pos']}, {b['age']}), FV {b['fv']}: {a_an(b['role'])}, and close to finished."),
                             f"**No. 1:** {b['player']}, FV {b['fv']}. The median outcome is {a_an(b['role'])}.")
        base = min((e["eta"] for e in ents if e.get("eta")), default=None)
        soon = [e for e in ents if e.get("eta") and base and e["eta"] <= base and e["fv"] >= 45]
        if soon:
            intro += "\n\n" + pk("**Close to helping:** ", "**Knocking on the door:** ") + join(f"{e['player']} ({e['pos']}, {e['level']})" for e in soon[:3]) + "."
        lotto = sorted([e for e in ents if e["pot"] - e["fv"] >= 15], key=lambda e: -e["pot"])
        if lotto:
            e = lotto[0]
            intro += "\n\n" + pk(f"**Lottery ticket:** {e['player']} has a {e['pot']} ceiling but a long road; FV {e['fv']}.",
                                 f"**Biggest upside:** {e['player']}, with {e['pot']} potential but only a {e['oa']} grade today.")
        return dict(headline=pk(f"{T} top {len(ents)} prospects: {f['month']}", f"Ranking the {T}' top prospects", f"{T} prospect rankings, {f['month']}"),
                    dek=f"{f['team']} · Future value rankings", body=intro,
                    entries=[dict(e, scout=scout_line(e), blurb=self._pros_blurb(e), current_team=f"{e['affiliate']} ({e['level']})") for e in ents])

    def k_prospect_risers(self):
        f = self.f
        pk = self.pick
        paras = [pk(f"Prospects move. Here's who has gained and lost the most future value since our {f['since']} look.",
                    f"Since {f['since']}, these prospects have seen the biggest changes in their scouting grades.")]
        if f["up"]:
            lines = []
            for e in f["up"]:
                ch = []
                if e["oa"] != e["was_oa"]:
                    ch.append(f"current grade {e['was_oa']} to {e['oa']}")
                if e["pot"] != e["was_pot"]:
                    ch.append(f"potential {e['was_pot']} to {e['pot']}")
                lines.append(f"- **{e['player']}** ({e['pos']}, {nick(e['team'])}): median {e['was_median']:.0f} to {e['median']:.0f}"
                             + (f" ({join(ch)})" if ch else "") + (f". {e['line']}" if e.get("line") else "") + ".")
            paras.append("### Risers\n" + "\n".join(lines))
        if f["down"]:
            lines = []
            for e in f["down"]:
                lines.append(f"- **{e['player']}** ({e['pos']}, {nick(e['team'])}): median {e['was_median']:.0f} to {e['median']:.0f}"
                             + (f", potential {e['was_pot']} to {e['pot']}" if e["pot"] != e["was_pot"] else "") + ".")
            paras.append("### Fallers\n" + "\n".join(lines))
        return dict(headline=pk("Prospect risers and fallers", "Stock up, stock down: prospect edition", "Whose prospect stock is moving?"),
                    dek="The biggest changes in future value.", body="\n\n".join(paras))

    def k_draft_board(self):
        f = self.f
        pk = self.pick
        ents = f["entries"]
        t = ents[0]
        intro = pk(f"Our {f['month']} big board for the {f['year']} draft: the top 50 amateurs, ranked by future value.",
                   f"The {f['year']} draft class, ranked. This is our {f['month']} big board.")
        intro += " " + pk(f"The pool has {f['n_pool']} players with scouting reports; {f['n55']} grade FV 55 or better and {f['n50']} at 50+.",
                          f"Of {f['n_pool']} draft-eligible players, {f['n50']} project as average big leaguers or better (FV 50+).")
        intro += "\n\n" + pk(f"**The top prospect:** {t['player']}, {a_an(str(t['age']))}-year-old {t['pos']}, FV {t['fv']} with a {t['ceiling']} ceiling.",
                             f"{t['player']} ({t['pos']}, {t['age']}) sits at No. 1 with FV {t['fv']}.")
        intro += " " + pk(f"The top 30 includes {f['pitchers']} pitchers and {f['young']} players 19 or younger.",
                          f"Of the top 30, {f['pitchers']} are pitchers; {f['young']} are 19 or younger.")
        intro += "\n\n*" + scale_note() + "*"
        return dict(headline=pk(f"{f['year']} draft big board: top 50 ({f['month']})", f"The {f['year']} draft class: our top 50", f"Big board: ranking the {f['year']} draft class"),
                    dek="The best amateurs in the next draft, by future value.", body=intro,
                    entries=[dict(e, scout=scout_line(e), blurb=self._pros_blurb(e, amateur=True),
                                  current_team=(f"from {e['born']}" if e.get("born") else "")) for e in ents])

    def k_mock_draft(self):
        f = self.f
        pk = self.pick
        ents = f["entries"]
        if f.get("final"):
            intro = pk(f"The {f['year']} draft is {f['draft_date']}. This is our last first-round mock before the picks are in.",
                       f"Our final mock before the {f['year']} draft ({f['draft_date']}): all {len(ents)} first-round picks.")
        else:
            intro = pk(f"Mock draft, {f['version']} edition: how the first round of the {f['year']} draft could go.",
                       f"It's early, but here's our {f['month']} first-round mock for {f['year']}.",
                       f"Projecting the first round of the {f['year']} draft ({f['month']} version).")
        if f.get("official"):
            intro += " " + (f"The order is OOTP's official draft order, compensation picks included. "
                            + (f"The first {f['n_made']} picks are already in; the rest is our projection. " if f.get("n_made") else "")
                            + "Each team takes the best player on our board unless a clear organizational need tips the scale.")
        else:
            intro += " " + (f"The order follows {f['order_basis']}, worst record first, with no lottery or compensation picks. "
                            "Each team takes the best player on our board unless a clear organizational need tips the scale.")
        t = ents[0]
        intro += "\n\n" + pk(f"**No. 1:** the {t['team']} take {t['player']} ({t['pos']}, FV {t['fv']}).",
                             f"With the top pick, the {nick(t['team'])} grab {t['player']}.")
        needs = [e for e in ents if e["why"] == "need"]
        if needs:
            intro += " " + pk(f"{len(needs)} teams pass on the top name available to fill a need.",
                              f"Need beats board {len(needs)} times in this mock.")
        mp = f.get("my_pick")
        if mp:
            intro += "\n\n" + pk(f"**The {nick(mp['team'])}** pick No. {mp['rank']} and land {mp['player']}, a {mp['pos']} with FV {mp['fv']}.",
                                 f"**For the {nick(mp['team'])}:** {mp['player']} at No. {mp['rank']}.")

        def blurb(e):
            pkk = self.pick
            s = self._pros_blurb(e, amateur=True)
            if e["why"] == "need":
                why = f"The organization ranks {ordinal(e['need_org'])} in {e['pos_group'].lower()} on the farm" if e.get("need_org") and e["need_org"] >= 20 else \
                      f"The big-league club ranks {ordinal(e['need_mlb'])} at the position" if e.get("need_mlb") else "It fills a need"
                s = pkk(f"Need over board: {why}, so they take him over {e['passed']['player']} (FV {e['passed']['fv']}). ",
                        f"{why}. That tips it over {e['passed']['player']}. ") + s
            elif e["why"] == "made":
                s = "The pick is in. " + s
            elif e["why"] == "upside":
                s = f"An upside swing over {e['passed']['player']}. " + s
            elif e["board_rank"] < e["rank"]:
                s = pkk(f"Value: No. {e['board_rank']} on our board falls to {e['rank']}. ", "Best player available. ") + s
            else:
                s = pkk("Best player available. ", "Straight off the top of the board. ", "") + s
            if e.get("why") != "made" and e.get("sign_level") in (1, 2):
                s += f" Signability is the catch: he's {e['sign']} for them" + (f", asking about ${e['demand'] / 1e6:.1f} million." if e.get("demand") else ".")
            return s
        if f.get("final"):
            return dict(headline=pk(f"Final {f['year']} mock draft: all {len(ents)} first-round picks", f"Final mock draft: who goes where on draft day",
                                    f"Draft eve: our last {f['year']} mock"),
                        dek=f"The first round as we see it going on {f['draft_date']}.", body=intro,
                        entries=[dict(e, scout=scout_line(e), blurb=blurb(e), current_team=f"No. {e['rank']}{' (comp)' if e.get('slot') else ''} · {e['team']}" + (f" ({e['team_record']})" if e.get('team_record') else "")) for e in ents])
        return dict(headline=pk(f"{f['year']} mock draft: {f['version']} edition", f"Mock draft {f['year']}: the first round ({f['month']})",
                                f"{f['year']} mock draft: who goes where"),
                    dek="A first-round projection based on our big board.", body=intro,
                    entries=[dict(e, scout=scout_line(e), blurb=blurb(e), current_team=f"No. {e['rank']}{' (comp)' if e.get('slot') else ''} · {e['team']}" + (f" ({e['team_record']})" if e.get('team_record') else "")) for e in ents])


    def k_draft_team_preview(self):
        f = self.f
        pk = self.pick
        T = nick(f["team"])
        paras = []
        if f.get("official") and f.get("all_picks"):
            ap = f["all_picks"]
            lst = join([f"No. {x['overall']}" + (" (a compensation pick)" if x["supplemental"] else f" ({ordinal(x['round'])} round)") for x in ap[:4]])
            s = f"Draft day is {f['draft_date']}. The {T}' first {len(ap[:4])} picks: {lst}."
            if f.get("missing"):
                s += " They have no " + join([f"{ordinal(r)}-round" for r in f["missing"]]) + f" pick{'s' if len(f['missing']) > 1 else ''}."
            paras.append(s)
            notes = []
            for c in f.get("comp_notes") or []:
                notes.append(f"the extra pick is compensation for losing {c['player']} in free agency" if c["received"]
                             else f"signing {c['player']} last winter cost them a pick")
            if notes:
                paras[-1] += " Per the front office: " + "; ".join(notes) + "."
        else:
            paras.append(pk(f"The {f['year']} draft is {f['draft_date']}, and the {T} pick No. {f['pick']} in the first round, "
                            f"slotted by last season's {f['record']} record.",
                            f"Draft day is {f['draft_date']}. The {T} are on the clock at No. {f['pick']} of {f['n_teams']}, "
                            f"where last season's {f['record']} finish put them."))
        m = f.get("mock")
        if m:
            s = f"Our final mock has them taking **{m['player']}** ({m['pos']}, age {m['age']}), FV {m['fv']} with a {m['ceiling']} ceiling."
            if m.get("why") == "need" and m.get("passed"):
                s += f" That's need over board: we have {m['passed']['player']} rated a bit higher."
            elif m.get("board_rank") and m["board_rank"] < f["pick"]:
                s += f" He's No. {m['board_rank']} on our board, so that would be value at {f['pick']}."
            if m.get("develop"):
                s += " " + m["develop"]
            if m.get("sign"):
                s += f" Signability: {m['sign']}" + (f" (asking about ${m['demand'] / 1e6:.1f} million)." if m.get("demand") else ".")
            more = [x for x in (f.get("mock_picks") or [])[1:]]
            if more:
                x = more[0]
                s += f" With No. {x['rank']}, we have them adding {x['player']} ({x['pos']}, FV {x['fv']})."
            paras.append(s)
        c = [x for x in f.get("candidates", []) if not m or x["pid"] != m["pid"]][:4]
        if c:
            paras.append("**Also in range:** " + "; ".join(
                f"{x['player']} ({x['pos']}, {x['age']}, FV {x['fv']}, board No. {x['rank']}"
                + (f", {x['sign']}" if x.get("sign") else "") + ")" for x in c)
                + ". Any of them could be there when the pick comes up.")
        if f.get("thin"):
            paras.append("**Where the system is thin:** " + join([f"{t['pos']} (ranked {ordinal(t['org_rank'])} of 30 farm systems)" for t in f["thin"]])
                         + ". The first pick is usually about the best player available, but later rounds tend to go to needs like these.")
        if f.get("deep"):
            paras.append("**Where they're deep:** " + join([f"{t['pos']} ({ordinal(t['org_rank'])})" for t in f["deep"]]) + ".")
        if f.get("farm"):
            paras.append(f"**The farm right now:** the {T}' top prospects are " + join(
                [f"{x['player']} ({x['pos']}, FV {x['fv']}{', ' + x['level'] if x.get('level') else ''})" for x in f["farm"][:4]]) + ".")
        if f.get("previous"):
            p0 = f["previous"][0]
            paras.append(f"For reference, their top pick in {p0['year']} was {p0['player']} ({p0['pos']}), taken No. {p0['overall']} overall.")
        return dict(headline=pk(f"{T} draft preview: who's in play at No. {f['pick']}", f"On the clock at No. {f['pick']}: the {T}' draft options",
                                f"{T} draft day primer: No. {f['pick']} pick"),
                    dek=f"What the {T} could do with their first pick on {f['draft_date']}.", body="\n\n".join(paras))


for _k, _v in vars(ProspectProse).items():
    if _k.startswith(("k_", "_pros_blurb")):
        setattr(Prose, _k, _v)
