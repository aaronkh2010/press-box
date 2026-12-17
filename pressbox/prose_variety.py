"""More varied writing: rebuilt game recaps (with box-score feats), feat stories, and fresh ledes and headlines for the
most common story types. Loaded last, so these replace the earlier versions."""
from __future__ import annotations

import re

from . import commentary as C
from .prose import Prose, a_an, cap, join, nick, num_word, ordinal, plural, split_wire, standing_sentence, surname

_orig = {k: getattr(Prose, k) for k in ("k_recap", "k_feat", "k_injury", "k_signing", "k_trade", "k_moves")}

# ------------------------------------------------------------------ verb banks (present tense for headlines, past for ledes)
HEAD_V = {
    1: ["edge", "nip", "slip past", "hold off", "squeak past", "outlast", "get by"],
    2: ["beat", "top", "down", "get past", "handle", "defeat", "take down"],
    5: ["cruise past", "pull away from", "breeze past", "handle", "beat", "roll past"],
    7: ["rout", "pound", "hammer", "thump", "roll over", "blow out", "bury", "trounce", "clobber"],
}
LEDE_V = {
    1: ["edged", "nipped", "slipped past", "held off", "squeaked past", "got past", "outlasted"],
    2: ["beat", "topped", "downed", "defeated", "got past", "handled", "took down"],
    5: ["cruised past", "pulled away from", "breezed past", "handled", "beat", "rolled past"],
    7: ["routed", "pounded", "hammered", "thumped", "rolled over", "blew out", "buried", "trounced", "clobbered"],
}
SHUT_H = ["blank", "shut out", "silence", "blank", "stymie"]
SHUT_L = ["shut out", "blanked", "silenced", "stifled", "muzzled"]


def _bank(bank, margin):
    k = 7 if margin >= 7 else 5 if margin >= 5 else 2 if margin >= 2 else 1
    return bank[k]


def _art(noun):
    n = str(noun)
    return "an" if re.match(r"(RBI|[aeiouAEIOU]|8|11\b|18\b)", n) else "a"


def _ip_parts(line):
    m = re.match(r"([\d.]+) IP, (\d+) H, (\d+) ER, (\d+) BB, (\d+) K", line or "")
    if not m:
        return None
    ip, h, er, bb, k = m.groups()
    whole = int(ip.split(".")[0])
    frac = int(ip.split(".")[1]) if "." in ip else 0
    return dict(ip=whole + frac / 3, inn=ip.split(".")[0] + ({1: "⅓", 2: "⅔"}.get(frac, "")), h=int(h), er=int(er), bb=int(bb), k=int(k))


