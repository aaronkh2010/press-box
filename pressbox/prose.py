"""Template-based newswriting: no API key, no cost.

Each story kind has a few phrasings, picked deterministically from the story id so an
article reads the same on every rebuild but different stories don't all sound alike.
Everything stated comes straight from the story's facts.
"""
from __future__ import annotations

import hashlib
import random
import re

TWO_WORD = ("Red Sox", "White Sox", "Blue Jays")


def nick(team: str) -> str:
    team = team or ""
    if "All-Star" in team or "Future Stars" in team:
        return team
    for t in TWO_WORD:
        if team.endswith(t):
            return t
    return team.split()[-1] if team else "club"


def standing_words(st, singular=False) -> str:
    """'went 90-72 and finished 2nd in the NL Central' after the season; 'are 47-30 and sit 1st ...' during it."""
    rank = f" {ordinal(st['division_rank'])} in the {st['division']}" if st.get("division_rank") else ""
    if (st.get("games_left") or 0) > 0:
        return (f"is {st['record']} and sits" if singular else f"are {st['record']} and sit") + rank if rank else \
            (f"is {st['record']}" if singular else f"are {st['record']}")
    return f"went {st['record']}" + (f" and finished{rank}" if rank else "")


def ordinal(n) -> str:
    n = int(n)
    suf = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suf}"


def plural(n, word, many=None) -> str:
    n = int(n)
    return f"{n} {word if n == 1 else (many or word + 's')}"


def num_word(n) -> str:
    words = "zero one two three four five six seven eight nine ten".split()
    return words[n] if 0 <= n < len(words) else str(n)


def gb_phrase(st: dict) -> str:
    if not st:
        return ""
    gb = st.get("games_back") or 0
    div = st.get("division", "division")
    if gb == 0:
        return f"first in the {div}"
    g = int(gb) if float(gb).is_integer() else gb
    return f"{g} game{'s' if gb != 1 else ''} back in the {div}"


def standing_sentence(team: str, st: dict) -> str:
    if not st or not st.get("record"):
        return ""
    gb = gb_phrase(st) if "games_back" in st else ""
    bits = [f"The {nick(team)} are {st['record']}" + (f", {gb}" if gb else "")]
    if st.get("streak") and st["streak"][1:].isdigit() and int(st["streak"][1:]) >= 3:
        n = int(st["streak"][1:])
        bits.append(f"and have {'won' if st['streak'][0] == 'W' else 'lost'} {num_word(n)} straight")
    return " ".join(bits) + "."


def split_wire(text: str) -> list:
    """OOTP's recap text runs paragraphs together ('did.There', 'baseball."We'). Split it back into paragraphs,
    tracking open quotes so a closing quote stays with its sentence."""
    text = text.strip()
    paras, cur, inq, i = [], [], False, 0
    while i < len(text):
        ch = text[i]
        cur.append(ch)
        if ch == '"':
            inq = not inq
        elif ch in ".!?":
            nxt = text[i + 1] if i + 1 < len(text) else ""
            if nxt == '"' and inq:
                cur.append(nxt)
                inq = False
                i += 1
                nxt = text[i + 1] if i + 1 < len(text) else ""
            if nxt and (nxt.isupper() or nxt == '"'):
                paras.append("".join(cur).strip())
                cur = []
        i += 1
    if cur:
        paras.append("".join(cur).strip())
    return [p for p in paras if p]


def season_line(s: dict) -> str:
    """A verb phrase: 'hit .302/.407/.477 with 20 homers and 73 RBI (5.0 WAR)'.

    While the season is still going (s['live']) it's present tense: 'has hit ...', 'is 7-2 with ...'."""
    if not s:
        return ""
    live = bool(s.get("live"))
    war = f" ({s['war']} WAR)" if s.get("war") not in (None, "") else ""
    if "slash" in s:
        bits = [plural(s.get("hr", 0), "homer"), f"{s.get('rbi', 0)} RBI"]
        if (s.get("sb") or 0) >= 15:
            bits.append(f"{s['sb']} steals")
        return ("is hitting " if live else "hit ") + f"{s['slash']} with " + join(bits) + war
    out = ("is " if live else "went ") + f"{s.get('w', 0)}-{s.get('l', 0)} with a {s.get('era')} ERA"
    extra = [plural(s.get("k", 0), "strikeout")]
    if (s.get("sv") or 0) >= 5:
        extra.append(plural(s["sv"], "save"))
    return out + " and " + join(extra) + f" in {s.get('ip')} innings" + war


def season_when(s: dict, past="last season") -> str:
    """'this season' for a season still in progress, otherwise the given past-tense label."""
    return "this season" if (s or {}).get("live") else past


def join(items) -> str:
    items = [i for i in items if i]
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1] if items else ""


def cap(t: str) -> str:
    return t[:1].upper() + t[1:] if t else t


def fv_names(text, fvn):
    """Put each prospect's FV next to the first mention of his name: "Name (FV 55)", or "Name (SS, FV 55, ...)"."""
    for nm, fv in sorted(fvn.items(), key=lambda kv: -len(kv[0])):
        if not nm or f"{nm} (FV" in text or f"{nm}** (FV" in text:
            continue
        pat = re.compile(re.escape(nm) + r"(\*\*|\])?(?!['’]s|\w)( \()?")

        def rep(m):
            close = m.group(1) or ""
            if "FV" in text[m.end():m.end() + 60].split(".")[0]:  # the sentence already gives his FV
                return m.group(0)
            if close == "]":  # inside a markdown link: leave it
                return m.group(0)
            if m.group(2):
                return f"{nm}{close} (FV {fv}, "
            return f"{nm}{close} (FV {fv})"
        new, n = pat.subn(rep, text, count=1)
        text = new
    return text


