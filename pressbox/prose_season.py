"""Writers for draft and preseason coverage (see stories_season.py for the facts each one gets)."""
from __future__ import annotations

from .prose import Prose, a_an, cap, join, nick, num_word, ordinal, plural, surname

TIER = {"superstar": "MVP-level superstar", "star": "All-Star", "allstar": "borderline All-Star", "regular": "everyday regular", "role": "role player", "longshot": "long shot"}


def _school(e):
    if e.get("source") == "college":
        return f"out of {e['school']}" if e.get("school") else "out of college"
    if e.get("source") == "high school":
        return f"a high schooler from {e['hometown']}" if e.get("hometown") else "out of high school"
    return ""


def _grade_word(g):
    return {"A": "an A", "A-": "an A-minus", "B+": "a B-plus", "B": "a B", "B-": "a B-minus", "C+": "a C-plus", "C": "a C", "D": "a D"}.get(g, g)


class SeasonProse:
    # ------------------------------------------------------------------ draft
    def _pick_note(self, e, short=False):
        pk = self.pick
        bits = []
        if e.get("pot"):
            tier = TIER.get(e["tier"], "")
            bits.append(pk(f"Scouts grade his potential at {e['pot']} on the 20-80 scale, the ceiling of {a_an(tier)}.",
                           f"His {e['pot']} potential grade projects {a_an(tier)} ceiling.",
                           f"The scouting report: {e['pot']} potential, {a_an(tier)} if it all comes together.") if tier else "")
            if e.get("oa") and e["oa"] <= 35 and e["pot"] >= 60:
                bits.append(pk("He's raw today, so this is a long-term bet.", "Expect a slow climb; the present tools are a ways off."))
            elif e.get("oa") and e["oa"] >= 45:
                bits.append(pk("He's already fairly polished and could move quickly.", "There's enough present ability to move fast."))
        sn = e.get("slot_norm")
        if sn and e.get("pot") and e.get("verdict") == "steal":
            bits.append(pk(f"Players taken around No. {e['rank']} in this draft usually grade about {sn} in potential; he's {a_an(str(e['pot']))}, so this is value.",
                           f"Value for the slot: {e['pot']} potential where picks near No. {e['rank']} usually bring about {sn}."))
        elif sn and e.get("pot") and e.get("verdict") == "reach":
            bits.append(pk(f"It's a reach for the slot: picks around No. {e['rank']} usually bring about {sn} potential, and he's {a_an(str(e['pot']))}.",
                           f"Some will call it a reach, since players taken near No. {e['rank']} usually grade around {sn} in potential and he's at {e['pot']}."))
        elif e.get("verdict") == "steal":
            best = "one of the top-rated talents in the class" if e["pot_rank"] <= 3 else f"the {ordinal(e['pot_rank'])}-best talent in the class"
            bits.append(pk(f"By the scouting grades he was {best}, so getting him at No. {e['rank']} looks like value.",
                           f"Value pick: his potential ranked {ordinal(e['pot_rank'])} in the class" + (" (tied)" if e['pot_rank'] <= 3 else "") + ", well above where he went."))
        elif e.get("verdict") == "reach":
            bits.append(pk(f"It's a reach on paper: his potential ranked only {ordinal(e['pot_rank'])} in the class.",
                           f"Some will call it a reach, since scouts had {e['pot_rank'] - 1} players with more upside."))
        if not short:
            o = e.get("org_rank_at_pos")
            m = e.get("mlb_rank_at_pos")
            if o and o >= 20:
                bits.append(pk(f"It fills a need: the farm system ranks {ordinal(o)} at his position.",
                               f"The {nick(e['team'])} needed this; their system was {ordinal(o)} at {e['position']}."))
            elif m and m >= 22:
                bits.append(f"The big-league club ranks {ordinal(m)} at {e['position']}, so there's a path.")
        if e.get("unsigned"):
            bits.append("He did not sign.")
        return " ".join(b for b in bits if b)

    def _pick_analysis(self, e, fit=True):
        """A pick card: who he is by his tools, how he fits the slot, the scouting grades, and what to watch."""
        pk = self.pick
        bits = []
        if e.get("profile"):
            bits.append(f"**{e['profile']}.** {e.get('profile_line') or ''}".strip())
        sn, pot = e.get("slot_norm"), e.get("pot")
        if sn and pot:
            if e.get("verdict") == "steal" or (e.get("surplus") or 0) >= 6:
                bits.append(pk(f"Value for the slot: {pot} potential where picks near No. {e['rank']} usually bring about {sn}.",
                               f"Players taken around No. {e['rank']} usually grade about {sn} in potential; he's {a_an(str(pot))}, so this is value."))
            elif e.get("verdict") == "reach" or (e.get("surplus") or 0) <= -6:
                bits.append(pk(f"A reach for the slot: picks around No. {e['rank']} usually bring about {sn} potential, and he's {a_an(str(pot))}.",
                               f"Some will call it a reach, since players taken near No. {e['rank']} usually grade around {sn} in potential and he's at {pot}."))
            else:
                bits.append(pk(f"About what the slot usually brings: {pot} potential against a norm of {sn} around No. {e['rank']}.",
                               f"Right in line with the slot ({pot} potential; picks near No. {e['rank']} usually bring about {sn})."))
        if e.get("fv"):
            line = f"FV {e['fv']}"
            if e.get("role"):
                line += f" ({e['role']})"
            line += f", {e['ceiling']} ceiling" if e.get("ceiling") else ""
            line += f", {str(e['risk']).lower()} risk" if e.get("risk") else ""
            line += f", ETA {e['eta']}" if e.get("eta") else ""
            bits.append(line + ".")
        elif pot:
            bits.append(f"{pot} potential, {e.get('oa')} now.")
        if e.get("watch"):
            w = e["watch"]
            bits.append(w if w.endswith(".") else w + ".")
        if fit:
            o, m = e.get("org_rank_at_pos"), e.get("mlb_rank_at_pos")
            if o and o >= 20:
                bits.append(f"It fills a need: the farm system ranks {ordinal(o)} at {e['position']}.")
            elif m and m >= 22:
                bits.append(f"The big-league club ranks {ordinal(m)} at {e['position']}, so there's a path.")
        if e.get("unsigned"):
            bits.append("He did not sign.")
        elif e.get("sign_level") and e["sign_level"] <= 2:
            d = f" (asking about ${e['demand'] / 1e6:.1f} million)" if e.get("demand") and e["demand"] >= 100000 else ""
            bits.append(f"Signing him won't be simple: OOTP lists him as {e['sign']}{d}.")
        return " ".join(b for b in bits if b)

    def k_draft(self):
        f = self.f
        pk = self.pick
        ents = f["entries"]
        intro = pk(f"The {f['year']} draft is in the books, {f['n_picks']} picks in all. ",
                   f"{f['n_picks']} players heard their names called in the {f['year']} draft. ")
        lean = "toward high schoolers" if f["hs"] > f["college"] else "toward college players"
        intro += pk(f"The first round leaned {lean} ({f['hs']} high school, {f['college']} college), and {f['pitchers']} of the {len(ents)} picks were pitchers. ",
                    f"Teams took {f['hs']} high schoolers and {f['college']} college players in round one, plus {f['pitchers']} pitchers. ")
        steals = [e for e in ents if e["verdict"] == "steal"]
        if steals:
            named = join(s["player"] + " at No. " + str(s["rank"]) for s in steals[:3])
            who = "he was" if len(steals[:3]) == 1 else "they were"
            intro += pk(f"The best value by the scouting grades: {named}. ",
                        f"Look for {join(s['player'] for s in steals[:3])} to outplay where {who} picked. ")
        reaches = [e for e in ents if e["verdict"] == "reach"]
        if reaches:
            intro += pk(f"The biggest reach: {reaches[0]['player']} at No. {reaches[0]['rank']}.",
                        f"The {nick(reaches[0]['team'])} took the biggest swing on {reaches[0]['player']} at No. {reaches[0]['rank']}.")
        intro += " Pick-by-pick analysis of the first round:"

        def blurb(e):
            head = cap(_school(e)) + "." if _school(e) else ""
            return (head + " " + self._pick_analysis(e)).strip()
        entries = [dict(e, blurb=blurb(e), current_team=f"No. {e['rank']} · {e['team']}") for e in ents]
        return dict(headline=pk(f"{f['year']} Draft: first-round tracker and analysis", f"Grading every first-round pick of the {f['year']} draft",
                                f"{f['year']} Draft: every first-round pick, analyzed"),
                    dek="Who went where, and what the scouting reports say.", body=intro, entries=entries)

    def k_draft_top_pick(self):
        f = self.f
        pk = self.pick
        e = f["pick"]
        T = nick(e["team"])
        P, Ln = e["player"], surname(e["player"])
        lede = pk(f"With the first pick of the {f['year']} draft, the {e['team']} selected {e['position']} {P}, {_school(e)}.",
                  f"The {T} went with {P} at No. 1 in the {f['year']} draft, a {e['age']}-year-old {e['position']} {_school(e)}.",
                  f"{P} is the first pick in the {f['year']} draft. The {e['team']} took the {e['age']}-year-old {e['position']} {_school(e)}.")
        paras = [lede]
        rec = f.get("team_record") or {}
        if rec.get("w") is not None:
            paras.append(pk(f"The pick was the reward for a hard season: the {T} went {rec['w']}-{rec['l']}.",
                            f"A {rec['w']}-{rec['l']} season earned the {T} the top selection."))
        note = self._pick_analysis(e)
        if note:
            paras.append(note if e.get("profile") else f"**{pk('The scouting report.', 'What they are getting.', 'The book on ' + Ln + '.')}** " + note)
        if e.get("source") == "college":
            paras.append(pk(f"As a college player, {Ln} could move quickly through the system.",
                            f"College experience should speed {Ln}'s path; a big-league debut within two or three years is realistic."))
        elif e.get("source") == "high school":
            paras.append(pk(f"At {e['age']}, {Ln} is a long-term project, but the upside is why he went first.",
                            f"High school picks take time. {Ln} is a bet on what he becomes in four or five years."))
        if f.get("next"):
            paras.append("**Next off the board:** " + join(f"{x['player']} ({x['position']}, {nick(x['team'])}) at No. {x['rank']}" for x in f["next"]) + ".")
        return dict(headline=pk(f"{T} take {P} with the No. 1 pick", f"{P} goes first overall to the {T}", f"No. 1: the {T} pick {P}"),
                    dek=f"The first pick of the {f['year']} draft.", body="\n\n".join(paras))

    def k_draft_grades(self):
        f = self.f
        pk = self.pick
        ents = f["entries"]
        intro = pk(f"Every team's {f['year']} draft class, graded. ", f"Draft grades are out for all {len(ents)} teams. ")
        intro += ("Grades are relative to draft position: every pick is measured against the potential players taken around that "
                  "slot usually have, with earlier picks counting a bit more. A team picking 30th isn't marked down for missing the "
                  "No. 1 talent, and a top-five pick has to land a top-five talent to grade well. "
                  if f.get("have_pot") else "Grades weigh where each club picked and how much upside it took. ")
        intro += pk(f"The {ents[0]['team']} lead the way; the {ents[-1]['team']} bring up the rear.",
                    f"Top of the class: the {ents[0]['team']}. Bottom: the {ents[-1]['team']}.")

        def blurb(e):
            pkk = self.pick
            b = e.get("best") or {}
            bits = [f"**Grade: {e['grade']}.**"]
            if b:
                bits.append(pkk(f"The prize is {b['player']} ({b['position']}, round {b['round']})" + (f", a {b['pot']}-potential {TIER.get(b['tier'], '')}" if b.get("pot") else "") + ".",
                                f"Best of the class: {b['player']} ({b['position']}), taken in round {b['round']}" + (f" with {b['pot']} potential." if b.get("pot") else ".")))
            mix = "college-heavy" if e["college"] > e["hs"] * 1.5 else "high-school-heavy" if e["hs"] > e["college"] * 1.5 else "balanced"
            bits.append(pkk(f"A {mix} class ({e['college']} college, {e['hs']} high school) with {e['pitchers']} pitchers among {e['n']} picks.",
                            f"{e['n']} picks: {e['college']} college, {e['hs']} high school, {e['pitchers']} pitchers."))
            bv, wv = e.get("best_value"), e.get("worst_value")
            if e.get("first_slot"):
                bits.append(f"First pick: No. {e['first_slot']}.")
            if bv and (bv.get("surplus") or 0) >= 5:
                bits.append(f"Best value: {bv['player']} at No. {bv['rank']}, {bv['pot']} potential where picks usually bring about {bv['slot_norm']}.")
            if wv and (wv.get("surplus") or 0) <= -8 and wv is not bv:
                bits.append(f"Biggest reach: {wv['player']} at No. {wv['rank']} ({wv['pot']} potential against a slot norm of {wv['slot_norm']}).")
            return " ".join(bits)
        return dict(headline=pk(f"{f['year']} draft grades for all 30 teams", f"Grading the {f['year']} draft, team by team",
                                f"Who won the {f['year']} draft?"),
                    dek="Every club's class, graded.", body=intro,
                    entries=[dict(e, blurb=blurb(e), team=e["team"]) for e in ents])

    def k_draft_class(self):
        f = self.f
        pk = self.pick
        T = nick(f["team"])
        first, best = f.get("first") or {}, f.get("best") or {}
        lede = pk(f"The {f['team']} added {f['n']} players in the {f['year']} draft, a class that grades out {_grade_word(f['grade'])}, {ordinal(f['grade_rank'])} of {f['n_teams']}.",
                  f"{f['n']} picks, {_grade_word(f['grade'])} grade ({ordinal(f['grade_rank'])} in baseball): that's the {T}' {f['year']} draft.",
                  f"How did the {T} do in the {f['year']} draft? Our grade: {f['grade']}, {ordinal(f['grade_rank'])} of {f['n_teams']}, across {f['n']} picks.")
        paras = [lede]
        if first:
            p = pk(f"**The first pick.** {first['player']}, {a_an(str(first['age']))}-year-old {first['position']}, {_school(first)}, went at No. {first['rank']}.",
                   f"**Round {first['round']}.** It started with {first['player']} ({first['position']}, {first['age']}), {_school(first)}, at No. {first['rank']}.")
            paras.append(p + " " + self._pick_note(first))
        if best and best.get("player") != first.get("player"):
            paras.append(pk(f"**The best prospect.** By the scouting grades the jewel of the class is {best['player']}, a round-{best['round']} {best['position']}"
                            + (f" with {best['pot']} potential." if best.get("pot") else "."),
                            f"**Upside play.** {best['player']} ({best['position']}, round {best['round']}) has the highest ceiling of the group"
                            + (f", {best['pot']} potential." if best.get("pot") else ".")))
        lean = ("leaned on college players" if f["college"] > f["hs"] * 1.5 else "leaned on high schoolers" if f["hs"] > f["college"] * 1.5
                else "split it between college and high school")
        paras.append(pk(f"**The approach.** The {T} {lean}: {f['college']} college players and {f['hs']} high schoolers, with {f['pitchers']} pitchers among the {f['n']} picks.",
                        f"**The mix.** {f['college']} college players, {f['hs']} high schoolers; {f['pitchers']} of the {f['n']} picks were pitchers."))
        thin = f.get("thin_spots") or []
        if thin:
            drafted_pos = {p["position"] for p in f["picks"]}
            hit = [t for t in thin if t["pos"] in drafted_pos or (t["pos"] == "RP" and drafted_pos & {"RP", "CL"})]
            miss = [t for t in thin if t not in hit]
            if hit:
                paras.append(pk(f"They addressed thin spots in the system at {join(t['pos'] for t in hit)}.",
                                f"Need met: the farm was weak at {join(t['pos'] for t in hit)}, and the draft added help there."))
            if miss:
                paras.append(pk(f"The system is still thin at {join(t['pos'] for t in miss)}.",
                                f"One thing they didn't fix: organizational depth at {join(t['pos'] for t in miss)}."))
        if f.get("steals"):
            s = f["steals"][0]
            paras.append(pk(f"**Value pick.** {s['player']} at No. {s['rank']} could be the steal of the class.",
                            f"**Sleeper.** Watch {s['player']}, taken at No. {s['rank']} despite top-of-the-class potential."))
        if f.get("unsigned"):
            paras.append(f"**Unsigned:** {join(f['unsigned'])}.")
        cards = f.get("cards")
        if cards:
            paras.append("**Pick by pick.** Each card below has the scouting grades and what has to develop.")
        else:
            rows = []
            for e in f["picks"][:10]:
                rows.append(f"- Round {e['round']}, No. {e['rank']}: **{e['player']}**, {e['position']}, {e['age']}, {_school(e)}"
                            + (f" (potential {e['pot']})" if e.get("pot") else ""))
            paras.append("**The class**\n" + "\n".join(rows))

        def card(e):
            head = cap(_school(e)) + "." if _school(e) else ""
            return (head + " " + self._pick_analysis(e)).strip()
        entries = [dict(e, blurb=card(e), current_team=f"Round {e['round']} · No. {e['rank']} overall") for e in cards or []]
        return dict(entries=entries, headline=pk(f"{T} draft review: grading the {f['year']} class", f"Inside the {T}' {f['year']} draft class",
                                f"The {T}' {f['year']} draft: {f['grade']} grade, led by {(best or first).get('player', 'a deep class')}"),
                    dek=f"{f['team']} · {f['year']} draft", body="\n\n".join(paras))

    def k_draft_steals(self):
        f = self.f
        pk = self.pick
        intro = pk(f"Not every star is a first-rounder. These are the best players in the majors this season who were drafted in the fourth round or later.",
                   f"The draft is an inexact science. Proof: {f['total']} big leaguers drafted in round four or later were worth at least 2 WAR this season. Here are the best.")

        def blurb(e):
            return self.pick(f"Round {e['round']}, {e['draft_year']} ({ordinal(e['pick'])} pick of the round). {e['war']} WAR this season.",
                             f"A {ordinal(e['round'])}-round pick in {e['draft_year']}, now worth {e['war']} WAR.")
        return dict(headline=pk("The best late-round draft finds in baseball", "Diamonds in the rough: the best late-round picks",
                                "Drafted late, playing great"),
                    dek=f"Mid- and late-round picks who became big leaguers, {f['season']}.", body=intro,
                    entries=[dict(e, blurb=blurb(e), current_team=e["team"]) for e in f["entries"]])

    # ------------------------------------------------------------------ preseason
    def k_predictions(self):
        f = self.f
        pk = self.pick
        paras = [pk(f"Opening Day is near, and OOTP's projection system has spoken. Here is how it sees the {f['year']} season, with our take.",
                    f"Every spring brings optimism. The projections bring perspective. Here's what they say about {f['year']}.",
                    f"The {f['year']} projections are out. Some will look smart in October; some won't. Our read on the numbers:")]
        t = f["top"]
        paras.append(pk(f"The favorite: the {t['team']}, projected for {t['w']} wins, the most in baseball.",
                        f"The {t['team']} enter as the team to beat, with a projected {t['w']} wins."))
        divs = []
        for d in f["divisions"]:
            ts = d["teams"]
            lead = ts[0]
            gap = lead["w"] - ts[1]["w"] if len(ts) > 1 else 0
            line = f"**{d['division']}.** " + ", ".join(f"{x['team']} {x['w']}-{162 - x['w']}" for x in ts) + ". "
            if gap >= 6:
                line += pk(f"The {nick(lead['team'])} are clear favorites.", f"It's the {nick(lead['team'])}' division to lose.")
            elif gap <= 2:
                line += pk(f"Expect a race: {join(nick(x['team']) for x in ts[:3])} are separated by a handful of wins.",
                           "Too close to call.")
            else:
                line += pk(f"The {nick(lead['team'])} have the edge, but it's no lock.", f"Advantage {nick(lead['team'])}.")
            divs.append(line)
        paras.append("### Division by division\n\n" + "\n\n".join(divs))
        if f.get("risers") or f.get("fallers"):
            bits = []
            if f.get("risers"):
                bits.append("**On the rise:** " + "; ".join(f"the {x['team']}, from {x['last_w']} wins to a projected {x['w']} (+{x['delta']})" for x in f["risers"]) + ".")
            if f.get("fallers"):
                bits.append("**Headed the wrong way:** " + "; ".join(f"the {x['team']}, from {x['last_w']} wins to {x['w']} ({x['delta']})" for x in f["fallers"]) + ".")
            paras.append("### Risers and fallers\n\n" + "\n\n".join(bits))
        bo, bp = f["best_offense"], f["best_pitching"]
        paras.append(pk(f"The projected best lineup belongs to the {bo['team']} ({bo['rs']} runs); the best staff to the {bp['team']} ({bp['ra']} runs allowed, {bp['era']} ERA).",
                        f"Best offense on paper: {bo['team']}, {bo['rs']} projected runs. Best pitching: {bp['team']}, {bp['era']} ERA."))
        aw = []
        if f.get("hitters"):
            h = f["hitters"]
            aw.append(pk(f"**MVP watch.** The projections like {h[0]['name']} ({h[0]['team']}): .{str(h[0].get('avg', ''))[2:5]} with {int(h[0].get('hr') or 0)} homers. "
                         f"Also in the mix: {join(x['name'] + ' (' + x['team'] + ')' for x in h[1:4])}.",
                         f"**MVP picks.** {h[0]['name']} ({h[0]['team']}) tops the projected hitters, followed by {join(x['name'] for x in h[1:4])}."))
        if f.get("pitchers"):
            p = f["pitchers"]
            aw.append(pk(f"**Cy Young watch.** {p[0]['name']} ({p[0]['team']}) projects for a {p[0].get('era', 0):.2f} ERA and {int(p[0].get('k') or 0)} strikeouts. "
                         f"Contenders: {join(x['name'] for x in p[1:4])}.",
                         f"**Cy Young picks.** {p[0]['name']} leads the projected arms ({p[0].get('era', 0):.2f} ERA); {join(x['name'] for x in p[1:4])} follow."))
        if aw:
            paras.append("### Award watch\n\n" + "\n\n".join(aw))
        mt = f.get("my_team")
        if mt:
            paras.append(f"### The {nick(mt['team'])}\n\n" + self._preview_take(mt))
        paras.append("*Projections come from OOTP's preseason prediction report; analysis and comparisons are ours.*")
        return dict(headline=pk(f"{f['year']} predictions: the favorites, the sleepers and the award picks",
                                f"Our {f['year']} MLB predictions", f"{f['year']} season predictions, division by division"),
                    dek="What the projections say, and what we think.", body="\n\n".join(paras))

    def _preview_take(self, f):
        pk = self.pick
        T = nick(f["team"])
        bits = [pk(f"Projected for {f['w']}-{f['l']}, {ordinal(f['div_rank'])} in the {f['division']}.",
                   f"The projection: {f['w']} wins, {ordinal(f['div_rank'])} in the {f['division']}.")]
        last = f.get("last") or {}
        if last.get("w") is not None and f.get("delta") is not None:
            d = f["delta"]
            bits.append(f"That's {abs(d)} {'more' if d > 0 else 'fewer'} wins than last season's {last['w']}" + ("" if last.get("actual") else " (estimated from runs)") + "." if d else "Same as last season.")
        return " ".join(bits)

    def k_season_preview(self):
        f = self.f
        pk = self.pick
        T = nick(f["team"])
        y = f["year"]
        d, w = f.get("delta"), f["w"]
        if f["div_rank"] == 1 and f["w_rank"] <= 3:
            head = pk(f"{T} {y} preview: the team to beat", f"{y} {T} preview: built to win now", f"Why the {T} are {y} favorites")
        elif f["div_rank"] == 1:
            head = pk(f"{T} {y} preview: division favorites", f"{y} {T} preview: top of the {f['division'].split()[-1]}")
        elif w >= 84:
            head = pk(f"{T} {y} preview: in the hunt", f"{y} {T} preview: a contender with questions")
        elif w >= 76:
            head = pk(f"{T} {y} preview: a team in the middle", f"{y} {T} preview: what has to go right")
        else:
            head = pk(f"{T} {y} preview: a building year", f"{y} {T} preview: patience required")
        paras = [pk(f"The {f['team']} open {y} projected for {f['w']}-{f['l']}, {ordinal(f['div_rank'])} in the {f['division']}.",
                    f"Projection for the {y} {f['team']}: {f['w']} wins and a {ordinal(f['div_rank'])}-place finish in the {f['division']}.",
                    f"{f['w']}-{f['l']}. That's where the projections have the {f['team']} in {y}, {ordinal(f['div_rank'])} in the {f['division']}.")]
        last = f.get("last") or {}
        if last.get("w") is not None and d is not None:
            src = "" if last.get("actual") else " (estimated from last year's runs)"
            if d >= 5:
                paras[0] += pk(f" That's a {d}-win jump from last season's {last['w']}{src}.", f" They won {last['w']} last year{src}, so the arrow is pointing up.")
            elif d <= -5:
                paras[0] += pk(f" That's {abs(d)} fewer wins than last season's {last['w']}{src}.", f" After {last['w']} wins last year{src}, the projections see a step back.")
            else:
                paras[0] += f" About where they were last season ({last['w']} wins{src})."
        paras.append(pk(f"**How they'll win.** A projected {f['rs']} runs scored ({ordinal(f['rs_rank'])}) and {f['ra']} allowed ({ordinal(f['ra_rank'])}), with a {f['era']} team ERA.",
                        f"**The formula.** The offense projects {ordinal(f['rs_rank'])} in runs ({f['rs']}), the pitching {ordinal(f['ra_rank'])} in runs allowed ({f['ra']})."))
        mv = f.get("moves") or {}
        if mv.get("added") or mv.get("lost"):
            bits = []
            if mv.get("added"):
                bits.append(pk("They added ", "In: ") + join(f"{x['name']} ({x['pos']}, {x['war']} WAR last year)" for x in mv["added"][:3]) + ".")
            if mv.get("lost"):
                bits.append(pk("They lost ", "Out: ") + join(f"{x['name']} ({x['pos']}, {x['war']} WAR)" for x in mv["lost"][:3]) + ".")
            net = sum(x["war"] for x in mv.get("added", [])) - sum(x["war"] for x in mv.get("lost", []))
            if abs(net) >= 2:
                bits.append(pk(f"By last season's numbers that's a net {'gain' if net > 0 else 'loss'} of about {abs(round(net, 1))} WAR.",
                               f"On paper, the offseason {'added' if net > 0 else 'cost them'} roughly {abs(round(net, 1))} WAR."))
            paras.append(f"**{pk('The offseason.', 'Comings and goings.', 'What changed.')}** " + " ".join(bits))
        if f.get("strengths"):
            paras.append(f"**{pk('Strengths.', 'Where they are strong.', 'The best of the roster.')}** "
                         + join(f"{s['pos']} ({s['player']}, {ordinal(s['rank'])} in MLB)" for s in f["strengths"]) + ".")
        if f.get("weaknesses"):
            paras.append(f"**{pk('Question marks.', 'Weak spots.', 'What could hold them back.')}** "
                         + join(f"{s['pos']} ({ordinal(s['rank'])})" for s in f["weaknesses"]) + pk(" rank near the bottom of the league.", " are among the weakest units in baseball."))
        if f.get("bounce_back"):
            e = f["bounce_back"][0]
            stat = f"a {e['actual']} wOBA against a {e['expected']} xwOBA" if e["kind"] == "bat" else f"{a_an(e['actual'])} ERA against {a_an(e['expected'])} xERA"
            paras.append(pk(f"**Bounce-back candidate.** {e['name']} had {stat} last season; the expected stats say better days are ahead.",
                            f"**Due for better luck.** {e['name']} was unlucky last year ({stat})."))
        if f.get("regress"):
            e = f["regress"][0]
            stat = f"a {e['actual']} wOBA but a {e['expected']} xwOBA" if e["kind"] == "bat" else f"{a_an(e['actual'])} ERA but {a_an(e['expected'])} xERA"
            paras.append(pk(f"**Regression watch.** {e['name']} posted {stat} last season.",
                            f"**Can it last?** {e['name']} outran his expected stats last year ({stat})."))
        if f.get("prospects"):
            p = f["prospects"][0]
            paras.append(pk(f"**Prospect to watch.** {p['name']} ({p['pos']}) is one of the top prospects at his position in baseball ({ordinal(p['rank'])}).",
                            f"**On the farm.** Keep an eye on {p['name']}, ranked {ordinal(p['rank'])} among {p['pos']} in the game."))
        riv = f.get("division_rivals") or []
        if riv:
            paras.append("**The division (projected):** " + ", ".join(f"{r['team']} {r['w']}-{r['l']}" for r in riv) + ".")
        if f["div_rank"] == 1:
            bl = pk("Anything short of a division title would be a disappointment.", "October is the expectation.")
        elif w >= 84:
            bl = pk("A wild-card push is realistic; a division title would take some luck.", "They'll be in the race; the margins will decide it.")
        elif w >= 76:
            bl = pk("They need a lot to break right to play in October.", "A .500 season is the baseline; anything more is a bonus.")
        else:
            bl = pk("Development matters more than the standings this year.", "Watch the young players; the wins will come later.")
        paras.append(f"**Bottom line.** {bl}")
        return dict(headline=head, dek=pk(f"{f['team']} {y} season preview.", f"Everything you need to know about the {y} {T}."),
                    body="\n\n".join(paras))

    def k_preseason_rankings(self):
        f = self.f
        pk = self.pick
        ents = f["entries"]
        intro = pk(f"Before a pitch is thrown in {f['year']}, here's how we rank all {len(ents)} teams, based on the projections, the offseason and the roster.",
                   f"Preseason power rankings for {f['year']}: projections, offseason moves and roster strength, all in one list.")

        def blurb(e):
            pkk = self.pick
            bits = []
            last = e.get("last") or {}
            if last.get("w") is not None and e.get("delta") is not None:
                bits.append(pkk(f"Last year: {last['w']} wins.", f"{last['w']} wins a year ago.") + (f" ({e['delta']:+d})" if e["delta"] else ""))
            if e.get("strengths"):
                s = e["strengths"][0]
                bits.append(pkk(f"Best unit: {s['pos']} ({ordinal(s['rank'])}).", f"Strength: {s['pos']}, led by {s['player']}."))
            if e.get("weaknesses"):
                s = e["weaknesses"][0]
                bits.append(pkk(f"Weak spot: {s['pos']} ({ordinal(s['rank'])}).", f"Concern: {s['pos']}."))
            mv = e.get("moves") or {}
            if mv.get("added"):
                bits.append(f"Added {mv['added'][0]['name']}.")
            bits.append(f"Projected {ordinal(e['rs_rank'])} in runs, {ordinal(e['ra_rank'])} in runs allowed.")
            return " ".join(bits)
        return dict(headline=pk(f"{f['year']} preseason power rankings", f"Preseason power rankings: all 30 teams for {f['year']}"),
                    dek="Where every team stands before Opening Day.", body=intro,
                    entries=[dict(e, blurb=blurb(e)) for e in ents])

    def k_projection_check(self):
        f = self.f
        pk = self.pick
        ents = f["entries"]
        over = [e for e in ents if e["diff"] >= 5]
        under = [e for e in ents if e["diff"] <= -5][::-1]
        if f["final"]:
            intro = pk(f"Back in spring, the projections made their calls for {f['season']}. Now the results are in. How did they do?",
                       f"Every preseason projection is a guess. Here's how this year's held up.")
            mae = sum(abs(e["diff"]) for e in ents) / len(ents)
            intro += " " + pk(f"On average the projections missed by {mae:.1f} wins per team.", f"The average miss: {mae:.1f} wins.")
        else:
            intro = pk(f"{f['games']} games in, who's beating the preseason projections and who's falling short? Teams are listed by their pace against the projection.",
                       f"A progress report: each team's win pace against its preseason projection, after {f['games']} games.")
        if over:
            intro += "\n\n" + pk(f"**Biggest surprise:** the {over[0]['team']}, projected for {over[0]['proj_w']} wins and "
                                 + (f"finishing with {over[0]['w']}." if f["final"] else f"on pace for {over[0]['pace']}."),
                                 f"**Overachievers:** " + join(f"the {e['team']} (+{e['diff']})" for e in over[:3]) + ".")
        if under:
            intro += "\n\n" + pk(f"**Biggest disappointment:** the {under[0]['team']}, projected for {under[0]['proj_w']} and "
                                 + (f"finishing with {under[0]['w']}." if f["final"] else f"on pace for {under[0]['pace']}."),
                                 f"**Falling short:** " + join(f"the {e['team']} ({e['diff']})" for e in under[:3]) + ".")

        def blurb(e):
            pkk = self.pick
            s = (f"Projected {e['proj_w']}-{e['proj_l']}; " + (f"finished {e['w']}-{e['l']}" if e["final"] else f"{e['w']}-{e['l']}, on pace for {e['pace']} wins")
                 + f" ({e['diff']:+d}).")
            if e.get("rs") is not None:
                ro, rp = e["rs"] - e["proj_rs"], e["ra"] - e["proj_ra"]
                if abs(ro) >= 40 or abs(rp) >= 40:
                    why = []
                    if abs(ro) >= 40:
                        why.append(f"the offense {'scored' if e['final'] else 'is on pace to score'} {abs(ro)} runs {'more' if ro > 0 else 'fewer'} than projected")
                    if abs(rp) >= 40:
                        why.append(f"the pitching {'allowed' if e['final'] else 'is on pace to allow'} {abs(rp)} {'more' if rp > 0 else 'fewer'} runs than projected")
                    s += " " + pkk("Why: ", "The story: ") + join(why) + "."
            return s
        return dict(headline=pk(f"How the {f['season']} projections held up" if f["final"] else "Beating the projections: who's ahead, who's behind",
                                f"Projection report card: {f['season']}" if f["final"] else f"{f['season']} projections check-in"),
                    dek="Preseason projections against reality.", body=intro,
                    entries=[dict(e, blurb=blurb(e), record=f"{e['w']}-{e['l']}") for e in ents])


for _k, _v in vars(SeasonProse).items():
    if _k.startswith(("k_", "_pick_note", "_pick_analysis", "_preview_take")):
        setattr(Prose, _k, _v)
