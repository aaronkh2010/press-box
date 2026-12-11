"""Writers for the weekly hitter and pitcher power rankings."""
from __future__ import annotations

from .prose import Prose, join, nick, ordinal, surname


class PlayerRankProse:
    def _pr_blurb(self, e, hitter):
        pk = self.pick
        Ln = surname(e["player"])
        bits = []
        if e.get("new"):
            bits.append(pk(f"New to the list this week.", f"{Ln} cracks the top 15.", "A newcomer.", f"Welcome aboard, {Ln}."))
        elif e.get("move"):
            m = e["move"]
            if m >= 4:
                bits.append(pk(f"Up {m} spots from No. {e['was']}.", f"A big jump: {e['was']} to {e['rank']}.", f"Climbs {m} places."))
            elif m > 0:
                bits.append(pk(f"Up from No. {e['was']}.", f"Moves up {m}.", f"Nudges up from {e['was']}."))
            elif m <= -4:
                bits.append(pk(f"Down {-m} from No. {e['was']}.", f"Slides from {e['was']} to {e['rank']}.", f"Drops {-m} spots."))
            elif m < 0:
                bits.append(pk(f"Down from No. {e['was']}.", f"Slips {-m}.", f"Was No. {e['was']}."))
        elif e.get("was"):
            bits.append(pk("Holds his spot.", f"Stays at No. {e['rank']}.", "No change."))
        wz = e.get("week_z", 0)
        if not e.get("played"):
            bits.append(pk("Didn't play enough this week to move the needle; the season numbers keep him here.",
                           "Quiet week (little or no playing time), but the body of work carries him.",
                           f"{Ln} barely played this week. The season line does the talking."))
        elif wz >= 1.2:
            bits.append(pk(f"Scorching week: {e['week_line']}.", f"The last seven days: {e['week_line']}. Hard to do better.",
                           f"{Ln} owned the week: {e['week_line']}.", f"On fire: {e['week_line']} over the last week."))
        elif wz >= 0.4:
            bits.append(pk(f"Good week: {e['week_line']}.", f"Kept rolling: {e['week_line']}.", f"Last 7 days: {e['week_line']}."))
        elif wz <= -0.8:
            bits.append(pk(f"Rough week, {e['week_line']}, but the season keeps him on the list.",
                           f"A week to forget: {e['week_line']}.", f"Cooled off: {e['week_line']} in the last seven days."))
        else:
            bits.append(pk(f"Last 7 days: {e['week_line']}.", f"This week: {e['week_line']}.", f"A steady week: {e['week_line']}."))
        bits.append(pk(f"Season: {e['season_line']}.", f"On the year: {e['season_line']}.", f"For the season, {e['season_line']}."))
        if e.get("war_rank") and e["war_rank"] <= 5:
            bits.append(pk(f"His WAR ranks {ordinal(e['war_rank'])} in baseball.", f"{ordinal(e['war_rank']).capitalize()} in MLB in WAR.",
                           f"Only {e['war_rank'] - 1} {'player has' if e['war_rank'] == 2 else 'players have'} more WAR." if e["war_rank"] > 1 else "Nobody has more WAR."))
        luck = e.get("luck")
        x = e.get("x") or {}
        if luck == "lucky":
            bits.append(pk(f"One caution: the expected stats are less impressed ({'xwOBA ' + str(x.get('xwoba')) if hitter else 'xERA ' + str(x.get('xera'))}).",
                           "Some regression may be coming, per the expected stats.", "The xStats say he's been a bit fortunate."))
        elif luck == "unlucky":
            bits.append(pk("If anything, he's been unlucky; the expected stats are even better.",
                           f"Scary thought: the xStats say he's underperformed ({'xwOBA ' + str(x.get('xwoba')) if hitter else 'xERA ' + str(x.get('xera'))}).",
                           "There may be more in the tank, per the expected stats."))
        return " ".join(bits)

    def _pr_article(self, hitter):
        f = self.f
        pk = self.pick
        ents = f["entries"]
        t = ents[0]
        what = "hitters" if hitter else "pitchers"
        intro = pk(f"Who are the best {what} in baseball right now? Our weekly top 15 blends the full season (60%) with the last seven days (40%).",
                   f"This week's {what[:-1]} power rankings, as of {f['date']}: season-long production weighed with how they've played over the past week.",
                   f"The top 15 {what} in the game this week. The formula: 60% season, 40% last seven days.")
        lead = pk(f"**No. 1:** {t['player']} ({nick(t['team'])}). {t['season_line']}.",
                  f"{t['player']} of the {nick(t['team'])} sits on top" + (" again." if t.get("move") == 0 and t.get("was") == 1 else "."),
                  f"Top spot: {t['player']}, {nick(t['team'])}.")
        paras = [intro, lead]
        if f.get("has_prev"):
            risers = sorted([e for e in ents if (e.get("move") or 0) >= 3], key=lambda e: -e["move"])
            new = [e for e in ents if e.get("new")]
            bits = []
            if risers:
                bits.append(pk(f"Biggest climber: {risers[0]['player']}, up {risers[0]['move']} to No. {risers[0]['rank']}.",
                               f"{risers[0]['player']} made the biggest jump ({risers[0]['was']} to {risers[0]['rank']})."))
            if new:
                bits.append(pk("New this week: ", "Joining the list: ", "Fresh faces: ") + join(e["player"] for e in new) + ".")
            if f.get("dropped"):
                bits.append(pk("Falling out: ", "Dropping off: ", "Out this week: ") + join(f["dropped"]) + ".")
            if bits:
                paras.append(" ".join(bits))
        teams = {}
        for e in ents:
            teams[e["team"]] = teams.get(e["team"], 0) + 1
        top_team, n = max(teams.items(), key=lambda kv: kv[1])
        if n >= 3:
            paras.append(pk(f"The {nick(top_team)} have {n} on the list, the most of any club.", f"Most represented: the {nick(top_team)}, with {n}."))
        head = (pk(f"Hitter power rankings: {t['player']} leads the way", "Top 15 hitters in baseball this week", f"Hitter rankings, week of {f['date']}",
                   f"The 15 best hitters right now ({f['date']})")
                if hitter else
                pk(f"Pitcher power rankings: {t['player']} on top", "Top 15 pitchers in baseball this week", f"Pitcher rankings, week of {f['date']}",
                   f"The 15 best arms right now ({f['date']})"))
        return dict(headline=head, dek=pk("Season production plus the last seven days.", "Who's best right now, updated weekly."),
                    body="\n\n".join(paras),
                    entries=[dict(e, blurb=self._pr_blurb(e, hitter), current_team=e["team"]) for e in ents])

    def k_hitter_rankings(self):
        return self._pr_article(True)

    def k_pitcher_rankings(self):
        return self._pr_article(False)


for _k, _v in vars(PlayerRankProse).items():
    if _k.startswith(("k_", "_pr_")):
        setattr(Prose, _k, _v)