class Prose:
    def __init__(self, story):
        self.s = story
        self.f = story.facts
        self.r = random.Random(int(hashlib.md5(story.id.encode()).hexdigest()[:8], 16))

    def pick(self, *opts):
        return self.r.choice(opts)

    def write(self) -> dict:
        fn = getattr(self, "k_" + self.s.kind, None)
        out = fn() if fn else None
        if out is None:
            return None
        out.setdefault("entries", None)
        if out.get("body"):
            out["body"] = vary(out["body"], self.r)
        for k in ("headline", "dek", "body"):
            if out.get(k):
                out[k] = tidy(out[k])
        for e in out.get("entries") or []:
            if e.get("blurb"):
                e["blurb"] = tidy(vary(e["blurb"], self.r))
        fvn = (self.f or {}).get("fv_names") if isinstance(self.f, dict) else None
        if fvn:
            if out.get("body"):
                out["body"] = fv_names(out["body"], fvn)
            for e in out.get("entries") or []:
                if e.get("fv") is None:
                    nm = e.get("player") or e.get("name")
                    if nm in fvn:
                        e["fv"] = fvn[nm]
                if e.get("blurb"):
                    own = e.get("player") or e.get("name")
                    e["blurb"] = fv_names(e["blurb"], {k: v for k, v in fvn.items() if k != own})
        return out

    # ------------------------------------------------------------ game recap
    def k_recap(self):
        f = self.f
        h, a = f["home"], f["away"]
        w, l = (h, a) if h["runs"] > a["runs"] else (a, h)
        W, Lo = nick(w["team"]), nick(l["team"])
        score = f"{w['runs']}-{l['runs']}"
        margin = w["runs"] - l["runs"]
        notes = " ".join(f.get("notable") or [])
        stars_w = [x for x in f.get("star_performers", []) if x["team"] == w["team"]]
        dec = {p["decision"]: p for p in f.get("pitchers", []) if p.get("decision")}
        wp, lp, sv = dec.get("W"), dec.get("L"), dec.get("S")
        extra = f.get("innings", 9) > 9

        if "NO-HITTER" in notes:
            head = f"{W} no-hit the {Lo} in {score} win"
        elif "walk-off" in notes:
            head = self.pick(f"{W} walk off on {Lo}, {score}", f"{W} beat {Lo} {score} on a walk-off")
        elif "comeback" in notes:
            head = self.pick(f"{W} rally past {Lo}, {score}", f"{W} come back to stun {Lo}, {score}")
        elif l["runs"] == 0:
            head = self.pick(f"{W} blank {Lo}, {score}", f"{W} shut out {Lo}, {score}")
        elif extra:
            head = f"{W} outlast {Lo} in {f['innings']} innings, {score}"
        elif margin >= 7:
            head = self.pick(f"{W} rout {Lo}, {score}", f"{W} roll past {Lo}, {score}", f"{W} pound {Lo}, {score}")
        elif stars_w and self.r.random() < 0.5:
            head = f"{stars_w[0]['name']} leads {W} past {Lo}, {score}"
        elif margin == 1:
            head = self.pick(f"{W} edge {Lo}, {score}", f"{W} hold off {Lo}, {score}", f"{W} slip past {Lo}, {score}")
        else:
            head = self.pick(f"{W} beat {Lo}, {score}", f"{W} top {Lo}, {score}", f"{W} down {Lo}, {score}")

        ctx = {"postseason": " in the postseason", "spring training": " in spring training",
               "all-star game": " in the All-Star Game", "futures game": " in the Futures Game"}.get(f.get("game_type"), "")
        when = f["date"].split(",")[0]
        how = {True: "walked off", False: "beat"}["walk-off" in notes]
        lede = f"The {w['team']} {how} the {l['team']} {score}{ctx} on {when}"
        if extra:
            lede += f" in {f['innings']} innings"
        if stars_w:
            lede += f", behind {stars_w[0]['name']}, who went {stars_w[0]['line']}"
        lede += "."
        paras = [lede]

        others = [x for x in f.get("star_performers", []) if not stars_w or x is not stars_w[0]][:3]
        mine = [x for x in others if x["team"] == w["team"]]
        theirs = [x for x in others if x["team"] != w["team"]]
        bits = []
        if mine:
            mine = [x for x in mine if not str(x['name']).startswith("#")] or mine[:0]
            if mine:
                bits.append(join(f"{x['name']} ({x['line']})" for x in mine) + self.pick(" also contributed.", " chipped in.", " added to the attack."))
        if theirs:
            bits.append(f"For the {Lo}, " + join(f"{x['name']} went {x['line']}" for x in theirs) + ".")
        if bits:
            paras.append(" ".join(bits))

        pit = []
        if wp:
            pit.append(self.pick(f"{wp['name']} earned the win, allowing {self._ip_phrase(wp['line'])}.",
                                 f"{wp['name']} picked up the win ({wp['line']})."))
        if sv:
            pit.append(f"{sv['name']} recorded the save.")
        if lp:
            pit.append(self.pick(f"{lp['name']} took the loss ({lp['line']}).", f"{lp['name']} was charged with the loss after {self._ip_phrase(lp['line'])}."))
        for n in f.get("notable") or []:
            if "struck out" in n:
                pit.append(n + ".")
        if pit:
            paras.append(" ".join(pit))

        wire = f.get("ootp_wire_story")
        if wire and ". " in wire:
            body = split_wire(wire.split(". ", 1)[1] if wire.split(". ", 1)[0] in head or len(wire.split(". ", 1)[0]) < 60 else wire)
            paras.extend(body[:6])

        st = standing_sentence(w["team"], f.get("winner_standing") or {})
        if st and f.get("game_type") == "regular season":
            if "games_back" not in (f.get("winner_standing") or {}):  # a past game: records as of that day
                st = st.replace(" are ", " improved to ", 1)
                lst = standing_sentence(l["team"], f.get("loser_standing") or {}).replace(" are ", " fell to ", 1)
            else:
                lst = standing_sentence(l["team"], f.get("loser_standing") or {})
            paras.append(st + " " + lst)
        if f.get("attendance"):
            paras.append(f"Attendance: {f['attendance']:,}.")
        return dict(headline=head, dek=f"{w['team']} {w['runs']}, {l['team']} {l['runs']}" + (f" ({f['innings']})" if extra else ""),
                    body="\n\n".join(p for p in paras if p))

    @staticmethod
    def _ip_phrase(line):
        m = re.match(r"([\d.]+) IP, (\d+) H, (\d+) ER, (\d+) BB, (\d+) K", line)
        if not m:
            return line
        ip, h, er, bb, k = m.groups()
        inn = ip.split(".")[0] + ({"1": "⅓", "2": "⅔"}.get(ip.split(".")[1], "") if "." in ip else "")
        walks = "no walks" if bb == "0" else plural(bb, "walk")
        return (f"{plural(er, 'run')} on {plural(h, 'hit')} over {inn} {'inning' if inn == '1' else 'innings'}, "
                f"with {plural(k, 'strikeout')} and {walks}")

    # ------------------------------------------------------------ beat notebook
    def k_notebook(self):
        f = self.f
        st = f.get("standing") or {}
        T = nick(f["team"])
        paras = []
        lw = f.get("last_week") or []
        wins = sum(1 for g in lw if ": W " in g)
        if lw:
            verdict = ("a strong week" if wins >= len(lw) * 0.67 else "a rough week" if wins <= len(lw) * 0.33 else "a mixed week")
            paras.append(f"The {T} went {wins}-{len(lw) - wins} over the last seven days, {verdict}. "
                         + standing_sentence(f["team"], st))
        elif st:
            paras.append(standing_sentence(f["team"], st))
        sk = st.get("streak") or ""
        if sk[1:].isdigit() and int(sk[1:]) >= 6:
            n = int(sk[1:])
            paras.append(("**The streak.** " + (f"The {T} have won {num_word(n)} in a row" if sk[0] == "W" else f"The {T} have lost {num_word(n)} straight"))
                         + (f"; {f['streak_note']}." if f.get("streak_note") else "."))
        if lw:
            paras.append("**Last week:** " + " · ".join(lw))
        if f.get("hot_hitters"):
            paras.append("**Swinging a hot bat:** " + "; ".join(f["hot_hitters"]) + ".")
        if f.get("cold_hitters"):
            paras.append("**Searching for answers:** " + "; ".join(f["cold_hitters"]) + ".")
        if f.get("hot_pitchers"):
            paras.append("**On the mound:** " + "; ".join(f["hot_pitchers"]) + ".")
        if f.get("injuries"):
            paras.append("**Injury report:** " + "; ".join(f["injuries"]) + ".")
        if f.get("upcoming"):
            paras.append("**Coming up:** " + "; ".join(f["upcoming"]) + ".")
        head = (f"{T} notebook: " + (f"{wins}-{len(lw) - wins} week" if lw else "where things stand")
                + (f", {gb_phrase(st)}" if st else ""))
        return dict(headline=head, dek=f"Week of {self.s.date}", body="\n\n".join(paras))

    # ------------------------------------------------------------ lists
    def _list(self, head, dek, intro, blurb):
        entries = [dict(e, blurb=blurb(e)) for e in self.f["entries"]]
        return dict(headline=head, dek=dek, body=intro, entries=entries)

    def k_power_rankings(self):
        f = self.f
        e = f["entries"]
        top = e[0]
        if f.get("offseason"):
            intro = (f"With the season in the books, here is how all {len(e)} clubs stack up. Rankings weigh final record, "
                     f"run differential and how teams finished. The {top['team']} ({top['record']}) top the list.")
        else:
            intro = (f"The {top['team']} hold the top spot this week at {top['record']}. Rankings blend winning percentage, "
                     f"run differential and the last 10 games.")

        def blurb(x):
            rd = x["run_diff"]
            bits = [f"{x['record']}, {'+' if rd > 0 else ''}{rd} run differential, {x['last10']} in their last 10."]
            th, tp = x.get("top_hitter"), x.get("top_pitcher")
            if th:
                bits.append(f"{th['name']} leads the lineup ({th['slash']}, {th['hr']} HR).")
            if tp and tp.get("ip") and float(str(tp["ip"]).split(".")[0]) >= 60:
                bits.append(f"{tp['name']} anchors the staff ({tp['era']} ERA in {tp['ip']} IP).")
            return " ".join(bits)
        return self._list("Power Rankings", "Where all 30 clubs stand." if len(e) == 30 else "Where every club stands.", intro, blurb)

    def k_trade_board(self):
        intro = ("The players most likely to move, ranked by value, contract status and how badly their teams "
                 "need to sell. Players their clubs have put on the trading block are marked.")

        def blurb(x):
            c = x.get("contract", {})
            bits = []
            if x.get("on_trading_block"):
                bits.append(f"The {nick(x['team'])} have put him on the block.")
            if x.get("season_stats"):
                bits.append(f"{cap(season_line(x['season_stats']))} {season_when(x['season_stats'])}.")
            if c.get("salary_this_year"):
                bits.append(f"Owed {c.get('remaining_total')} over {plural(c.get('years_left_including_this_one', 1), 'year')}.")
            if x.get("suitors"):
                bits.append("Fits: " + ", ".join(nick(s["team"]) for s in x["suitors"]) + ".")
            return " ".join(bits)
        return self._list("Trade Candidates Big Board", "Who could be on the move.", intro, blurb)

    def k_fa_board(self):
        f = self.f
        off = f.get("offseason")
        intro = (("These are the best players on the open market right now, with projected contracts based on "
                  "recent production, age and what this league pays per win.") if off else
                 (f"A look ahead at the {f.get('class_year', '')} free-agent class, with projected contracts based on "
                  "recent production, age and what this league pays per win."))

        def blurb(x):
            bits = [f"Projection: {x['projection']}.", f"Projects for about {x['projected_war_per_season']} WAR a season."]
            if x.get("best_fits"):
                bits.append("Best fits: " + ", ".join(x["best_fits"]) + ".")
            return " ".join(bits)
        return self._list("Top Free Agents" if off else "Top Pending Free Agents",
                          "The best players available, and what they could get." if off else "Who's next to hit the market.",
                          intro, blurb)

    def k_prospects(self):
        intro = ("The top minor leaguers in the game by future value, with how each is performing this season. FV weighs the ceiling "
                 "against the odds of reaching it and how close he is, so the list leans on players in the upper minors.")

        def blurb(x):
            lv = f", {x['level']}" if x.get("level") else ""
            eta = f" ETA {x['eta']}." if x.get("eta") else ""
            line = x.get("this_season") or ""
            return f"{x['organization']} ({x['affiliate']}{lv}).{eta} {line + '.' if line else ''}".strip()
        return self._list("Top Prospects", "The best young talent in the minors.", intro, blurb)

    # ------------------------------------------------------------ hot stove
    def k_rumor(self):
        f = self.f
        P, T = f["player"], nick(f["team"])
        c = f.get("contract", {})
        ts = f.get("team_situation", {})
        suitors = f.get("suitors", [])
        block = f.get("on_trading_block")
        head = (self.pick(f"{T} shopping {P}", f"{P} on the block in {f['team'].split()[0] if T != f['team'] else T}")
                if block else self.pick(f"{P} drawing trade interest", f"Could {P} be on the move?"))
        paras = []
        if block:
            paras.append(f"The {f['team']} have put {f['position']} {P} on the trading block, and a deal could come quickly.")
        else:
            paras.append(f"{f['position']} {P} is one of the more logical trade candidates in the league, and the {T} may be listening.")
        if f.get("season_stats"):
            paras.append(f"{P}, {int(f['age'])}, {season_line(f['season_stats'])} {season_when(f['season_stats'])}.")
        why = []
        if ts.get("record"):
            why.append(f"The {T} {standing_words(ts)}")
        if c.get("years_left_including_this_one"):
            yrs = c["years_left_including_this_one"]
            why.append(f"{P} has {plural(yrs, 'year')} and {c.get('remaining_total')} left on his deal"
                       + (", so his value to a contender is highest now" if yrs <= 2 else ""))
        if why:
            paras.append(". ".join(why) + ".")
        for s in suitors[:3]:
            st = s.get("standing", {})
            needs = s.get("biggest_needs") or []
            line = f"**{s['team']}**"
            if st.get("record"):
                line += f" ({st['record']})"
            if f["position"] in needs:
                line += f": {f['position']} is one of their biggest needs."
            elif needs:
                line += f": they need help at {', '.join(needs[:2])}."
            else:
                line += "."
            paras.append(line)
        paras.append("*This is speculation based on team needs and roster fit, not reporting.*")
        return dict(headline=head, dek=f"The {f['team']} {f['position']} could be traded" + (" this winter." if f.get("window") == "offseason" else " before the deadline."),
                    body="\n\n".join(paras))

    def k_trade(self):
        f = self.f
        txt = f["summary"]
        m = re.match(r"The (.+?) traded (.+?) to the (.+?), getting (.+?) in return", txt)
        teams = f.get("teams", [])
        if m:
            t1, sent, t2, got = m.groups()
            names = lambda s: [re.sub(r"^\d+-year old (minor league )?\w+ ", "", x).strip() for x in re.split(r",\s*(?:and\s+)?|\s+and\s+", s)]
            got_n, sent_n = names(got), names(sent)
            if len(got_n) == 1 and len(sent_n) == 1:
                head = f"{nick(t1)} trade {sent_n[0]} to {nick(t2)} for {got_n[0]}"
            elif len(got_n) == 1:
                head = f"{nick(t1)} acquire {got_n[0]} from {nick(t2)}"
            else:
                head = f"{nick(t1)}, {nick(t2)} swap {len(sent_n) + len(got_n)} players"
        else:
            head = "Trade: " + " and ".join(t["team"] for t in teams[:2])
        paras = [self.pick(txt, f"It's a deal. {txt}", f"In a trade announced {f['date']}, " + txt[0].lower() + txt[1:])]
        seen = set()
        for p in f.get("players", []):
            if p["name"] in seen:
                continue
            seen.add(p["name"])
            if p.get("season"):
                when = "this season before the deal" if p["season"].get("asof") else season_when(p["season"])
                paras.append(f"{p['name']} ({p['pos']}, {int(p['age'])}) {season_line(p['season'])} {when}.")
            elif p.get("prospect"):
                x = p["prospect"]
                bits = []
                if x.get("top100"):
                    bits.append(f"No. {x['top100']} on our Top 100")
                if x.get("org_rank") and x["org_rank"] <= 30:
                    bits.append(f"No. {x['org_rank']} in his new organization")
                if x.get("fv"):
                    bits.append(f"graded {x['fv']} FV")
                where = f", now with {x['level']}" if x.get("level") else ""
                age = f", {int(p['age'])}" if p.get("age") else ""
                paras.append(f"{p['name']} ({p['pos']}{age}) is a minor leaguer{where}" + (": " + join(bits) if bits else "") + ".")
        for t in teams:
            st = t.get("standing") or {}
            if st.get("record"):
                paras.append(f"The {t['team']} {standing_words(st)}.")
        return dict(headline=head, dek=f["date"], body="\n\n".join(paras))

    def k_signing(self):
        f = self.f
        p = f.get("player") or {}
        who = p.get("name") or "Free agent"
        team = (f.get("team") or {}).get("team", "")
        ext = f["kind"] == "extension"
        verb = "extends with" if ext else "signs with"
        head = (self.pick(f"{who} {verb} {nick(team)}: {plural(f['years'], 'year')}, {f['total']}",
                          f"{nick(team)} lock up {who} for {plural(f['years'], 'more year')}" if ext else f"{nick(team)} land {who} on {f['years']}-year deal",
                          f"{who}, {nick(team)} agree to {f['years']}-year, {f['total']} {'extension' if ext else 'deal'}"))
        paras = [(f"The {team} have locked up {who} with {a_an(str(f['years']) + '-year')} extension worth {f['total']}, about {f['aav']} a season."
                  if ext else f"{who} has signed {a_an(str(f['years']) + '-year')}, {f['total']} deal with the {team}, an average of {f['aav']} a season.")]
        if p.get("last_season"):
            paras.append(f"{who}" + (f", {int(p['age'])}," if p.get("age") else "") + f" {season_line(p['last_season'])} {season_when(p['last_season'])}.")
        if p.get("career_war") is not None and p.get("mlb_seasons"):
            paras.append(f"He has {p['career_war']} career WAR over {plural(p['mlb_seasons'], 'major league season')}.")
        st = (f.get("team") or {}).get("standing") or {}
        if st.get("record"):
            paras.append(f"The {nick(team)} {standing_words(st)}.")
        paras.append(f"From the transaction wire: {f['transaction']}")
        return dict(headline=head, dek=f"{f['aav']} per season" + (", extension" if ext else ""), body="\n\n".join(paras))

    # ------------------------------------------------------------ awards
    def k_award(self):
        f = self.f
        award = re.sub(r"^\d{4} MLB ", "", f["award"]).replace(" Award", "")
        res = f["results"]
        if f.get("positional_award"):
            paras = [f"The {re.sub(r' MLB ', ' ', f['award']).replace(' Award', '')} winners have been announced."]
            rows = []
            for r in res:
                m = re.match(r"(\S+) (.+?) of the (.+?) honored: Wins the .*? (AL|NL)? ?.*? at (\w+)", r["result"])
                p = r.get("player") or {}
                name = p.get("name") or (m.group(2) if m else r["result"])
                lg = re.search(r"\b(AL|NL)\b", r["result"])
                pos = r.get("position") or (re.search(r" at (\w+)\.?$", r["result"]) or [None, ""])[1]
                team = re.search(r" of the (.+?) honored", r["result"])
                rows.append((lg.group(1) if lg else "", pos, name, team.group(1) if team else ""))
            for lg in ("AL", "NL", ""):
                part = [x for x in rows if x[0] == lg]
                if part:
                    if lg:
                        paras.append(f"### {'American' if lg == 'AL' else 'National'} League")
                    paras.append("\n".join(f"- **{x[1]}:** {x[2]}, {x[3]}" for x in part))
            return dict(headline=f"{award} winners announced", dek=f["award"], body="\n\n".join(paras))

        def place(r):
            m = re.search(r"Finished (\w+)", r["result"])
            return 1 if "Wins the" in r["result"] else int(re.sub(r"\D", "", m.group(1)) or 9) if m else 9
        res = sorted(res, key=place)
        win = res[0]
        p = win.get("player") or {}
        name = p.get("name") or re.sub(r" honored:.*", "", win["result"])
        team = re.search(r" of the (.+?) honored", win["result"])
        team = team.group(1) if team else ""
        lg = re.search(r"\b(AL|NL)\b", f["award"])
        head = self.pick(f"{name} wins {award}", f"{name} named {award}") if "Year" in award else f"{name} wins {award}"
        full = re.sub(r" MLB ", " ", f["award"]).replace(" Award", "")
        paras = [self.pick(f"{name} of the {team} has been named the {full}.", f"The {team}'s {name} has won the {full}.")]
        if p.get("last_season"):
            paras.append(f"The {int(p['age'])}-year-old {p.get('pos', '')} {season_line(p['last_season'])}.")
        if p.get("career_war") is not None and p.get("mlb_seasons"):
            paras.append("He did it in his first major league season." if p["mlb_seasons"] == 1 else
                         f"It is the latest highlight of a career that has produced {p['career_war']} WAR over {plural(p['mlb_seasons'], 'major league season')}.")
        others = []
        for r in res[1:]:
            q = r.get("player") or {}
            t = re.search(r" of the (.+?) honored", r["result"])
            line = f"{q.get('name', '')} of the {t.group(1) if t else ''} finished {ordinal(place(r))}"
            if q.get("last_season"):
                line += f" after he {season_line(q['last_season'])}"
            others.append(line + ".")
        if others:
            paras.append(" ".join(others))
        return dict(headline=head, dek=f["award"], body="\n\n".join(paras))

    def k_awards(self):
        parts = ["Here is where the major award races stand."]
        for lg, r in self.f["races"].items():
            parts.append(f"### {lg}")
            for key, label in (("mvp", "MVP"), ("cy_young", "Cy Young")):
                lst = r.get(key) or []
                if lst:
                    lead = lst[0]
                    parts.append(f"**{label}:** {lead['name']} ({nick(lead.get('team', ''))}) {'leads: he' if lead.get('live') else 'leads after he'} {season_line(lead)}. "
                                 + ("Also in the mix: " + ", ".join(x["name"] for x in lst[1:3]) + "." if len(lst) > 1 else ""))
            if r.get("rookie"):
                roy = r["rookie"]
                first = roy[0] if isinstance(roy, list) and roy else roy
                if isinstance(first, dict) and first.get("name"):
                    parts.append(f"**Rookie of the Year:** {first['name']} leads the rookie class.")
        return dict(headline="Awards watch: who leads the races", dek="MVP, Cy Young and rookie races.", body="\n\n".join(parts))

    # ------------------------------------------------------------ races, hot/cold, milestones, roundup
    def k_race(self):
        f = self.f
        t = f["teams"]
        lead, chase = t[0], t[1]
        gb = chase["games_back"]
        head = (f"{nick(lead['team'])}, {nick(chase['team'])} tied atop the {f['division']}" if gb == 0 else
                f"{nick(chase['team'])} {gb} back of {nick(lead['team'])} in the {f['division']}")
        body = [f"The {f['division']} race is tight. The {lead['team']} ({lead['record']}) lead"
                + (f" the {chase['team']} ({chase['record']}) by {gb} game{'s' if gb != 1 else ''}." if gb else f", tied with the {chase['team']}.")]
        body.append("\n".join(f"- **{x['team']}:** {x['record']}, {x['games_back'] or '-'} GB" for x in t))
        return dict(headline=head, dek="The standings, game by game.", body="\n\n".join(body))

    def k_hot_cold(self):
        f = self.f
        parts = []
        for key, label in (("hottest_hitters", "Hot bats"), ("hottest_pitchers", "Dealing"),
                           ("coldest_hitters", "Ice cold")):
            if f.get(key):
                parts.append(f"**{label}:**\n" + "\n".join(f"- {x['name']} ({nick(x['team'])}): {x['line']}" for x in f[key]))
        hot = (f.get("hottest_hitters") or [{}])[0].get("name")
        return dict(headline=f"Who's hot: {hot} leads the way" if hot else "Who's hot, who's not",
                    dek=f"Over the {f['window']}.", body="\n\n".join(parts))

    def k_milestone(self):
        f = self.f
        stat = {"HR": "home runs", "H": "hits", "SB": "stolen bases", "K": "strikeouts", "W": "wins", "SV": "saves", "RBI": "RBI"}.get(f["stat"], f["stat"])
        return dict(headline=self.pick(f"{f['player']} {f['needed']} away from {f['milestone']:,} {stat}",
                                       f"Milestone watch: {f['player']} closing in on {f['milestone']:,} {stat}",
                                       f"{f['player']} on the doorstep of {f['milestone']:,} career {stat}"),
                    dek=f"The {nick(f['team'])} {'veteran' if f['milestone'] >= 200 else 'standout'} is closing in.",
                    body=f"{f['player']} of the {f['team']} has {f['career_total']:,} career {stat}, "
                         f"{f['needed']} short of {f['milestone']:,}.")

    def k_roundup(self):
        f = self.f
        labels = {"trade": "Trades", "signing": "Signings", "extension": "Extensions", "minor_signing": "Minor league deals",
                  "dfa": "Designated for assignment", "release": "Releases", "waiver_claim": "Waiver claims",
                  "trading_block": "On the block", "injury": "Injuries", "activated": "Activated", "option": "Options",
                  "award": "Awards", "retirement": "Retirements"}
        groups = {}
        for i in f["items"]:
            groups.setdefault(labels.get(i["kind"], "Other moves"), []).append(i["item"])
        parts = [f"Everything that happened around the league in {f['window']}."]
        block = groups.pop("On the block", None)
        for label, items in groups.items():
            parts.append(f"**{label}**\n" + "\n".join(f"- {x}" for x in items[:8]))
        if block:
            names = [re.sub(r"^.*?Put (.+?) on the trading block\.?$", r"\1", x) for x in block]
            byteam = {}
            for x, n in zip(block, names):
                byteam.setdefault(x.split(":")[0], []).append(n)
            parts.append("**On the block**\n" + "\n".join(f"- {t}: {', '.join(ns)}" for t, ns in byteam.items()))
        return dict(headline="Around the league", dek=f"Trades, signings and moves from {f['window']}.", body="\n\n".join(parts))