class VarietyProse:
    # ============================================================== game recaps
    def k_recap(self):
        f = self.f
        pk = self.pick
        h, a = f["home"], f["away"]
        w, l = (h, a) if h["runs"] > a["runs"] else (a, h)
        W, Lo = nick(w["team"]), nick(l["team"])
        score = f"{w['runs']}-{l['runs']}"
        margin = w["runs"] - l["runs"]
        total = w["runs"] + l["runs"]
        notes = f.get("notable") or []
        nt = " ".join(notes)
        feats = [x for x in (f.get("feats") or [])]
        big = next((x for x in feats if x["pri"] >= 6), None)
        stars = f.get("star_performers") or []
        stars_w = [x for x in stars if x["team"] == w["team"] and not str(x["name"]).startswith("#")]
        dec = {p["decision"]: p for p in f.get("pitchers", []) if p.get("decision")}
        wp, lp, sv = dec.get("W"), dec.get("L"), dec.get("S")
        extra = f.get("innings", 9) > 9
        walkoff = "walk-off" in nt
        comeback = re.search(r"comeback from (\d+)", nt)
        nohit = any(x["kind"] in ("no_hitter", "perfect", "combined_no_hitter") for x in feats) or "NO-HITTER" in nt
        shutout = l["runs"] == 0
        ctx = {"postseason": " in the postseason", "spring training": " in spring training",
               "all-star game": " in the All-Star Game", "futures game": " in the Futures Game"}.get(f.get("game_type"), "")
        day = f["date"].split(",")[0]
        when = pk(f"on {day}", f"{day}", f"on {day}")
        inn = f" in {f['innings']} innings" if extra else ""
        win_team_big = bool(big) and big.get("team") == w["team"]
        km = f.get("moments") or None
        go = (km or {}).get("go_ahead")

        # ---------------------------------------------------------- headline
        hv = pk(*_bank(HEAD_V, margin))
        if big and big["kind"] == "perfect":
            head = pk(f"Perfection: {big['name']} throws a perfect game as {W} beat {Lo}", f"{big['name']} is perfect against the {Lo}",
                      f"{surname(big['name'])} retires all 27 in {W}' {score} win")
        elif nohit:
            nh = next((x for x in feats if x["kind"] in ("no_hitter", "combined_no_hitter")), None)
            who = nh["name"] if nh and nh["kind"] == "no_hitter" else None
            if nh and nh.get("team") and nh["team"] != w["team"]:  # the no-hit team still lost
                head = pk(f"{Lo} no-hit the {W} and lose anyway, {score}", f"No hits, no win: {W} beat {Lo} without a hit",
                          f"{W} win {score} without getting a hit")
                win_team_big = False
            elif who:
                head = pk(f"{who} no-hits the {Lo}", f"{who} throws a no-hitter in {W}' {score} win", f"No-hitter! {surname(who)} holds {Lo} hitless")
            else:
                head = pk(f"{W} combine to no-hit the {Lo}", f"Combined no-hitter: {W} hold {Lo} hitless", f"{W} pitchers no-hit the {Lo}, {score}")
        elif big and big["kind"] == "cycle":
            P = big["name"]
            head = (pk(f"{P} hits for the cycle as {W} {hv} {Lo}", f"{P} completes the cycle in {W}' {score} win", f"Cycle! {P} does it all in {score} win")
                    if win_team_big else pk(f"{P} hits for the cycle, but {Lo} fall to {W}", f"{P}'s cycle not enough as {W} {hv} {Lo}"))
        elif big and big["kind"] in ("four_hr", "three_hr"):
            n = "four" if big["kind"] == "four_hr" else "three"
            P = big["name"]
            head = (pk(f"{P} homers {n} times as {W} {hv} {Lo}", f"{n.capitalize()}-homer game for {P} in {W}' win", f"{P} goes deep {n} times; {W} {hv} {Lo}")
                    if win_team_big else pk(f"{P} hits {n} homers in a losing cause", f"{P}'s {n} homers not enough vs. {W}"))
        elif big and big["kind"] in ("six_hit", "five_hit", "big_rbi", "xbh") and win_team_big:
            P = big["name"]
            what = {"six_hit": "six hits", "five_hit": "five hits", "xbh": "a flurry of extra-base hits"}.get(big["kind"], f"{big['detail'].get('rbi')} RBI")
            head = pk(f"{P} piles up {what} as {W} {hv} {Lo}", f"{P}'s {what} power {W} past {Lo}, {score}", f"{W} {hv} {Lo} behind {P}'s {what}")
        elif big and big["kind"] == "maddux":
            head = pk(f"{big['name']} needs just {big['detail']['pi']} pitches to blank {Lo}", f"A Maddux for {big['name']}: {W} shut out {Lo}")
        elif big and big["kind"] == "strikeouts" and win_team_big:
            head = pk(f"{big['name']} fans {big['detail']['k']} as {W} {hv} {Lo}", f"{big['detail']['k']} strikeouts for {big['name']} in {W}' win")
        elif walkoff and km and km.get("walkoff") and go and go.get("by_batter"):
            B = go["batter"]
            head = pk(f"{B}'s walk-off {go['noun']} lifts {W} past {Lo}", f"{surname(B)} walks it off as {W} beat {Lo}, {score}",
                      f"{B} ends it with a walk-off {go['noun']}", f"Walk-off {go['noun']}: {surname(B)} sends {Lo} home losers")
        elif walkoff:
            head = pk(f"{W} walk off on {Lo}, {score}", f"{W} beat {Lo} {score} on a walk-off", f"Walk-off: {W} stun {Lo} in their final at-bat",
                      f"{W} win it in their last at-bat, {score}", f"{W} walk off winners against {Lo}")
        elif comeback:
            d = comeback.group(1)
            head = pk(f"{W} rally past {Lo}, {score}", f"{W} come back to stun {Lo}, {score}", f"{W} erase {d}-run deficit, beat {Lo}",
                      f"Down {d}, {W} storm back to beat {Lo}", f"{W} rally from {d} down to top {Lo}")
        elif shutout:
            head = pk(*[f"{W} {v} {Lo}, {score}" for v in SHUT_H], f"{Lo} held scoreless as {W} win {score}")
        elif extra:
            head = pk(f"{W} outlast {Lo} in {f['innings']} innings, {score}", f"{W} win it in the {ordinal(f['innings'])}, {score}",
                      f"Extra innings: {W} {hv} {Lo}, {score}", f"{W} survive {Lo} in {f['innings']}")
        elif total >= 17:
            head = pk(f"{W} win a slugfest with {Lo}, {score}", f"{W} outslug {Lo}, {score}", f"Runs galore: {W} {hv} {Lo}, {score}")
        elif total <= 3:
            head = pk(f"{W} win a pitchers' duel with {Lo}, {score}", f"Runs scarce as {W} {hv} {Lo}, {score}", f"{W} {hv} {Lo} in a low-scoring game, {score}")
        elif go and go.get("by_batter") and go["kind"] != "walk" and self.r.random() < (0.6 if go["inning"] >= 7 else 0.35):
            B = go["batter"]
            late = go["inning"] >= 7
            head = pk(f"{B}'s go-ahead {go['noun']} lifts {W} past {Lo}", f"{surname(B)}'s {go['noun']} in the {ordinal(go['inning'])} sends {W} past {Lo}",
                      *( [f"{W} break through late on {B}'s {go['noun']}", f"{surname(B)} comes through late as {W} edge {Lo}, {score}"] if late and margin <= 2 else
                         [f"{B}'s {go['noun']} the difference as {W} {hv} {Lo}", f"{surname(B)} delivers the big hit; {W} {hv} {Lo}, {score}"]))
        elif stars_w and self.r.random() < 0.45:
            s = stars_w[0]
            head = pk(f"{s['name']} leads {W} past {Lo}, {score}", f"{s['name']} powers {W} past {Lo}", f"{W} {hv} {Lo} behind {s['name']}",
                      f"{surname(s['name'])} sparks {W} in {score} win over {Lo}")
        else:
            head = f"{W} {hv} {Lo}, {score}"

        cx = [c for c in (f.get("context") or []) if c["pri"] >= 3.5]
        if cx and not (big and big["pri"] >= 8) and not nohit and self.r.random() < 0.6:
            c = cx[0]
            ch = {"sweep": pk(f"{W} sweep {Lo}", f"{W} complete sweep of {Lo}, {score}", f"Broom time: {W} finish off {Lo}"),
                  "first_place": pk(f"{W} take over first place with {score} win", f"{W} move into first, {hv} {Lo}", f"First place: {W} {hv} {Lo}"),
                  "ps_clinch": pk(f"{W} eliminate {Lo}", f"{W} advance past {Lo}", f"{W} close out {Lo}, {score}"),
                  "ps_even": pk(f"{W} force Game 7", f"{W} even series with {Lo}"),
                  "w100": pk(f"{W} win No. 100", f"100 wins: {W} {hv} {Lo}")}.get(c["kind"])
            if c["kind"] == "win_streak":
                m = re.search(r"their (\w+) straight", c["text"])
                n = {"fifth": 5, "sixth": 6, "seventh": 7, "eighth": 8, "ninth": 9}.get(m.group(1), re.sub(r"\D", "", m.group(1))) if m else None
                if n:
                    ch = pk(f"{W} win {n} straight, {hv} {Lo}", f"{W} stretch winning streak to {n}",
                            f"Make it {n} in a row for {W}", f"{W} keep rolling: {n} straight")
            if ch:
                head = ch

        # ---------------------------------------------------------- lede
        lv = pk(*(SHUT_L if shutout else _bank(LEDE_V, margin)))
        if walkoff:
            lv = pk("walked off on", "beat", "stunned")
        elif comeback:
            lv = pk("rallied past", "came back to beat", "fought back to beat")
        star = stars_w[0] if stars_w else None

        def star_clause():
            if not star:
                return ""
            S, line = star["name"], star["line"]
            return pk(f", behind {S}, who went {line}", f", as {S} went {line}", f", led by {S} ({line})", f", with {S} going {line}",
                      f". {S} led the way, going {line}")

        WT, LT = w["team"], l["team"]
        opts = []
        if big and big["pri"] >= 6:
            ft = cap(big["text"])
            opts.append(f"{ft} {when}{ctx}, and the {WT} {lv} the {LT} {score}{inn}." if win_team_big
                        else f"{ft} {when}{ctx}, but it wasn't enough: the {WT} {lv} the {LT} {score}{inn}.")
            bt = big["text"]
            if bt.startswith(f"the {WT} "):
                bt = "they " + bt[len(f"the {WT} "):]
            opts.append(f"The {WT} {lv} the {LT} {score} {when}{ctx}{inn}, a game that will be remembered for one thing: {bt}.")
        else:
            opts.append(f"The {WT} {lv} the {LT} {score}{ctx} {when}{inn}{star_clause()}.")
            opts.append(f"{cap(when)}, the {WT} {lv} the {LT}{inn}, {score}{ctx}{star_clause()}.")
            if star:
                opts.append(f"{star['name']} went {star['line']}, and the {WT} {lv} the {LT} {score} {when}{ctx}{inn}.")
                opts.append(f"{star['name']} set the tone {when}, going {star['line']} as the {WT} {lv} the {LT} {score}{inn}.")
            if margin >= 7:
                opts.append(pk("It wasn't close.", "This one got away early.", "No drama here.", "It was a laugher.")
                            + f" The {WT} {lv} the {LT} {score} {when}{ctx}{star_clause()}.")
            if margin == 1 or extra:
                opts.append(pk("Every run mattered.", "It went down to the wire.", "Nobody could relax in this one.", "This one was tight all the way.")
                            + f" The {WT} {lv} the {LT} {score} {when}{inn}{ctx}{star_clause()}.")
            if shutout:
                opts.append(pk(f"The {LT} never got on the board.", "Pitching carried the day.", "Zeros all the way across for the other side.")
                            + f" The {WT} {lv} them {score} {when}{ctx}{star_clause()}.")
            if total >= 17:
                opts.append(pk("Bring a calculator.", "The scoreboard got a workout.", "Pitchers, look away.")
                            + f" The {WT} outscored the {LT} {score} {when}{ctx}{star_clause()}.")
        lede = pk(*opts)
        flow = C.game_flow(f.get("line_score") or {}, "home" if w is h else "away", pk)
        if km and km.get("go_ahead"):
            flow = ""  # the play-by-play tells it better below
        ctx_s = context_sentence(f.get("context") or [], w["team"], l["team"], pk)
        paras = [lede + (" " + ctx_s if ctx_s else "") + (" " + flow if flow else "")]
        if km:
            kp, notes2 = self._moment_paras(km, f, w, l, W, Lo, margin)
            if kp:
                paras.append(kp)

        # ---------------------------------------------------------- the rest of the offense
        others = [x for x in stars if x is not star and not str(x["name"]).startswith("#")][:3]
        mine = [x for x in others if x["team"] == w["team"]]
        theirs = [x for x in others if x["team"] != w["team"]]
        bits = []
        if mine:
            bits.append(pk(join(f"{x['name']} ({x['line']})" for x in mine) + pk(" also contributed.", " chipped in.", " added to the attack.", " did damage too.", " helped out."),
                           "Support came from " + join(f"{x['name']} ({x['line']})" for x in mine) + ".",
                           pk("He had help: ", "Plenty of help, too: ") + join(f"{x['name']} went {x['line']}" for x in mine) + "."))
        if theirs:
            bits.append(pk(f"For the {Lo}, " + join(f"{x['name']} went {x['line']}" for x in theirs) + ".",
                           f"In a losing effort, " + join(f"{x['name']} went {x['line']}" for x in theirs) + ".",
                           f"On the other side, " + join(f"{x['name']} ({x['line']})" for x in theirs) + (" did what he could." if len(theirs) == 1 else " did what they could."),
                           f"The {Lo} got " + join(f"{x['line']} from {x['name']}" for x in theirs) + "."))
        if bits:
            paras.append(" ".join(bits))

        # ---------------------------------------------------------- other feats from the box score
        used = {big["text"]} if big else set()
        odd_h = [x for x in feats if x["kind"].startswith("odd_") and ((x.get("detail") or {}).get("history") or (x.get("detail") or {}).get("real"))]
        extras = [x["text"] for x in feats if x["text"] not in used and x["pri"] >= 2.5 and x["kind"] not in ("strikeouts",) and x not in odd_h[:1]][:3]
        if extras:
            paras.append(pk("Also of note: ", "Box score notes: ", "Elsewhere in the box: ", "Worth noting: ") + "; ".join(extras) + ".")
        if km and notes2:
            paras.append(" ".join(notes2))
        odd = next((x for x in feats if x["kind"].startswith("odd_") and ((x.get("detail") or {}).get("history") or (x.get("detail") or {}).get("real"))), None)
        if odd:
            if odd is not big:
                paras.append(cap(odd["text"]) + ". " + history_sentence(odd["detail"], pk))
            else:
                paras.append(history_sentence(odd["detail"], pk))

        # ---------------------------------------------------------- pitching
        pit = []
        if wp:
            q = _ip_parts(wp["line"])
            ipp = self._ip_phrase(wp["line"])
            if q and q["ip"] >= 7 and q["er"] <= 1:
                pit.append(pk(f"{wp['name']} was dominant, allowing {ipp}.", f"{wp['name']} was the story on the mound: {ipp}.",
                              f"{wp['name']} dealt, giving up {ipp}, and earned the win.", f"{wp['name']} carved through the lineup ({wp['line']}) for the win."))
            elif q and q["ip"] < 5 and wp.get("starter") is False:
                pit.append(pk(f"{wp['name']} got the win in relief.", f"Reliever {wp['name']} picked up the win.", f"The win went to {wp['name']}, out of the bullpen."))
            else:
                pit.append(pk(f"{wp['name']} earned the win, allowing {ipp}.", f"{wp['name']} picked up the win ({wp['line']}).",
                              f"{wp['name']} ({wp['line']}) got the win.", f"The win went to {wp['name']}, who allowed {ipp}.",
                              f"{wp['name']} was credited with the win after {ipp}."))
        if sv:
            pit.append(pk(f"{sv['name']} recorded the save.", f"{sv['name']} nailed down the save.", f"{sv['name']} slammed the door for the save.",
                          f"{sv['name']} closed it out.", f"{sv['name']} locked down the final outs for the save."))
        if lp:
            q = _ip_parts(lp["line"])
            if q and q["ip"] < 4 and lp.get("starter"):
                pit.append(pk(f"{lp['name']} didn't make it out of the {ordinal(int(q['ip']) + 1)} and took the loss ({lp['line']}).",
                              f"It was a short night for {lp['name']}, who lasted {q['inn']} {'inning' if q['inn'] == '1' else 'innings'} and took the loss.",
                              f"{lp['name']} was knocked out early ({lp['line']}) and took the loss."))
            elif q and q["ip"] >= 7 and q["er"] <= 2:
                pit.append(pk(f"{lp['name']} pitched well enough to win ({lp['line']}) but took the loss.",
                              f"Hard-luck loss for {lp['name']}, who allowed {self._ip_phrase(lp['line'])}.",
                              f"{lp['name']} deserved better: {lp['line']}, and the loss."))
            else:
                pit.append(pk(f"{lp['name']} took the loss ({lp['line']}).", f"{lp['name']} was charged with the loss after {self._ip_phrase(lp['line'])}.",
                              f"The loss went to {lp['name']} ({lp['line']}).", f"{lp['name']} ({lp['line']}) took the defeat.",
                              f"{lp['name']} absorbed the loss."))
        for x in feats:
            if x["kind"] == "strikeouts" and x is not big and x["pri"] >= 2.5:
                pit.append(pk(f"{x['name']} struck out {x['detail']['k']}.", f"{x['name']} piled up {x['detail']['k']} strikeouts.",
                              f"{x['detail']['k']} strikeouts for {x['name']}."))
        if pit:
            paras.append(" ".join(pit))

        wire = f.get("ootp_wire_story")
        if wire and ". " in wire:
            first, rest = wire.split(". ", 1)
            body = split_wire(rest if first in head or len(first) < 60 else wire)
            paras.extend(body[:3] if km else body[:6])

        ws, ls_ = f.get("winner_standing") or {}, f.get("loser_standing") or {}
        st = standing_sentence(w["team"], ws)
        if st and f.get("game_type") == "regular season":
            past = "games_back" not in ws
            if past:
                st = st.replace(" are ", " " + pk("improved to", "moved to", "climbed to", "are now") + " ", 1)
                lst = standing_sentence(l["team"], ls_).replace(" are ", " " + pk("fell to", "dropped to", "slipped to", "are now") + " ", 1)
            else:
                lst = standing_sentence(l["team"], ls_)
            paras.append(st + " " + lst)
        if f.get("attendance"):
            n = f"{f['attendance']:,}"
            paras.append(pk(f"Attendance: {n}.", f"A crowd of {n} was on hand.", f"{n} fans were in the stands.", f"Paid attendance: {n}."))
        dek = f"{w['team']} {w['runs']}, {l['team']} {l['runs']}" + (f" ({f['innings']})" if extra else "")
        return dict(headline=head, dek=dek, body="\n\n".join(p for p in paras if p))

    # ============================================================== feats (box score)
    def _moment_paras(self, km, f, w, l, W, Lo, margin):
        """The play that decided it (and how they got there), plus a few things only the play-by-play shows."""
        pk = self.pick
        side_team = {"home": f["home"]["team"], "away": f["away"]["team"]}
        T = lambda side: nick(side_team[side])  # noqa: E731
        go, tie, first = km.get("go_ahead"), km.get("tying"), km.get("first")
        out = []

        def when(x, walk=False):
            if walk or (x["inning"] >= 9 and x["side"] == "home"):
                return f"in the bottom of the {ordinal(x['inning'])}"
            return pk(f"in the {ordinal(x['inning'])}", f"in the {ordinal(x['inning'])} inning")

        def sc(d):
            a, b = sorted([d["away"], d["home"]], reverse=True)
            return f"{a}-{b}"

        def off(x):
            return f" off {x['pitcher']}" if x.get("pitcher") and x.get("by_batter") else ""

        two = lambda x: " with two outs" if x.get("two_outs") else ""  # noqa: E731

        if go and km.get("walkoff"):
            B = go["batter"]
            b = go["before"]
            situ = "with the score tied" if b["away"] == b["home"] else f"with the {T(km['winner'])} down a run" if abs(b["away"] - b["home"]) == 1 else "trailing"
            if go.get("by_batter") and go["kind"] in ("walk", "hbp"):
                out.append(pk(f"{B} {go['verb']}{off(go)} {when(go, True)} to force in the winning run.",
                              f"{cap(when(go, True))}, {B} {go['verb']}{off(go)}, and the {W} won without swinging the bat."))
            elif go.get("by_batter"):
                out.append(pk(f"{B} ended it {when(go, True)}, {go['verb'].replace('hit a', 'with a', 1) if go['verb'].startswith('hit a') else 'when he ' + go['verb']}{off(go)}{two(go).rstrip(',')}.",
                              f"{cap(when(go, True))}, {situ}, {B} {go['verb']}{off(go)} to win it.",
                              f"It came down to the last swing: {B} {go['verb']}{off(go)} {when(go, True)}{two(go).rstrip(',')}, and the {W} poured out of the dugout."))
            else:
                out.append(f"The winning run scored on {go['noun']} {when(go, True)}.")
        elif go:
            B = go["batter"]
            b, a = go["before"], go["after"]
            tied = b["away"] == b["home"]
            to = f"break a {b['away']}-{b['home']} tie" if tied else f"put the {W} ahead {sc(a)}"
            if not go.get("by_batter"):
                who = go.get("scorer")
                if go["noun"].startswith("a play"):
                    out.append(f"The go-ahead run scored {when(go)}" + (f", with {who} crossing the plate." if who else "."))
                else:
                    out.append(pk(f"The go-ahead run scored {when(go)} on {go['noun']}" + (f", with {who} racing home." if who else "."),
                                  f"{cap(go['noun'])} {when(go)} brought in the run that put the {W} ahead for good."))
            elif km.get("never_trailed") and first and first.get("batter_id") == go.get("batter_id") and first["inning"] == go["inning"]:
                out.append(pk(f"The {W} scored first, on {B}'s {go['noun']}{off(go)} {when(go)}, and never trailed.",
                              f"{B} {go['verb']} {when(go)} to give the {W} the lead, and they never gave it back.",
                              f"{B}'s {go['noun']} {when(go)} put the {W} on top for good."))
            else:
                out.append(pk(f"The decisive blow came {when(go)}, when {B} {go['verb']}{off(go)}{two(go).rstrip(',')} to {to}.",
                              f"{B} {go['verb']}{off(go)} {when(go)}{two(go).rstrip(',')} to {to}, and the {W} never gave the lead back.",
                              f"{cap(when(go))},{' with two outs,' if go.get('two_outs') else ''} {B} {go['verb']} to {to}. The {W} didn't trail again.",
                              f"The go-ahead run came {when(go)} on {B}'s {go['noun']}{off(go)}."))
            if tie:
                tb = tie["after"]
                if tie.get("by_batter"):
                    out.insert(0, pk(f"{tie['batter']} tied it at {tb['away']} {when(tie)} with {_art(tie['noun'])} {tie['noun']}.",
                                     f"First, {tie['batter']} {tie['verb']} {when(tie)} to tie it, {tb['away']}-{tb['home']}.",
                                     f"The comeback started with {tie['batter']}'s game-tying {tie['noun']} {when(tie)}."))
                else:
                    who = tie.get("scorer")
                    out.insert(0, (f"{who} scored the tying run {when(tie)} on {tie['noun']}." if who and not tie["noun"].startswith("a play")
                                   else f"The {W} tied it at {tb['away']} {when(tie)}."))
        n = km.get("lead_changes", 0)
        if n >= 3:
            out.append(pk(f"The lead changed hands {num_word(n)} times.", f"It was a back-and-forth game, with {num_word(n)} lead changes.",
                          f"Neither side could hold a lead for long: {num_word(n)} lead changes in all."))
        elif km.get("ties", 0) >= 3:
            out.append(f"The game was tied {num_word(km['ties'])} times.")
        bi = km.get("big_inning")
        if bi and not (go and go["inning"] == bi["inning"] and go["side"] == bi["side"] and bi["runs"] < 5):
            team = T(bi["side"])
            keys = [k for k in bi.get("key") or [] if k and k.get("by_batter") and k["kind"] in ("hr", "hit", "sf", "squeeze")
                    and not (go and k.get("batter_id") == go.get("batter_id") and k["inning"] == go["inning"])][:2]
            kt = (pk(", keyed by ", ", highlighted by ", ", with the damage done by ") + join(f"{k['batter']}'s {k['noun']}" for k in keys)) if keys else ""
            same = go and go["inning"] == bi["inning"] and go["side"] == bi["side"]
            if same:
                out.append(pk(f"It was part of a {bi['runs']}-run inning" + (", with " + join(f"{k['batter']}'s {k['noun']}" for k in keys) + " adding on." if keys else "."),
                              f"By the time the {ordinal(bi['inning'])} was over, the {team} had scored {num_word(bi['runs'])}" + (", with " + join(f"{k['batter']}'s {k['noun']}" for k in keys) + " adding on." if keys else ".")))
            elif bi["side"] == km["winner"]:
                out.append(pk(f"The {team} broke it open with a {bi['runs']}-run {ordinal(bi['inning'])}{kt}.",
                              f"A {bi['runs']}-run {ordinal(bi['inning'])} did most of the damage{kt}.",
                              f"The big inning was the {ordinal(bi['inning'])}: {num_word(bi['runs'])} runs{kt}."))
            else:
                out.append(pk(f"The {team} made it interesting with {num_word(bi['runs'])} runs in the {ordinal(bi['inning'])}{kt}, but it wasn't enough.",
                              f"A {bi['runs']}-run {ordinal(bi['inning'])} for the {team}{kt} came up short."))
        for k in (km.get("struck_out_side") or [])[:1]:
            if k["inning"] >= 8:
                out.append(pk(f"{k['pitcher']} struck out the side in the {ordinal(k['inning'])}.", f"{k['pitcher']} fanned all three batters he faced in the {ordinal(k['inning'])}."))
        fo = km.get("final_out")
        if fo and margin <= 3 and not km.get("walkoff"):
            out.append(pk(f"{fo['pitcher']} struck out {fo['batter']} {fo['how']} to end it.", f"It ended with {fo['batter']} striking out {fo['how']} against {fo['pitcher']}.",
                          f"{fo['pitcher']} got {fo['batter']} {fo['how']} for the final out."))
        notes = []
        lh = km.get("longest_hr")
        if lh and lh["dist"] >= 420:
            notes.append(pk(f"{lh['batter']}'s homer {when(lh)} traveled {lh['dist']} feet.", f"{lh['batter']} hit the longest ball of the game, a {lh['dist']}-foot shot {when(lh)}.",
                            f"Tape-measure blast: {lh['batter']}'s {lh['noun']} went {lh['dist']} feet."))
        hd = km.get("hardest")
        if hd and hd["ev"] >= 112 and not (lh and hd.get("batter_id") == lh.get("batter_id") and hd["inning"] == lh["inning"]):
            what = hd["noun"] if hd.get("rbi_runs") or hd["kind"] in ("hr", "hit") else "out"
            if hd["kind"] in ("hr", "hit"):
                notes.append(pk(f"{hd['batter']}'s {what} left the bat at {hd['ev']:.1f} mph, the hardest-hit ball of the game.",
                                f"Hardest-hit ball: {hd['batter']}'s {what} {when(hd)}, at {hd['ev']:.1f} mph."))
            else:
                notes.append(f"{hd['batter']} hit a {hd['ev']:.1f} mph rocket {when(hd)}, but right at someone.")
        lob = (km.get("lob") or {}).get(km["loser"], 0)
        if lob >= 10:
            notes.append(pk(f"The {Lo} left {lob} runners on base.", f"The {Lo} stranded {lob}.", f"{lob} runners left on base will sting for the {Lo}."))
        dp = (km.get("dp_turned") or {}).get(km["winner"], 0)
        if dp >= 3:
            notes.append(pk(f"The {W} turned {num_word(dp)} double plays.", f"{cap(num_word(dp))} double plays helped the {W} pitchers out."))
        return " ".join(out), notes

    def k_feat(self):
        f = self.f
        if not f.get("box"):
            return _orig["k_feat"](self)
        pk = self.pick
        k, d = f["feat"], f.get("detail") or {}
        if k.startswith("odd_"):
            return odd_feat(self, f, k, d)
        P, T, O = f["player"], nick(f["team"]), nick(f.get("opponent") or "")
        Ln = surname(P) if P else ""
        when = f"on {f['date']}"
        result = (pk(f"The {T} won, {f['score']}.", f"It came in a {f['score']} {T} win.", f"The {T} won the game {f['score']}.")
                  if f.get("won") else pk(f"The {T} lost anyway, {f['score']}.", f"It came in a {f['score']} loss.", f"The {O} won the game, {f['score']}."))
        bat = f"{d.get('h')}-for-{d.get('ab')}" if "h" in d else ""
        paras = []
        if k == "cycle":
            head = pk(f"{P} hits for the cycle", f"{P} completes the cycle against the {O}", f"Single, double, triple, homer: {P} hits for the cycle",
                      f"Cycle! {P} does it all vs. {O}")
            paras.append(pk(f"{P} hit for the cycle {when} against the {f['opponent']}, going {bat} with {plural(d['rbi'], 'RBI', 'RBI')}.",
                            f"Single, double, triple, home run. {P} collected all four {when}, finishing {bat} against the {f['opponent']}.",
                            f"{P} joined one of baseball's most exclusive clubs {when}: he hit for the cycle against the {f['opponent']} ({bat})."))
            paras.append(pk("Cycles are rarer than no-hitters; the triple is usually the hard part.", "It's one of the rarest feats in the sport, rarer than a no-hitter.",
                            "The triple is what makes it hard, and he got it."))
        elif k in ("four_hr", "three_hr"):
            n = 4 if k == "four_hr" else 3
            head = pk(f"{P} homers {num_word(n)} times against the {O}", f"{num_word(n).capitalize()}-homer game for {P}", f"{P} goes deep {num_word(n)} times",
                      f"{P} launches {num_word(n)} home runs vs. {O}")
            paras.append(pk(f"{P} went deep {num_word(n)} times {when} against the {f['opponent']}, finishing {bat} with {d['rbi']} RBI.",
                            f"{num_word(n).capitalize()} swings, {num_word(n)} home runs. {P} did it {when} against the {f['opponent']} ({bat}, {d['rbi']} RBI).",
                            f"{P} had the power stroke going {when}: {num_word(n)} homers against the {f['opponent']}, {d['rbi']} RBI in all."))
            if n == 4:
                paras.append("Four-homer games are rarer than perfect games in big-league history.")
        elif k in ("six_hit", "five_hit"):
            n = d["h"]
            head = pk(f"{P} collects {num_word(n)} hits vs. {O}", f"{num_word(n).capitalize()}-hit game for {P}", f"{P} goes {bat} against the {O}",
                      f"{P} can't be retired: {bat} vs. {O}")
            xb = [x for x in (f"{d['hr']} HR" if d.get("hr") else "", f"{d['d']} 2B" if d.get("d") else "", f"{d['t']} 3B" if d.get("t") else "") if x]
            paras.append(pk(f"{P} went {bat} {when} against the {f['opponent']}" + (f", with {join(xb)}" if xb else "") + f" and {plural(d['rbi'], 'RBI', 'RBI')}.",
                            f"There was no getting {Ln} out {when}. He went {bat} against the {f['opponent']}" + (f" ({join(xb)})." if xb else "."),
                            f"{num_word(n).capitalize()} times up, {num_word(n)} hits: {P} went {bat} {when} against the {f['opponent']}."))
        elif k == "big_rbi":
            head = pk(f"{P} drives in {d['rbi']} against the {O}", f"{d['rbi']}-RBI game for {P}", f"{P} knocks in {d['rbi']} runs vs. {O}")
            paras.append(pk(f"{P} drove in {d['rbi']} runs {when} against the {f['opponent']}, going {bat}" + (f" with {plural(d['hr'], 'homer')}." if d.get("hr") else "."),
                            f"{d['rbi']} RBI in one game: {P} did it {when} against the {f['opponent']} ({bat})."))
        elif k in ("xbh", "triples", "runs", "steals"):
            what = {"xbh": f"{d['d'] + d['t'] + d['hr']} extra-base hits", "triples": f"{d['t']} triples", "runs": f"{d['r']} runs scored",
                    "steals": f"{d['sb']} stolen bases"}[k]
            head = pk(f"{P}: {what} against the {O}", f"{what.capitalize()} for {P} vs. {O}", f"{P} runs wild with {what}")
            paras.append(f"{P} finished with {what} {when} against the {f['opponent']}, going {bat}.")
        elif k == "perfect":
            head = pk(f"{P} throws a perfect game against the {O}", f"Perfect: {P} retires all 27 {O}", f"{P} is perfect vs. {O}")
            paras.append(pk(f"Twenty-seven up, twenty-seven down. {P} threw a perfect game against the {f['opponent']} {when}, striking out {d.get('k')}.",
                            f"{P} was perfect {when}: no hits, no walks, nobody on base for the {f['opponent']}. He struck out {d.get('k')}."))
            if d.get("pi"):
                paras.append(f"He needed {d['pi']} pitches.")
        elif k == "no_hitter":
            head = pk(f"{P} no-hits the {O}", f"{P} throws a no-hitter against the {O}", f"No-hitter for {P}", f"{P} holds the {O} hitless")
            paras.append(pk(f"{P} threw a no-hitter against the {f['opponent']} {when}, with {plural(d.get('k', 0), 'strikeout')} and {plural(d.get('bb', 0), 'walk')}.",
                            f"The {f['opponent']} didn't get a hit off {P} {when}. He finished with {d.get('k')} strikeouts" + (f" on {d['pi']} pitches." if d.get("pi") else ".")))
        elif k == "combined_no_hitter":
            ps = d.get("pitchers") or [P]
            head = pk(f"{T} combine to no-hit the {O}", f"Combined no-hitter: {T} hold {O} hitless", f"{len(ps)} {T} pitchers no-hit the {O}")
            paras.append(pk(f"{join(ps)} combined to hold the {f['opponent']} without a hit {when}, striking out {d.get('k')} in all.",
                            f"It took {num_word(len(ps))} pitchers, but the {f['team']} no-hit the {f['opponent']} {when}: {join(ps)}."))
            paras.append(pk("OOTP's news feed doesn't announce combined no-hitters, but the box score doesn't lie.",
                            "It's a team no-hitter, and it counts."))
        elif k == "one_hitter":
            head = pk(f"{P} one-hits the {O}", f"{P} throws a one-hitter", f"One hit, nine innings: {P} vs. {O}")
            paras.append(f"{P} went the distance {when} and allowed one hit to the {f['opponent']}, striking out {d['k']}.")
        elif k == "maddux":
            head = pk(f"{P} throws a Maddux against the {O}", f"{d['pi']} pitches, nine shutout innings for {P}", f"Efficient: {P} blanks {O} on {d['pi']} pitches")
            paras.append(pk(f"{P} threw a complete-game shutout against the {f['opponent']} {when}, and needed only {d['pi']} pitches.",
                            f"Nine innings, no runs, {d['pi']} pitches: {P} was as efficient as it gets {when} against the {f['opponent']}."))
            paras.append("A shutout in under 100 pitches is known as a Maddux, after the master of the form.")
        elif k == "cg_shutout":
            head = pk(f"{P} goes the distance, blanks {O}", f"Complete-game shutout for {P}")
            paras.append(f"{P} threw a complete-game shutout against the {f['opponent']} {when}, allowing {plural(d['ha'], 'hit')} with {d['k']} strikeouts.")
        elif k == "strikeouts":
            head = pk(f"{P} strikes out {d['k']} against the {O}", f"{d['k']}-strikeout game for {P}", f"{P} fans {d['k']} {O}",
                      f"{P} overpowers the {O} with {d['k']} strikeouts")
            q = _ip_parts(_line(d))
            inn = f"{q['inn']} {'inning' if q['inn'] == '1' else 'innings'}"
            allowed = f"{plural(d.get('r', 0), 'run')} on {plural(d.get('ha', 0), 'hit')}"
            paras.append(pk(f"{P} struck out {d['k']} {f['opponent']} hitters {when}, allowing {allowed} over {inn}.",
                            f"{d['k']} strikeouts in {inn}: that was {P}'s day {when} against the {f['opponent']}. He allowed {allowed}.",
                            f"The {f['opponent']} couldn't touch {P} {when}. He struck out {d['k']} in {inn} and gave up {allowed}."))
        else:
            return _orig["k_feat"](self)
        if not f.get("won") and k in ("no_hitter", "combined_no_hitter", "perfect"):
            result = pk(f"And somehow, the {T} lost anyway, {f['score']}: walks and errors did the damage.",
                        f"The strangest part: the {T} lost, {f['score']}. You can lose without allowing a hit, and they did.")
        paras.append(result)
        cs = context_sentence(f.get("context") or [], f["team"], f.get("opponent") or "", pk) if f.get("won") else ""
        if cs:
            paras.append(cs)
        if f.get("others"):
            paras.append(pk("Also in that game: ", "Elsewhere in the box score: ") + "; ".join(f["others"]) + ".")
        info = f.get("player_info") or {}
        from .prose import _season_tail
        tail = _season_tail(info, f"in {f['date'][-4:]}")
        if tail:
            paras.append(tail)
        return dict(headline=head, dek=f"{f['team']} · {f['date']}", body="\n\n".join(paras))

    # ============================================================== injuries, signings, trades, moves: fresh ledes
    def k_injury(self):
        out = _orig["k_injury"](self)
        f = self.f
        pk = self.pick
        P, T = f["player"], nick(f["team"])
        pos = (f.get("player_info") or {}).get("pos", "")
        Ln = surname(P)
        if f["placed"]:
            il = f"{f['il_days']}-day injured list" if f.get("il_days") else "injured list"
            hurt = f.get("injury")
            out["headline"] = pk(f"{T} place {P} on {il}", f"{P} lands on the {il}", f"Injury sidelines {T}' {P}",
                                 f"{T} lose {P} to the {il}", f"{P} heads to the IL" + (f" with {hurt}" if hurt and len(hurt) < 40 else ""),
                                 f"{T} without {P} for now", f"Setback for {T}: {P} to the IL")
            lede = pk(f"The {f['team']} placed {pos} {P} on the {il} on {f['date']}.",
                      f"{P} is headed to the {il}. The {f['team']} made the move on {f['date']}.",
                      f"The {T} will be without {P} for a while. The {pos} went on the {il} on {f['date']}.",
                      f"Bad news for the {T}: {P} landed on the {il} on {f['date']}.",
                      f"{cap(f['date'])}: the {T} moved {P} to the {il}.")
        else:
            out["headline"] = pk(f"{P} back from the injured list", f"{T} activate {P}", f"{P} returns for the {T}", f"{T} get {P} back",
                                 f"{P} is back", f"Reinforcements: {T} activate {P}")
            lede = pk(f"The {f['team']} activated {pos} {P} from the injured list on {f['date']}.",
                      f"{P} is back. The {f['team']} activated him from the injured list on {f['date']}.",
                      f"Help has arrived for the {T}: {P} came off the injured list on {f['date']}.",
                      f"The {T} welcomed back {P} on {f['date']}, activating him from the IL.")
        body = out["body"].split("\n\n")
        body[0] = lede
        out["body"] = "\n\n".join(body)
        return out

    def k_signing(self):
        out = _orig["k_signing"](self)
        f = self.f
        pk = self.pick
        p = f.get("player") or {}
        who = p.get("name") or "Free agent"
        team = (f.get("team") or {}).get("team", "")
        T = nick(team)
        y, tot, aav = f["years"], f["total"], f["aav"]
        yr = a_an(f"{y}-year")
        if f["kind"] == "extension":
            out["headline"] = pk(f"{who} extends with {T}: {plural(y, 'year')}, {tot}", f"{T} lock up {who} for {plural(y, 'more year')}",
                                 f"{who}, {T} agree to {y}-year extension", f"{T} keep {who} around with {tot} extension",
                                 f"{who} staying put: {y} more years with {T}")
            lede = pk(f"The {team} have locked up {who} with {yr} extension worth {tot}, about {aav} a season.",
                      f"{who} isn't going anywhere. The {T} signed him to {yr}, {tot} extension, an average of {aav} a year.",
                      f"The {T} made a long-term commitment to {who}: {plural(y, 'year')} and {tot}.",
                      f"{who} and the {team} agreed on {yr} extension worth {tot} ({aav} per season).")
        else:
            out["headline"] = pk(f"{who} signs with {T}: {plural(y, 'year')}, {tot}", f"{T} land {who} on {y}-year deal",
                                 f"{who}, {T} agree to {y}-year, {tot} deal", f"{T} add {who}", f"{who} heads to the {T}",
                                 f"{T} sign {who} for {tot}")
            lede = pk(f"{who} has signed {yr}, {tot} deal with the {team}, an average of {aav} a season.",
                      f"The {T} have added {who} on {yr} contract worth {tot}.",
                      f"{who} is joining the {T} on {yr}, {tot} deal ({aav} a year).",
                      f"New addition for the {T}: {who}, on {yr} deal worth {tot}.",
                      f"The {team} reached agreement with {who} on {yr}, {tot} contract.")
        when = str(f.get("date") or "")
        if when.startswith("sometime between"):
            lede += f" The deal got done {when.split(' (')[0]}."
        body = out["body"].split("\n\n")
        body[0] = lede
        out["body"] = "\n\n".join(body)
        return out

    def k_trade(self):
        out = _orig["k_trade"](self)
        f = self.f
        pk = self.pick
        txt = f["summary"]
        m = re.match(r"The (.+?) traded (.+?) to the (.+?), getting (.+?) in return", txt)
        if m:
            t1, sent, t2, got = m.groups()
            names = lambda s: [re.sub(r"^\d+-year old (minor league )?\w+ ", "", x).strip() for x in re.split(r",\s*(?:and\s+)?|\s+and\s+", s)]
            got_n, sent_n = names(got), names(sent)
            if len(got_n) == 1 and len(sent_n) == 1:
                out["headline"] = pk(f"{nick(t1)} trade {sent_n[0]} to {nick(t2)} for {got_n[0]}", f"{nick(t1)} deal {sent_n[0]} to {nick(t2)}",
                                     f"{sent_n[0]} to {nick(t2)}, {got_n[0]} to {nick(t1)}", f"{nick(t1)}, {nick(t2)} swap {sent_n[0]} and {got_n[0]}",
                                     f"Trade: {nick(t1)} get {got_n[0]} for {sent_n[0]}")
            elif len(got_n) == 1:
                out["headline"] = pk(f"{nick(t1)} acquire {got_n[0]} from {nick(t2)}", f"{got_n[0]} dealt to {nick(t1)}",
                                     f"{nick(t1)} land {got_n[0]} in {len(sent_n) + 1}-player deal", f"{nick(t2)} send {got_n[0]} to {nick(t1)}")
            else:
                out["headline"] = pk(f"{nick(t1)}, {nick(t2)} swap {len(sent_n) + len(got_n)} players", f"{len(sent_n) + len(got_n)}-player trade between {nick(t1)} and {nick(t2)}",
                                     f"{nick(t1)} and {nick(t2)} make a {len(sent_n) + len(got_n)}-player deal")
            lede = pk(txt, f"It's a deal. {txt}", f"In a trade announced {f['date']}, " + txt[0].lower() + txt[1:],
                      f"The {t1} and the {t2} have made a trade. The {nick(t1)} sent {sent} to {nick(t2)} for {got}.",
                      f"Trade alert: the {t1} acquired {got} from the {t2} for {sent}.",
                      f"{cap(f['date'])}: the {nick(t1)} got {got} from the {nick(t2)}, sending {sent} the other way.")
            body = out["body"].split("\n\n")
            body[0] = lede
            out["body"] = "\n\n".join(body)
        return out


