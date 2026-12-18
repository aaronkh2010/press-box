"""Turn Stories into Articles, with Claude (or plain templates when there's no API key)."""
from __future__ import annotations

import json

from .prose import Prose
from . import prose_analysis  # noqa: F401  (adds analysis to the templates)
from . import prose_season  # noqa: F401  (draft and preseason writers)
from . import prose_prospects  # noqa: F401  (prospect rankings, mock drafts)
from . import prose_playerpr  # noqa: F401  (weekly hitter and pitcher rankings)
from . import prose_allstar  # noqa: F401  (All-Star ballots, starters and rosters)
from . import prose_variety  # noqa: F401  (varied recaps, box-score feats, fresh ledes)
from . import prose_postseason  # noqa: F401  (series previews and results, playoff recaps; load last)
import re
import threading

# Periodic pieces (weekly rankings, monthly features, once-a-season history, prospect editions): written once, then
# kept as they were, date and all, until the next edition gets a new id. Without this every rebuild re-dated them
# to today and they looked like fresh news all week.
FROZEN = {"power_rankings", "hitter_rankings", "pitcher_rankings", "hot_cold", "trade_board", "rumor", "race", "leaders",
          "xstats", "projection_check", "payroll", "awards", "fa_board", "notebook", "spotlight", "top_prospects",
          "farm_rankings", "team_prospects", "prospects", "prospect_risers", "draft_board", "mock_draft", "hof_case",
          "hof_watch", "award_history", "franchise", "champions", "milestone", "outlook", "season_preview", "predictions",
          "preseason_rankings", "draft_steals"}
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict
from pathlib import Path
from typing import Dict, List

from .stories import Story

LIST_KINDS = {"hitter_rankings", "pitcher_rankings", "top_prospects", "farm_rankings", "team_prospects", "draft_board", "mock_draft", "draft", "draft_grades", "draft_steals", "preseason_rankings", "projection_check", "power_rankings", "trade_board", "fa_board", "prospects", "payroll", "hof_watch", "champions"}

LENGTH = {
    "recap": "350-500 words",
    "notebook": "500-700 words, organized as 3-5 short notebook items each with a bold lead-in",
    "rumor": "200-320 words",
    "trade": "400-550 words: what happened, why each side did it, and a quick verdict",
    "awards": "550-750 words with a subheading per league",
    "race": "350-500 words",
    "hot_cold": "400-550 words",
    "milestone": "150-250 words",
    "signing": "300-450 words: the deal, how the player got here, what it means for the team, and whether the price is right",
    "award": "400-550 words: the winner's case, the runners-up, and what the season meant",
    "roundup": "350-550 words; a lively around-the-league notes column covering the most important items, with a bold lead-in for each",
    "power_rankings": "intro of 80-120 words; each blurb 35-60 words",
    "trade_board": "intro of 80-120 words; each blurb 40-70 words",
    "fa_board": "intro of 80-120 words; each blurb 40-70 words",
    "prospects": "intro of 80-120 words; each blurb 35-60 words",
}

SYSTEM = """You are a staff writer for a baseball news website covering a simulated league played in Out of the Park Baseball. \
The site should read like a polished major-league news site: confident, specific, lively, and accurate.

Rules:
- The facts you are given are the complete truth of this league. Use them exactly; never invent statistics, scores, \
injuries, transactions, contract figures or events that are not in the facts.
- Write as the byline writer described, in their voice.
- {quotes}
- `ootp_wire_story`, when present, is the game's official wire report; you may draw on its events and any quotes in it, \
but write your own story.
- Trade rumors and free-agent projections are speculation: attribute them to "league sources", "rival executives" or \
the writer's own read of the market, and make clear nothing is done. Never present a rumor as a completed deal.
- Refer to a player by full name on first mention, last name after that. Use team nicknames freely after first mention.
- Vary your openings; don't start with the date or with "In a". No clichés like "when the dust settled".
- The body is Markdown: paragraphs, optional **bold** lead-ins, optional ### subheadings. Do not repeat the headline \
in the body and don't add a byline or sign-off.
- Headline: punchy, specific, under 90 characters. Dek: one sentence that adds information beyond the headline."""

QUOTES_OFF = ("Do not write direct quotes from players, managers or executives. Describe their situation instead; "
              "anonymous sourcing is fine for rumors.")