# ====================================================================== more story kinds
FEAT_STAT = {"hit": "hits", "home run": "home runs", "strikeout": "strikeouts", "win": "wins", "save": "saves",
             "stolen base": "stolen bases", "rbi": "RBI"}


def _season_tail(p: dict, label="this season") -> str:
    ls = (p or {}).get("last_season")
    return f"{surname(p['name'])} {season_line(ls)} {season_when(ls, label)}." if ls else ""


STAT_WORDS = {"2B": ("double", "doubles"), "3B": ("triple", "triples"), "HR": ("homer", "homers"), "RBI": ("RBI", "RBI"),
              "R": ("run scored", "runs scored"), "BB": ("walk", "walks"), "SB": ("stolen base", "stolen bases")}


def stat_words(rest: str) -> str:
    """'2 2B, 2 RBI and 1 R' -> '2 doubles, 2 RBI and 1 run scored'."""
    out = []
    for n, code in re.findall(r"(\d+) (\w+)", rest or ""):
        one, many = STAT_WORDS.get(code, (code, code))
        out.append(f"{n} {one if n == '1' else many}")
    return join(out)


def surname(name: str) -> str:
    """'Bobby Witt Jr.' -> 'Witt', 'Ken Griffey III' -> 'Griffey'."""
    parts = (name or "").split()
    while len(parts) > 1 and parts[-1].rstrip(".") in ("Jr", "Sr", "II", "III", "IV", "V"):
        parts = parts[:-1]
    return parts[-1] if parts else name