LIGHT = ("opener", "even", "two_oh")
LOSER = ("lost_first", "below_500", "l100", "lose_streak")


def context_sentence(ctx, wt, lt, pick):
    """'With the win, the Cubs completed a three-game sweep of the Red Sox. The Red Sox fell out of first place.'"""
    ctx = [c for c in ctx if isinstance(c, dict) and "kind" in c] if isinstance(ctx, list) else []
    if not ctx:
        return ""
    W, Lo = nick(wt), nick(lt)
    big = [c["text"] for c in ctx if c["kind"] not in LOSER + LIGHT]
    light = [c["text"] for c in ctx if c["kind"] in LIGHT]
    theirs = [c["text"] for c in ctx if c["kind"] in LOSER][:1]
    if len(big) > 1 and "," in big[0]:
        big = big[:1]
    out = []
    if big:
        out.append(pick("With the win, the ", "And with that, the ", "In the process, the ", "The win also means the ")
                   .replace("The win also means the ", "With it, the ") + f"{W} " + join(big[:2]) + ".")
    elif light:
        out.append(f"The {W} " + light[0] + ".")
    if theirs:
        out.append(f"The {Lo} " + theirs[0] + ".")
    return " ".join(out)


def history_sentence(d, pick):
    """'It was the biggest inning by any team since ...' plus a real-life record note, from an oddity's detail."""
    out = []
    if d.get("history"):
        out.append(pick("It was ", "That made it ", "By the numbers, it was ") + d["history"] + ".")
    if d.get("real"):
        out.append(pick("For perspective, ", "For the record, ", "Some perspective: ") + d["real"] + ".")
    return " ".join(out)