QUOTES_ON = ("You may include brief, plausible quotes from players and managers, clearly in character; keep them "
             "consistent with the facts.")

ARTICLE_SCHEMA = {
    "type": "object",
    "properties": {"headline": {"type": "string"}, "dek": {"type": "string"}, "body": {"type": "string"}},
    "required": ["headline", "dek", "body"],
    "additionalProperties": False,
}
LIST_SCHEMA = {
    "type": "object",
    "properties": {
        "headline": {"type": "string"}, "dek": {"type": "string"}, "intro": {"type": "string"},
        "blurbs": {"type": "array", "items": {
            "type": "object",
            "properties": {"key": {"type": "string"}, "blurb": {"type": "string"}},
            "required": ["key", "blurb"], "additionalProperties": False}},
    },
    "required": ["headline", "dek", "intro", "blurbs"],
    "additionalProperties": False,
}

PRICES = {  # $ per million tokens (input, output)
    "claude-opus-5-5": (4.0, 20.0), "claude-sonnet-5-5": (2.0, 10.0), "claude-haiku-5-5": (0.10, 0.50),
    "claude-fable-5-2": (8.0, 40.0),
}


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:70]


class Writer:
    def __init__(self, cache_path: Path, league_name: str, config: dict, use_ai: bool):
        self.cache_path = cache_path
        self.cache: Dict[str, dict] = json.loads(cache_path.read_text()) if cache_path.exists() else {}
        self.league_name = league_name
        self.cfg = config
        self.model = config.get("model", "claude-opus-5-5")
        self.effort = config.get("effort", "low")
        self.system = SYSTEM.format(quotes=QUOTES_ON if config.get("allow_quotes") else QUOTES_OFF)
        self.client = None
        self.lock = threading.Lock()
        self.usage = {"input": 0, "output": 0, "calls": 0}
        if use_ai:
            import anthropic
            self.anthropic = anthropic
            self.client = anthropic.Anthropic()

    # ------------------------------------------------------------------ public
    def write_all(self, stories: List[Story], max_new: int, rewrite=False, log=print) -> List[dict]:
        """Write every story. Claude (if on) takes the newest, highest-priority ones up to max_new; the rest use
        templates. Everything is kept in the archive, so articles about events that have dropped out of the
        current window stay on the site."""
        from datetime import date as _date
        stories = sorted(stories, key=lambda s: -s.priority)
        max_age = int(self.cfg.get("ai_max_age_days", 10))
        newest = max((s.date for s in stories), default="")
        todo, articles, n_template = [], {}, 0
        for s in stories:
            cached = self.cache.get(s.id)
            recent = bool(newest) and (_date.fromisoformat(newest[:10]) - _date.fromisoformat(s.date[:10])).days <= max_age
            if cached and s.facts.get("_edition") and (cached.get("date") != s.date or cached.get("v") != 2):
                cached = None  # an edition from before weekly dating: write it again for its own Monday
            if cached and s.facts.get("final") and not cached.get("ai"):
                cached = None  # the draft-eve mock follows the latest draft-screen export until the draft starts
            if cached and (cached.get("ai") or s.kind in FROZEN) and not rewrite:
                articles[s.id] = cached
            elif self.client and recent and len(todo) < max_new:
                todo.append(s)
            else:
                articles[s.id] = self.template(s)
                n_template += 1
        if todo:
            log(f"  Writing {len(todo)} new articles with {self.model} ...")
            with ThreadPoolExecutor(max_workers=int(self.cfg.get("concurrency", 4))) as ex:
                futs = {ex.submit(self.ai_article, s): s for s in todo}
                for f in as_completed(futs):
                    s = futs[f]
                    try:
                        a = f.result()
                        log(f"    ✓ {a['headline']}")
                    except Exception as e:
                        log(f"    ✗ {s.id}: {type(e).__name__}: {e} (using a template instead)")
                        a = self.template(s)
                    articles[s.id] = a
                    with self.lock:
                        self.cache[s.id] = a
                        self.save()
        for s in stories:
            if s.facts.get("_edition") and s.id in articles:
                articles[s.id]["v"] = 2
        # archive: keep articles whose story is no longer current (older events, last week's rankings ...)
        wk = re.compile(r"-\d{4}-W\d{2}$")
        for k, a in self.cache.items():
            if k not in articles and wk.search(k) and a.get("v") != 2:
                continue  # a weekly piece from before weekly dating (dated whenever a build happened): retired
            articles.setdefault(k, a)
        self.cache = dict(articles)
        self.save()
        return list(articles.values())

    def cost(self) -> float:
        pin, pout = PRICES.get(self.model, (4.0, 20.0))
        return self.usage["input"] / 1e6 * pin + self.usage["output"] / 1e6 * pout

    def save(self):
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        slim = {k: {x: y for x, y in v.items() if x != "facts" or v.get("ai") or v.get("entries")} for k, v in self.cache.items()}
        self.cache_path.write_text(json.dumps(slim, default=str))

    # ------------------------------------------------------------------ Claude
    def ai_article(self, s: Story) -> dict:
        is_list = s.kind in LIST_KINDS
        payload = {
            "league": self.league_name,
            "story_type": s.kind,
            "length": LENGTH.get(s.kind, "400-550 words"),
            "byline": {"name": s.author["name"], "title": s.author["title"], "voice": s.author["style"]},
            "facts": s.facts,
        }
        instructions = ("Write this article. Return JSON with headline, dek and body."
                        if not is_list else
                        "Write this ranked list feature. Return JSON with headline, dek, intro, and one blurb per entry "
                        "(use each entry's `key` value exactly, in the same order). Don't restate the rank number "
                        "or the stat line in the blurb; the page shows those.")
        msg = self.client.beta.messages.create(
            model=self.model,
            max_tokens=16000,
            system=self.system,
            messages=[{"role": "user", "content": f"{instructions}\n\n```json\n{json.dumps(payload, default=str, indent=1)}\n```"}],
            output_config={"effort": self.effort,
                           "format": {"type": "json_schema", "schema": LIST_SCHEMA if is_list else ARTICLE_SCHEMA}},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
        with self.lock:
            self.usage["input"] += msg.usage.input_tokens
            self.usage["output"] += msg.usage.output_tokens
            self.usage["calls"] += 1
        if msg.stop_reason == "refusal":
            raise RuntimeError("model declined this story")
        if msg.stop_reason == "max_tokens":
            raise RuntimeError("ran out of tokens")
        text = next(b.text for b in msg.content if b.type == "text")
        data = json.loads(text)
        if is_list:
            data["body"] = data.pop("intro")
            blurbs = {b["key"]: b["blurb"] for b in data.pop("blurbs")}
            entries = [dict(e, blurb=blurbs.get(str(e.get("key")), "")) for e in s.facts["entries"]]
        else:
            entries = None
        return self._wrap(s, data, entries, ai=True)

    def _wrap(self, s: Story, data: dict, entries, ai: bool) -> dict:
        return dict(
            id=s.id, kind=s.kind, section=s.section, date=s.date, priority=s.priority,
            headline=data["headline"].strip(), dek=data.get("dek", "").strip(), body=data.get("body", "").strip(),
            entries=entries, author=s.author, teams=s.teams, players=s.players, game_id=s.game_id,
            slug=f"{s.date}-{_slug(data['headline'])}", ai=ai, facts=s.facts,
        )

    # ------------------------------------------------------------------ templates (no API key / over budget)
    def template(self, s: Story) -> dict:
        try:
            out = Prose(s).write()
        except Exception as e:  # never let one odd story break the build
            print(f"  (template fallback for {s.id}: {type(e).__name__}: {e})")
            out = None
        if out:
            return self._wrap(s, out, out.get("entries"), False)
        return self._basic_template(s)

    def _basic_template(self, s: Story) -> dict:
        f = s.facts
        k = s.kind
        if k == "recap":
            w, l = (f["home"], f["away"]) if f["home"]["runs"] > f["away"]["runs"] else (f["away"], f["home"])
            head = f"{w['team'].split()[-1]} {'edge' if w['runs'] - l['runs'] <= 2 else 'beat'} {l['team'].split()[-1]}, {w['runs']}-{l['runs']}"
            paras = [f"The {w['team']} beat the {l['team']} {w['runs']}-{l['runs']}"
                     + (f" in {f['innings']} innings" if f["innings"] > 9 else "") + f" on {f['date']}."]
            if f["star_performers"]:
                paras.append(" ".join(f"{x['name']} went {x['line']} for the {x['team'].split()[-1]}." for x in f["star_performers"][:3]))
            for p in f["pitchers"]:
                if p["decision"]:
                    paras.append(f"{p['name']} ({p['decision']}) threw {p['line']}.")
            if f.get("notable"):
                paras.append("Notable: " + "; ".join(f["notable"]) + ".")
            st = f.get("winner_standing") or {}
            if st:
                paras.append(f"The {w['team'].split()[-1]} are {st.get('record')} on the season.")
            return self._wrap(s, dict(headline=head, dek=f"{w['team']} {w['runs']}, {l['team']} {l['runs']}", body="\n\n".join(paras)), None, False)
        if k in LIST_KINDS:
            titles = {"power_rankings": "Power Rankings", "trade_board": "Trade Candidates Big Board",
                      "fa_board": f"Top Pending Free Agents", "prospects": "Top Prospects"}
            return self._wrap(s, dict(headline=titles[k], dek="Updated rankings from around the league.", body=""),
                              [dict(e, blurb="") for e in f["entries"]], False)
        if k == "notebook":
            st = f["standing"]
            body = [f"The {f['team']} are {st.get('record')}, {'leading' if st.get('games_back') == 0 else str(st.get('games_back')) + ' games back in'} the {st.get('division')}."]
            for label, key in (("Last week", "last_week"), ("Hot bats", "hot_hitters"), ("On the mound", "hot_pitchers"),
                               ("Injuries", "injuries"), ("Up next", "upcoming")):
                if f.get(key):
                    body.append(f"**{label}:** " + "; ".join(f[key]) + ".")
            return self._wrap(s, dict(headline=f"{f['team']} notebook", dek=f"Week of {s.date}", body="\n\n".join(body)), None, False)
        if k == "rumor":
            sts = ", ".join(x["team"] for x in f["suitors"])
            return self._wrap(s, dict(headline=f"{f['player']} drawing trade interest",
                                      dek=f"The {f['team']} {f['position']} could be on the move.",
                                      body=f"With {f['contract']['years_left_including_this_one']} year(s) left on his deal, "
                                           f"{f['player']} looks like a logical trade candidate. Possible fits: {sts}."), None, False)
        if k == "trade":
            return self._wrap(s, dict(headline="Trade: " + f["summary"][:80], dek=f["date"], body=f["summary"]), None, False)
        if k == "milestone":
            return self._wrap(s, dict(headline=f"{f['player']} {f['needed']} away from {f['milestone']} career {f['stat']}",
                                      dek=f"The {f['team']} veteran is closing in.", body=f"{f['player']} has {f['career_total']} career {f['stat']}."), None, False)
        if k == "awards":
            parts = []
            for lg, r in f["races"].items():
                parts.append(f"### {lg}\n\n**MVP:** " + ", ".join(x["name"] for x in r["mvp"][:3]) +
                             "\n\n**Cy Young:** " + ", ".join(x["name"] for x in r["cy_young"][:3]))
            return self._wrap(s, dict(headline="Awards watch", dek="Who leads the major award races.", body="\n\n".join(parts)), None, False)
        if k == "race":
            body = "\n".join(f"- {t['team']}: {t['record']}, {t['games_back']} GB" for t in f["teams"])
            return self._wrap(s, dict(headline=f"Tight race in the {f['division']}", dek="The standings, game by game.", body=body), None, False)
        if k == "hot_cold":
            body = "**Hot:** " + "; ".join(f"{x['name']} ({x['line']})" for x in f["hottest_hitters"])
            return self._wrap(s, dict(headline="Who's hot, who's not", dek=f"Over the {f['window']}.", body=body), None, False)
        if k == "signing":
            who = (f.get("player") or {}).get("name") or "Free agent"
            team = (f.get("team") or {}).get("team", "")
            return self._wrap(s, dict(headline=f"{who} {'extends with' if f['kind'] == 'extension' else 'signs with'} {team}: {f['years']} years, {f['total']}",
                                      dek=f"{f['aav']} per season.", body=f["transaction"]), None, False)
        if k == "award":
            return self._wrap(s, dict(headline=f["results"][0]["result"].split(":")[-1].strip()[:90], dek=f["award"],
                                      body="\n".join(f"- {r['result']}" for r in f["results"])), None, False)
        if k == "roundup":
            return self._wrap(s, dict(headline="Around the league", dek=f"News from {f['window']}.",
                                      body="\n".join(f"- {i['item']}" for i in f["items"][:15])), None, False)
        return self._wrap(s, dict(headline=s.kind.title(), dek="", body=json.dumps(f, default=str)[:500]), None, False)