# Interchangeable phrasings. Each occurrence in an article's body or list blurbs is swapped for one of its alternatives
# (seeded per story, so a rebuild writes the same words). Patterns are kept to ones that read right in any sentence.
VARY = [
    (r"\bthis season\b(?!')", ["this season", "this year", "this season", "this campaign"]),
    (r"\bthis season's\b", ["this season's", "this year's"]),
    (r"\bearned the win\b", ["earned the win", "picked up the win", "got the win", "was credited with the victory"]),
    (r"\btook the loss\b", ["took the loss", "was tagged with the loss", "absorbed the loss", "was saddled with the loss"]),
    (r"\brecorded the save\b", ["recorded the save", "notched the save", "converted the save", "earned the save"]),
    (r"^However, ", ["However, ", "Still, ", "That said, ", "Even so, "]),
    (r"(?<=\. )However, ", ["However, ", "Still, ", "That said, ", "Even so, "]),
    (r"(?<=\. )Meanwhile, ", ["Meanwhile, ", "Elsewhere, ", "At the same time, "]),
    (r"\bis on pace for\b", ["is on pace for", "is tracking toward", "is headed for"]),
    (r"\bleads the league in\b", ["leads the league in", "tops the league in", "is first in the league in"]),
    (r"\ba career-high\b", ["a career-high", "a career-best"]),
    (r"\bbig-league\b", ["big-league", "major league", "big-league"]),
    (r"\bin the majors\b", ["in the majors", "in the big leagues", "in MLB"]),
    (r"\bto the majors\b", ["to the majors", "to the big leagues"]),
    (r"\bchipped in\b", ["chipped in", "contributed", "helped out"]),
    (r"\bdrove in\b", ["drove in", "knocked in", "plated", "drove in"]),
    (r"\bhomered\b", ["homered", "went deep", "left the yard", "homered"]),
    (r"\bhome runs\b", ["home runs", "homers", "home runs"]),
    (r"\bthe team's\b", ["the team's", "the club's"]),
    (r"\ba good sign\b", ["a good sign", "an encouraging sign", "a point in his favor"]),
    (r"\bexcellent\b", ["excellent", "outstanding", "superb"]),
    (r"\bimpressive\b", ["impressive", "eye-catching", "striking"]),
    (r"\bstruggled\b(?! to)", ["struggled", "scuffled", "had a rough go of it"]),
    (r"\bin a row\b", ["in a row", "straight"]),
    (r"\bfor the first time\b", ["for the first time", "for the first time"]),
    (r"\bby a wide margin\b", ["by a wide margin", "comfortably", "with room to spare"]),
    (r"\bmost likely\b", ["most likely", "probably", "in all likelihood"]),
    (r"\bjust\b(?= \d)", ["just", "only"]),
    (r"\bthe best in baseball\b", ["the best in baseball", "the best in the game", "tops in MLB"]),
    (r"\bthe worst in baseball\b", ["the worst in baseball", "last in MLB", "the game's worst"]),
    (r"\bexpect\b(?= (?:him|them|the|a))", ["expect", "look for"]),
    (r"\bnear the top\b", ["near the top", "among the leaders"]),
    (r"\bnear the bottom\b", ["near the bottom", "among the worst"]),
    (r"\bplenty of\b", ["plenty of", "lots of", "no shortage of"]),
]
_VARY = [(re.compile(p), alts) for p, alts in VARY]


