"""Writers for the postseason: series previews, series results, the World Series champion, and playoff recaps that
say which round and game they were (load after prose_variety, which writes the recaps this builds on)."""
from __future__ import annotations

import re

from .prose import Prose, cap, join, nick, ordinal, plural, season_line, surname

_recap = Prose.k_recap

WORDS = {1: "one", 2: "two", 3: "three", 4: "four", 5: "five", 6: "six", 7: "seven"}


def _series_status(ps, W, Lo):
    """'The Braves win the World Series, 4-3' / 'The Padres lead the NLDS 2-1' / 'The series is tied 2-2'."""
    w, l_ = ps["wins"], ps["losses"]
    rnd = ps["short"] if ps["short"] != ps["round"] else ps["round"]
    if ps["clinched"]:
        if ps["final"]:
            return f"The {W} are World Series champions, winning the series {w}-{l_}."
        return f"The {W} take the {rnd}, {w}-{l_}, and move on to the {ps['next_round']}." if ps.get("next_round") \
            else f"The {W} take the {rnd}, {w}-{l_}."
    if w == l_:
        return f"The {rnd} is tied {w}-{l_}" + (", with a decisive Game 7 to come." if w == 3 and ps["best_of"] == 7 else
                                               ", with a winner-take-all game to come." if w == ps["best_of"] // 2 else ".")
    if w > l_:
        need = ps["best_of"] // 2 + 1 - w
        return f"The {W} lead the {rnd} {w}-{l_}" + (f" and are a win from {'the title' if ps['final'] else 'advancing'}." if need == 1 else ".")
    return f"The {W} stayed alive and trail the {rnd} {l_}-{w}."


def k_recap(self):
    ps = (self.f or {}).get("ps") if isinstance(self.f, dict) else None
    if not ps:
        return _recap(self)
    full = self.f
    # the status line below says where the series stands; the recap's generic series context would repeat it
    self.f = dict(full, context=[c for c in (full.get("context") or []) if not str(c.get("kind", "")).startswith("ps_")])
    try:
        out = _recap(self)
    finally:
        self.f = full
    if not out:
        return out
    f, pk = self.f, self.pick
    h, a = f["home"], f["away"]
    w, l_ = (h, a) if h["runs"] > a["runs"] else (a, h)
    W, Lo = nick(w["team"]), nick(l_["team"])
    score = f"{w['runs']}-{l_['runs']}"
    where = f"Game {ps['game_no']} of the {ps['round']}"
    body = out["body"]
    body = body.replace(" in the postseason", f" in {where}", 1)
    if f" in {where}" not in body:
        first, _, rest = body.partition("\n\n")
        body = first.rstrip(".") + f", in {where}." + ("\n\n" + rest if rest else "")
    paras = body.split("\n\n")
    paras.insert(1, _series_status(ps, W, Lo))
    out["body"] = "\n\n".join(paras)
    if ps["clinched"] and ps["final"]:
        out["headline"] = pk(f"{W} win the World Series", f"{W} are champions: {score} in Game {ps['game_no']}",
                             f"{W} beat {Lo} in Game {ps['game_no']} to win the World Series")
    elif ps["clinched"]:
        out["headline"] = pk(f"{W} eliminate {Lo}, advance to the {ps['next_round'] or 'next round'}",
                             f"{W} close out {Lo} in the {ps['short']}", f"{W} win the {ps['short']}, {ps['wins']}-{ps['losses']}")
    elif ps["wins"] == ps["losses"] and ps["wins"] == ps["best_of"] // 2 and ps["best_of"] >= 5:
        out["headline"] = pk(f"{W} force Game {ps['best_of']} against {Lo}", f"{W} even the {ps['short']}, force a Game {ps['best_of']}")
    else:
        out["headline"] = re.sub(r",? \d+-\d+$", "", out["headline"]) + f", {score} ({ps['short']} Game {ps['game_no']})" \
            if len(out["headline"]) < 60 else out["headline"]
    out["dek"] = f"{ps['round']}, Game {ps['game_no']} · {f['date']}"
    return out


class PostseasonProse:
    def k_ps_preview(self):
        f, pk = self.f, self.pick
        A, B = f["home"], f["away"]
        a, b = nick(A["team"]), nick(B["team"])
        rnd = f["round"]
        head = pk(f"{rnd} preview: {a} vs. {b}", f"{a}-{b}: what to know about the {f['short']}",
                  f"{a} and {b} meet in the {f['short']}") if not f["final"] else \
            pk(f"World Series preview: {a} vs. {b}", f"{a} and {b} meet for the {f['season']} title")
        paras = [pk(f"The {f['season']} {rnd} starts {f['start']}: the {A['team']} ({A['record']}) against the {B['team']} ({B['record']}), "
                    f"best of {WORDS.get(f['best_of'], f['best_of'])}. The {a} have home field.",
                    f"It's the {A['team']} and the {B['team']} in the {rnd}, opening {f['start']}. The {a} ({A['record']}) host the "
                    f"{b} ({B['record']}) in a best-of-{f['best_of']}.")]
        for T, other in ((A, B), (B, A)):
            path = (f.get("path") or {}).get(T["team"]) or []
            if path:
                paras.append(f"The {nick(T['team'])} got here by beating " + join(f"the {nick(x['opp'])} in the {x['round']} ({x['result']})" for x in path) + ".")
        if f.get("h2h"):
            paras.append(f"The {a} went {f['h2h']} against the {b} in the regular season.")
        for T in (A, B):
            n = nick(T["team"])
            bits = []
            if T.get("rd") is not None:
                bits.append(f"a {'+' if T['rd'] > 0 else ''}{T['rd']} run differential")
            if T.get("ops_rank") and T.get("n_teams"):
                bits.append(f"the {ordinal(T['ops_rank'])}-best offense by OPS")
            if T.get("rotation_era"):
                bits.append(f"a {T['rotation_era']} rotation ERA")
            if T.get("bullpen_era"):
                bits.append(f"a {T['bullpen_era']} bullpen ERA")
            line = f"**The {n}.** " + (cap(join(bits)) + "." if bits else "")
            if T.get("hitters"):
                line += " " + " ".join(f"{x['name']} {season_line(x)}." for x in T["hitters"][:2])
            if T.get("starters"):
                line += " On the mound, " + join(f"{x['name']} ({x['era']} ERA in {x['ip']} innings)" for x in T["starters"][:2]) + " lead the rotation."
            paras.append(line)
        return dict(headline=head, dek=f"{rnd} · best of {f['best_of']} · starts {f['start']}", body="\n\n".join(paras))

    def _ps_games_line(self, f):
        return "Game by game: " + "; ".join(f"Game {g['no']}, {nick(g['winner'])} {g['score']}" for g in f["games"]) + "."

    def _ps_stars(self, f, side):
        stars, arm = f.get(f"{side}_stars") or [], f.get(f"{side}_arm") or []
        bits = [f"{x['name']} went {x['line']} ({x['slash']})" for x in stars]
        bits += [f"{x['name']} threw {x['ip']} innings with a {x['era']} ERA and {plural(x['k'], 'strikeout')}" for x in arm]
        return bits

    def k_series_result(self):
        f, pk = self.f, self.pick
        W, Lo = nick(f["winner"]), nick(f["loser"])
        res = f["result"]
        how = ("swept" if f["sweep"] else "beat")
        head = pk(f"{W} {how} {Lo} in the {f['short']}" + ("" if f["sweep"] else f", {res}"),
                  f"{W} advance past {Lo}, {res}", f"{W} eliminate {Lo} in the {f['short']}")
        lede = pk(f"The {f['winner']} {how} the {f['loser']} in the {f['round']}, {res}, clinching it on {f['clinch']['date']}"
                  + (f" in Game {f['clinch']['no']}." if not f["sweep"] else "."),
                  f"The {W} are moving on. They took the {f['round']} from the {f['loser']} {res}, finishing it off on {f['clinch']['date']}.")
        paras = [lede]
        if f.get("came_back"):
            paras.append(f"They did it the hard way, coming back from {f['came_back']} games down in the series.")
        elif f.get("went_distance"):
            paras.append(f"It took all {WORDS.get(f['best_of'], f['best_of'])} games.")
        paras.append(self._ps_games_line(f))
        st = self._ps_stars(f, "winner")
        if st:
            paras.append(pk(f"**Who did it.** ", f"**The difference.** ") + cap(join(st)) + ".")
        ls = self._ps_stars(f, "loser")
        if ls:
            paras.append(f"For the {Lo}, " + join(ls) + ". Their season is over.")
        else:
            paras.append(f"The {Lo}' season is over.")
        if f.get("next_opp"):
            paras.append(f"Next for the {W}: the {f['next_opp']} in the {f['next_round']}.")
        elif f.get("next_round"):
            paras.append(f"Next for the {W}: the {f['next_round']}.")
        return dict(headline=head, dek=f"{f['round']} · {W} win {res}", body="\n\n".join(paras))

    def k_world_series(self):
        f, pk = self.f, self.pick
        W, Lo = nick(f["winner"]), nick(f["loser"])
        res = f["result"]
        head = pk(f"The {W} win the {f['season']} World Series", f"{W} are World Series champions",
                  f"{W} beat {Lo} {res} for the title")
        paras = [pk(f"The {f['winner']} are the {f['season']} World Series champions. They beat the {f['loser']} {res}, "
                    f"clinching it in Game {f['clinch']['no']} on {f['clinch']['date']}.",
                    f"For the first time since {f['titles']['last']}, the {f['winner']} are champions." if (f.get("titles") or {}).get("last")
                    else f"The {f['winner']} won the {f['season']} World Series, beating the {f['loser']} {res}.")]
        t = f.get("titles")
        if t:
            if t.get("count"):
                paras.append(f"It's the franchise's {ordinal(t['count'] + 1)} title in the league's records here, and the first since {t['last']}.")
            elif t.get("known_since") and t["known_since"] < f["season"]:
                paras.append(f"It's their first title since at least {t['known_since']}, as far back as this league's records go.")
        if f.get("came_back"):
            paras.append(f"They came back from {f['came_back']} games down to do it.")
        elif f.get("went_distance"):
            paras.append(pk("It went the full seven games.", "It came down to a Game 7."))
        mvp = f.get("mvp")
        if mvp:
            paras.append(pk(f"**Series MVP.** {mvp['name']}: {mvp['line']}.", f"**The star of the series.** {mvp['name']} ({mvp['line']})."))
        paras.append(self._ps_games_line(f))
        st = [x for x in self._ps_stars(f, "winner") if not mvp or not x.startswith(mvp["name"])]
        if st:
            paras.append("Also big for the " + W + ": " + join(st) + ".")
        path = f.get("path") or []
        if path:
            paras.append(f"**The road.** " + (f"After a {f['record']} regular season, the " if f.get("record") else "The ") + W + " beat "
                         + join(f"the {nick(x['opp'])} in the {x['round']} ({x['result']})" for x in path)
                         + f", then the {Lo} in the World Series.")
        ls = self._ps_stars(f, "loser")
        if ls:
            paras.append(f"For the {Lo}, " + join(ls) + ". It wasn't enough.")
        return dict(headline=head, dek=f"{f['season']} World Series · {W} win {res}", body="\n\n".join(paras))


Prose.k_recap = k_recap
for _k, _v in vars(PostseasonProse).items():
    if _k.startswith(("k_", "_ps_")):
        setattr(Prose, _k, _v)
