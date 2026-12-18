"""Analysis-driven versions of the main article types: season reviews, power rankings, player features,
awards, trades, signings, rumors, the xStats column, plus extra context for recaps, injuries, leaders,
notebooks and the trade and free-agent boards."""
from __future__ import annotations

import re

from . import commentary as C
from .prose import Prose, a_an, cap, join, nick, num_word, ordinal, plural, season_line

_orig = {k: getattr(Prose, k) for k in ("k_recap", "k_injury", "k_leaders", "k_notebook", "k_fa_board", "k_award",
                                         "k_trade", "k_signing", "k_rumor", "k_spotlight", "k_outlook", "k_power_rankings",
                                         "k_trade_board", "k_honors", "k_feat")
         if hasattr(Prose, k)}


def _but(sentence, pick=lambda *a: a[0]):
    """'The bullpen ...' -> 'But the bullpen ...'; leaves names capitalized."""
    first = sentence.split(" ", 1)[0]
    if first in ("The", "A", "An", "Their", "They", "Run", "Only", "Too", "Late", "Home", "On", "Close", "Tight",
                 "Scoring", "Relief", "Starters", "Pitching", "Few", "For", "At", "One", "Bad", "Expect", "By"):
        sentence = sentence[0].lower() + sentence[1:]
    return pick("But ", "Still, ", "On the other hand, ") + sentence


def _insert(out: dict, paras, at=1):
    body = out["body"].split("\n\n")
    body[at:at] = [p for p in paras if p]
    out["body"] = "\n\n".join(body)
    return out



def _tense(f) -> str:
    """'present' while the season is on (judged from the story's own facts), else 'past'."""
    if "offseason" in f:
        return "past" if f["offseason"] else "present"
    for t in [f.get("team")] + list(f.get("teams") or []):
        st = t.get("standing") if isinstance(t, dict) else None
        if st and st.get("games_left") is not None:
            return "present" if st["games_left"] > 0 else "past"
    return "past"