def vary(text: str, rng) -> str:
    """Swap stock phrases for alternatives, outside markdown links and bold labels."""
    if not text:
        return text
    parts = re.split(r"(\[[^\]]*\]\([^)]*\)|\*\*[^*]+\*\*)", text)
    for i in range(0, len(parts), 2):
        seg = parts[i]
        for rx, alts in _VARY:
            seg = rx.sub(lambda m: (lambda c: c if m.group(0)[:1].islower() or not c[:1].islower() else c[:1].upper() + c[1:])(rng.choice(alts)), seg)
        parts[i] = seg
    return "".join(parts)


def tidy(t: str) -> str:
    """Last-pass cleanup: 'Jr..' -> 'Jr.', ' ,' -> ',', '-0.0' -> '0.0', '1 games' -> '1 game'."""
    t = re.sub(r"(?<!\.)\.\.(?!\.)", ".", t)
    t = re.sub(r"(\w) +([,;])", r"\1\2", t)
    t = re.sub(r"(?<![\w.])-0\.0\b", "0.0", t)
    t = re.sub(r"(?<![\d.,])\b1 (game|year|win|run|homer|inning|start)s\b", r"1 \1", t)
    t = re.sub(r"\b([Aa]) ((?:8\d*|11|18)(?:-|%| percent\b|(?:\.\d+)?\b))", lambda m: m.group(1) + "n " + m.group(2), t)
    t = t.replace("becomes a free-agent", "becomes a free agent")
    t = re.sub(r"(?<=\S) {2,}(?=\S)", " ", t)
    return t


def a_an(text: str) -> str:
    t = str(text)
    m = re.match(r"\d+", t)
    if m:
        n = m.group()
        an = n.startswith("8") or n in ("11", "18") or (len(n) in (5, 6) and n[:2] in ("11", "18") and len(n) == 5)
    else:
        an = t[:1].lower() in "aeiou" and not t.lower().startswith(("one", "uni", "use", "eu"))
    return ("an " if an else "a ") + t


def grab(pattern, text, group=1, default=""):
    m = re.search(pattern, text)
    return m.group(group) if m else default


