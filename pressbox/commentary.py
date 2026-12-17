"""Commentary: the analysis paragraphs that sit around the numbers, MLB.com style.

Each helper reads computed facts (team profiles, player context, expected stats, contract value,
targets) and returns sentences. Nothing here invents information; every claim is a reading of a
number in the facts. Every idea has several phrasings, chosen by the story's own seeded `pick`, so
thirty capsules in one power rankings piece don't all sound alike.
"""
from __future__ import annotations

from .prose import a_an, cap, join, nick, num_word, ordinal, plural, season_line


def _first(*opts):
    return opts[0]


def pct(rec: str) -> float:
    try:
        w, l = (int(x) for x in rec.split("-"))
        return w / (w + l) if w + l else 0.5
    except Exception:
        return 0.5


def games(rec: str) -> int:
    try:
        return sum(int(x) for x in rec.split("-"))
    except Exception:
        return 0


def rank_word(rank, n=30, pick=_first) -> str:
    if not rank:
        return ""
    if rank == 1:
        return pick("the best in baseball", "tops in MLB", "No. 1 in the majors")
    if rank == n:
        return pick("the worst in baseball", "last in MLB", "dead last in the majors")
    return pick(f"{ordinal(rank)} in MLB", f"{ordinal(rank)} in the majors", f"{ordinal(rank)} of {n}")