def _line_score_sentence(ls, team_side):
    """'Cubs by inning: 0-0-0-13-0-0-0-0-x.'"""
    if not ls or team_side not in ls:
        return ""
    return "-".join(str(x) if x != "" else "x" for x in ls[team_side])


def odd_feat(self, f, k, d):
    """Feat story for an odd game (game_oddities): a 13-run inning, a 9-run comeback, a 17-inning marathon..."""
    pk = self.pick
    T, O = nick(f["team"]), nick(f.get("opponent") or "")
    TT, OO = f["team"], f.get("opponent") or ""
    when = f"on {f['date']}"
    inn = ordinal(d["inning"]) if d.get("inning") else ""
    runs, opp = d.get("runs", 0), d.get("opp_runs", 0)
    paras = []
    if k == "odd_one_inning":
        n, rest = d["big"], d.get("others", 8)
        head = pk(f"{T} score {n} in the {inn}, and nothing else", f"One inning, {n} runs: {T}' strange night vs. {O}",
                  f"{T} get all {n} runs in one inning against the {O}", f"{n}-run {inn} is all the {T} need" if f.get("won") else f"{T}' {n}-run {inn} not enough")
        paras.append(pk(f"The {TT} scored {n} runs in the {inn} inning against the {OO} {when}. In the other {num_word(rest)} {'inning' if rest == 1 else 'innings'}, they scored none.",
                        f"For one inning {when}, the {TT} couldn't be stopped: {n} runs in the {inn} against the {OO}. The rest of the night, they didn't score at all.",
                        f"All {n} of the {T}' runs {when} came in one burst, in the {inn} inning against the {OO}. Every other inning was a zero."))
    elif k == "odd_big_inning":
        n = d["big"]
        head = pk(f"{T} erupt for {n} runs in the {inn}", f"{n}-run {inn} inning powers {T}" if f.get("won") else f"{T} score {n} in the {inn} but fall",
                  f"{T} send the lineup around in a {n}-run {inn}")
        paras.append(pk(f"The {TT} scored {n} runs in the {inn} inning against the {OO} {when}.",
                        f"The {inn} inning {when} belonged to the {TT}: {n} runs against the {OO}."))
    elif k == "odd_wasted_inning":
        n = d["big"]
        head = pk(f"{T} score {n} in one inning and still lose", f"{n}-run {inn} not enough for {T}", f"{T} waste a {n}-run {inn}")
        paras.append(pk(f"The {TT} scored {n} runs in the {inn} inning against the {OO} {when}, and lost anyway.",
                        f"A {n}-run {inn} inning usually wins a game. Not for the {TT} {when}, who lost to the {OO} anyway."))
    elif k == "odd_comeback":
        n = d["deficit"]
        if d.get("late"):
            head = pk(f"{T} rally from {n} down in their last at-bat", f"{T} stun {O} with late {n}-run comeback", f"Down {n} in the last inning, {T} win")
            paras.append(f"The {TT} trailed the {OO} by {n} going into their final turn at bat {when}, and won.")
        else:
            head = pk(f"{T} erase {n}-run deficit to beat {O}", f"{T} come back from {n} down vs. {O}", f"Down {n}, {T} rally past {O}")
            paras.append(pk(f"The {TT} fell behind the {OO} by {n} runs {when} and came all the way back to win.",
                            f"Down {n} runs to the {OO} {when}, the {TT} won anyway."))
    elif k == "odd_every_inning":
        head = pk(f"{T} score in every inning vs. {O}", f"Every inning, a run: {T} vs. {O}")
        paras.append(f"The {TT} scored in every inning they came to bat against the {OO} {when}, one of the rarest things a lineup can do.")
    elif k == "odd_rout":
        head = pk(f"{T} rout {O} by {d['margin']}", f"{d['margin']}-run blowout: {T} bury {O}")
        paras.append(pk(f"The {TT} beat the {OO} {runs}-{opp} {when}, a {d['margin']}-run margin.",
                        f"Final score {when}: {T} {runs}, {O} {opp}. That's a {d['margin']}-run margin."))
    elif k == "odd_slugfest":
        head = pk(f"{d['total']} runs: {T} and {O} trade blows", f"Slugfest: {T}, {O} combine for {d['total']} runs")
        paras.append(f"The {TT} and the {OO} combined for {d['total']} runs {when}.")
    elif k == "odd_marathon":
        head = pk(f"{T} outlast {O} in {d['innings']} innings", f"{d['innings']}-inning marathon goes to {T}")
        paras.append(f"The {TT} and the {OO} played {d['innings']} innings {when} before the {nick(f['team'] if f.get('won') else OO)} finally won it.")
    elif k == "odd_outhit_win":
        head = pk(f"Outhit {d['opp_hits']}-{d['hits']}, {T} beat {O} anyway", f"{T} win despite being outhit by {d['opp_hits'] - d['hits']}")
        paras.append(f"The {OO} outhit the {TT} {d['opp_hits']}-{d['hits']} {when}. The {T} won anyway.")
    elif k == "odd_hits_no_runs":
        head = pk(f"{d['hits']} hits, {plural(runs, 'run')}: {T} strand the night away", f"{T} can't cash in {d['hits']} hits")
        paras.append(f"The {TT} had {d['hits']} hits against the {OO} {when} and scored {plural(runs, 'run')}.")
    else:
        head = cap(f["text"])
        paras.append(cap(f["text"]) + f" {when}.")
    hs = history_sentence(d, pk)
    if hs:
        paras.append(hs)
    ls = f.get("line_score")
    if ls and k in ("odd_one_inning", "odd_big_inning", "odd_wasted_inning", "odd_comeback", "odd_every_inning"):
        mine = "home" if f.get("side") == "home" else "away"
        theirs = "away" if mine == "home" else "home"
        a, b = _line_score_sentence(ls, mine), _line_score_sentence(ls, theirs)
        if a and b:
            paras.append(f"By inning: {T} {a}; {O} {b}.")
    if k != "odd_rout":
        paras.append(pk(f"Final: {T} {runs}, {O} {opp}." if f.get("won") else f"Final: {O} {opp}, {T} {runs}.",
                        f"The {T} {'won' if f.get('won') else 'lost'}, {max(runs, opp)}-{min(runs, opp)}."))
    cs = context_sentence(f.get("context") or [], f["team"], f.get("opponent") or "", pk) if f.get("won") else ""
    if cs:
        paras.append(cs)
    if f.get("others"):
        paras.append(pk("Also in that game: ", "Elsewhere in the box score: ") + "; ".join(f["others"]) + ".")
    return dict(headline=head, dek=f"{f['team']} · {f['date']}", body="\n\n".join(paras))


def _line(d):
    outs = d.get("outs", 0)
    ip = f"{outs // 3}.{outs % 3}" if outs % 3 else f"{outs // 3}.0"
    return f"{ip} IP, {d.get('ha', 0)} H, {d.get('er', 0)} ER, {d.get('bb', 0)} BB, {d.get('k', 0)} K"


for _k, _v in vars(VarietyProse).items():
    if _k.startswith(("k_", "_moment")):
        setattr(Prose, _k, _v)