class MoreProse:
    def k_feat(self):
        f = self.f
        d = f["detail"]
        P, T = f["player"], nick(f["team"])
        last = surname(P)
        opp = nick(f.get("opponent") or "")
        kind = f["feat"]
        info = f.get("player_info") or {}
        paras = []
        if kind == "five_hit":
            head = self.pick(f"{P} piles up {d['h']} hits against {opp}", f"{P} goes {d['h']}-for-{d['ab']} vs. {opp}",
                             f"{d['h']}-hit night for {T}' {P}")
            paras.append(f"{P} had the kind of night hitters dream about on {f['date']}, going {d['h']}-for-{d['ab']} against "
                         f"the {f['opponent']}" + (f" with {stat_words(d['rest'])}." if d.get("rest") else "."))
        elif kind == "streak_ext":
            head = self.pick(f"{P} stretches hitting streak to {d['n']} games", f"{P}'s hitting streak reaches {d['n']}")
            paras.append(f"{P} kept it going on {f['date']}. His {d['h']}-for-{d['ab']} day against the {f['opponent']} pushed his "
                         f"hitting streak to {d['n']} games, one of the longest in the league this season.")
        elif kind == "streak_end":
            head = f"{P}'s {d['n']}-game hitting streak snapped"
            paras.append(f"All good things end. {P} went {d['h']}-for-{d['ab']} against the {f['opponent']} on {f['date']}, "
                         f"ending a hitting streak that reached {d['n']} games.")
        elif kind == "no_hitter":
            perfect = "perfect" in d.get("what", "").lower()
            head = f"{P} throws a {'perfect game' if perfect else 'no-hitter'} against {opp}"
            paras.append(f"{P} made history on {f['date']}, holding the {f['opponent']} without a hit"
                         + (" or a baserunner" if perfect else "") + (f", finishing with {d['rest']}." if d.get("rest") else "."))
        elif kind == "cycle":
            head = f"{P} hits for the cycle"
            paras.append(f"{P} hit for the cycle against the {f['opponent']} on {f['date']}, one of the rarest feats in the game.")
        else:  # milestone_reached
            stat = FEAT_STAT.get(d["stat"].strip().lower(), d["stat"] + "s")
            n = int(d["n"])
            head = self.pick(f"{P} reaches {n:,} career {stat}", f"{P} collects career {stat[:-1] if stat.endswith('s') else stat} No. {n:,}")
            paras.append(f"{P} of the {f['team']} reached {n:,} career {stat} on {f['date']}.")
            if info.get("mlb_seasons"):
                paras.append(f"It came in his {ordinal(info['mlb_seasons'])} major league season. He has {info.get('career_war')} career WAR.")
        tail = _season_tail(info, f"in {self.f['date'][-4:]}")
        if tail and kind != "milestone_reached":
            paras.append(tail)
        return dict(headline=head, dek=f"{f['team']} · {f['date']}", body="\n\n".join(paras))

    def k_honors(self):
        f = self.f
        w = f["winners"]
        per = f["period"]
        names = [x["name"] for x in w]
        head = (f"{join(names)} named {'Players' if len(w) > 1 else 'Player'} of the Week" if per == "week"
                else f"{join(names)} earn monthly honors")
        paras = []
        for x in w:
            lg = "American League" if x["league"] == "AL" else "National League"
            line = f"**{x['name']}** ({x['pos']}, {x['team']}) won the {lg} {x['award']} award."
            if x.get("season_so_far"):
                ss = x["season_so_far"]
                line += (f" On the season, he {season_line(ss)}." if ss.get("live")
                         else f" For the full {str(f['date'])[-4:]} season, he {season_line(ss)}.")
            paras.append(line)
        return dict(headline=head, dek=f"{'Weekly' if per == 'week' else 'Monthly'} honors announced {f['date']}.", body="\n\n".join(paras))

    def k_injury(self):
        f = self.f
        P, T = f["player"], nick(f["team"])
        info = f.get("player_info") or {}
        pos = info.get("pos", "")
        Ln = surname(P)
        paras = []
        if f["placed"]:
            days = f.get("il_days")
            il = f"{days}-day injured list" if days else "injured list"
            head = self.pick(f"{T} place {P} on {il}", f"{P} lands on the {il}", f"Injury sidelines {T}' {P}")
            paras.append(f"The {f['team']} placed {pos} {P} on the {il} on {f['date']}.")
            # the injury and how long
            diag = f.get("diagnosis") or f.get("injury")
            exp = f.get("expected")
            setback = bool(diag and re.match(r"(?:a )?setback", diag, re.I))
            if setback:
                diag = re.sub(r"^(?:a )?setback in (?:his|her) recovery from ", "", diag, flags=re.I)
                paras.append(f"It's a setback in {Ln}'s recovery from {a_an(diag) if diag.split()[0].endswith('ed') else diag}"
                             + (f". He's expected to be out {exp}." if exp else "."))
            elif diag and exp:
                paras.append(self.pick(f"The diagnosis: {diag}. He's expected to be out {exp}.",
                                       f"The diagnosis is {diag}, with a timetable of {exp}.",
                                       f"Team trainers diagnosed {Ln} with {diag}; he's expected to miss {exp}."))
            elif diag:
                paras.append(f"The diagnosis: {diag}.")
            elif exp:
                paras.append(f"He's expected to be out {exp}.")
            if f.get("return_by"):
                guess = f.get("il_guess") if not days else None
                paras.append(f"That timeline puts his return around {f['return_by']}"
                             + (", long enough for a move to the 60-day injured list." if guess == "60-day"
                                else f", past the minimum stay on the {guess} injured list." if guess and (f.get("expected_days") or 0) > int(guess[:2]) + 3
                                else "."))
            if not f.get("return_by") and (f.get("days_left_now") or 0) > 60 and not days:
                paras.append("That's long enough for a move to the 60-day injured list.")
            if f.get("season_ending"):
                paras.append(f"His season is likely over.")
            elif (days or 0) >= 60 or f.get("il_guess") == "60-day":
                paras.append(f"{Ln} will miss significant time.")
            if f.get("days_left_now") and abs((f.get("expected_left") or -99) - f["days_left_now"]) > 4:
                paras.append(f"As of now, he's about {plural(f['days_left_now'], 'day')} from returning (around {f['return_now']}).")
            elif f.get("healed"):
                paras.append("He has since recovered.")
            if f.get("prior_injuries"):
                paras.append(f"It's {Ln}'s {ordinal(f['prior_injuries'] + 1)} significant injury in the last three years.")
        else:
            head = self.pick(f"{P} back from the injured list", f"{T} activate {P}", f"{P} returns to {T} lineup" if pos != "P" else f"{P} returns to {T} staff")
            paras.append(f"The {f['team']} activated {pos} {P} from the injured list on {f['date']}.")
            if f.get("days_missed"):
                paras.append(f"He missed {plural(f['days_missed'], 'day')}.")
        # his season so far, and what the club loses (or gets back)
        ss, ls = f.get("season"), f.get("last_season")
        if ss:
            if "slash" in ss:
                line = f"{Ln} was hitting {ss['slash']} with {plural(ss['hr'], 'homer') if ss['hr'] else 'no homers'} and {ss['rbi']} RBI in {plural(ss['g'], 'game')}"
            else:
                role = ("a starter" if ss.get("gs", 0) >= max(1, ss.get("g", 0)) * 0.5 else "a reliever")
                line = (f"{Ln} was {ss['w']}-{ss['l']} with a {ss['era']} ERA and {plural(ss['k'], 'strikeout')} "
                        f"in {ss['ip']} innings as {role}" + (f", with {plural(ss['sv'], 'save')}" if ss.get("sv", 0) >= 3 else ""))
            if not f["placed"]:
                line = line.replace(" was ", " had been ", 1)
            paras.append(line + " before " + ("the injury." if f["placed"] else "he got hurt."))
        elif ls:
            paras.append(f"He hasn't played a regular-season game yet this year. Last season, {Ln} {season_line(ls)}.")
        else:
            tail = _season_tail(info, "on the season")
            if tail:
                paras.append(tail)
        rec = f.get("team_record")
        if rec:
            paras.append(f"The {T} finished {rec}." if f.get("season_over") else f"The {T} are {rec} so far.")
        if f.get("callup"):
            paras.append(f"In a corresponding move: {f['callup']}.")
        return dict(headline=head, dek=f"{f['team']} injury update", body="\n\n".join(paras))

    def k_moves(self):
        f = self.f
        T = nick(f["team"])
        moves = f["moves"]
        top = moves[0]
        txt = lambda m: m["text"].split(": ", 1)[-1]
        if len(moves) == 1:
            t = txt(top)
            mm = re.match(r"(\w+) (.+?) becomes a free-agent", t)
            if mm:
                head = f"{mm.group(2)} hits free agency"
            elif "designated for assignment" in t:
                head = T + " designate " + grab(r"^\w+ (.+?) was designated", t) + " for assignment"
            elif "arbitration" in t:
                head = T + " settle with " + grab(r"^\w+ (.+?) received", t) + " through arbitration"
            elif t.startswith("Claimed"):
                head = T + " claim " + grab(r"^Claimed \w+ (.+?) off waivers", t) + " off waivers"
            else:
                head = f"{T} roster move: " + t[:70].rstrip(".")
            paras = [f"{mm.group(2)} ({mm.group(1)}) is now a free agent, leaving the {f['team']}." if mm else f"{t}"]
        else:
            head = f"{T} make {num_word(len(moves)) if len(moves) <= 10 else len(moves)} roster moves"
            paras = [f"The {f['team']} made several moves on {f['date']}:", "\n".join(f"- {txt(m)}" for m in moves)]
        for m in moves[:3]:
            if m.get("player") and m["player"].get("last_season"):
                paras.append(_season_tail(m["player"], "last season" if "free-agent" in m["text"] else "this season"))
        return dict(headline=head, dek=f"{f['team']} transactions · {f['date']}", body="\n\n".join(p for p in paras if p))

    def k_front_office(self):
        f = self.f
        T = nick(f["team"])
        t = f["text"].split(": ", 1)[-1]
        sub = f["sub"]
        st = f.get("standing") or {}
        paras = [t]
        if sub == "focus":
            m = re.search(r"from '(.+?)' to '(.+?)'", t)
            new = m.group(2).rstrip("!") if m else "a new direction"
            head = f"{T} shift into '{new}' mode" if m else f"{T} change direction"
            paras = [f"The {f['team']} have changed course. The club announced it has moved its focus"
                     + (f" from '{m.group(1)}' to '{m.group(2)}'." if m else ".")]
            if st.get("record"):
                paras.append(f"The move comes after {a_an(st['record'])} season that left them {ordinal(st['division_rank'])} in the {st['division']}.")
            if "Win Now" in new:
                paras.append("Expect them to be buyers: veterans in, prospects possibly out.")
            elif "Rebuild" in new:
                paras.append("Expect veterans on short deals to be shopped as the club turns to its young players.")
        elif sub == "suspension":
            m = re.search(r"(.+?) was suspended (\d+) games? (.*)$", t)
            head = f"{m.group(1)} suspended {m.group(2)} games" if m else f"{T} player suspended"
        elif sub == "player_retirement":
            name = re.sub(r"^(\w+ )?(.+?) retires.*$", r"\2", t)
            head = f"{name} announces retirement"
            c = f.get("career") or {}
            if c.get("seasons"):
                if "hr" in c:
                    paras.append(f"{name} retires after {plural(c['seasons'], 'major league season')}, with a .{c['avg'].lstrip('.')} career average, "
                                 f"{c['hits']:,} hits, {c['hr']} home runs, {c['rbi']} RBI and {c['war']} WAR.")
                else:
                    paras.append(f"{name} retires after {plural(c['seasons'], 'major league season')}, with a {c['w']}-{c['l']} record, "
                                 f"{a_an(c['era'])} ERA, {c['k']:,} strikeouts" + (f", {c['sv']} saves" if c.get("sv") else "") + f" and {c['war']} WAR.")
        elif sub == "coach":
            head = f"{T} coaching staff: " + re.sub(r"\.$", "", t)[:70]
        else:
            m = re.search(r"Signed (General Manager|Manager) (.+?) to a (\d+)-year", t)
            if m:
                head = f"{T} hire {m.group(2)} as {m.group(1).lower()}"
                paras = [f"The {f['team']} have a new {m.group(1).lower()}. {m.group(2)} agreed to a {m.group(3)}-year contract."]
                if st.get("record"):
                    paras.append(f"He inherits a club that {standing_words(st, singular=True)}.")
            elif "leaves the team" in t or "fired" in t.lower() or "not renewed" in t:
                who = re.sub(r"^(General Manager|Manager) (.+?) (leaves|was|is).*$", r"\2", t)
                head = f"{T} part ways with {who}"
            elif "retires" in t:
                head = f"{T}: {grab(r'^(.+?) retires', t)} retires"
            else:
                head = f"{T} front office: " + t[:70].rstrip(".")
        return dict(headline=head, dek=f"{f['team']} · {f['date']}", body="\n\n".join(paras))

    def k_outlook(self):
        f = self.f
        T = nick(f["team"])
        st = f.get("standing") or {}
        rec = st.get("record", "")
        w, l = (int(x) for x in rec.split("-")) if rec else (0, 0)
        pct = w / max(1, w + l)
        verdict = ("a season to remember" if pct >= .58 else "a winning season" if pct >= .52 else
                   "a middling season" if pct >= .47 else "a season to forget")
        head = self.pick(f"{T} {f['season']} review: {verdict}", f"{T} season in review and what comes next",
                         f"Where the {T} go from here after a {rec} season")
        paras = [f"The {f['team']} finished {rec}, {ordinal(st.get('division_rank', 0))} in the {st.get('division', 'division')}"
                 + (f" and {st['games_back']:g} games back" if st.get("games_back") else ", winning the division")
                 + f". {cap(verdict)}, with a run differential of {st.get('run_diff', 0):+d}."]
        if f.get("best_hitters"):
            b = f["best_hitters"][0]
            paras.append(f"**The lineup.** {b['name']} {'leads' if b.get('live') else 'led'} the way: he {season_line(b)}."
                         + (" " + join(f"{x['name']} ({x['slash']}, {x['hr']} HR)" for x in f["best_hitters"][1:]) + " also produced." if len(f["best_hitters"]) > 1 else ""))
        if f.get("best_pitchers"):
            p = f["best_pitchers"][0]
            paras.append(f"**The staff.** {p['name']} {season_line(p)}."
                         + (f" {f['best_pitchers'][1]['name']} posted a {f['best_pitchers'][1]['era']} ERA over {f['best_pitchers'][1]['ip']} innings." if len(f["best_pitchers"]) > 1 else ""))
        money = f"**The money.** The {T}' major league payroll stands at {f['payroll']}."
        if f.get("expiring"):
            money += " Deals running out: " + join(f"{x['name']} ({x['pos']})" for x in f["expiring"][:4]) + "."
        paras.append(money)
        if f.get("free_agents_lost"):
            paras.append("**Gone to free agency.** " + join(f"{x['name']} ({x['pos']}, {x['war']} WAR)" for x in f["free_agents_lost"]) + ".")
        if f.get("needs"):
            paras.append(f"**Shopping list.** Based on this year's production, the biggest holes are at {join(f['needs'])}.")
        if f.get("top_prospects"):
            paras.append("**Help on the way.** " + join(f"{x['name']} ({x['pos']}, {x['age']}" + (f", {x['level']}" if x.get("level") else "") + ")" for x in f["top_prospects"])
                         + " lead the farm system.")
        return dict(headline=head, dek=f"{f['team']}: the {f['season']} season and the winter ahead.", body="\n\n".join(paras))

    def k_spotlight(self):
        f = self.f
        P, T = f["player"], nick(f["team"])
        ln = f["line"]
        c = f.get("career") or {}
        war = ln.get("war")
        tier = ("an MVP-caliber" if (war or 0) >= 7 else "an All-Star" if (war or 0) >= 4.5 else "a strong" if (war or 0) >= 2.5 else "a solid")
        if f["kind"] == "pit":
            tier = tier.replace("MVP", "Cy Young")
        when = "season" if f["offseason"] else "season so far"
        head = self.pick(f"Spotlight: {P}'s {tier.split(' ', 1)[1]} {f['season']}", f"Inside {P}'s {f['season']} {'season' if f['offseason'] else 'run'}",
                         f"How {P} became the {T}' {'ace' if f['kind'] == 'pit' else 'centerpiece'}")
        paras = [f"{P}" + (f", {int(f['age'])}," if f.get("age") else "") + f" is putting together {tier} {when} for the {f['team']}." if not f["offseason"]
                 else f"{P}" + (f", {int(f['age'])}," if f.get("age") else "") + f" had {tier} {f['season']} season for the {f['team']}."]
        paras.append(f"He {season_line(ln)}.")
        if f["kind"] == "bat":
            extra = []
            if ln.get("sb", 0) >= 25:
                extra.append(f"His {ln['sb']} steals made him a threat every time he reached base")
            if ln.get("hr", 0) >= 35:
                extra.append(f"His {ln['hr']} home runs were among the league's best")
            if extra:
                paras.append(". ".join(extra) + ".")
        else:
            if ln.get("k") and ln.get("ip"):
                ip = float(str(ln["ip"]).split(".")[0]) or 1
                paras.append(f"That works out to {ln['k'] / ip * 9:.1f} strikeouts per nine innings, with a {ln.get('whip')} WHIP.")
        if c.get("seasons"):
            if "hr" in c:
                paras.append(f"Over {plural(c['seasons'], 'major league season')} he has a {c['avg']} average, {c['hits']:,} hits and {c['hr']} homers, worth {c['war']} WAR.")
            else:
                paras.append(f"Over {plural(c['seasons'], 'major league season')} he is {c['w']}-{c['l']} with a {c['era']} ERA and {c['k']:,} strikeouts, worth {c['war']} WAR.")
        return dict(headline=head, dek=f"{f['team']} · {P}", body="\n\n".join(paras))

    def k_leaders(self):
        f = self.f
        head = f"{f['season']} final league leaders" if f["final"] else "League leaders: who's on top"
        parts = ["The final numbers are in." if f["final"] else "Here is where the stat races stand."]
        for lg, cats in f["groups"].items():
            parts.append(f"### {lg}")
            rows = []
            for cat, top in cats.items():
                if top:
                    rows.append(f"- **{cat}:** {top[0]['name']} ({top[0]['team']}) {top[0]['value']}"
                                + (", then " + join(f"{x['name']} {x['value']}" for x in top[1:]) if len(top) > 1 else ""))
            parts.append("\n".join(rows))
        return dict(headline=head, dek="The top three in every major category.", body="\n\n".join(parts))

    def k_payroll(self):
        e = self.f["entries"]
        intro = (f"The {e[0]['team']} lead the league at {e[0]['payroll']}, while the {e[-1]['team']} spend the least at "
                 f"{e[-1]['payroll']}. Figures are this season's major league salaries.")
        return self._list("Payroll Rankings", "Who's spending, and who isn't.", intro,
                          lambda x: f"{x['payroll']} payroll · {x['record']} · Biggest contract: {x['biggest_contract']}.")

    def k_preview(self):
        f = self.f
        T, O = nick(f["team"]), nick(f["opponent"])
        where = "host" if f["home"] else "visit"
        head = self.pick(f"Series preview: {O} at {T}" if f["home"] else f"Series preview: {T} at {O}", f"{T} {where} {O} for {num_word(f['games'])}")
        paras = [f"The {f['team']} {where} the {f['opponent']} for {plural(f['games'], 'game')} starting {f['starts']}."]
        for side, name in (("team", f["team"]), ("opp", f["opponent"])):
            s = standing_sentence(name, f.get(f"{side}_standing") or {})
            if s:
                paras.append(s)
        for side, name in (("team_hitters", T), ("opp_hitters", O)):
            if f.get(side):
                paras.append(f"**{name} bats to watch:** " + "; ".join(f"{x['name']} ({x['slash']}, {x['hr']} HR)" for x in f[side]) + ".")
        return dict(headline=head, dek=f"{plural(f['games'], 'game')} starting {f['starts']}.", body="\n\n".join(paras))