def tier(rank, n=30):
    if not rank:
        return None
    if rank <= max(3, n // 10):
        return "elite"
    if rank <= n // 3:
        return "good"
    if rank > n - max(3, n // 10):
        return "bad"
    if rank > n - n // 3:
        return "poor"
    return "average"


def an(n) -> str:
    """'a' or 'an' before a spoken number: an 11-game, an 8-game, a 13-game."""
    s = str(n)
    return "an" if s.startswith("8") or s in ("11", "18") or (s.startswith("18") and len(s) in (2, 5)) else "a"


def last(name: str) -> str:
    from .prose import surname
    return surname(name)


# ====================================================================== teams
# Season-in-progress rewrites for the review-style sentences below (applied in order).
PRESENT = [
    ("Runs were never the problem", "Runs haven't been the problem"), ("Few teams could match", "Few teams can match"),
    ("The offense was", "The offense has been"), ("The lineup did its job, scoring", "The lineup has done its job, scoring"),
    ("put up ", "has put up "), ("The offense never got going.", "The offense hasn't gotten going."),
    ("was a season-long struggle", "has been a struggle all season"), ("The bats went quiet.", "The bats have gone quiet."),
    ("crossed the plate", "have crossed the plate"), ("team OPS was", "team OPS is"), ("runs ranked", "runs rank"),
    ("The lineup was middle", "The lineup is middle"), ("Offensively they were", "Offensively they are"),
    ("the offense was neither", "the offense is neither"), ("Run prevention was", "Run prevention has been"),
    ("The pitching staff was the backbone", "The pitching staff has been the backbone"),
    ("Nobody was tougher", "Nobody has been tougher"), ("The pitching held up", "The pitching has held up"),
    ("The staff kept games close", "The staff has kept games close"), ("Pitching was the problem", "Pitching has been the problem"),
    ("couldn't keep", "can't keep"), ("allowed ranked", "allowed rank"), ("sank them", "is sinking them"),
    ("gave back", "has given back"), ("Starters posted", "Starters have posted"), ("Late innings were", "Late innings have been"),
    ("undercut a", "undercuts a"), ("The rotation was the weak link", "The rotation has been the weak link"),
    ("Starters put the bullpen in a bind all year", "Starters keep putting the bullpen in a bind"),
    ("kept it from getting", "have kept it from getting"), ("The staff was deep", "The staff is deep"),
    ("both delivered", "have both delivered"), ("There was no soft spot", "There's no soft spot"),
    ("cost them games", "has cost them games"), ("Relief was a weak spot", "Relief has been a weak spot"),
    ("record beat their", "record is beating their"), ("The record flattered them", "The record flatters them"),
    ("came from timing", "have come from timing"), ("they won ", "they have won "),
    ("They were better than their record", "They're better than their record"), ("they played like", "they've played like"),
    ("; they got ", "; they have "), ("Bad luck cost them", "Bad luck has cost them"), ("should have meant", "should mean"),
    ("They won the close ones, going", "They're winning the close ones:"), ("tells you something", "tells you something"),
    ("Tight games broke their way", "Tight games are breaking their way"), ("Close games went the other way", "Close games have gone the other way"),
    ("They couldn't close", "They can't close"), ("was the difference between a good season and this one", "is the difference between a good season and this one"),
    ("The high point was", "The high point so far is"), ("They ripped off", "They've ripped off"),
    ("was the season's best stretch", "is the season's best stretch so far"), ("did real damage", "has done real damage"),
    ("They lost ", "They've lost "), ("and never fully recovered", "and haven't fully recovered"), ("did lasting damage", "has done lasting damage"),
    ("Home cooking mattered", "Home cooking matters"), ("They were a different team", "They're a different team"),
    ("The road was a problem", "The road has been a problem"), ("bought only", "has bought only"), (" is a poor return", " is a poor return"),
    ("They did it on a budget", "They're doing it on a budget"), ("bought the", "has bought the"),
    ("Few front offices got more", "Few front offices have gotten more"), ("they won ", "they've won "),
    ("They spent like contenders", "They spend like contenders"), ("and won like them", "and win like them"),
    ("showed up in the standings", "is showing up in the standings"), ("broke out with", "has broken out with"),
    ("took a leap", "has taken a leap"), ("whose ", "whose "), ("blew past", "has blown past"), ("produced just", "has produced just"),
    ("was a disappointment", "has been a disappointment"), ("WAR was well short", "WAR is well short"),
    ("deserved better", "deserve better"), (" was better than the results showed", " has been better than the results show"),
    (" were better than the results showed", " have been better than the results show"), ("ran into bad luck", "have run into bad luck"),
    ("outran", "have outrun"), ("got some help", "have gotten some help"), ("that ranked", "that ranks"),
    ("got the most time and produced", "has gotten the most time and produced"), ("The position produced", "The position has produced"),
    ("held the job without locking it down", "has held the job without locking it down"), ("totaled", "has totaled"),
    (" was thin", " has been thin"), ("Nobody took hold", "Nobody has taken hold"), ("The DH job was", "The DH job has been"),
    ("The spot produced", "The spot has produced"), (" was a soft spot", " has been a soft spot"),
    ("Nobody nailed down", "Nobody has nailed down"), ("expected stats were better than his results", "expected stats are better than his results"),
]


def present(text: str) -> str:
    for a, b in PRESENT:
        text = text.replace(a, b)
    return text.replace("have have", "have").replace("has has", "has")


def team_notes(p: dict, T: str, pick=_first) -> dict:
    """Sentences about a team, sorted into what went right, what went wrong, and neutral context.

    Written as a season review; while the season is still going (p['live']) the sentences are put in the present."""
    out = _team_notes(p, T, pick)
    if p.get("live"):
        out = {k: [present(s) for s in v] for k, v in out.items()}
    xs = team_x_sentence(p.get("x") or {}, T, pick, live=bool(p.get("live")))
    if xs:
        out["ctx"].append(xs)
    return out


def _team_notes(p: dict, T: str, pick=_first) -> dict:
    n = p.get("n_teams", 30)
    good, bad, ctx = [], [], []
    off, pit = tier(p.get("rs_rank"), n), tier(p.get("ra_rank"), n)
    style = []
    if p.get("hr_rank") and p["hr_rank"] <= 5:
        style.append(pick(f"power ({p['hr']} homers, {ordinal(p['hr_rank'])} in MLB)",
                          f"the long ball ({p['hr']} home runs, {ordinal(p['hr_rank'])})"))
    if p.get("sb_rank") and p["sb_rank"] <= 5:
        style.append(pick(f"speed ({p['sb']} steals, {ordinal(p['sb_rank'])})",
                          f"pressure on the bases ({p['sb']} steals, {ordinal(p['sb_rank'])})"))
    style_txt = pick(f", built on {join(style)}", f", thanks to {join(style)}", f", with {join(style)} as calling cards") if style else ""
    rw = lambda r: rank_word(r, n, pick)
    if off == "elite":
        good.append(pick(f"The offense was among the best in the game: {p['rs']} runs, {rw(p['rs_rank'])}{style_txt}.",
                         f"Few teams could match this lineup. It scored {p['rs']} runs, {rw(p['rs_rank'])}{style_txt}.",
                         f"Runs were never the problem: {p['rs']} of them, {rw(p['rs_rank'])}{style_txt}."))
    elif off == "good":
        good.append(pick(f"The offense was a strength: {p['rs']} runs, {rw(p['rs_rank'])}{style_txt}.",
                         f"The lineup did its job, scoring {p['rs']} runs ({ordinal(p['rs_rank'])}){style_txt}.",
                         f"An above-average attack put up {p['rs']} runs, {rw(p['rs_rank'])}{style_txt}."))
    elif off in ("bad", "poor"):
        ops = f", and the {p['ops']} team OPS was {ordinal(p['ops_rank'])}" if p.get("ops") else ""
        bad.append(pick(f"The offense never got going. {p['rs']} runs ranked {ordinal(p['rs_rank'])} in MLB{ops}.",
                        f"Scoring was a season-long struggle: {p['rs']} runs, {rw(p['rs_rank'])}{ops}.",
                        f"The bats went quiet. Only {p['rs']} runs crossed the plate ({ordinal(p['rs_rank'])}){ops}."))
    else:
        ctx.append(pick(f"The lineup was middle of the pack, {ordinal(p['rs_rank'])} in runs{style_txt}.",
                        f"Offensively they were average, {ordinal(p['rs_rank'])} in runs scored{style_txt}.",
                        f"At {p['rs']} runs ({ordinal(p['rs_rank'])}), the offense was neither a weapon nor a liability{style_txt}."))
    era = f", with a {p['era']} team ERA" if p.get("era") else ""
    if pit == "elite":
        good.append(pick(f"Run prevention was elite: {p['ra']} runs allowed, {rw(p['ra_rank']).replace('best', 'stingiest')}{era}.",
                         f"The pitching staff was the backbone, allowing just {p['ra']} runs ({ordinal(p['ra_rank'])}){era}.",
                         f"Nobody was tougher to score on than this group, or close to it: {p['ra']} runs allowed, {ordinal(p['ra_rank'])}{era}."))
    elif pit == "good":
        good.append(pick(f"Run prevention was a strength: {p['ra']} runs allowed, {rw(p['ra_rank'])}{era}.",
                         f"The pitching held up its end, allowing {p['ra']} runs ({ordinal(p['ra_rank'])}){era}.",
                         f"The staff kept games close: {p['ra']} runs allowed, {ordinal(p['ra_rank'])} in MLB{era}."))
    elif pit in ("bad", "poor"):
        e2 = f", and a {p['era']} ERA" if p.get("era") else ""
        bad.append(pick(f"Pitching was the problem: {p['ra']} runs allowed, {ordinal(p['ra_rank'])} in MLB{e2}.",
                        f"The staff couldn't keep runs off the board. {p['ra']} allowed ranked {ordinal(p['ra_rank'])}{e2}.",
                        f"Run prevention sank them: {p['ra']} runs allowed ({rw(p['ra_rank'])}){e2}."))
    rr, br = p.get("rotation_rank"), p.get("bullpen_rank")
    if rr and br:
        if rr <= n // 3 and br > n - n // 3:
            bad.append(pick(f"The bullpen gave back what the rotation built. Starters posted a {p['rotation_era']} ERA "
                            f"({ordinal(rr)}), relievers a {p['bullpen_era']} ({ordinal(br)}).",
                            f"Late innings were a problem: a {p['bullpen_era']} bullpen ERA ({ordinal(br)}) undercut a rotation "
                            f"that ranked {ordinal(rr)} at {p['rotation_era']}."))
        elif br <= n // 3 and rr > n - n // 3:
            bad.append(pick(f"The rotation was the weak link: a {p['rotation_era']} starters' ERA ({ordinal(rr)}), "
                            f"propped up by a {p['bullpen_era']} bullpen ({ordinal(br)}).",
                            f"Starters put the bullpen in a bind all year ({p['rotation_era']} ERA, {ordinal(rr)}); "
                            f"the relievers ({p['bullpen_era']}, {ordinal(br)}) kept it from getting worse."))
        elif rr <= 5 and br <= 10:
            good.append(pick(f"The staff was deep: starters ({p['rotation_era']}, {ordinal(rr)}) and relievers ({p['bullpen_era']}, {ordinal(br)}) both delivered.",
                             f"There was no soft spot on the staff. The rotation ranked {ordinal(rr)} ({p['rotation_era']}) and the bullpen {ordinal(br)} ({p['bullpen_era']})."))
        elif br > n - 5:
            bad.append(pick(f"The bullpen ({p['bullpen_era']} ERA, {ordinal(br)} in MLB) cost them games.",
                            f"Relief was a weak spot: a {p['bullpen_era']} bullpen ERA, {ordinal(br)} in the majors."))
    luck = p.get("luck", 0)
    if luck >= 4:
        ctx.append(pick(f"Their {p['record']} record beat their run differential, which points to about {p['pyth_w']} wins. "
                        f"That {num_word(luck)}-win cushion usually doesn't repeat.",
                        f"The record flattered them. A {p['rd']:+d} run differential is more like {an(p['pyth_w'])} {p['pyth_w']}-win team, "
                        f"so {num_word(luck)} wins came from timing as much as talent.",
                        f"Expect some regression: they won {num_word(luck)} more games than a {p['rd']:+d} run differential predicts."))
    elif luck <= -4:
        ctx.append(pick(f"They were better than their record. A {p['rd']:+d} run differential says they played like "
                        f"{an(p['pyth_w'])} {p['pyth_w']}-win team, {num_word(-luck)} more than they got.",
                        f"The run differential ({p['rd']:+d}) says {p['pyth_w']} wins; they got {p['w']}. That gap tends to close.",
                        f"Bad luck cost them about {num_word(-luck)} wins: {p['rd']:+d} in run differential should have meant {p['pyth_w']}."))
    one = p.get("one_run")
    if one and games(one) >= 20:
        if pct(one) >= .6:
            good.append(pick(f"They won the close ones, going {one} in one-run games.",
                             f"A {one} mark in one-run games tells you something about the late innings.",
                             f"Tight games broke their way: {one} when decided by a run."))
        elif pct(one) <= .4:
            bad.append(pick(f"Close games went the other way: {one} in one-run games.",
                            f"They couldn't close: {one} in one-run games.",
                            f"A {one} record in one-run games was the difference between a good season and this one."))
    h1, h2 = p.get("first_half_pct"), p.get("second_half_pct")
    if h1 is not None and h2 is not None:
        if h2 - h1 >= .08:
            good.append(pick(f"They got better as the year went on: {p['first_half']} before mid-July, {p['second_half']} after.",
                             f"The second half was the real team: {p['second_half']} after a {p['first_half']} start."))
        elif h1 - h2 >= .08:
            bad.append(pick(f"They faded. After a {p['first_half']} first half they went {p['second_half']} the rest of the way.",
                            f"A {p['first_half']} first half gave way to a {p['second_half']} finish.",
                            f"The wheels came off late: {p['second_half']} after the break, following a {p['first_half']} first half."))
    if p.get("longest_win_streak", 0) >= 10:
        ctx.append(pick(f"The high point was {an(p['longest_win_streak'])} {p['longest_win_streak']}-game winning streak.",
                        f"They ripped off {num_word(p['longest_win_streak'])} straight wins at one point.",
                        f"{cap(an(p['longest_win_streak']))} {p['longest_win_streak']}-game win streak was the season's best stretch."))
    if p.get("longest_losing_streak", 0) >= 9:
        bad.append(pick(f"{cap(an(p['longest_losing_streak']))} {p['longest_losing_streak']}-game losing streak did real damage.",
                        f"They lost {num_word(p['longest_losing_streak'])} in a row at one point, and never fully recovered.",
                        f"One {p['longest_losing_streak']}-game skid did lasting damage."))
    if pct(p.get("home", "0-0")) - pct(p.get("away", "0-0")) >= .12 and games(p.get("home", "")) > 40:
        ctx.append(pick(f"Home cooking mattered: {p['home']} at home, {p['away']} on the road.",
                        f"They were a different team at home ({p['home']}) than away ({p['away']}).",
                        f"The road was a problem: {p['away']} away from home, {p['home']} at home."))
    pr, wr = p.get("payroll_rank"), p.get("wins_rank")
    if pr and wr:
        if pr <= 5 and wr > 12:
            bad.append(pick(f"The {ordinal(pr)}-highest payroll in baseball ({p['payroll']}) bought only {p['w']} wins, about {p['cost_per_win']} per win.",
                            f"For {p['payroll']} (the {ordinal(pr)}-biggest payroll), {p['w']} wins is a poor return: {p['cost_per_win']} a win."))
        elif pr > n - 10 and wr <= 10:
            good.append(pick(f"They did it on a budget: the {ordinal(pr)}-highest payroll ({p['payroll']}) bought the {ordinal(wr)}-most wins.",
                             f"Few front offices got more for less. At {p['payroll']} ({ordinal(pr)} in payroll), they won {p['w']} games."))
        elif pr <= 3 and wr <= 5:
            ctx.append(pick(f"They spent like contenders ({p['payroll']}, {ordinal(pr)} in MLB) and won like them.",
                            f"The money ({p['payroll']}, {ordinal(pr)} in baseball) showed up in the standings."))
    for b in p.get("breakouts", []):
        good.append(pick(f"{b['name']} broke out with {b['war']} WAR, well past his previous best of {b['prev_best']}.",
                         f"{b['name']} took a leap: {b['war']} WAR after never topping {b['prev_best']} before.",
                         f"The breakout was {b['name']}, whose {b['war']} WAR blew past his old high of {b['prev_best']}."))
    for d in p.get("disappointments", []):
        bad.append(pick(f"{d['name']} ({d['salary']}) produced just {d['war']} WAR, not the return the contract demands.",
                        f"{d['name']} was a disappointment: {d['war']} WAR on a {d['salary']} salary.",
                        f"At {d['salary']}, {d['name']}'s {d['war']} WAR was well short of what the club is paying for."))
    return dict(good=good, bad=bad, ctx=ctx)


def contributors_sentence(p: dict, T: str, pick=_first) -> str:
    tc = p.get("top_contributors") or []
    if not tc:
        return ""
    a = tc[0]
    s = pick(f"{a['name']} was the {T}' most valuable player at {a['war']} WAR ({a['share']}% of the team total)",
             f"The {T} went as far as {a['name']} took them: {a['war']} WAR, {a['share']}% of the club's total",
             f"{a['name']} led the {T} with {a['war']} WAR, {a['share']}% of the team's value")
    if len(tc) > 1:
        s += pick(", with ", ", followed by ", "; next were ") + join(f"{x['name']} ({x['war']})" for x in tc[1:3])
    s += "."
    if p.get("top3_share", 0) >= 45:
        s += pick(f" That's a top-heavy roster: three players produced {p['top3_share']}% of the value.",
                  f" The depth wasn't there behind them; the top three accounted for {p['top3_share']}% of the WAR.")
    elif 0 < p.get("top3_share", 100) <= 30:
        s += pick(f" It was a team effort: the top three produced only {p['top3_share']}% of the value.",
                  f" The value was spread out, with the top three at just {p['top3_share']}% of the total.")
    return s


def postseason_sentence(p: dict, T: str, pick=_first) -> str:
    ps = p.get("postseason")
    if not ps:
        return ""
    if ps["champion"]:
        path = join(f"{nick(x['opp'])} ({x['result'].replace('won ', '')})" for x in ps["series"])
        return pick(f"And they finished it: World Series champions, through {path}.",
                    f"Then they won it all, beating the {path}.",
                    f"October belonged to them, a title run through the {path}.")
    lastx = ps["series"][-1]
    score = lastx["result"].replace("lost ", "")
    if len(ps["series"]) == 1:
        return pick(f"Their October was brief: the {lastx['opp']} beat them {score} in the {lastx['round']}.",
                    f"The postseason lasted one round, a {score} loss to the {lastx['opp']} in the {lastx['round']}.",
                    f"The {lastx['opp']} ended it quickly, {score} in the {lastx['round']}.")
    wins = [x for x in ps["series"] if x["result"].startswith("won")]
    return pick(f"They won {plural(len(wins), 'series', 'series')} in October before the {lastx['opp']} ended it in the {lastx['round']}, {score}.",
                f"After {plural(len(wins), 'series win', 'series wins')}, the run stopped in the {lastx['round']} against the {lastx['opp']}, {score}.")


def window_sentence(p: dict, T: str, pick=_first) -> str:
    age = p.get("core_age")
    if not age:
        return ""
    if age <= 27:
        return pick(f"The core is young (the top contributors average {age} years old), so this group should still be improving.",
                    f"Time is on their side: the core averages {age} years old.")
    if age >= 31:
        return pick(f"The clock is a factor: the top contributors average {age} years old, and the window won't stay open forever.",
                    f"With the core averaging {age}, the urgency is real.")
    return ""


def verdict(p: dict, pick=_first) -> str:
    ps = p.get("postseason") or {}
    pc = pct(p["record"])
    if ps.get("champion"):
        return pick("A championship season. Nothing else needs saying.", "The best kind of season: the last one standing.",
                    "Every goal met. Now the hard part is doing it again.")
    if ps:
        if "Wild Card" in ps.get("result", "") or "Division" in ps.get("result", ""):
            return pick("A good season that ended too soon.", "Good enough to get in, not good enough to stay long.",
                        "A playoff team with work left to do.")
        return pick("A deep October run, a few wins short.", "Close enough to taste it, which makes the ending hurt more.")
    if pc >= .54:
        return pick("A winning team that came up short of October; the margins are thin.",
                    "Good, not good enough. The difference is one or two moves.")
    if pc >= .47:
        return pick("Stuck in the middle, which is the hardest place to build from.",
                    "Neither a contender nor a seller, and that's a decision waiting to be made.")
    return pick("A lost season. The question now is how fast the rebuild can go.",
                "A year to learn from. The next one has to look different.")


# ====================================================================== expected stats
def team_x_sentence(x: dict, T: str, pick=_first, live=False) -> str:
    """One line on which regulars beat (or fell short of) their expected stats (present tense while live)."""
    if not x:
        return ""
    if not live:
        return _team_x_past(x, T, pick)
    lucky = [e for e in x.get("lucky", []) if e["kind"] == "bat"][:1] + [e for e in x.get("lucky", []) if e["kind"] == "pit"][:1]
    unl = [e for e in x.get("unlucky", []) if e["kind"] == "bat"][:1] + [e for e in x.get("unlucky", []) if e["kind"] == "pit"][:1]

    def desc(e):
        if e["kind"] == "bat":
            return f"{e['name']} ({e['actual']} wOBA, {e['expected']} expected)"
        return f"{e['name']} ({e['actual']} ERA, {e['expected']} xERA)"
    bits = []
    if unl:
        one = len(unl) == 1
        bits.append(pick(f"The expected stats say {join(desc(e) for e in unl)} {'deserves' if one else 'deserve'} better",
                         f"{join(desc(e) for e in unl)} {'has' if one else 'have'} been better than the results show",
                         f"By xStats, {join(desc(e) for e in unl)} {'has' if one else 'have'} run into bad luck"))
    if lucky:
        one = len(lucky) == 1
        bits.append(pick(f"{join(desc(e) for e in lucky)} {'is' if one else 'are'} outrunning {'his' if one else 'their'} underlying numbers",
                         f"{join(desc(e) for e in lucky)} {'has' if one else 'have'} gotten some help from the baseball gods",
                         f"{join(desc(e) for e in lucky)} may be due for a correction"))
    return cap("; ".join(bits)) + "." if bits else ""


def _team_x_past(x: dict, T: str, pick=_first) -> str:
    """One line on which regulars beat (or fell short of) their expected stats."""
    if not x:
        return ""
    lucky = [e for e in x.get("lucky", []) if e["kind"] == "bat"][:1] + [e for e in x.get("lucky", []) if e["kind"] == "pit"][:1]
    unl = [e for e in x.get("unlucky", []) if e["kind"] == "bat"][:1] + [e for e in x.get("unlucky", []) if e["kind"] == "pit"][:1]

    def desc(e):
        if e["kind"] == "bat":
            return f"{e['name']} ({e['actual']} wOBA, {e['expected']} expected)"
        return f"{e['name']} ({e['actual']} ERA, {e['expected']} xERA)"
    bits = []
    if unl:
        bits.append(pick(f"The expected stats say {join(desc(e) for e in unl)} deserved better",
                         f"{join(desc(e) for e in unl)} {'was' if len(unl) == 1 else 'were'} better than the results showed",
                         f"By xStats, {join(desc(e) for e in unl)} ran into bad luck"))
    if lucky:
        bits.append(pick(f"{join(desc(e) for e in lucky)} outran {'his' if len(lucky) == 1 else 'their'} underlying numbers",
                         f"{join(desc(e) for e in lucky)} got some help from the baseball gods",
                         f"{join(desc(e) for e in lucky)} may be due for a correction"))
    if not bits:
        return ""
    return cap("; ".join(bits)) + "."


def x_sentence(name: str, x: dict, pick=_first, tense="past") -> str:
    """Player-level read of actual vs. expected: is the season for real?"""
    if not x:
        return ""
    L = last(name)
    b, p = x.get("bat"), x.get("pit")
    out = []
    if b:
        if b["luck"] == "unlucky":
            out.append(pick(f"The underlying numbers were better than the line: a {b['xba']} xBA and {b['xwoba']} xwOBA against "
                            f"an actual {b['avg']} and {b['woba']}, with a {b['babip']} BABIP that should bounce back.",
                            f"{L} deserved better. His expected stats ({b['xba']} xBA, {b['xslg']} xSLG) beat the real ones "
                            f"({b['avg']}, {b['slg']}), and a {b['babip']} average on balls in play is hard to sustain that low.",
                            f"Don't read too much into the {b['avg']} average: a {b['babip']} BABIP dragged it down, and his "
                            f"{b['xwoba']} xwOBA says the quality was there."))
        elif b["luck"] == "lucky":
            out.append(pick(f"Some caution is warranted: a {b['babip']} BABIP inflated the line, and his expected stats "
                            f"({b['xba']} xBA, {b['xwoba']} xwOBA) sit below the actual {b['avg']} and {b['woba']}.",
                            f"The expected stats are less glowing. {L}'s {b['xwoba']} xwOBA trails his {b['woba']} wOBA, "
                            f"helped by a {b['babip']} BABIP.",
                            f"Regression could be coming: {L} hit {b['babip']} on balls in play, and his {b['xba']} xBA is "
                            f"well under the {b['avg']} he posted."))
        elif b["pa"] >= 300:
            out.append(pick(f"The expected stats back it up: a {b['xwoba']} xwOBA against a {b['woba']} actual.",
                            f"Nothing about it looks like a fluke; his {b['xba']} xBA and {b['xslg']} xSLG line up with the results.",
                            f"His expected stats ({b['xba']} xBA, {b['xslg']} xSLG) say the production was earned."))
    if p:
        if p["luck"] == "lucky":
            out.append(pick(f"There's a warning sign: his {p['xera']} xERA and {p['fip']} FIP run well above the {p['era']} ERA.",
                            f"The ERA ({p['era']}) is better than the process. His xERA is {p['xera']}, his FIP {p['fip']}.",
                            f"Expect some correction: a {p['babip']} BABIP against helped hold his ERA to {p['era']}, while his xERA sits at {p['xera']}."))
        elif p["luck"] == "unlucky":
            out.append(pick(f"He pitched better than the ERA says: a {p['xera']} xERA and {p['fip']} FIP against a {p['era']} ERA.",
                            f"{L}'s {p['era']} ERA hides a {p['xera']} xERA; a {p['babip']} BABIP against did him no favors.",
                            f"The peripherals are kinder than the ERA: {p['fip']} FIP, {p['xfip']} xFIP, {p['xera']} xERA."))
        elif p["ip"] >= 100:
            out.append(pick(f"The peripherals agree ({p['fip']} FIP, {p['xera']} xERA), so this looks sustainable.",
                            f"His {p['xera']} xERA says the {p['era']} ERA was earned.",
                            f"Nothing lucky about it: a {p['fip']} FIP and {p['xera']} xERA line up with the ERA."))
    return " ".join(out)


def x_tag(x: dict) -> str:
    """Short buy-low / sell-high tag for list blurbs."""
    if not x:
        return ""
    b, p = x.get("bat") or {}, x.get("pit") or {}
    if b.get("luck") == "unlucky" or p.get("luck") == "unlucky":
        return "buy-low"
    if b.get("luck") == "lucky" or p.get("luck") == "lucky":
        return "sell-high"
    return ""


# ====================================================================== targets
def targets_paragraph(targets: list, T: str, pick=_first, offseason=True) -> str:
    """'The shopping list': for each hole, who played there, the best free agent fit, and a trade target."""
    if not targets:
        return ""
    lines = []
    for t in targets:
        pos = t["pos"]
        where = {"SP": "the rotation", "RP": "the bullpen", "DH": "designated hitter"}.get(pos, pos)
        inc = t.get("incumbent")
        if inc and inc.get("pa", 0) >= 250:
            head = pick(f"**{pos}.** {inc['name']} got the most time and produced {inc['war']} WAR",
                        f"**{pos}.** The position produced {t['incumbent_war']} WAR, most of it from {inc['name']} ({inc['war']})",
                        f"**{pos}.** {inc['name']} ({inc['war']} WAR in {inc['pa']} PA) held the job without locking it down")
        elif pos in ("SP", "RP"):
            head = pick(f"**{pos}.** {cap(where)} totaled {t['incumbent_war']} WAR",
                        f"**{pos}.** {cap(where)} was thin: {t['incumbent_war']} WAR as a group")
        elif pos == "DH":
            head = pick("**DH.** Nobody took hold of the designated hitter spot", "**DH.** The DH job was a revolving door")
        else:
            head = pick(f"**{pos}.** The spot produced {t['incumbent_war']} WAR", f"**{pos}.** {pos} was a soft spot: {t['incumbent_war']} WAR as a group",
                        f"**{pos}.** Nobody nailed down {pos}, and the position totaled {t['incumbent_war']} WAR")
        bits = [(head if offseason else present(head)) + "."]
        fa = t.get("free_agents") or []
        if fa:
            a = fa[0]
            tag = {"unlucky": (" His expected stats were better than his results, so he could come cheaper than he's worth." if offseason else
                               " His expected stats are better than his results, so he could come cheaper than he's worth."),
                   "lucky": " Be careful: his expected stats lag his results."}.get(a.get("luck"), "")
            if offseason:
                bits.append(pick(f"The best fit on the open market is {a['name']} ({a['age']}), projected for {a['proj_war']} WAR; "
                                 f"he figures to cost about {a['aav']} a year over {plural(a['years'], 'year')}.",
                                 f"{a['name']} is the free agent who makes the most sense: {a['war']} WAR last season, "
                                 f"with a projected deal around {a['years']} years at {a['aav']} per.",
                                 f"In free agency, look at {a['name']}, {a['age']}, who should command roughly {a['aav']} annually "
                                 f"and projects for {a['proj_war']} WAR.") + tag)
                if len(fa) > 1:
                    b = fa[1]
                    bits.append(pick(f"{b['name']} ({b['proj_war']} projected WAR, about {b['aav']}) is the fallback.",
                                     f"If that's too rich, {b['name']} ({b['aav']} a year) is a cheaper option."))
            else:
                bits.append(pick(f"Rental option: {a['name']} is in the last year of his deal and has {a['war']} WAR.",
                                 f"A pending free agent like {a['name']} ({a['war']} WAR) would cost less in prospects."))
        tr = t.get("trade_targets") or []
        if tr:
            c = tr[0]
            ctl = f"{plural(c['years_left'], 'year')} of control at {c['salary']}"
            bits.append(pick(f"On the trade market, the {nick(c['team'])}' {c['name']} ({c['war']} WAR, {ctl}) is the name to watch.",
                             f"If they'd rather trade, {c['name']} of the {nick(c['team'])} fits: {c['war']} WAR with {ctl}.",
                             f"A trade for {c['name']} ({nick(c['team'])}, {c['war']} WAR) would cost talent, but brings {ctl}.")
                        + (" His expected stats say there's more in the tank." if c.get("luck") == "unlucky" else ""))
        lines.append(" ".join(bits))
    intro = pick(f"Where the {T} need help, and who could provide it.", f"Here's where the {T} can get better, and how.",
                 f"The weakest spots on the roster, and the names that fit.")
    return intro + "\n\n" + "\n\n".join(lines)


# ====================================================================== players
def ranks_sentence(name: str, ctx: dict, tense="past", pick=_first) -> str:
    r = ctx.get("league_ranks") or []
    if not r:
        return ""
    lead = [x["stat"] for x in r if x["rank"] == 1]
    others = [f"{ordinal(x['rank'])} in {x['stat']}" for x in r if x["rank"] > 1]
    past = tense == "past"
    bits = []
    if lead:
        bits.append(pick(f"{'led' if past else 'leads'} MLB in {join(lead)}",
                         f"{'finished' if past else 'sits'} first in the majors in {join(lead)}"))
    if others:
        bits.append(pick(f"{'ranked' if past else 'ranks'} ", f"{'placed' if past else 'is'} ") + join(others))
    return pick(f"{name} {join(bits)}.", f"Among his peers, {last(name)} {join(bits)}.", f"{last(name)} {join(bits)}.")


def career_sentence(name: str, ctx: dict, pick=_first) -> str:
    tw, pb = ctx.get("this_war"), ctx.get("prev_best")
    if tw is None or not pb:
        return ""
    L = last(name)
    pace = ctx.get("pace_war")
    if pace is not None:  # a season in progress
        ly = ctx.get("last_year_war")
        if pace > pb["war"] and pace >= 4:
            return pick(f"He's on pace for {pace} WAR, which would top his career best of {pb['war']} ({pb['year']}).",
                        f"At this rate he'd finish with {pace} WAR, a new high (his best is {pb['war']}, in {pb['year']}).")
        if ly is not None and pace - ly >= 2.5:
            return pick(f"He's on pace for {pace} WAR, well up from {ly} last season.",
                        f"A year ago he was worth {ly} WAR; this year he's on pace for {pace}.")
        if ly is not None and ly - pace >= 2.5:
            return pick(f"That's a {pace}-WAR pace, down from {ly} last season, worth watching.",
                        f"He was worth {ly} WAR a year ago and is on pace for {pace} now.")
        return ""
    if ctx.get("career_high"):
        return pick(f"It was a career year: {tw} WAR tops his previous best of {pb['war']}, set in {pb['year']}.",
                    f"He's never been better. {tw} WAR beats his {pb['year']} high of {pb['war']}.",
                    f"That's a new personal best, past the {pb['war']} WAR he put up in {pb['year']}.")
    ly = ctx.get("last_year_war")
    if ly is not None and tw - ly >= 2.5:
        return pick(f"That's a big jump from last season's {ly} WAR.",
                    f"A year ago he was at {ly} WAR, so this is a real step forward.",
                    f"Compare that with {ly} WAR last season: {L} took a leap.")
    if ly is not None and ly - tw >= 2.5:
        return pick(f"Good as that is, it's a step down from {ly} WAR last season, and from his {pb['year']} peak of {pb['war']}.",
                    f"It's a dip from last year's {ly} WAR, though, worth watching.",
                    f"He was at {ly} WAR a year ago, so it was a step back.")
    avg = ctx.get("career_avg_war")
    if avg and abs(tw - avg) < 1.2 and ctx.get("mlb_seasons", 0) >= 4:
        return pick(f"Consistency is the story: {L} has averaged {avg} WAR a season, and this was right on that line.",
                    f"It's what he does. {L} has averaged {avg} WAR a year.",
                    f"Right on his career norm of {avg} WAR a season: you know what you're getting.")
    return ""


def value_sentence(v: dict, who: str, aav: str, pick=_first) -> str:
    if not v:
        return ""
    base = pick(f"At this league's going rate of about {v['price_per_war']} per win, {who}'s recent production "
                f"({v['recent_avg_war']} WAR a season) projects to roughly {v['expected_war']} WAR over the deal, worth about {v['expected_value']}.",
                f"Wins cost about {v['price_per_war']} apiece in this league. {who} has averaged {v['recent_avg_war']} WAR lately, "
                f"which projects to {v['expected_war']} WAR over the contract, or about {v['expected_value']} in value.",
                f"Project {who}'s recent {v['recent_avg_war']} WAR a season across the deal and you get about {v['expected_war']} WAR, "
                f"worth roughly {v['expected_value']} at {v['price_per_war']} per win.")
    tail = {"bargain": pick("That makes it a bargain.", "The team gets the better end of this.", "That's a steal on paper."),
            "fair": pick("That's a fair price.", "Market value, more or less.", "Neither side gave much away."),
            "pricey": pick("That's a premium: the team is paying for more than the numbers project.",
                           "The club is paying a little extra for certainty.", "It's on the rich side."),
            "overpay": pick("On the numbers, it's an overpay; the team is betting on a rebound or valuing something WAR doesn't capture.",
                            "The numbers don't support the price. The team must see something more.",
                            "It's a lot of money for that production, a bet on upside.")}[v["verdict"]]
    age = f" He'll be {v['age_at_end']} in the final year." if v.get("age_at_end", 0) >= 34 else ""
    return f"{base} {tail}{age}"


# ====================================================================== games
def game_flow(ls: dict, winner_side: str, pick=_first) -> str:
    """'They took the lead for good in the 7th' and the big inning, from the line score."""
    if not ls or not ls.get("home") or not ls.get("away"):
        return ""
    w = [x or 0 for x in ls[winner_side] if x != ""]
    l = [x or 0 for x in ls["home" if winner_side == "away" else "away"] if x != ""]
    n = min(len(w), len(l))
    if n < 3:
        return ""
    cw = cl = 0
    lead_inn = None
    trailed = False
    for i in range(max(len(w), len(l))):
        prev_ahead = cw > cl
        cw += w[i] if i < len(w) else 0
        cl += l[i] if i < len(l) else 0
        if cl > cw:
            trailed = True
        if cw > cl and not prev_ahead:
            lead_inn = i + 1
    big = max(range(len(w)), key=lambda i: w[i])
    bits = []
    if w[big] >= 3 and lead_inn == big + 1:  # the big inning is the one that put them ahead: say it once
        rally = a_an(str(num_word(w[big])) + "-run") + f" {ordinal(big + 1)}"
        if trailed:
            return cap(pick(f"{rally} inning brought them from behind for good", f"they came back with {rally}, and never trailed again")) + "."
        return cap(pick(f"{rally} inning put them ahead to stay", f"{rally} gave them a lead they never gave up")) + "."
    if w[big] >= 3:
        bits.append(pick(f"{a_an(str(num_word(w[big])) + '-run')} {ordinal(big + 1)} inning did the most damage",
                         f"the big blow was {a_an(str(num_word(w[big])) + '-run')} {ordinal(big + 1)}",
                         f"they broke it open with {num_word(w[big])} runs in the {ordinal(big + 1)}"))
    if lead_inn:
        if lead_inn == 1:
            bits.append(pick("they led from the first inning on", "they never trailed after the 1st"))
        elif trailed:
            bits.append(pick(f"they came from behind, taking the lead for good in the {ordinal(lead_inn)}",
                             f"they rallied and went ahead to stay in the {ordinal(lead_inn)}"))
        else:
            bits.append(pick(f"they took the lead for good in the {ordinal(lead_inn)}",
                             f"the go-ahead runs came in the {ordinal(lead_inn)}"))
        if len(bits) == 2 and lead_inn < big + 1:  # tell it in order: the lead, then the big inning
            bits.reverse()
    return cap(join(bits)) + "." if bits else ""


# ====================================================================== deals (contracts and trades)
def market_sentence(v: dict, pick=_first) -> str:
    """How much a win costs in this league right now, and which way it's moving."""
    if not v.get("price_per_war"):
        return ""
    now = v["price_per_war"]
    last, before = v.get("market_last"), v.get("market_before")
    how = "what clubs pay free-agent-eligible veterans above the minimum, divided by the wins those veterans produce"
    s = pick(f"The going rate for a win in this league is about {now} ({how}).",
             f"Start with the market: teams are paying roughly {now} per win above replacement this season.",
             f"In this league a win currently costs about {now} on the open market.")
    if last and before:
        s += " " + pick(f"That figure was {last['price']} in {last['year']} and {before['price']} in {before['year']}.",
                        f"It was {before['price']} in {before['year']}, then {last['price']} in {last['year']}.")
    elif last:
        s += " " + pick(f"Last full season it was {last['price']}.", f"It was {last['price']} in {last['year']}.")
    if v.get("market_partial"):
        s += " " + pick("This year's number is still settling, so it's blended with last season's.",
                        "(This season's figure is a partial-year estimate, weighted toward last season's.)")
    return s


def projection_sentence(v: dict, who: str, aav: str, pick=_first) -> str:
    if not v:
        return ""
    path = v.get("war_by_year") or []
    shape = ""
    if len(path) >= 3:
        shape = pick(f" Year by year, that's {', '.join(str(x) for x in path)} WAR.",
                     f" The projection runs {path[0]} WAR in year one down to {path[-1]} by the last season.") if path[0] != path[-1] else ""
    infl = (f", with the price of a win climbing about {v['growth_pct']}% a year" if v.get("growth_pct", 0) > 0.5 else "")
    lately = f"in the seasons before he signed" if v.get("as_of_season") else "lately"
    s = pick(f"{who} has averaged {v['recent_avg_war']} WAR a season {lately}. Run that through a standard aging curve and the deal "
             f"projects to about {v['expected_war']} WAR, worth roughly {v['expected_value']}{infl}.",
             f"Projected forward with normal aging, {who}'s {v['recent_avg_war']} WAR a season {lately} becomes about "
             f"{v['expected_war']} WAR over the deal, or {v['expected_value']} at market prices{infl}.") + shape
    be = v.get("breakeven_war")
    if be is not None:
        s += " " + pick(f"To earn {aav} a year, he needs about {be} WAR a season.",
                        f"The break-even point is roughly {be} WAR a season.",
                        f"Break-even is about {be} WAR per season; he's been at {v['recent_avg_war']}.")
    tail = {"bargain": pick("On that math the team comes out well ahead.", "That's a bargain on paper.",
                            "The club gets the better end of it."),
            "fair": pick("That's close to market value.", "Neither side gave much away.", "It's a fair price."),
            "pricey": pick("The team is paying a premium over the projection, presumably for certainty.",
                           "It's on the rich side of the projection."),
            "overpay": pick("The projection doesn't support the price; the club is betting on more than his recent numbers.",
                            "On the numbers it's an overpay: a bet on upside or something WAR doesn't see.")}[v["verdict"]]
    return f"{s} {tail}"


def control_sentence(v: dict, who: str, years: int, pick=_first) -> str:
    c = v.get("control")
    if not c:
        return ""
    bits = []
    if c["pre_arb"]:
        bits.append(plural_n(c["pre_arb"], "pre-arbitration year"))
    if c["arb"]:
        bits.append(plural_n(c["arb"], "arbitration year"))
    if c["fa"]:
        bits.append(plural_n(c["fa"], "would-be free-agent year"))
    if not bits:
        return ""
    lead = (f"{who} has {c['service']:g} years of service time"
            + (f" and was {plural_n(c['fa_after'], 'season')} from free agency." if c["fa_after"] > 0
               else " and was headed for free agency once his current deal ran out."))
    if c["fa"] == years:
        mid = pick(f"Every season of the extension would otherwise have been free agency, so the team is paying open-market money to keep him off the market.",
                   f"All {years} years would have been free agency; this is the price of never letting him test the market.")
    else:
        mid = pick(f"The extension covers {join(bits)}.", f"Of the {years} years it adds, it buys out {join(bits)}.")
        if c["arb"] or c["pre_arb"]:
            mid += " " + pick("Those cheaper control years are where teams usually find the savings.",
                              "Buying out control years at a fixed price is how clubs get extensions below market.")
    return f"{lead} {mid}"


def ages_sentence(v: dict, who: str, pick=_first) -> str:
    a, b = v.get("age_at_start"), v.get("age_at_end")
    if a is None or b is None:
        return ""
    s = f"The deal covers his age-{a}" + (f" through age-{b} seasons." if b > a else " season.")
    if b <= 30:
        s += " " + pick("Those are prime years, the safest kind to buy.", "That's his prime, which is the best case for a long deal.")
    elif a >= 32:
        s += " " + pick("Every year of it comes after the usual decline begins.", "It's all on the far side of 31, where most players start to fade.")
    elif b >= 33:
        s += " " + pick(f"The back end, at {b}, is where the risk is.", f"He'll be {b} by the final season; that's the part to worry about.")
    return s


def payroll_sentence(v: dict, team: str, pick=_first) -> str:
    sh = v.get("payroll_share")
    if not sh:
        return ""
    if sh >= 12:
        return pick(f"It's a big bite: about {sh:g}% of the {team} payroll ({v['payroll']}).",
                    f"At about {sh:g}% of a {v['payroll']} payroll, it's one of the club's biggest commitments.")
    if sh >= 5:
        return pick(f"It's about {sh:g}% of the {team}' {v['payroll']} payroll.", f"That's roughly {sh:g}% of payroll.")
    return pick(f"At {sh:g}% of payroll, it barely moves the budget.", f"It's a small slice of the budget, about {sh:g}% of payroll.")


def comps_sentence(v: dict, who: str, aav: str, pick=_first) -> str:
    cs = v.get("comps") or []
    if not cs:
        return ""
    parts = []
    for c in cs:
        w = f", coming off {c['recent_war']} WAR a season" if c.get("recent_war") is not None else ""
        parts.append(f"{c['name']} ({c['years']} years, {c['aav']} a year from the {c['team']}{w})")
    s = pick("For comparison: ", "The closest recent deals: ", "Comparable contracts around the league: ") + join(parts) + "."
    mine = v.get("recent_avg_war")
    others = [c["recent_war"] for c in cs if c.get("recent_war") is not None]
    if mine is not None and others:
        avg = sum(others) / len(others)
        if mine >= avg + 0.7:
            s += " " + pick(f"{who} has been more productive than those players, which makes {aav} look reasonable.",
                            f"Against that group, {who}'s production stands out.")
        elif mine <= avg - 0.7:
            s += " " + pick(f"Those players have produced more than {who} has lately.",
                            f"By that standard, {who} is being paid like a better player than his recent numbers show.")
        else:
            s += " " + pick("He fits right in with that group.", "It's in line with the market.")
    return s


def plural_n(n, word) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def trade_value_sentences(t1: str, t2: str, a: list, b: list, pick=_first) -> list:
    """a: what t1 receives, b: what t2 receives. Each item: (name, surplus dict)."""
    def total(side):
        return sum((s or {}).get("surplus_raw", (s or {}).get("value_raw", 0)) or 0 for _, s in side)

    def desc(name, s):
        if not s:
            return None
        if s["kind"] == "prospect":
            eta = f", ETA {s['eta']}" if s.get("eta") else ""
            worth = f"worth about {s['value']}" if s.get("value_raw", 0) >= 500_000 else "little projected value"
            return f"{name} ({a_an(str(s['fv']))} FV prospect projecting as {a_an(s['role'].lower())}{eta}, {s['risk'].lower()} risk; {worth})"
        return (f"{name} ({plural_n(s['control'], 'season')} of control, about {s['war']} projected WAR, worth {s['value']} "
                f"against {s['owed']} owed, so {s['surplus']} of surplus)")
    out = []
    da = [x for x in (desc(n, s) for n, s in a) if x]
    db = [x for x in (desc(n, s) for n, s in b) if x]
    if da or db:
        out.append(pick("**By the numbers.** ", "**The surplus math.** ") +
                   "Pricing each player's projected wins at this league's going rate and subtracting what he's owed: "
                   + (f"the {t1} get {join(da)}" if da else f"the {t1} get little measurable value") + "; "
                   + (f"the {t2} get {join(db)}." if db else f"the {t2} get little measurable value."))
        ta, tb = total(a), total(b)
        diff = ta - tb
        from .stats import fmt_money
        if abs(diff) < 3_000_000:
            out.append(pick("By that measure it's almost dead even.", "The value lines up almost exactly."))
        else:
            win, lose = (t1, t2) if diff > 0 else (t2, t1)
            out.append(pick(f"That puts the {win} ahead by about {fmt_money(abs(diff))} in surplus value.",
                            f"On paper the {win} win the deal by roughly {fmt_money(abs(diff))} of value, though the {lose} may care more about timing than totals."))
    return out


def direction_sentence(t1: dict, t2: dict, pick=_first) -> str:
    """Buyers and sellers, from the standings."""
    def mode(t):
        st = (t or {}).get("standing") or {}
        if not st or not st.get("games_left"):
            return None, st
        gb, rk = st.get("games_back", 0) or 0, st.get("division_rank", 9)
        return ("buyer" if rk == 1 or gb <= 4 else "seller" if gb >= 10 else "middle"), st
    (m1, s1), (m2, s2) = mode(t1), mode(t2)
    if not m1 or not m2:
        return ""
    def where(t, st):
        gb = st.get("games_back") or 0
        return f"{st['record']}, " + (f"leading the {st['division']}" if st.get("division_rank") == 1 else f"{gb:g} games back")
    n1, n2 = nick(t1["team"]), nick(t2["team"])
    if m1 == "buyer" and m2 == "seller":
        return pick(f"It's a classic buyer-seller deal: the {n1} ({where(t1, s1)}) are adding for a run, and the {n2} ({where(t2, s2)}) are cashing in.",
                    f"The standings explain it. The {n1} ({where(t1, s1)}) are going for it; the {n2} ({where(t2, s2)}) are selling.")
    if m2 == "buyer" and m1 == "seller":
        return pick(f"The {n2} ({where(t2, s2)}) are the buyers here, and the {n1} ({where(t1, s1)}) are the sellers.",
                    f"Contender meets seller: the {n2} ({where(t2, s2)}) load up while the {n1} ({where(t1, s1)}) look ahead.")
    if m1 == m2 == "buyer":
        return pick(f"Two contenders swapping pieces: the {n1} ({where(t1, s1)}) and {n2} ({where(t2, s2)}) are each filling a need.",
                    f"Both teams are in the race, the {n1} at {where(t1, s1)} and the {n2} at {where(t2, s2)}, so this is about fit, not direction.")
    return ""


def fa_sentence(v: dict, who: str, team: str, years: int, aav: str, pick=_first) -> str:
    """Free-agent signings: our projection vs. the deal, where he came from, who's still out there."""
    fa = v.get("fa")
    if not fa:
        return ""
    bits = []
    if fa.get("last_team"):
        bits.append(pick(f"{who} spent last season with the {fa['last_team']}.", f"He comes over from the {fa['last_team']}."))
    elif fa.get("reunion"):
        bits.append(pick(f"It's a reunion: {who} last played for the {team}.", f"{who} is coming back to the {team}."))
    proj = f"{plural_n(fa['proj_years'], 'year')} at about {fa['proj_aav']} a year ({fa['proj_total']})"
    r = fa["vs_proj"]
    if r >= 1.25:
        verdict = pick(f"so the {team} paid well over our number to win the bidding.", f"which means the {team} went above market to land him.")
    elif r <= 0.75:
        verdict = pick(f"so the {team} got him for well under what we expected.", "a discount, by our math.")
    else:
        verdict = pick("and the deal landed close to that.", "so this was right around the expected price.")
    bits.append(pick(f"Before he signed, our free-agent model had him at {proj}, {verdict}",
                     f"Our projection for {who} was {proj}, {verdict}"))
    if fa["proj_years"] > years and years <= 2:
        bits.append(pick("The short term is the story: the team avoids his decline years, and he gets another shot at the market soon.",
                         f"Fewer years than projected: a {'prove-it' if years == 1 else 'short'} deal that limits the club's risk."))
    elif fa["proj_years"] < years:
        bits.append(pick(f"The extra years are what it took; the back end is the price of getting the deal done.",
                         "He got more years than we expected, which is where the risk sits."))
    elif fa.get("one_year"):
        bits.append(pick("On one year, there's little downside for the club.", "A one-year deal keeps the risk small."))
    alts = fa.get("alternatives") or []
    if alts:
        role = {"SP": "starters", "RP": "relievers"}.get(fa.get("role"), "players at his position")
        names = join(f"{a['name']} ({a['war']} WAR over the last two seasons)" for a in alts)
        bits.append(pick(f"The best {role} still unsigned: {names}.", f"Still on the market among {role}: {names}."))
    return " ".join(bits)