class AnalysisProse:
    # ------------------------------------------------------------------ season in review
    def k_outlook(self):
        f = self.f
        p = f.get("profile")
        if not p:
            return _orig["k_outlook"](self)
        pk = self.pick
        T = nick(f["team"])
        st = f.get("standing") or {}
        notes = C.team_notes(p, T, pk)
        ps = p.get("postseason")
        pc = C.pct(p["record"])
        if ps and ps.get("champion"):
            head = pk(f"Champions: how the {T} won it all", f"{T} season review: a title run to remember",
                      f"How the {T} built a champion")
        elif ps:
            head = pk(f"{T} season review: {p['record']}, then an October exit", f"Why the {T}' season ended in the {ps['eliminated_in']}",
                      f"{T} review: a playoff team, and what's missing")
        elif pc >= .52:
            head = pk(f"{T} season review: good, not good enough", f"The {T} won {p['w']}. Why wasn't it enough?",
                      f"So close: inside the {T}' {p['record']} season")
        elif pc >= .47:
            head = pk(f"{T} season review: stuck in the middle", f"{T} {f['season']}: a .500 team looking for an identity",
                      f"The {T} were average in {f['season']}. Here's why.")
        else:
            head = pk(f"{T} season review: a year to rebuild from", f"What went wrong for the {T} in {f['season']}",
                      f"Picking up the pieces: the {T}' {p['record']} season")
        place = ordinal(st.get("division_rank", 0))
        gb = f" and {st['games_back']:g} games out" if st.get("games_back") else " as division champions"
        lede = pk(f"The {f['team']} finished {p['record']}, {place} in the {st.get('division', 'division')}{gb}, with a {p['rd']:+d} run differential.",
                  f"{p['record']}. {cap(place)} in the {st.get('division', 'division')}{gb}. A {p['rd']:+d} run differential. That's the {f['season']} {f['team']} in brief.",
                  f"The {f['team']}' {f['season']} ended at {p['record']}, {place} in the {st.get('division', 'division')}{gb} ({p['rd']:+d} in run differential).")
        lede += " " + C.postseason_sentence(p, T, pk)
        paras = [lede.strip(), C.contributors_sentence(p, T, pk)]
        h_good = pk("What went right.", "What worked.", "The good.")
        h_bad = pk("What went wrong.", "What didn't.", "The bad.")
        h_ctx = pk("Under the hood.", "Beneath the surface.", "The fine print.")
        if notes["good"]:
            paras.append(f"**{h_good}** " + " ".join(notes["good"][:4]))
        if notes["bad"]:
            paras.append(f"**{h_bad}** " + " ".join(notes["bad"][:4]))
        if notes["ctx"]:
            paras.append(f"**{h_ctx}** " + " ".join(notes["ctx"][:4]))
        nums = []
        for lab, key, rk in (("Runs scored", "rs", "rs_rank"), ("Runs allowed", "ra", "ra_rank"), ("Team OPS", "ops", "ops_rank"),
                             ("Team ERA", "era", "era_rank"), ("Rotation ERA", "rotation_era", "rotation_rank"),
                             ("Bullpen ERA", "bullpen_era", "bullpen_rank"), ("Home runs", "hr", "hr_rank"), ("Stolen bases", "sb", "sb_rank")):
            if p.get(key) is not None and p.get(rk):
                nums.append(f"- {lab}: {p[key]} ({ordinal(p[rk])})")
        x = p.get("x") or {}
        if x.get("team_woba"):
            nums.append(f"- Regulars' wOBA / xwOBA: {x['team_woba']} / {x['team_xwoba']}")
        if p.get("pyth_w"):
            nums.append(f"- Expected record from run differential: {p['pyth_w']}-{games(p['record']) - p['pyth_w']}")
        for lab, key in (("One-run games", "one_run"), ("Extra innings", "extra_innings"), ("First half / second half", None),
                         ("Best month", "best_month"), ("Worst month", "worst_month")):
            if key is None and p.get("first_half"):
                nums.append(f"- {lab}: {p['first_half']} / {p['second_half']}")
            elif key and isinstance(p.get(key), dict):
                nums.append(f"- {lab}: {p[key]['month']} ({p[key]['record']})")
            elif key and p.get(key):
                nums.append(f"- {lab}: {p[key]}")
        if nums:
            paras.append("**By the numbers**\n" + "\n".join(nums))
        tc = p.get("top_contributors") or []
        if tc:
            a = tc[0]
            mvp = f"**{pk('Team MVP', 'Most valuable', 'The standout')}: {a['name']}.** He {season_line(a['line'])}."
            paras.append(mvp)
        ahead = []
        if f.get("free_agents_lost"):
            lost = join(f"{x['name']} ({x['pos']}, {x['war']} WAR)" for x in f["free_agents_lost"])
            ahead.append(pk(f"They've already lost {lost} to free agency.", f"Free agency has already cost them {lost}.",
                            f"{lost} {'is' if len(f['free_agents_lost']) == 1 else 'are'} gone to free agency."))
        if f.get("payroll"):
            ahead.append(pk(f"Payroll stands at {f['payroll']}", f"They're carrying a {f['payroll']} payroll")
                         + (f" ({ordinal(p['payroll_rank'])} in MLB)" if p.get("payroll_rank") else "")
                         + (f", with {f['committed_next_year']} already committed for next season." if f.get("committed_next_year") not in (None, "$0") else "."))
        if f.get("top_prospects"):
            ahead.append(pk("Help could come from the farm: ", "The system offers some reinforcements: ", "Keep an eye on the prospects: ")
                         + join(f"{x['name']} ({x['pos']}, {x['age']})" for x in f["top_prospects"]) + ".")
        w = C.window_sentence(p, T, pk)
        if w:
            ahead.append(w)
        if ahead:
            paras.append(f"**{pk('The offseason.', 'What comes next.', 'Looking ahead.')}** " + " ".join(ahead))
        shop = C.targets_paragraph(f.get("targets") or [], T, pk, offseason=True)
        if shop:
            paras.append(f"**{pk('The shopping list.', 'Filling the holes.', 'Where to upgrade.')}** " + shop)
        elif f.get("needs"):
            paras.append(f"The biggest holes, by this year's production, are at {join(f['needs'])}.")
        paras.append(f"**Bottom line.** {C.verdict(p, pk)}")
        return dict(headline=head, dek=pk(f"{f['team']}: what went right, what went wrong, and what's next.",
                                          f"A look back at the {T}' {f['season']}, and the road ahead.",
                                          f"Inside the {T}' season: the numbers, the analysis and the offseason plan."),
                    body="\n\n".join(x for x in paras if x))

    # ------------------------------------------------------------------ power rankings
    def k_power_rankings(self):
        out = _orig["k_power_rankings"](self)
        f = self.f
        pk = self.pick
        top = f["entries"][0]
        if f.get("offseason"):
            out["body"] = pk(f"The season's over, so this is the final word: where all {len(f['entries'])} clubs stand, weighing final "
                             f"record, run differential and how they finished. The {top['team']} ({top['record']}) top the list. "
                             "Each team's capsule covers who carried them, what the numbers say, and how it ended.",
                             f"One last ranking before the hot stove heats up. The {top['team']} ({top['record']}) finish on top; "
                             f"below, all {len(f['entries'])} teams, with the players who mattered and the numbers that explain them.")

        def blurb(e, i):
            p = e.get("profile")
            if not p:
                return ""
            T = nick(e["team"])
            notes = C.team_notes(p, T, pk)
            bits = []
            tc = p.get("top_contributors") or []
            if tc:
                bits.append(pk(f"{tc[0]['name']} ({tc[0]['war']} WAR)" + (f" and {tc[1]['name']} ({tc[1]['war']})" if len(tc) > 1 else "")
                               + pk(" led the way.", " carried the load.", " set the tone."),
                               f"It starts with {tc[0]['name']}, worth {tc[0]['war']} WAR" + (f", and {tc[1]['name']} ({tc[1]['war']})." if len(tc) > 1 else "."),
                               f"{tc[0]['name']} was the engine ({tc[0]['war']} WAR)" + (f", with {tc[1]['name']} ({tc[1]['war']}) close behind." if len(tc) > 1 else ".")))
            if notes["good"]:
                bits.append(notes["good"][0])
            if notes["bad"]:
                bits.append(_but(notes["bad"][0], pk) if notes["good"] else notes["bad"][0])
            if notes["ctx"]:
                bits.append(pk(*notes["ctx"][:2]))
            ps = C.postseason_sentence(p, T, pk)
            if ps and f.get("offseason"):
                bits.append(ps)
            return " ".join(bits[:5])

        def move_note(e):
            m, was, T = e.get("move"), e.get("was"), nick(e["team"])
            if m is None or not was:
                return ""
            if m >= 5:
                return pk(f"Up {m} spots from No. {was}.", f"A big climb, from {was} to {e['rank']}.", f"The {T} jump {m} places.")
            if m > 0:
                return pk(f"Up from No. {was}.", f"Up {m}.", f"Climbs from {was}.")
            if m <= -5:
                return pk(f"Down {-m} from No. {was}.", f"A hard fall, from {was} to {e['rank']}.", f"The {T} tumble {-m} spots.")
            if m < 0:
                return pk(f"Down from No. {was}.", f"Slips {-m}.", f"Was No. {was}.")
            return pk(f"Holds at No. {e['rank']}.", "No change.", "Same spot as last week.")

        def full(e, i):
            b = blurb(e, i) or (_orig_blurbs[i] if i < len(_orig_blurbs) else "")
            mv = move_note(e)
            return (mv + " " + b).strip() if mv else b
        _orig_blurbs = [x.get("blurb", "") for x in out.get("entries", [])]
        out["entries"] = [dict(e, blurb=full(e, i)) for i, e in enumerate(f["entries"])]
        if f.get("has_prev") and not f.get("offseason"):
            ents = f["entries"]
            up = sorted([e for e in ents if (e.get("move") or 0) >= 3], key=lambda e: -e["move"])
            down = sorted([e for e in ents if (e.get("move") or 0) <= -3], key=lambda e: e["move"])
            bits = []
            if top.get("was") == 1:
                bits.append(pk(f"The {nick(top['team'])} stay on top.", f"No change at No. 1: still the {nick(top['team'])}."))
            elif top.get("was"):
                bits.append(pk(f"New No. 1: the {nick(top['team'])}, up from {top['was']}.", f"The {nick(top['team'])} take over the top spot (from No. {top['was']})."))
            if up:
                bits.append(pk(f"Biggest climb: the {nick(up[0]['team'])}, {up[0]['was']} to {up[0]['rank']}.",
                               f"The {nick(up[0]['team'])} made the biggest move up, {up[0]['move']} spots to No. {up[0]['rank']}."))
            if down:
                bits.append(pk(f"Biggest drop: the {nick(down[0]['team'])}, {down[0]['was']} to {down[0]['rank']}.",
                               f"Going the other way: the {nick(down[0]['team'])} fell {-down[0]['move']} to No. {down[0]['rank']}."))
            if bits:
                out["body"] = (out.get("body") or "") + "\n\n" + " ".join(bits)
        return out

    # ------------------------------------------------------------------ player features
    def k_spotlight(self):
        out = _orig["k_spotlight"](self)
        f = self.f
        pk = self.pick
        ctx = f.get("context") or {}
        P = f["player"]
        extra = [C.ranks_sentence(P, ctx, "past" if f.get("offseason") else "present", pk), C.career_sentence(P, ctx, pk)]
        if ctx.get("share_of_team_war"):
            sh = ctx["share_of_team_war"]
            extra.append(pk(f"He accounted for {sh}% of the {nick(f['team'])}' WAR" + (", a huge share for one player." if sh >= 15 else "."),
                            f"That's {sh}% of the {nick(f['team'])}' total WAR" + (", and no one else on the roster came close." if sh >= 15 else "."),
                            f"His share of the team's WAR: {sh}%" + (". Few players anywhere carry that much." if sh >= 15 else ".")))
        xs = C.x_sentence(P, ctx.get("x") or {}, pk)
        if xs:
            extra.append(f"**{pk('Is it real?', 'Behind the numbers.', 'The expected stats.')}** " + xs)
        return _insert(out, extra, at=2)

    def k_award(self):
        out = _orig["k_award"](self)
        f = self.f
        pk = self.pick
        if f.get("positional_award"):
            return out
        res = f["results"]
        win = (res[0].get("player") or {})
        name = win.get("name", "")
        extra = []
        prior = f.get("prior_wins") or []
        if prior:
            extra.append(pk(f"It's his {ordinal(len(prior) + 1)} time winning it, after {join(str(y) for y in prior)}.",
                            f"He's done this before, in {join(str(y) for y in prior)}; this is win No. {len(prior) + 1}.",
                            f"Add it to the collection. He also won in {join(str(y) for y in prior)}."))
        else:
            extra.append(pk("It's the first time he's won it.", "It's his first.", "It's the first of his career."))
        ctx = f.get("context") or {}
        r = C.ranks_sentence(name, ctx, _tense(f), pk)
        if r:
            extra.append(r)
        ww = (win.get("last_season") or {}).get("war")
        others = [(x.get("player") or {}) for x in res[1:]]
        ow = [(o.get("name"), (o.get("last_season") or {}).get("war")) for o in others if (o.get("last_season") or {}).get("war") is not None]
        if ww is not None and ow:
            best_other = max(ow, key=lambda x: x[1])
            if best_other[1] > ww:
                extra.append(pk(f"It wasn't a clean sweep on the numbers: {best_other[0]} had more WAR ({best_other[1]} to {ww}). "
                                "Voters weighed the full picture.",
                                f"WAR would have picked {best_other[0]} ({best_other[1]} to {ww}), so expect some debate."))
            elif ww - best_other[1] >= 2:
                extra.append(pk(f"It wasn't close: his {ww} WAR beat the next-best finalist, {best_other[0]}, by {round(ww - best_other[1], 1)}.",
                                f"The numbers made this easy. {C.last(name)} had {ww} WAR; no other finalist topped {best_other[1]}."))
            else:
                extra.append(pk(f"It was a tight race: {ww} WAR for {C.last(name)}, {best_other[1]} for {best_other[0]}.",
                                f"{best_other[0]} ({best_other[1]} WAR) pushed him to the end; {C.last(name)} finished at {ww}."))
        extra.append(C.career_sentence(name, ctx, pk))
        xs = C.x_sentence(name, ctx.get("x") or {}, pk)
        if xs:
            extra.append(xs)
        return _insert(out, extra, at=2)

    def k_honors(self):
        out = _orig["k_honors"](self)
        ctx = self.f.get("context") or {}
        xs = C.x_sentence(self.f.get("player", ""), ctx.get("x") or {}, self.pick) if isinstance(self.f.get("player"), str) else ""
        return _insert(out, [xs], at=len(out["body"].split("\n\n"))) if xs else out

    # ------------------------------------------------------------------ transactions
    def k_trade(self):
        out = _orig["k_trade"](self)
        f = self.f
        pk = self.pick
        m = re.match(r"The (.+?) traded (.+?) to the (.+?)(?:, getting | for )(.+?)(?: in return)?\.?$", f["summary"].strip())
        if not m:
            return out
        t1, sent, t2, got = m.groups()
        players = {p["name"]: p for p in f.get("players", []) if p.get("name")}

        def side(text):
            names = [n for n in players if n in text]
            war = sum((players[n].get("season") or {}).get("war") or 0 for n in names)
            ages = [players[n].get("age") for n in names if players[n].get("age")]
            young = [n for n in names if (players[n].get("age") or 99) <= 23 and not players[n].get("season")]
            money = [players[n]["contract"] for n in names if players[n].get("contract")]
            return dict(names=names, war=round(war, 1), young=young, avg_age=sum(ages) / len(ages) if ages else None, money=money)
        a, b = side(got), side(sent)   # a: what t1 gets, b: what t2 gets
        extra = []
        head = f"**{pk('The analysis.', 'Who won the deal?', 'Breaking it down.')}** "
        if a["names"] or b["names"]:
            if a["war"] - b["war"] >= 1.5:
                extra.append(head + pk(f"In the short term, the {nick(t1)} get the production: {a['war']} WAR this season "
                                       f"from what they acquired, against {b['war']} going the other way.",
                                       f"On this season's numbers the {nick(t1)} come out ahead, {a['war']} WAR to {b['war']}."))
            elif b["war"] - a["war"] >= 1.5:
                extra.append(head + pk(f"The {nick(t2)} get the proven production here ({b['war']} WAR this season to {a['war']}).",
                                       f"The {nick(t2)} land the bigger bat or arm right now: {b['war']} WAR to {a['war']}."))
            else:
                extra.append(head + pk("On this season's numbers, this one is close to even.",
                                       "There's no clear winner on paper; this season's WAR is nearly a wash.",
                                       "Neither side is giving up much more production than it gets."))
            if b["young"] and not a["young"]:
                extra.append(pk(f"The {nick(t2)} are betting on the future with {join(b['young'])}, while the {nick(t1)} want help now.",
                                f"It's a now-for-later swap: the {nick(t1)} win today, the {nick(t2)} hope {join(b['young'])} {'win' if len(b['young']) > 1 else 'wins'} tomorrow."))
            elif a["young"] and not b["young"]:
                extra.append(pk(f"The {nick(t1)} are betting on the future with {join(a['young'])}; the {nick(t2)} want the help now.",
                                f"The {nick(t2)} are buying; the {nick(t1)} are building around {join(a['young'])}."))
            for team, sd in ((t1, a), (t2, b)):
                for mny in sd["money"]:
                    if mny.get("years_left", 0) >= 3:
                        extra.append(pk(f"The {nick(team)} also take on a long commitment: {mny['total_left']} over {mny['years_left']} years.",
                                        f"There's money involved, too: the {nick(team)} pick up {mny['total_left']} through {mny['years_left']} more seasons."))
                        break
            for n, pl in players.items():
                if (pl.get("season") or {}).get("asof"):
                    continue  # expected stats are for the whole season, not the numbers before the deal
                px = (pl.get("context") or {}).get("x") or {}
                if C.x_tag(px):
                    extra.append(f"A note on {n}: " + C.x_sentence(n, px, pk))
                    break
        for t in f.get("teams", []):
            pr = t.get("profile") or {}
            ps = pr.get("postseason")
            if ps and ps.get("champion"):
                extra.append(pk(f"The {nick(t['team'])} are the defending champions, adding pieces to run it back.",
                                f"For the defending champion {nick(t['team'])}, it's about staying on top."))
        tm = {t["team"]: t for t in f.get("teams", [])}
        d = C.direction_sentence(tm.get(t1), tm.get(t2), pk)
        if d:
            extra.insert(0, f"**{pk('The context.', 'Why now.', 'Reading the standings.')}** " + d)
        extra += C.trade_value_sentences(t1, t2, [(n, players[n].get("surplus")) for n in a["names"]],
                                         [(n, players[n].get("surplus")) for n in b["names"]], pk)
        return _insert(out, extra, at=len(out["body"].split("\n\n")))

    def k_signing(self):
        out = _orig["k_signing"](self)
        f = self.f
        pk = self.pick
        who = (f.get("player") or {}).get("name") or "the player"
        v = f.get("value") or {}
        W = C.last(who)
        T = nick((f.get("team") or {}).get("team", ""))
        paras = []
        if v:
            head = f"**{pk('The analysis.', 'Is it a good deal?', 'Breaking down the contract.')}** "
            paras.append(head + " ".join(x for x in (C.market_sentence(v, pk), C.projection_sentence(v, W, f.get("aav", ""), pk)) if x))
            terms = [C.ages_sentence(v, W, pk), C.control_sentence(v, W, int(f.get("years") or 0), pk) if f.get("kind") == "extension" else "",
                     C.payroll_sentence(v, T, pk)]
            if any(terms):
                paras.append(f"**{pk('The fine print.', 'Years and dollars.', 'The structure.')}** " + " ".join(x for x in terms if x))
            fs = C.fa_sentence(v, W, T, int(f.get("years") or 0), f.get("aav", ""), pk) if f.get("kind") == "signing" else ""
            if fs:
                paras.append(f"**{pk('The free-agent market.', 'How the market played out.', 'The market.')}** " + fs)
            cs = C.comps_sentence(v, W, f.get("aav", ""), pk)
            if cs:
                paras.append(f"**{pk('The comparables.', 'How it stacks up.', 'Measuring it against the market.')}** " + cs)
        extra = []
        ctx = f.get("context") or {}
        r = C.ranks_sentence(who, ctx, _tense(f), pk)
        if r:
            extra.append(r)
        xs = C.x_sentence(who, ctx.get("x") or {}, pk)
        if xs:
            extra.append(xs)
        if f.get("fills_need"):
            extra.append(pk("It also fills a real need: his position was one of the club's weakest spots last season.",
                            "And it addresses a hole; that position was among the team's least productive.",
                            "The fit matters as much as the money: this was a position of need."))
        tp = f.get("team_profile") or {}
        if tp.get("postseason") and tp["postseason"].get("champion"):
            extra.append(pk("For the defending champions, it's about keeping the band together.",
                            "The champs are keeping their core intact."))
        if any(extra):
            paras.append(f"**{pk('The player.', 'What the team is getting.', 'Why him.')}** " + " ".join(x for x in extra if x))
        return _insert(out, paras, at=3)

    def k_rumor(self):
        out = _orig["k_rumor"](self)
        f = self.f
        pk = self.pick
        ctx = f.get("context") or {}
        P = f["player"]
        extra = [C.ranks_sentence(C.last(P), ctx, _tense(f), pk), C.career_sentence(P, ctx, pk)]
        xs = C.x_sentence(P, ctx.get("x") or {}, pk)
        if xs:
            extra.append(xs)
        pitcher = f["position"] in ("SP", "RP", "P", "CL")
        why = []
        for sx in f.get("suitors", []):
            pr = sx.get("profile") or {}
            T = nick(sx["team"])
            if pitcher and f["position"] == "RP" and pr.get("bullpen_rank", 0) >= 18:
                why.append(f"the {T} ({ordinal(pr['bullpen_rank'])} in bullpen ERA)")
            elif pitcher and pr.get("rotation_rank", 0) >= 15:
                why.append(f"the {T} ({ordinal(pr['rotation_rank'])} in rotation ERA)")
            elif not pitcher and pr.get("rs_rank", 0) >= 12:
                why.append(f"the {T} ({ordinal(pr['rs_rank'])} in runs)")
        if why:
            extra.append(pk("Several suitors need exactly this: ", "The fits make sense for ", "Look at the need: ") + join(why) + "."
                         if len(why) > 1 else pk("The fit is obvious for ", "It would address a clear need for ") + join(why) + ".")
        return _insert(out, extra, at=2)

    # ------------------------------------------------------------------ lists
    def k_trade_board(self):
        out = _orig["k_trade_board"](self)
        ents = []
        for e in out.get("entries") or []:
            tag = C.x_tag(e.get("x") or {})
            note = {"buy-low": self.pick(" Buy-low candidate: his expected stats beat his results.",
                                         " His xStats say he's better than this year's line."),
                    "sell-high": self.pick(" Sell-high candidate: his results outran his expected stats.",
                                           " The expected stats suggest his value may never be higher.")}.get(tag, "")
            ents.append(dict(e, blurb=(e.get("blurb") or "") + note))
        out["entries"] = ents
        return out

    def k_fa_board(self):
        out = _orig["k_fa_board"](self)
        pk = self.pick
        ents = []
        for e in out.get("entries") or []:
            age = e.get("age") or 0
            note = ""
            if age and age >= 33:
                note = pk(" The age is the risk: expect a shorter deal than his talent alone would get.",
                          " At his age, teams will want to keep the term short.")
            elif age and age <= 28:
                note = pk(" Young for a free agent, which is why the projected term is long.",
                          " He'll hit the market in his prime, and the years will reflect it.")
            tag = C.x_tag(e.get("x") or {})
            if tag == "buy-low":
                note += pk(" His expected stats were better than his results; a smart team gets a discount.",
                           " Buy-low alert: the xStats are kinder than the surface numbers.")
            elif tag == "sell-high":
                note += pk(" Buyer beware: his expected stats lag his results.",
                           " His xStats suggest the walk year was a bit of a mirage.")
            ents.append(dict(e, blurb=(e.get("blurb") or "") + note))
        out["entries"] = ents
        return out

    # ------------------------------------------------------------------ the xStats column
    def k_xstats(self):
        f = self.f
        pk = self.pick
        off = f.get("offseason")
        when = f"the {f['season']} season" if off else "the season so far"
        head = pk("xStats report: who's been lucky, who's due", "Fact or fluke? What the expected stats say",
                  "Beyond the box score: the xStats report", "Buy low, sell high: the xStats report")
        intro = pk(f"Results aren't the whole story. Expected stats strip out what a player can't control, like where a ball "
                   f"in play happens to land, and keep what he can: strikeouts, walks and power. Here's who outplayed, and who "
                   f"underplayed, their numbers over {when}.",
                   f"Batting average and ERA tell you what happened. Expected stats estimate what should have happened, "
                   f"regressing luck-driven numbers like batting average on balls in play toward a player's norm and the league's. "
                   f"The gaps over {when} are telling.",
                   f"Every season has players riding hot luck and players stuck in a bad run. Our expected stats sort them out. "
                   f"League-wide, the BABIP is {f['lg_babip']}, the average wOBA {f['lg_woba']} and the ERA {f['lg_era']}.")
        paras = [intro]

        def bat_line(e):
            sc = f"; {e['ev']} mph avg. exit velocity, {e['barrel']} barrels, {e['hardhit']} hard-hit" if e.get("ev") else ""
            return (f"**{e['name']}**, {nick(e['team'])}: {e['avg']} AVG / {e['slg']} SLG, but {e['xba']} xBA / {e['xslg']} xSLG "
                    f"({e['woba']} wOBA, {e['xwoba']} xwOBA; {e['babip']} BABIP{sc})")

        def pit_line(e):
            sc = f", {e['barrel']} barrels and {e['hardhit']} hard-hit against" if e.get("barrel") else ""
            return (f"**{e['name']}**, {nick(e['team'])}: {e['era']} ERA, {e['xera']} xERA, {e['fip']} FIP "
                    f"({e['ip']} IP, {e['k_pct']}% K, {e['babip']} BABIP{sc})")

        sec = [("Hitters who deserved better", f["bat_unlucky"], bat_line,
                pk("Every hitter here made enough quality contact to expect more. If they keep doing what they're doing, the results should follow.",
                   "Low BABIPs, normal strikeout and walk rates: these are slumps, not declines.")),
               ("Hitters due for a correction", f["bat_lucky"], bat_line,
                pk("Good seasons all, but the balls in play found grass at a rate that rarely lasts.",
                   "Enjoy it while it lasts: the expected stats are a step behind the results.")),
               ("Pitchers better than their ERA", f["pit_unlucky"], pit_line,
                pk("The strikeout and walk numbers say these arms pitched well. Hits on balls in play and timing did the damage.",
                   "Judge them by the peripherals, not the ERA.")),
               ("Pitchers outrunning their peripherals", f["pit_lucky"], pit_line,
                pk("Shiny ERAs, shakier foundations. Expect these numbers to climb.",
                   "The run prevention was real on the scoreboard; the underlying numbers are more ordinary."))]
        for title, rows, fn, note in sec:
            if rows:
                paras.append(f"### {title}\n\n{note}\n\n" + "\n".join("- " + fn(e) for e in rows))
        best = f.get("best_xwoba") or []
        bestp = f.get("best_xera") or []
        if best and bestp:
            paras.append("### The real best\n\n" + pk(
                f"Strip out the luck and the best hitter has been {best[0]['name']} ({best[0]['xwoba']} xwOBA), with "
                f"{join(e['name'] for e in best[1:3])} next. On the mound, {bestp[0]['name']} leads with a {bestp[0]['xera']} xERA.",
                f"By expected stats, {best[0]['name']} ({best[0]['xwoba']} xwOBA) is the game's best hitter and {bestp[0]['name']} "
                f"({bestp[0]['xera']} xERA) its best pitcher."))
        if f.get("statcast"):
            lines = []
            bl, ev, fr = f.get("barrel_leaders") or [], f.get("ev_leaders") or [], f.get("frv_leaders") or []
            if bl:
                lines.append(f"Barrel rate: {join(e['name'] + ' (' + e['barrel'] + ')' for e in bl[:3])}"
                             f" (league {f['lg_barrel']}).")
            if ev:
                lines.append(f"Average exit velocity: {join(e['name'] + ' (' + e['ev'] + ' mph)' for e in ev[:3])} (league {f['lg_ev']} mph).")
            if fr:
                lines.append(f"Fielding Run Value: {join(e['name'] + ' (' + e['frv'] + ')' for e in fr[:3])}.")
            if lines:
                paras.append("### Statcast leaders\n\n" + "\n".join("- " + x for x in lines))
        mt = f.get("my_team") or {}
        if mt and (mt.get("lucky") or mt.get("unlucky")):
            T = nick(mt["team"])
            s = C.team_x_sentence(mt, T, pk, live=not f.get("offseason"))
            if mt.get("team_woba"):
                s += f" As a group, the {T}' regulars have a {mt['team_woba']} wOBA against a {mt['team_xwoba']} xwOBA."
            paras.append(f"### Around the {T}\n\n{s}")
        if f.get("statcast"):
            paras.append("*How it works: these are Statcast numbers from OOTP's batted-ball tracking. Every ball in play gets the "
                         "league's results for balls hit at the same exit velocity and launch angle; strikeouts and walks count as "
                         "they happened. A barrel is a ball hit 98 mph or harder at an ideal launch angle; hard-hit means 95 mph or "
                         "more. xERA turns a pitcher's expected wOBA against into runs per nine innings. Players with too few balls "
                         "in play fall back on box-score estimates.*")
        else:
            paras.append("*How it works: strikeouts, walks and most of a player's home run rate are kept as they happened. Hits on balls "
                         "in play and extra-base hits are blended with the player's career rate and the league rate, weighted by sample "
                         "size. xERA turns a pitcher's expected hits, walks and home runs into runs, scaled to this league.*")
        return dict(headline=head, dek=pk("Who's been lucky, who's been unlucky, and what to expect next.",
                                          "Expected stats separate skill from luck.", "Reading between the lines of the stat sheet."),
                    body="\n\n".join(paras))

    # ------------------------------------------------------------------ context for everything else
    def k_recap(self):
        out = _orig["k_recap"](self)
        f = self.f
        h, a = f["home"], f["away"]
        side = "home" if h["runs"] > a["runs"] else "away"
        flow = C.game_flow(f.get("line_score") or {}, side, self.pick)
        if not flow:
            return out
        body = out["body"].split("\n\n")
        body[0] = body[0] + " " + flow
        out["body"] = "\n\n".join(body)
        return out

    def k_injury(self):
        out = _orig["k_injury"](self)
        f = self.f
        pk = self.pick
        ctx = f.get("context") or {}
        sh = ctx.get("share_of_team_war")
        L = C.last(f["player"])
        extra = []
        if f["placed"] and sh:
            if sh >= 12:
                extra.append(pk(f"It's a significant loss: {L} produced {sh}% of the {nick(f['team'])}' WAR this season.",
                                f"This one hurts. {L} has been worth {sh}% of the team's WAR.",
                                f"There's no easy replacement for {sh}% of a team's WAR."))
            elif sh >= 6:
                extra.append(pk(f"He's been a meaningful piece, about {sh}% of the team's WAR.",
                                f"{L} has contributed {sh}% of the club's WAR, so depth will be tested."))
        elif not f["placed"] and sh and sh >= 8:
            extra.append(pk(f"Getting him back matters: he's produced {sh}% of the club's WAR.",
                            f"It's a real boost; {L} accounts for {sh}% of the team's WAR."))
        r = C.ranks_sentence(f["player"], ctx, "present", pk)
        if r and f["placed"]:
            extra.append(r)
        return _insert(out, extra, at=1)

    def k_leaders(self):
        out = _orig["k_leaders"](self)
        pk = self.pick
        notes = []
        for lg, cats in self.f["groups"].items():
            for cat, top in cats.items():
                if len(top) < 2:
                    continue
                try:
                    v1, v2 = float(top[0]["value"]), float(top[1]["value"])
                except (TypeError, ValueError):
                    continue
                lead = abs(v1 - v2)
                if cat in ("Home runs", "Stolen bases", "Saves", "Strikeouts", "RBI") and v2 and lead / v2 >= 0.15:
                    notes.append(pk(f"{top[0]['name']} ran away with the {lg} {cat.lower()} title, {top[0]['value']} to {top[1]['value']}.",
                                    f"Nobody touched {top[0]['name']} in {cat.lower()} ({top[0]['value']}; {top[1]['name']} was next at {top[1]['value']}).",
                                    f"The {lg} {cat.lower()} race was a runaway: {top[0]['name']} {top[0]['value']}, the field {top[1]['value']} or fewer."))
                elif cat in ("Home runs", "RBI", "Strikeouts", "Wins", "Saves") and lead <= 1:
                    notes.append(pk(f"The {lg} {cat.lower()} race came down to the wire: {top[0]['name']} {top[0]['value']}, {top[1]['name']} {top[1]['value']}.",
                                    f"{top[0]['name']} edged {top[1]['name']} for the {lg} {cat.lower()} lead, {top[0]['value']} to {top[1]['value']}.",
                                    f"Photo finish in {lg} {cat.lower()}: {top[0]['value']} for {top[0]['name']}, {top[1]['value']} for {top[1]['name']}."))
        if notes and not self.f.get("final"):  # still being decided
            live = [(" ran away with the ", " is running away with the "), (" title, ", " race, "), ("Nobody touched ", "Nobody is near "),
                    (" was next at ", " is next at "), (" race was a runaway", " race is a runaway"),
                    (" came down to the wire", " is going down to the wire"), (" edged ", " leads "), (" for the ", " in the "), (" lead, ", " race, "),
                    ("Photo finish in ", "It's a photo finish in ")]
            for a, b in live:
                notes = [n.replace(a, b) for n in notes]
        if notes:
            out = _insert(out, [f"**{pk('The races.', 'Races worth watching.', 'Close calls and runaways.')}** " + " ".join(notes[:6])], at=1)
        lb = self.f.get("luck_check") or []
        if lb:
            out = _insert(out, [f"**{pk('Built to last?', 'Do the leaders hold up?', 'The xStats check.')}** " + " ".join(lb)],
                          at=len(out["body"].split("\n\n")))
        return out

    def k_notebook(self):
        out = _orig["k_notebook"](self)
        f = self.f
        late = []
        key = f.get("key_contributors") or []
        if key:
            late.append(f"**{self.pick('Key contributors.', 'Carrying the load.', 'Who is driving it.')}** "
                        + " ".join(f"{x['name']} {season_line(x)}." for x in key))
        watch = f.get("awards_watch") or []
        if watch:
            def place(x):
                lead = "leads" if x["rank"] == 1 else f"is {ordinal(x['rank'])} in"
                return f"{x['name']} {lead} the {x['league']} {x['award']} race" + (f" ({x['war']} WAR)" if x.get("war") is not None else "")
            late.append(f"**{self.pick('Awards watch.', 'In the awards races.', 'Hardware watch.')}** " + "; ".join(place(x) for x in watch[:4]) + ".")
        if late:
            out = dict(out, body=out["body"] + "\n\n" + "\n\n".join(late))
        p = f.get("profile")
        if not p:
            return out
        pk = self.pick
        T = nick(f["team"])
        notes = C.team_notes(p, T, pk)
        bits = (notes["good"][:1] + notes["bad"][:1] + notes["ctx"][:2])
        paras = [f"**{pk('The big picture.', 'Zooming out.', 'Where they stand.')}** " + " ".join(bits)] if bits else []
        tg = [t for t in (f.get("targets") or []) if t.get("trade_targets") or t.get("free_agents")]
        if tg:
            paras.append(f"**{pk('Upgrade watch.', 'If they buy.', 'Possible upgrades.')}** "
                         + C.targets_paragraph(tg[:2], T, pk, offseason=False))
        return _insert(out, paras, at=1)


def games(rec):
    return C.games(rec)


for _k, _v in vars(AnalysisProse).items():
    if _k.startswith("k_"):
        setattr(Prose, _k, _v)
