"""Writers for the All-Star pieces: ballot updates, elected starters, rosters and the prospects game."""
from __future__ import annotations

from .prose import Prose, join, nick, surname


class AllStarProse:
    def _asg_leader_line(self, x):
        bit = f"{x['pos']}: {x['player']} ({nick(x['team'])}), {x['votes']} votes"
        if x.get("runner_up"):
            bit += (f", just ahead of {x['runner_up']} ({nick(x['runner_up_team'])})" if x.get("close")
                    else f"; {x['runner_up']} is next")
        return bit

    def k_allstar_ballot(self):
        f, pk = self.f, self.pick
        lgs = f["leagues"]
        tops = [lg["top"] for lg in lgs]
        lead = max(tops, key=lambda t: int(t["votes"].replace(",", "")))
        paras = [pk(f"The latest All-Star fan vote is in, and {lead['player']} of the {nick(lead['team'])} leads everyone with {lead['votes']} votes.",
                    f"{lead['player']} ({nick(lead['team'])}) is still the fans' favorite: {lead['votes']} votes in the newest All-Star ballot update.",
                    f"With the {f['season']} All-Star Game approaching, {lead['player']} tops the fan vote ({lead['votes']}).")]
        mine = f.get("my_leaders") or []
        others = [x for x in (f.get("my_players") or []) if x["rank"] > 1]
        if mine:
            paras.append(pk(f"Good news for the {nick(f['my_team'])}: ", f"For {nick(f['my_team'])} fans, ")
                         + join(f"{x['player']} ({x['pos']}, {x['votes']})" for x in mine)
                         + (" leads at his position." if len(mine) == 1 else " lead at their positions."))
        if others:
            paras.append(pk("Also in the running: ", "Within reach: ", "Chasing a starting spot: ")
                         + join(f"{x['player']} ({'second' if x['rank'] == 2 else 'third'} at {x['pos']})" for x in others) + ".")
        for lg in lgs:
            close = [x for x in lg["leaders"] if x.get("close")]
            rows = "\n".join(f"- {self._asg_leader_line(x)}" for x in lg["leaders"])
            paras.append(f"**{lg['league']}**\n\n{rows}")
            if close:
                paras.append(pk("Closest races: ", "Too close to call: ", "Watch these spots: ")
                             + join(f"{x['pos']} ({surname(x['player'])} vs. {surname(x['runner_up'])})" for x in close[:3]) + ".")
        bats = [x for x in mine if x["pos"] not in ("SP", "RP")]
        hl = bats or mine
        head = (f"All-Star ballot: {join(surname(x['player']) for x in hl[:3])} lead{'s' if len(hl[:3]) == 1 else ''} the "
                f"{nick(f['my_team'])}' push" if len(hl) > 1 else
                f"All-Star ballot: {hl[0]['player']} leads at {hl[0]['pos']}" if hl else
                pk(f"All-Star ballot update: {lead['player']} on top", f"{surname(lead['player'])} leads All-Star voting",
                   f"All-Star voting, {f['date']}: who's leading"))
        return dict(headline=head, dek=pk("The leaders at every position in the latest fan vote.",
                                          "Where the races stand for the starting spots."),
                    body="\n\n".join(paras))

    def k_allstar_starters(self):
        f, pk = self.f, self.pick
        paras = [pk(f"The fans have spoken. Here are the elected starters for the {f['season']} All-Star Game.",
                    f"Voting is closed and the {f['season']} All-Star starters are set.")]
        mine = f.get("my_leaders") or []
        if mine:
            paras.append(pk(f"The {nick(f['my_team'])} will have ", f"{nick(f['my_team'])} fans get to see ")
                         + join(f"{x['player']} ({x['pos']})" for x in mine) + pk(" in the starting lineup.", " start the game."))
        for lg in f["leagues"]:
            hitters = [x for x in lg["leaders"] if x["pos"] not in ("SP", "RP")]
            pitch = [x for x in lg["leaders"] if x["pos"] in ("SP", "RP")]
            rows = "\n".join(f"- {x['pos']}: {x['player']}, {nick(x['team'])} ({x['votes']} votes)" for x in hitters)
            txt = f"**{lg['league']}**\n\n{rows}"
            if pitch:
                txt += "\n\n" + pk("Top vote-getters on the mound: ", "Fans' picks among the pitchers: ") + join(
                    f"{x['player']} ({x['pos']}, {nick(x['team'])})" for x in pitch) + "."
            paras.append(txt)
        tops = [lg["top"] for lg in f["leagues"]]
        lead = max(tops, key=lambda t: int(t["votes"].replace(",", "")))
        paras.append(pk(f"The leading vote-getter overall: {lead['player']}, with {lead['votes']}.",
                        f"Nobody drew more votes than {lead['player']} ({lead['votes']})."))
        head = (f"{join(surname(x['player']) for x in mine[:3])} voted All-Star starter{'s' if len(mine) > 1 else ''}" if mine
                else pk(f"{f['season']} All-Star starters revealed", "The fans pick their All-Star starters"))
        return dict(headline=head, dek="The final fan vote, position by position.", body="\n\n".join(paras))

    def _asg_side(self, s, prospects):
        rows = "\n".join(f"- {x['pos']} {x['player']}, {nick(x['team']) if x.get('team') else x['club']}"
                         + (" (elected starter)" if x.get("starter") else "") + f": {x['line']}" for x in s["players"])
        return f"**{s['side']}**\n\n{rows}"

    def k_allstar_rosters(self):
        f, pk = self.f, self.pick
        ours = f.get("ours") or []
        most = f.get("most") or []
        paras = [pk(f"The rosters for the {f['season']} All-Star Game are out: {f['n']} players in all.",
                    f"{f['n']} players have been named to the {f['season']} All-Star Game.")]
        if ours:
            paras.append(pk(f"The {nick(f['my_team'])} send {len(ours)}: ", f"{nick(f['my_team'])} selections ({len(ours)}): ")
                         + join(f"{x['player']} ({x['pos']}" + (", elected by the fans" if x.get("starter") else "") + ")"
                                for x in ours) + ".")
        else:
            paras.append(f"No {nick(f['my_team'])} made the team this time.")
        if most and most[0][1] >= 3:
            paras.append(pk(f"The {nick(most[0][0])} lead all clubs with {most[0][1]} All-Stars.",
                            f"Most represented: the {nick(most[0][0])}, with {most[0][1]}."))
        paras += [self._asg_side(s, False) for s in f["sides"]]
        head = (f"{nick(f['my_team'])} send {len(ours)} to the All-Star Game" if len(ours) > 1 else
                f"{ours[0]['player']} named an All-Star" if ours else pk(f"{f['season']} All-Star rosters announced",
                                                                        "Meet the All-Stars"))
        return dict(headline=head, dek="Every player selected, with his numbers.", body="\n\n".join(paras))

    def k_futures_rosters(self):
        f, pk = self.f, self.pick
        ours = f.get("ours") or []
        paras = [pk("The rosters are set for the Prospects Game, the showcase for the best players still in the minors.",
                    f"{f['n']} of the game's top prospects have been picked for the All-Star Prospects Game.")]
        if ours:
            paras.append(pk(f"The {nick(f['my_team'])} system is represented by ", f"From the {nick(f['my_team'])} farm: ")
                         + join(f"{x['player']} ({x['pos']}" + (f", {x['level']}" if x.get("level") else "") + ")" for x in ours) + ".")
        paras += [self._asg_side(s, True) for s in f["sides"]]
        head = (f"{join(surname(x['player']) for x in ours)} picked for the Prospects Game" if 0 < len(ours) <= 3 else
                f"{len(ours)} {nick(f['my_team'])} prospects picked for the Prospects Game" if ours
                else "Prospects Game rosters announced")
        return dict(headline=head, dek="The best of the minor leagues, one game.", body="\n\n".join(paras))

    def k_allstar_team(self):
        f, pk = self.f, self.pick
        ps = f["players"]
        names = join(x["player"] for x in ps)
        st = f.get("starters") or []
        paras = [pk(f"{names} {'is' if len(ps) == 1 else 'are'} headed to the All-Star Game.",
                    f"The {nick(f['team'])} will be represented at the {f['season']} All-Star Game by {names}.")]
        if st:
            paras.append(pk(f"{join(st)} {'was' if len(st) == 1 else 'were'} voted in as a starter by the fans.",
                            f"The fans made {join(st)} {'a starter' if len(st) == 1 else 'starters'}."))
        for x in ps:
            paras.append(f"**{x['player']}** ({x['pos']}): {x['line']}.")
        head = (f"{ps[0]['player']} is the {nick(f['team'])}' All-Star" if len(ps) == 1
                else f"{join(surname(x['player']) for x in ps)} named All-Stars" if len(ps) <= 3
                else f"{len(ps)} {nick(f['team'])} named All-Stars")
        return dict(headline=head, dek=pk("How they got there, by the numbers.", "The selections, and the seasons behind them."),
                    body="\n\n".join(paras))


for _k, _v in vars(AllStarProse).items():
    if _k.startswith(("k_", "_asg_")):
        setattr(Prose, _k, _v)
