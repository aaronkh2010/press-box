"""The (fictional) newsroom: one beat writer per team plus a national staff.

Names are generated deterministically from the league + team, so the same save always
has the same writers. Override any of them in press.json under "staff".
"""
from __future__ import annotations

import hashlib
import random

FIRST = ("Abby Adrian Amara Ben Bianca Cal Carmen Cole Dana Dev Eliza Ethan Faye Gil Grace Hal Hana Ian Iris Jalen "
         "Jo Jonah Kara Kurt Lena Leo Mara Miles Nadia Noel Owen Paige Priya Quentin Reese Rosa Sasha Seth Talia "
         "Toby Uma Vance Vera Wade Willa Xander Yara Zeke").split()
LAST = ("Albright Bancroft Calloway Danforth Eckert Fairley Gaines Halvorsen Ingram Jessup Kessler Langford Merritt "
        "Nyberg Oakes Pell Quarles Redding Sauer Tolliver Upshaw Vickers Wendt Yoder Zeller Ashby Brandt Corrigan "
        "Delacroix Esposito Fenwick Gallardo Hollis Imbrie Juarez Kowal Lund McCaffrey Novak Ortega Pryor Rinaldi "
        "Stroud Thayer Varga Whitfield").split()

STYLES = [
    "measured and stat-literate; leads with the key number, explains why it matters",
    "old-school storyteller; scene-setting openings, an eye for the dugout and the crowd",
    "wry and conversational; a dry joke now and then but never at a player's expense",
    "brisk wire-service style; short paragraphs, facts first, no fluff",
    "big-picture thinker; ties tonight's game to the season-long arc",
    "fan-friendly and energetic; captures the emotion of the swings in the game",
]

NATIONAL = {
    "insider": ("Insider", "trade and free-agent insider; plugged-in, careful to flag speculation, never overstates certainty"),
    "columnist": ("National Columnist", "opinionated national columnist; strong takes backed by numbers"),
    "analyst": ("Senior Data Analyst", "analytics writer; explains advanced numbers in plain language"),
    "prospects": ("Prospects Writer", "prospect evaluator; focuses on tools, age-relative-to-level and ETA"),
    "fa": ("Free Agency Reporter", "free-agency reporter; thinks in terms of market, years and dollars"),
}


def _rng(*parts) -> random.Random:
    seed = int(hashlib.sha1("|".join(map(str, parts)).encode()).hexdigest()[:12], 16)
    return random.Random(seed)


def _name(rng, used):
    for _ in range(100):
        n = f"{rng.choice(FIRST)} {rng.choice(LAST)}"
        if n not in used:
            used.add(n)
            return n
    return n


class Staff:
    def __init__(self, league, overrides: dict | None = None):
        overrides = overrides or {}
        used: set = set()
        self.national = {}
        for key, (title, style) in NATIONAL.items():
            o = overrides.get(key, {})
            self.national[key] = dict(key=key, name=o.get("name") or _name(_rng(league.name, key), used),
                                      title=o.get("title", title), style=o.get("style", style))
        self.beat = {}
        for tid, t in league.teams.iterrows():
            rng = _rng(league.name, "beat", t.full)
            o = overrides.get(t.abbr, {})
            self.beat[tid] = dict(key=f"beat-{t.slug}", name=o.get("name") or _name(rng, used),
                                  title=f"{t.nickname} Beat Reporter", style=o.get("style") or rng.choice(STYLES),
                                  team_id=int(tid))

    def all(self):
        return list(self.national.values()) + list(self.beat.values())