# ====================================================================== history
AWARD_SHORT = {"Most Valuable Player": "MVP", "Cy Young": "Cy Young", "Rookie of the Year": "Rookie of the Year",
               "Reliever of the Year": "Reliever of the Year"}


class HistoryProse:
    def k_award_history(self):
        f = self.f
        a = AWARD_SHORT.get(f["award"], f["award"])
        lead = f["leader"]
        T = nick(lead["team"])
        streak = f.get("current_team_streak") or {}
        w = f["winners"]
        if streak.get("years", 0) >= 3:
            head = self.pick(f"{nick(streak['team'])} have won {num_word(streak['years'])} straight {f['league'].split()[0]} {a} awards",
                             f"The {nick(streak['team'])}' {a} dynasty reaches {num_word(streak['years'])} years")
        elif lead["wins"] >= 3:
            head = f"{T} own the {f['league']} {a}: {lead['wins']} of the last {lead['of']}"
        else:
            m = f["multiple_winners"][0]
            head = f"{m['name']} and the {f['league']} {a} club"
        paras = []
        if streak.get("years", 0) >= 3:
            paras.append(f"Every {f['league']} {a} since {w[streak['years'] - 1]['year']} has gone to a member of the {streak['team']}. "
                         f"That's {num_word(streak['years'])} consecutive seasons.")
        else:
            paras.append(f"The {lead['team']} have won {lead['wins']} of the last {lead['of']} {f['league']} {a} awards we have on record.")
        for m in f.get("multiple_winners", [])[:3]:
            yrs = m["years"]
            times = {2: "twice", 3: "three times"}.get(m["wins"], f"{num_word(m['wins'])} times")
            paras.append(f"**{m['name']}** has won it {times} ({join(str(y) for y in yrs)}).")
        paras.append("**Recent winners**\n" + "\n".join(f"- {x['year']}: {x['name']}, {x['team'] or 'team unknown'}" for x in w[:10]))
        if len(f.get("team_counts", [])) > 1:
            paras.append("Since " + f["seasons_covered"].split("-")[0] + ": " + join(f"{x['team']} {x['wins']}" for x in f["team_counts"]) + ".")
        paras.append("*Award history is drawn from active players' career records and the league news wire, so winners who "
                     "have since retired may be missing.*")
        return dict(headline=head, dek=f"{f['league']} {a} winners, {f['seasons_covered']}.", body="\n\n".join(paras))

    def k_hof_watch(self):
        e = self.f["entries"]
        locks = [x["player"] for x in e if x["tier"] == "Lock"]
        intro = ("Who among today's players is headed for Cooperstown? We weighed career WAR, peak value (the best seven "
                 "seasons), awards and All-Star selections, then projected each career forward. "
                 + (f"{join(locks[:4])} {'look like locks' if len(locks) > 1 else 'looks like a lock'} already." if locks else ""))

        def blurb(x):
            hw = (" " + join(x["hardware"]) + ".") if x.get("hardware") else ""
            return (f"**{x['tier']}.** {x['war']} career WAR, {x['peak7']} over his best seven seasons.{hw} "
                    f"Projected to finish around {x['projected_war']} WAR.")
        return self._list("Hall of Fame Watch", "Ranking today's players with a Cooperstown case.", intro, blurb)

    def k_hof_case(self):
        f = self.f
        P = f["player"]
        last = surname(P)
        tier = f["tier"]
        c = f.get("career") or {}
        bm = f["benchmarks"]
        head = {"Lock": self.pick(f"{P} is already a Hall of Famer", f"The case for {P} is closed: he's a Hall of Famer"),
                "Strong case": self.pick(f"{P}'s Hall of Fame case is strong, and still growing", f"Is {P} a Hall of Famer? Getting close"),
                "On track": self.pick(f"{P}, {f['age']}, is on a Hall of Fame path", f"Early returns: {P} is pacing for Cooperstown"),
                }.get(tier, f"{P} is building a Hall of Fame case")
        paras = [f"{P}" + (f" of the {f['team']}" if f["team"] != "free agent" else "") + f" is {f['age']} and has played "
                 f"{plural(f['seasons'], 'major league season')}. Here's where his Cooperstown case stands."]
        if f["pitcher"]:
            paras.append(f"**The numbers.** {c.get('w', 0)}-{c.get('l', 0)} with a {c.get('era')} ERA and {c.get('k', 0):,} strikeouts in "
                         f"{c.get('ip', 0):,} innings" + (f", plus {c['sv']} saves" if c.get("sv", 0) >= 20 else "") + ".")
        else:
            paras.append(f"**The numbers.** A {c.get('avg')} career average with {c.get('hits', 0):,} hits, {c.get('hr', 0)} home runs, "
                         f"{c.get('rbi', 0):,} RBI" + (f" and {c['sb']} steals" if c.get("sb", 0) >= 100 else "") + ".")
        paras.append(f"**The value.** {f['war']} career WAR, against roughly {bm['typical_hall_of_famer_war']} for a typical Hall of Famer. "
                     f"His best seven seasons add up to {f['peak7']} WAR, giving him a JAWS score of {f['jaws']} (the typical "
                     f"Hall of Famer is around {bm['typical_jaws']}).")
        if f.get("best_seasons"):
            paras.append("**The peak.** His best years: " + join(f"{x['year']} ({x['war']} WAR)" for x in f["best_seasons"]) + ".")
        if f.get("hardware"):
            paras.append(f"**The hardware.** {cap(join(f['hardware']))}. Voters notice trophies, and {last} has them.")
        lock = (f"He already clears the bar. Even if he retired tomorrow, {last} would have a strong case on the first ballot."
                if f["war"] >= bm["typical_hall_of_famer_war"] else
                f"His WAR total still trails the typical Hall of Famer, but {join(f['hardware'][:2]) if f.get('hardware') else 'his peak'} "
                f"by age {f['age']} is a résumé voters don't ignore. If he stays healthy he gets in; he projects to about {f['projected_war']} WAR.")
        verdict = {"Lock": lock,
                   "Strong case": f"He's close. A few more good seasons should put him over the top; at his current pace he finishes "
                                  f"around {f['projected_war']} WAR.",
                   "On track": f"He isn't there yet, but he's ahead of the pace. If he ages normally, he projects to about "
                               f"{f['projected_war']} career WAR, which is Hall of Fame territory.",
                   }.get(tier, f"The foundation is there. He projects to about {f['projected_war']} career WAR.")
        paras.append(f"**The verdict: {tier}.** {verdict}")
        return dict(headline=head, dek=f"Hall of Fame watch · {f['team'] if f['team'] != 'free agent' else 'Free agent'}", body="\n\n".join(paras))

    def k_franchise(self):
        f = self.f
        T = nick(f["team"])
        titles = f.get("titles", [])
        ac = f.get("award_counts", {})
        bits = []
        if titles:
            bits.append(f"{num_word(len(titles))} World Series title{'s' if len(titles) > 1 else ''}")
        for a in ("Cy Young", "Most Valuable Player", "Rookie of the Year"):
            if ac.get(a):
                bits.append(f"{num_word(ac[a])} {AWARD_SHORT[a]}{'s' if ac[a] > 1 and a != 'Rookie of the Year' else ''}")
        head = (self.pick(f"The {T} dynasty, by the numbers", f"Inside the {T}' run: " + join(bits[:3]))
                if len(titles) >= 3 or (len(titles) >= 2 and max(titles) - min(titles) <= 4) or sum(ac.values()) >= 6
                else f"{T} history: " + join(bits[:3]))
        paras = []
        if titles:
            paras.append(f"The {f['team']} have won the World Series in {join(str(y) for y in titles)}.")
        aw = f.get("major_awards", [])
        if aw:
            by = {}
            for x in aw:
                by.setdefault(f"{x['league']} {AWARD_SHORT.get(x['award'], x['award'])}", {}).setdefault(x["name"], []).append(str(x["year"]))
            paras.append("**Award winners**\n" + "\n".join(f"- {k}: " + join(f"{n} ({', '.join(ys)})" for n, ys in v.items()) for k, v in by.items()))
        if f.get("hall_of_fame_track"):
            paras.append("**Future Hall of Famers?** " + join(f"{x['name']} ({x['tier'].lower()}, {x['war']} WAR)" for x in f["hall_of_fame_track"]) + ".")
        st = f.get("current_standing") or {}
        if st.get("record"):
            paras.append(f"This season they went {st['record']}, {ordinal(st['division_rank'])} in the {st['division']}.")
        champs = f.get("champions_known") or {}
        if champs:
            paras.append("**Recent champions:** " + join(f"{y} {nick(t)}" for y, t in sorted(champs.items(), reverse=True)[:10]) + ".")
        return dict(headline=head, dek=f"{f['team']}: titles, trophies and the stars behind them.", body="\n\n".join(paras))

    def k_champions(self):
        e = self.f["entries"]
        cnt = {}
        for x in e:
            cnt[x["champion"]] = cnt.get(x["champion"], 0) + 1
        top = max(cnt.items(), key=lambda kv: kv[1])
        intro = (f"Every World Series champion we have on record. The {top[0]} lead with {plural(top[1], 'title')}."
                 if top[1] > 1 else "Every World Series champion we have on record.")
        return self._list("World Series Champions", "A roll call of recent title winners.", intro, lambda x: "")


for _k, _v in [*vars(MoreProse).items(), *vars(HistoryProse).items()]:
    if _k.startswith('k_'):
        setattr(Prose, _k, _v)
