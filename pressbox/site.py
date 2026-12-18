"""Render the static website."""
from __future__ import annotations

from .compat import fmt

import colorsys
import hashlib
import json
import os
import pickle
import re
import shutil
from collections import Counter, defaultdict
from datetime import date, datetime
from pathlib import Path

import markdown as md
import numpy as np
import pandas as pd
from jinja2 import Environment, FileSystemLoader, select_autoescape
from markupsafe import Markup

from .stats import POS, fmt_era, fmt_ip, fmt_money, fmt_rate

HERE = Path(__file__).parent


def team_color(name: str):
    h = int(hashlib.md5(name.encode()).hexdigest()[:6], 16) / 0xFFFFFF
    r, g, b = colorsys.hls_to_rgb(h, 0.32, 0.55)
    return "#%02x%02x%02x" % (int(r * 255), int(g * 255), int(b * 255))



def _retry(fn, tries=40):
    """Windows won't rename a folder while a file in it is open (the web server reading a page, say): wait and retry."""
    import time as _t
    for i in range(tries):
        try:
            return fn()
        except PermissionError:
            if i == tries - 1:
                raise
            _t.sleep(0.5)


def _between(earliest, when) -> str:
    """'between June 28 and July 3' for a dump move with no exact day."""
    e = pd.to_datetime(earliest, errors="coerce") if isinstance(earliest, str) and earliest else None
    if e is None or pd.isna(e) or pd.isna(when) or e.date() >= when.date():
        return ""
    return f"between {fmt(e, '%B %-d')} and {fmt(when, '%B %-d')}"


def _split_items(text):
    """'A (x, y), B (z) and C' -> ['A (x, y)', 'B (z)', 'C'], splitting only outside parentheses."""
    items, depth, cur, i = [], 0, "", 0
    while i < len(text):
        ch = text[i]
        depth += ch == "("
        depth -= ch == ")"
        if depth == 0 and text.startswith(", ", i):
            items.append(cur); cur = ""; i += 2; continue
        if depth == 0 and text.startswith(" and ", i):
            items.append(cur); cur = ""; i += 5; continue
        cur += ch
        i += 1
    items.append(cur)
    return [x.strip() for x in items if x.strip()]


def _strip_names(body, names):
    """Take players out of a list article's intro: from '**Label:** A, B and C.' lists, and any other sentence."""
    out = []
    for para in body.split("\n\n"):
        hit = [n for n in names if n in para]
        if not hit:
            out.append(para)
            continue
        m = re.match(r"(\*\*[^*]+:\*\*\s*)(.*?)(\.?)$", para, re.S)
        if m and ":" in m.group(2) and any(m.group(2).startswith(n) for n in hit):
            continue  # a one-player paragraph ('**The headliner:** X (P, 25), FV 60: ...')
        if m:
            items = [x for x in _split_items(m.group(2)) if not any(x.startswith(n) for n in hit)]
            if items and not any(n in " ".join(items) for n in hit):
                out.append(m.group(1) + (items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]) + m.group(3))
            continue
        sents = re.split(r"(?<=[.!?])\s+", para)
        sents = [x for x in sents if not any(n in x for n in hit)]
        if sents:
            out.append(" ".join(sents))
    return "\n\n".join(out)

class SiteBuilder:
    def __init__(self, league, staff, articles, finder, out_dir: Path, config: dict, save=None):
        self.L = league
        self.staff = staff
        self.finder = finder
        self.out = out_dir
        self.cfg = config
        self.save = save
        self.articles = sorted(articles, key=lambda a: (a["date"], a.get("priority", 0)), reverse=True)
        self._drop_graduates()
        self.env = Environment(loader=FileSystemLoader(HERE / "templates"), autoescape=select_autoescape(["html"]))
        self.env.filters.update(rate=fmt_rate, era=fmt_era, money=fmt_money, ip=fmt_ip,
                                num=lambda x, d=0: "-" if x is None or (isinstance(x, float) and np.isnan(x)) else f"{x:,.{d}f}",
                                date=self._fmt_date, dt=fmt, md=self._md)
        self.site_name = config.get("site_name") or f"{league.abbr} Press Box"
        self.logos = {}
        self.photos = {}

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _fmt_date(s, f="%B %-d, %Y"):
        try:
            return fmt(datetime.fromisoformat(str(s)[:10]), f)
        except ValueError:
            return s

    def _md(self, text, R=""):
        # Python-Markdown needs a blank line before a list that follows a paragraph line
        text = re.sub(r"(?m)^(?!- )(.+)\n(?=- )", r"\1\n\n", text or "")
        html = md.markdown(text, extensions=["extra"])
        return Markup(self._link_players(html, R))

    def _link_players(self, html, R):
        # link the first mention of each rostered player's full name
        # whole names only ("Drew Rom" must not match inside "Drew Romo"), longest first, never inside a link
        if not hasattr(self, "_names_sorted"):
            self._names_sorted = sorted(self._name_index.items(), key=lambda x: -len(x[0]))
        for name, pid in self._names_sorted:
            if name not in html:
                continue
            pat = re.compile(rf"(?<![\w'-]){re.escape(name)}(?![\w'-])(?![^<]*</a>)")
            html = pat.sub(lambda m: f'<a href="{R}players/{pid}.html">{m.group(0)}</a>', html, count=1)
        return html

    def team_info(self, tid):
        t = self.L.team(tid)
        if not t:
            return None
        return dict(t, color=team_color(t["full"]), logo=self.logos.get(int(tid)))

    def render(self, template, path, **ctx):
        depth = path.count("/")
        R = "../" * depth
        ctx.setdefault("title", self.site_name)
        html = self.env.get_template(template).render(
            R=R, site=self.site_name, league=self.L, today=self.L.today, nav_teams=self.nav_teams,
            ticker=self.ticker, T=self.team_info, team_url=lambda tid: f"{R}teams/{(self.L.team(tid) or {}).get('slug', '')}.html",
            human=self.L.human_team_id, save_slug=self.save_slug, has_postseason=getattr(self, "has_postseason", False), **ctx)
        dest = self.out / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(html, encoding="utf-8")

    # ------------------------------------------------------------------ page loop
    def _parallel(self, items, fn, workers=None):
        """Call fn(item) for every item. (Forked workers were tried and removed: on macOS, SQLite crashes in a
        forked child, and every crash pops up a "Python quit unexpectedly" dialog.)"""
        for it in items:
            fn(it)

    # ------------------------------------------------------------------ build
    PROSPECT_LISTS = ("top_prospects", "team_prospects", "prospects", "prospect_risers")

    def _drop_graduates(self):
        """Prospect lists never show players who had already used up rookie status when the list came out."""
        for a in self.articles:
            if a.get("kind") not in self.PROSPECT_LISTS or not a.get("entries"):
                continue
            try:
                grad = self.L.graduated(before_year=int(str(a["date"])[:4]))
            except Exception:
                continue
            keep = [e for e in a["entries"] if int(e.get("pid") or e.get("player_id") or 0) not in grad]
            if len(keep) != len(a["entries"]):
                gone = [e.get("player") or e.get("name") for e in a["entries"] if e not in keep]
                for i, e in enumerate(keep):
                    if "rank" in e:
                        e["rank"] = i + 1
                a["entries"] = keep
                a["body"] = _strip_names(a.get("body") or "", [g for g in gone if g])

    def build(self, log=print):
        L = self.L
        final = self.out
        self.final_dir = final
        self._pending_sigs = None
        self.save_slug = final.name
        self.out = final.with_name(final.name + ".building")  # build aside, then swap, so the live site never goes blank
        if self.out.exists():
            shutil.rmtree(self.out, ignore_errors=True)
        (self.out / "static").mkdir(parents=True)
        for f in ("style.css", "pressbox.js"):
            shutil.copy(HERE / "static" / f, self.out / "static" / f)
        self._copy_images()
        rostered = L.players[L.players.team_id.isin(list(L.team_ids) + list(L.affiliates.index))]
        self._name_index = {n: int(p) for p, n in zip(rostered.player_id, rostered.name)
                            if isinstance(n, str) and len(n) > 4}
        # unsigned players (free agents, draft prospects) link too, unless a rostered player has the same name;
        # a name two unsigned players share stays unlinked
        loose = L.players[(L.players.team_id == 0) & (L.players.retired == 0)]
        seen = Counter(n for n in loose.name if isinstance(n, str))
        for p, n in zip(loose.player_id, loose.name):
            if isinstance(n, str) and len(n) > 4 and seen[n] == 1 and n not in self._name_index:
                self._name_index[n] = int(p)
        # longer names first so "Luis Garcia Jr." wins over "Luis Garcia"
        self._name_index = dict(sorted(self._name_index.items(), key=lambda kv: -len(kv[0])))

        self.standings = L.standings()
        self.games = L.scored_games()
        season_games = self.games[self.games.when.dt.year == L.season] if len(self.games) else self.games
        self.nav_teams = self._grouped_teams()
        last_day = season_games.when.max() if len(season_games) else None
        self.ticker = self._score_cards(season_games[season_games.when == last_day]) if last_day is not None else []
        self._recap_by_game = {}
        for a in self.articles:
            if a.get("game_id"):
                self._recap_by_game.setdefault(int(a["game_id"]), a)
        self.by_team_articles = defaultdict(list)
        self.by_player_articles = defaultdict(list)
        for a in self.articles:
            for t in a.get("teams") or []:
                self.by_team_articles[t].append(a)
            for p in a.get("players") or []:
                self.by_player_articles[p].append(a)

        self.has_postseason = bool(self.finder.ps_bracket()) if hasattr(self.finder, "ps_bracket") else False
        log("  Rendering pages ...")
        self._prefetch = None
        self._prefetch_boxes(season_games)
        self.page_articles()
        self.page_scores(season_games)
        self.page_standings()
        self.page_postseason()
        self.page_stats()
        self.page_teams()
        self._write_live_js()
        self.page_players()
        self.page_hot_stove()
        self.page_free_agency()
        self.page_prospects()
        self.page_injuries()
        self.page_transactions()
        self.page_staff()
        self.page_home()
        n = sum(1 for _ in self.out.rglob("*.html"))
        old = final.with_name(final.name + ".old")
        if old.exists():
            shutil.rmtree(old, ignore_errors=True)
        if final.exists():
            _retry(lambda: final.rename(old))
        _retry(lambda: self.out.rename(final))
        shutil.rmtree(old, ignore_errors=True)
        if self._pending_sigs:  # only now that the new site is live: what each player page was built from
            f, sigs = self._pending_sigs
            try:
                f.write_text(json.dumps(sigs))
            except OSError:
                pass
        self.out = final
        log(f"  Wrote {n} pages to {final}")

    def _copy_images(self):
        """Use OOTP's own team logos and player photos when the save has them."""
        if not self.save:
            return
        roots = [self.save.path / "news" / "html" / "images", self.save.path / "logos",
                 self.save.ootp_base / "logos", self.save.ootp_base / "pictures"]
        files = {}
        for root in roots:
            if root.is_dir():
                for dirpath, _, fnames in os.walk(root):
                    for f in fnames:
                        if f.lower().endswith((".png", ".jpg")):
                            files.setdefault(f.lower(), Path(dirpath) / f)
        img = self.out / "static" / "img"
        img.mkdir(parents=True, exist_ok=True)
        for tid, t in self.L.all_teams.iterrows():
            fn = str(t.get("logo_file_name") or "").lower()
            if fn and fn in files:
                shutil.copy(files[fn], img / f"team_{tid}{Path(fn).suffix}")
                self.logos[int(tid)] = f"static/img/team_{tid}{Path(fn).suffix}"
        for pid in self.L.players.player_id:
            for cand in (f"player_{pid}.png", f"player_{pid}.jpg"):
                if cand in files:
                    shutil.copy(files[cand], img / cand)
                    self.photos[int(pid)] = f"static/img/{cand}"
                    break

    def _grouped_teams(self):
        dn = self.L.division_names()
        groups = []
        for (sub, div), grp in self.standings.groupby(["sub_league_id", "division_id"]):
            groups.append(dict(name=f"{dn['sub'].get(sub, '')} {dn['div'].get((sub, div), '')}".strip() or "Teams",
                               teams=[self.team_info(t) for t in grp.team_id]))
        return groups

    def _score_cards(self, games):
        cards = []
        for _, g in games.iterrows():
            cards.append(dict(game_id=int(g.game_id), date=g.when.date().isoformat(), innings=int(g.innings),
                              away=self.team_info(g.away_team), home=self.team_info(g.home_team),
                              ar=int(g.away_runs), hr=int(g.home_runs), ah=int(g.away_hits), hh=int(g.home_hits),
                              ae=int(g.away_err), he=int(g.home_err),
                              wp=self.L.pname(g.winning_pitcher) if g.winning_pitcher else "",
                              lp=self.L.pname(g.losing_pitcher) if g.losing_pitcher else "",
                              sv=self.L.pname(g.save_pitcher) if g.save_pitcher else ""))
        return cards

    # ------------------------------------------------------------------ pages
    # the front page is for news: history pieces never go there, and features only when they're about your team
    HISTORY_KINDS = {"hof_case", "hof_watch", "award_history", "franchise", "champions"}
    FEATURE_KINDS = {"payroll", "spotlight", "leaders", "xstats", "projection_check", "team_prospects", "prospects",
                     "prospect_risers", "rumor", "draft_class", "draft_steals", "outlook", "season_preview", "notebook",
                     "hot_cold", "race", "fa_board", "trade_board", "awards", "milestone", "honors", "moves"}

    def _front_page(self, a):
        k = a["kind"]
        if k in self.HISTORY_KINDS:
            return False
        teams = a.get("teams") or []
        mine = self.L.human_team_id in teams and len(teams) <= 2  # about your team, not a league-wide list that mentions it
        if k in ("top_prospects", "farm_rankings", "prospects", "team_prospects") and not re.search(r"-(preseason|draft|deadline|final)$", a["id"]):
            return False  # only the four yearly prospect editions are news
        if k == "recap":
            return bool(a.get("ai")) or mine
        if mine:
            return True
        return k not in self.FEATURE_KINDS and a.get("priority", 0) >= 6

    def page_home(self):
        from .writer import FROZEN
        news, recaps, features, periodic = [], 0, 0, set()
        for a in self.articles:
            if not self._front_page(a):
                continue
            if a["kind"] in FROZEN and not (self.L.human_team_id in (a.get("teams") or []) and len(a.get("teams") or []) <= 2):
                if a["kind"] in periodic:
                    continue  # only the latest power rankings, mock draft, etc.
                periodic.add(a["kind"])
            if a["kind"] == "recap" and not a.get("ai"):
                recaps += 1
                if recaps > 3:
                    continue
            if a["kind"] in self.FEATURE_KINDS:
                features += 1  # your team's notebook and a feature or two, not a wall of them
                if features > 2:
                    continue
            news.append(a)
        lead = news[0] if news else None
        top = sorted([a for a in news[:40]], key=lambda a: (a["date"], a["priority"]), reverse=True)
        lead = max(top[:12], key=lambda a: a["priority"]) if top else None
        rest = [a for a in top if a is not lead]
        b = self.L.season_stats("bat")
        p = self.L.season_stats("pit")
        team_headlines = {str(tid): [dict(h=a["headline"], s=a["slug"], d=a["date"]) for a in arts[:6]]
                          for tid, arts in self.by_team_articles.items() if tid in self.L.team_ids}
        wire = self._wire()
        newest = wire[0]["date"] if wire else None
        big = [r for r in wire if r["grade"] == "big" and (newest - r["date"]).days <= 30][:8] if wire else []
        self.render("home.html", "index.html", lead=lead, headlines=rest[:14], team_headlines=team_headlines, wire=big,
                    rumors=[a for a in self.articles if a["section"] == "Hot Stove"][:5],
                    standings=self._standings_groups(), leaders=self._leaders(b, p, n=5, compact=True))

    def page_articles(self):
        for a in self.articles:  # build every game box once here, so the workers don't each rebuild them
            if a.get("game_id"):
                self._box(a["game_id"])
        self._parallel(self.articles, self._article_page)
        sections = defaultdict(list)
        for a in self.articles:
            sections[a["section"]].append(a)
        order = ["News", "Postseason", "Scores", "Hot Stove", "Transactions", "Teams", "Features", "Free Agency", "Injuries", "Stats", "Prospects"]
        names = sorted(sections, key=lambda x: order.index(x) if x in order else 99)
        self.render("news.html", "news/index.html", sections=dict(sections), section_names=names, articles=self.articles,
                    title=f"News | {self.site_name}")

    def _article_page(self, a):
        related = []
        for t in (a.get("teams") or [])[:2]:
            for x in self.by_team_articles.get(t, []):
                if x is not a and x not in related and x["kind"] != "recap":
                    related.append(x)
                if len(related) >= 5:
                    break
        game = self._box(a["game_id"]) if a.get("game_id") else None
        self.render("article.html", f"news/{a['slug']}.html", a=a, related=related, game=game,
                    title=f"{a['headline']} | {self.site_name}", photos=self.photos)

    def _box(self, game_id):
        memo = getattr(self, "_box_memo", None)
        if memo is not None and game_id in memo:
            return memo[game_id]
        box = self._box_uncached(game_id)
        if memo is not None:
            memo[game_id] = box
        return box

    def _box_uncached(self, game_id):
        L = self.L
        g = self.games[self.games.game_id == game_id]
        if not len(g):
            return None
        g = g.iloc[0]
        pre = getattr(self, "_prefetch", None)
        if pre and (game_id in pre["bat"] or game_id in pre["pit"]):
            ls = pre["ls"].get(game_id, {})
            n = max(len(ls.get("away", [])), len(ls.get("home", [])), 9)
            sides = [dict(side=side, team=self.team_info(tid), bat=[dict(r) for r in pre["bat"].get(game_id, {}).get(tid, [])],
                          pit=[dict(r) for r in pre["pit"].get(game_id, {}).get(tid, [])], line=(ls.get(side, []) + [""] * n)[:n])
                     for side, tid in (("away", g.away_team), ("home", g.home_team))]
            return dict(g=g, card=self._score_cards(self.games[self.games.game_id == game_id])[0], sides=sides,
                        innings=list(range(1, n + 1)), recap=self._recap_by_game.get(game_id))
        else:
            bat = L.box_batting(game_id)
            pit = L.box_pitching(game_id)
            ls = L.linescore(game_id)
        n = max(len(ls.get("away", [])), len(ls.get("home", [])), 9)
        sides = []
        for side, tid in (("away", g.away_team), ("home", g.home_team)):
            sides.append(dict(side=side, team=self.team_info(tid),
                              bat=bat[bat.team_id == tid].to_dict("records") if len(bat) else [],
                              pit=pit[pit.team_id == tid].to_dict("records") if len(pit) else [],
                              line=(ls.get(side, []) + [""] * n)[:n]))
        recap = self._recap_by_game.get(game_id)
        return dict(g=g, card=self._score_cards(self.games[self.games.game_id == game_id])[0], sides=sides,
                    innings=list(range(1, n + 1)), recap=recap)

    def _prefetch_boxes(self, games):
        """Every box score line for the season, loaded once and split into plain rows per (game, team)."""
        if getattr(self, "_prefetch", None) is not None or not len(games):
            return
        L = self.L
        start = games.when.min().date()
        pre = {"ls": L.linescores_all()}
        for kind in ("bat", "pit"):
            lg = L.game_logs(kind, start=start)
            rows = {}
            if len(lg):
                lg["name"] = lg.player_id.map(L.pname)
                if kind == "bat":
                    lg["pos"] = lg.position.map(lambda x: POS.get(int(x), "") if pd.notna(x) else "") if "position" in lg else lg.player_id.map(L.ppos)
                # keep the box score's own order (lineup order / order of appearance)
                lg = lg.sort_values(["game_id", "team_id"], kind="stable")
                for r in lg.to_dict("records"):
                    rows.setdefault(int(r["game_id"]), {}).setdefault(r["team_id"], []).append(r)
            pre[kind] = rows
        self._prefetch = pre
        self._box_memo = {}

    def page_scores(self, games):
        if not len(games):
            self.render("scores.html", "scores/index.html", day=None, cards=[], days=[])
            return
        days = sorted(games.when.dt.date.unique())
        L = self.L
        self._prefetch_boxes(games)
        for i, d in enumerate(days):
            cards = self._score_cards(games[games.when.dt.date == d])
            for c in cards:
                c["recap"] = self._recap_by_game.get(c["game_id"])
            ctx = dict(day=d, cards=cards, prev=days[i - 1] if i else None, next=days[i + 1] if i + 1 < len(days) else None,
                       title=f"Scores {fmt(d, '%B %-d')} | {self.site_name}")
            self.render("scores.html", f"scores/{d.isoformat()}.html", **ctx)
            if i == len(days) - 1:
                self.render("scores.html", "scores/index.html", **ctx)
        def one(gid):
            box = self._box(int(gid))
            if box:
                try:
                    from . import pbp
                    c = box["card"]
                    km = pbp.game_moments(L.db_path, int(gid), c["away"]["full"], c["home"]["full"], (int(c["ar"]), int(c["hr"])))
                    box["scoring"] = km["scoring_plays"] if km else []
                except Exception:
                    box["scoring"] = []
                self.render("game.html", f"games/{int(gid)}.html", box=box,
                            title=f"{box['card']['away']['abbr']} @ {box['card']['home']['abbr']} | {self.site_name}")

        self._parallel([int(g) for g in games.game_id], one)

    def _standings_groups(self):
        groups = []
        dn = self.L.division_names()
        for (sub, div), grp in self.standings.groupby(["sub_league_id", "division_id"]):
            rows = grp.sort_values("pct", ascending=False).to_dict("records")
            for r in rows:
                r["team"] = self.team_info(r["team_id"])
            groups.append(dict(sub=dn["sub"].get(sub, ""), name=dn["div"].get((sub, div), "Division"), rows=rows))
        return groups

    def page_postseason(self):
        """The bracket: every series by round, game by game, with its preview and result stories."""
        br = self.finder.ps_bracket() if hasattr(self.finder, "ps_bracket") else []
        if not br:
            return
        by_id = {a["id"]: a for a in self.articles}
        rounds = defaultdict(list)
        for s in br:
            a, b = s["teams"]
            games = [dict(no=g["no"], game_id=g["game_id"], date=g["when"].strftime("%b %-d"),
                          away=self.team_info(g["away"]), home=self.team_info(g["home"]), ar=g["ar"], hr=g["hr"],
                          winner=g["winner"], recap=self._recap_by_game.get(g["game_id"])) for g in s["games"]]
            rounds[(s["rnd"], s["round"])].append(dict(
                name=s["full_round"], best_of=s["best_of"], done=s["done"], winner=s["winner"], final=s["final"],
                teams=[dict(t=self.team_info(t), wins=s["wins"].get(t, 0), won=s["winner"] == t) for t in (a, b)],
                games=games, preview=by_id.get(f"ps-preview-{s['id']}"), result=by_id.get(f"ps-result-{s['id']}")))
        cols = [dict(name=k[1], series=v) for k, v in sorted(rounds.items())]
        champ = self.finder.ps_champion()
        self.render("postseason.html", "postseason.html", rounds=cols, season=self.L.season,
                    champion=self.team_info(champ) if champ else None, title=f"Postseason | {self.site_name}")

    def page_standings(self):
        self.render("standings.html", "standings.html", groups=self._standings_groups(), title=f"Standings | {self.site_name}")

    def _leaders(self, b, p, n=10, compact=False):
        L = self.L
        tg = (self.standings.w + self.standings.l).mean() if len(self.standings) else 0
        out = []
        if len(b):
            q = b[b.pa >= 3.1 * tg] if tg else b
            cats = [("AVG", "avg", False, q, fmt_rate), ("HR", "hr", False, b, int), ("RBI", "rbi", False, b, int),
                    ("OPS", "ops", False, q, fmt_rate), ("SB", "sb", False, b, int)]
            if "war" in b and b.war.abs().sum():
                cats.append(("WAR", "war", False, b, lambda x: f"{x:.1f}"))
            for label, col, asc, df, f in cats[: 3 if compact else None]:
                top = df.sort_values(col, ascending=asc).head(n)
                out.append(dict(label=label, kind="Batting", rows=[dict(pid=int(r.player_id), name=r["name"], team=self.team_info(r.team_id), val=f(r[col])) for _, r in top.iterrows()]))
        if len(p):
            q = p[p.outs >= 3 * tg] if tg else p
            cats = [("ERA", "era", True, q, fmt_era), ("W", "w", False, p, int), ("SO", "k", False, p, int),
                    ("SV", "s", False, p, int), ("WHIP", "whip", True, q, lambda x: f"{x:.2f}")]
            if "war" in p and p.war.abs().sum():
                cats.append(("WAR", "war", False, p, lambda x: f"{x:.1f}"))
            for label, col, asc, df, f in cats[: 3 if compact else None]:
                top = df.sort_values(col, ascending=asc).head(n)
                out.append(dict(label=label, kind="Pitching", rows=[dict(pid=int(r.player_id), name=r["name"], team=self.team_info(r.team_id), val=f(r[col])) for _, r in top.iterrows()]))
        return out

    def page_stats(self):
        from .xstats import sc_fmt, statcast_for
        b = self.L.season_stats("bat")
        p = self.L.season_stats("pit")
        xb, xp = self.finder.xstats() if hasattr(self.finder, "xstats") else (pd.DataFrame(), pd.DataFrame())
        tg = (self.standings.w + self.standings.l).mean() if len(self.standings) else 0
        xbat, xpit = [], []
        if len(xb):
            q = xb[xb.pa >= max(100, 3.1 * tg)].dropna(subset=["xwoba"]).sort_values("xwoba", ascending=False)
            xbat = [dict(pid=int(r.player_id), name=r["name"], team=self.team_info(r.team_id), pa=int(r.pa),
                         avg=fmt_rate(r.avg), xba=fmt_rate(r.xba), slg=fmt_rate(r.slg), xslg=fmt_rate(r.xslg),
                         woba=fmt_rate(r.woba), xwoba=fmt_rate(r.xwoba), babip=fmt_rate(r.babip), diff=float(r.woba_diff), **sc_fmt(r))
                    for _, r in q.iterrows()]
        if len(xp):
            q = xp[xp.outs >= max(60, 3 * tg)].dropna(subset=["xera"]).sort_values("xera")
            xpit = [dict(pid=int(r.player_id), name=r["name"], team=self.team_info(r.team_id), ip=r.ipd,
                         era=fmt_era(r.era), fip=fmt_era(r.fip), xfip=fmt_era(r.xfip), xera=fmt_era(r.xera),
                         babip=fmt_rate(r.babip), diff=float(r.era_diff), **sc_fmt(r)) for _, r in q.iterrows()]
        xart = next((a for a in self.articles if a["kind"] == "xstats"), None)
        statcast = any(r.get("ev") for r in xbat + xpit)
        frv = []
        sc = statcast_for(self.L, self.L.season)
        if sc and sc.get("frv") is not None and len(sc["frv"]):
            fr = sc["frv"]
            for pid, v in list(fr.sort_values(ascending=False).head(10).items()) + list(fr.sort_values().head(5).items()):
                pl = self.L.player(pid) or {}
                frv.append(dict(pid=int(pid), name=self.L.pname(pid), team=self.team_info(pl.get("team_id")) if pl.get("team_id") in self.L.team_ids else None,
                                pos=pl.get("pos", ""), frv=f"{v:+.1f}", good=v > 0))
        self.render("stats.html", "stats.html", leaders=self._leaders(b, p), xbat=xbat, xpit=xpit, xart=xart, statcast=statcast, frv=frv,
                    title=f"Stats | {self.site_name}")

    def page_teams(self):
        L = self.L
        b = L.season_stats("bat", by_team=True)
        p = L.season_stats("pit", by_team=True)
        c = L.contracts()
        inj = L.injuries()
        prospects = L.prospects()
        st = self.standings.set_index("team_id")
        for tid, t in L.teams.iterrows():
            tb = b[b.team_id == tid].sort_values("pa", ascending=False) if len(b) else b
            tp = p[p.team_id == tid].sort_values("outs", ascending=False) if len(p) else p
            tc = c[(c.org == tid) & (c.is_major == 1)].sort_values("salary", ascending=False) if len(c) else c
            sched = L.scored_games(team_id=tid)
            sched = sched[sched.when.dt.year == L.season].tail(12) if len(sched) else sched
            results = [dict(g=int(g.game_id), date=g.when.date(), home=g.home_team == tid,
                            opp=self.team_info(g.away_team if g.home_team == tid else g.home_team),
                            won=g.winner == tid,
                            score=f"{int(max(g.home_runs, g.away_runs))}-{int(min(g.home_runs, g.away_runs))}")
                       for _, g in sched.iloc[::-1].iterrows()]
            upcoming = [dict(date=g.when.date(), home=g.home_team == tid,
                             opp=self.team_info(g.away_team if g.home_team == tid else g.home_team))
                        for _, g in L.upcoming_games(10, tid).iterrows()]
            self.render("team.html", f"teams/{t.slug}.html", t=self.team_info(tid), rec=st.loc[tid].to_dict() if tid in st.index else {},
                        bat=tb.to_dict("records") if len(tb) else [], pit=tp.to_dict("records") if len(tp) else [],
                        contracts=tc.to_dict("records") if len(tc) else [], payroll=float(tc.salary.sum()) if len(tc) else 0,
                        injuries=inj[inj.org == tid].to_dict("records") if len(inj) else [],
                        prospects=self._team_prospects(tid, prospects),
                        moves=[r for r in self._wire() if r["grade"] != "minor" and (r["org"] == int(tid) or any(o and o["team_id"] == int(tid) for o in r["others"]))][:12],
                        results=results, upcoming=upcoming, writer=self.staff.beat.get(tid),
                        articles=self.by_team_articles.get(tid, [])[:12], n_articles=len(self.by_team_articles.get(tid, [])),
                        title=f"{t.full} | {self.site_name}")
            self.render("team_news.html", f"news/team/{t.slug}.html", t=self.team_info(tid),
                        articles=self.by_team_articles.get(tid, []), title=f"{t.full} news | {self.site_name}")
        self.render("teams.html", "teams/index.html", title=f"Teams | {self.site_name}")

    def _code_version(self):
        from .autoupdate import _code_stamp
        return _code_stamp()

    def _write_live_js(self):
        """Today's date and the scores ticker, for pages that load them instead of carrying them (player pages: so a
        player's page only changes when his own numbers do, and unchanged pages are reused on the next build)."""
        import json as _json
        tick = [dict(g=int(c["game_id"]), a=c["away"]["abbr"], h=c["home"]["abbr"], ar=int(c["ar"]), hr=int(c["hr"]),
                     x=int(c["innings"]) if int(c["innings"]) > 9 else 0) for c in (self.ticker or [])]
        data = dict(today=fmt(self.L.today, "%b %-d, %Y") if self.L.today else "", ticker=tick)
        js = ("(function(){var d=" + _json.dumps(data) + ",R=(window.PB&&PB.root)||'';"
              "var t=document.getElementById('pb-today');if(t)t.textContent=d.today;"
              "var k=document.getElementById('pb-ticker');if(!k||!d.ticker.length)return;"
              "k.innerHTML=d.ticker.map(function(c){return '<a class=\"tick\" href=\"'+R+'games/'+c.g+'.html\">'"
              "+'<span class=\"'+(c.ar>c.hr?'w':'')+'\">'+c.a+' '+c.ar+'</span>'"
              "+'<span class=\"'+(c.hr>c.ar?'w':'')+'\">'+c.h+' '+c.hr+'</span>'"
              "+'<small>F'+(c.x?'/'+c.x:'')+'</small></a>';}).join('');k.hidden=false;})();")
        (self.out / "live.js").write_text(js, encoding="utf-8")

    def page_players(self):
        L = self.L
        ids = set(L.players[L.players.team_id.isin(list(L.team_ids) + list(L.affiliates.index))].player_id)
        # everyone still playing gets a card: free agents, draft prospects and amateurs included
        ids |= set(L.players[L.players.retired == 0].player_id)
        ids |= set(self.by_player_articles)
        c = L.contracts()
        cmap_rows = {}
        if len(c):
            for r in c.to_dict("records"):
                cmap_rows.setdefault(r["player_id"], r)
        season_logs = {}
        for kind in ("bat", "pit"):
            lg = L.game_logs(kind, start=date(L.season, 1, 1))
            season_logs[kind] = {}
            if len(lg):
                lg = lg.sort_values(["player_id", "when", "game_id"], ascending=[True, False, False]).groupby("player_id").head(10)
                for r in lg.to_dict("records"):
                    season_logs[kind].setdefault(r["player_id"], []).append(r)
        gmap = {int(r.game_id): (int(r.home_team), int(r.away_team)) for r in self.games.itertuples()}
        L.career_records("bat"), L.career_records("pit")  # warm caches before the workers fork
        if ids and hasattr(self.finder, "player_x"):
            self.finder.player_x(next(iter(ids)))
        if ids and hasattr(self.finder, "player_fv"):
            self.finder.player_fv(next(iter(ids)))
        try:
            from .xstats import all_seasons_x
            xs_all = all_seasons_x(L)
        except Exception:
            xs_all = {}

        def add_x(rows, kind, pid):
            """Each MLB row gets the expected stats for that stint."""
            for r in rows:
                if r.get("league_id") == L.league_id:
                    x = xs_all.get(int(r["year"]), {}).get((kind, int(pid), int(r["team_id"])))
                    if x:
                        r["x"] = x

        def one(pid):
            p = L.player(pid)
            if not p:
                return
            bat = [dict(r) for r in L.career_records("bat").get(int(pid), [])]
            pit = [dict(r) for r in L.career_records("pit").get(int(pid), [])]
            add_x(bat, "bat", pid)
            add_x(pit, "pit", pid)
            pitcher = p.get("position") == 1
            logs = season_logs["pit" if pitcher else "bat"].get(pid)
            logs = [dict(r) for r in logs] if logs is not None else []
            for r in logs:
                r["opp"] = None
                if int(r["game_id"]) in gmap:
                    home, away = gmap[int(r["game_id"])]
                    r["opp"] = self.team_info(away if home == r["team_id"] else home)
                    r["home"] = home == r["team_id"]
            contract = cmap_rows.get(pid)
            ext = L.extensions().get(int(pid))
            if ext and contract:
                contract = dict(contract, extension=ext)
            fvp = self.finder.player_fv(pid) if hasattr(self.finder, "player_fv") else None
            try:
                from .development import development
                dev = development(L, pid, fvp, p.get("name")) if fvp else None
            except Exception:
                dev = None
            ctx = dict(p=p, team=self.team_info(p.get("team_id")), dev=dev, bat=bat, pit=pit,
                       pitcher=pitcher, logs=logs, contract=contract, photo=self.photos.get(int(pid)),
                       season=L.season, fv=fvp,
                       articles=self.by_player_articles.get(pid, [])[:8], title=f"{p['name']} | {self.site_name}")
            rel = f"players/{int(pid)}.html"
            try:
                sig = hashlib.sha1(page_salt + pickle.dumps(ctx, protocol=4)).hexdigest()
            except Exception:
                sig = None
            prev = self.final_dir / rel
            if sig and old_sigs.get(str(pid)) == sig and prev.exists():
                dest = self.out / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                try:
                    os.link(prev, dest)  # same page as last build: reuse it instead of rendering again
                except OSError:
                    shutil.copy2(prev, dest)
                stats["reused"] += 1
            else:
                self.render("player.html", rel, live_js=True, **ctx)
            if sig:
                new_sigs[str(pid)] = sig

        # pages are reused only when this player's data, the templates and Press Box itself are all unchanged
        sig_file = Path(L.db_path).parent / "player_pages.json"
        try:
            saved = json.loads(sig_file.read_text()) if sig_file.exists() else {}
        except ValueError:
            saved = {}
        page_salt = repr((self._code_version(), self.site_name, self.save_slug, L.human_team_id, L.name, L.abbr,
                          [(g["name"], [t["team_id"] for t in g["teams"]]) for g in self.nav_teams],
                          sorted(self.logos.items()) if isinstance(self.logos, dict) else None)).encode()
        old_sigs = saved.get("pages", {}) if saved.get("salt") == hashlib.sha1(page_salt).hexdigest() else {}
        new_sigs, stats = {}, {"reused": 0}
        self._parallel(sorted(ids), one)
        self._pending_sigs = (sig_file, dict(salt=hashlib.sha1(page_salt).hexdigest(), pages=new_sigs))
        if stats["reused"]:
            print(f"  Player pages: {len(ids) - stats['reused']:,} updated, {stats['reused']:,} unchanged", flush=True)

    def page_hot_stove(self):
        rumors = [a for a in self.articles if a["kind"] == "rumor"]
        board = next((a for a in self.articles if a["kind"] == "trade_board"), None)
        trades = self.L.trades()
        tlist = [dict(date=r.when.date() if pd.notna(r.when) else "", summary=str(r.summary)) for _, r in trades.head(40).iterrows()] if len(trades) else []
        trade_articles = [a for a in self.articles if a["kind"] == "trade"]
        self.render("hot_stove.html", "hot-stove.html", rumors=rumors, board=board, trades=tlist,
                    trade_articles=trade_articles, title=f"Hot Stove | {self.site_name}")

    def page_free_agency(self):
        fa = self.finder.fa_projections()
        rows = []
        for _, r in fa.iterrows():
            rows.append(dict(pid=int(r.player_id), name=r["name"], pos=r.pos, age=r.age, team=self.team_info(r.org),
                             salary=r.salary, proj_war=r.proj_war, years=int(r.years), aav=r.aav, total=r.total, fits=r.fits))
        board = next((a for a in self.articles if a["kind"] == "fa_board"), None)
        self.render("free_agency.html", "free-agency.html", rows=rows, board=board, title=f"Free Agency | {self.site_name}")

    def _team_prospects(self, tid, prospects):
        F = self.finder
        pf = getattr(self, "_pfv", None)
        if pf is None:
            try:
                pf = F.prospect_fv() if hasattr(F, "prospect_fv") else pd.DataFrame()
            except Exception:
                pf = pd.DataFrame()
            self._pfv = pf
        if len(pf) and "org" in pf.columns:
            sub = pf[pf.org == tid].head(10)
            if len(sub):
                return sub.to_dict("records")
        return prospects[prospects.org == tid].head(10).to_dict("records") if len(prospects) else []

    def page_prospects(self):
        newest = {}
        for a in sorted(self.articles, key=lambda a: a.get("date", ""), reverse=True):
            newest.setdefault(a["kind"], a)
        links = [newest[k] for k in ("top_prospects", "farm_rankings", "mock_draft", "draft_board", "prospect_risers", "prospects") if k in newest]
        F = self.finder
        p = F.prospect_fv() if hasattr(F, "prospect_fv") else pd.DataFrame()
        top, orgs, farms, board = [], [], [], []
        if len(p):
            top = p.head(100).to_dict("records")
            for r in top:
                r["org_abbr"] = (self.L.team(r["org"]) or {}).get("abbr", "")
            for tid in self.L.team_ids:
                sub = p[p.org == tid].head(10)
                if len(sub):
                    orgs.append(dict(team=self.team_info(tid), rows=sub.to_dict("records")))
            fa = newest.get("farm_rankings")
            if fa and fa.get("entries"):
                farms = fa["entries"]
        dp = F.draft_pool() if hasattr(F, "draft_pool") else pd.DataFrame()
        if len(dp):
            board = dp.head(50).to_dict("records")
        self.render("prospects.html", "prospects.html", links=links, top=top, orgs=orgs, farms=farms, board=board,
                    draft_year=F.draft_year() if len(dp) else None, title=f"Prospects | {self.site_name}")

    def page_injuries(self):
        inj = self.L.injuries()
        rows = inj.to_dict("records") if len(inj) else []
        levels = {2: "Triple-A", 3: "Double-A", 4: "High-A", 5: "Single-A"}
        majors = set(self.L.team_ids)
        for r in rows:
            r["team"] = self.team_info(r["org"])
            tid = int(r.get("team_id") or 0)
            club = self.L.team(tid) or {}
            r["major"] = tid in majors
            lv = club.get("level")
            r["level"] = levels.get(lv, "Rookie" if (lv or 0) >= 6 else "") if not r["major"] else ""
            r["club"] = club.get("full", "") if not r["major"] else ""
        # big leaguers first; in the minors, the higher level first
        rows.sort(key=lambda r: (r["team"]["full"], -(r.get("days_out") or 0) if r["days_out"] == r["days_out"] else 0))
        major = [r for r in rows if r["major"]]
        order = {"Triple-A": 0, "Double-A": 1, "High-A": 2, "Single-A": 3, "Rookie": 4, "": 5}
        minor = sorted([r for r in rows if not r["major"]], key=lambda r: (r["team"]["full"], order.get(r["level"], 5)))
        self.render("injuries.html", "injuries.html", major=major, minor=minor, title=f"Injury Report | {self.site_name}")

    # ------------------------------------------------------------------ transaction wire
    WIRE_TYPES = {"trade": "Trade", "extension": "Extension", "signing": "Signing", "minor_signing": "Minor-league deal",
                  "waiver_claim": "Waiver claim", "dfa": "DFA", "release": "Release", "injury": "Injured list",
                  "activated": "Activated", "roster": "Roster move", "option": "Contract option", "renewal": "Renewal",
                  "retirement": "Retirement", "other": "Other"}
    MINOR_RX = re.compile(r"minor league contract|7-day injured list|Rookie League|Complex League|international complex|"
                          r"\(DSL\)|non-roster|Spring Training camp|Promoted|Demoted|Assigned|returns from his rehab|for injury rehab|Dominican|"
                          r"to (?:Triple|Double|Single|High|Low)[- ]A|to Class|to Rookie", re.I)
    MLB_IL_RX = re.compile(r"(10|15|60)-day (?:injured list|IL)", re.I)

    def _wire(self):
        """Every transaction, graded: 'big' (front page), 'team' (that team's page) or 'minor' (wire only)."""
        if getattr(self, "_wire_rows", None) is not None:
            return self._wire_rows
        L = self.L
        ev = L.events("transactions_all") if L.has("transactions_all", "date", "text") else L.events("transactions")
        vm = self.finder._value_map() if hasattr(self.finder, "_value_map") else {}
        page_ids = set(int(x) for x in L.players[L.players.team_id.isin(list(L.team_ids) + list(L.affiliates.index))].player_id)
        art = {}
        for a in self.articles:  # link a move to its write-up (trade, signing, roster-move stories) when there is one
            if a["kind"] in ("trade", "signing", "moves", "injury", "front_office"):
                for t in a.get("teams") or []:
                    art.setdefault((a["date"], int(t)), a["slug"])
        rows = []
        for e in ev.itertuples(index=False):
            if pd.isna(e.when):
                continue
            ids = [int(x) for x in str(e.team_ids or "").split(",") if x.strip().isdigit()]
            orgs = [o for o in (L.org_of(t) for t in ids) if o]
            org = orgs[0] if orgs else None
            text = str(e.text)
            body = text.split(": ", 1)[1] if ": " in text[:60] and text.split(": ", 1)[0] == (L.team(org) or {}).get("full") else text
            kind = str(getattr(e, "kind", "") or "other")
            pids = [int(x) for x in str(getattr(e, "player_ids", "") or "").split(",") if x.strip().isdigit()]
            pid = pids[0] if pids else None
            val = vm.get(pid, -9) if pid else -9
            money = re.search(r"worth a total of \$([\d,]+)", text)
            total = int(money.group(1).replace(",", "")) if money else 0
            mlb_roster = bool(re.search(r"Optioned|Recalled|Called up|active roster|Selected the contract|Purchased the contract|Outrighted", text, re.I))
            minor = kind == "minor_signing" or (bool(self.MINOR_RX.search(text)) and not mlb_roster)
            if kind == "trade" or kind == "extension":
                grade = "big"
            elif kind == "signing" and not minor:
                grade = "big" if total >= 10_000_000 or val >= 2 else "team"
            elif kind in ("dfa", "release", "waiver_claim"):
                grade = "big" if val >= 1.5 else "team" if (val > -9 and not minor) or kind != "release" else "minor"
            elif kind == "injury":
                grade = "minor" if minor or not self.MLB_IL_RX.search(text) else "big" if val >= 3 else "team"
            elif minor:
                grade = "minor"
            elif kind == "roster" and not mlb_roster:
                grade = "minor"
            else:
                grade = "team"
            name = (L.pname(pid) if pid else "") or ""
            pre, nm, post = body, "", ""
            if name and name in body and pid in page_ids:
                i = body.index(name)
                pre, nm, post = body[:i], name, body[i + len(name):]
            rows.append(dict(date=e.when.date(), month=e.when.strftime("%Y-%m"), team=self.team_info(org) if org else None,
                             org=org, others=[self.team_info(o) for o in orgs[1:2] if o != org], kind=kind,
                             label="Roster move" if kind == "other" and mlb_roster else "Restricted list" if "restricted list" in text else self.WIRE_TYPES.get(kind, "Other"), grade=grade, pre=pre, name=nm, post=post, pid=pid,
                             text=body, via=getattr(e, "via", "") or "",
                             between=_between(getattr(e, "earliest", None), e.when) if getattr(e, "via", "") in ("dump", "save") else "",
                             article=art.get((e.when.date().isoformat(), org)) if grade != "minor" else None))
        rows.sort(key=lambda r: r["date"], reverse=True)
        self._wire_rows = rows
        return rows

    def page_transactions(self):
        rows = self._wire()
        if not rows:
            return
        months = sorted({r["month"] for r in rows}, reverse=True)
        mlabel = {m: datetime.strptime(m, "%Y-%m").strftime("%B %Y") for m in months}
        types = [(k, v) for k, v in self.WIRE_TYPES.items() if any(r["kind"] == k for r in rows)]
        for i, m in enumerate(months):
            sub = [r for r in rows if r["month"] == m]
            ctx = dict(rows=sub, months=months, mlabel=mlabel, month=m, types=types, team=None,
                       counts=dict(big=sum(r["grade"] == "big" for r in sub), all=len(sub)),
                       title=f"Transactions, {mlabel[m]} | {self.site_name}")
            self.render("transactions.html", f"transactions/{m}.html", **ctx)
            if i == 0:
                self.render("transactions.html", "transactions/index.html", **dict(ctx, index=True))
        for tid, t in self.L.teams.iterrows():
            sub = [r for r in rows if r["org"] == int(tid) or any(o and o["team_id"] == int(tid) for o in r["others"])]
            self.render("transactions.html", f"transactions/team/{t.slug}.html", rows=sub, months=months, mlabel=mlabel,
                        month=None, types=types, team=self.team_info(tid), counts=dict(big=sum(r["grade"] == "big" for r in sub), all=len(sub)),
                        title=f"{t.full} transactions | {self.site_name}")

    def page_staff(self):
        self.render("staff.html", "staff.html", national=list(self.staff.national.values()),
                    beat=[dict(w, team=self.team_info(w["team_id"])) for w in self.staff.beat.values()],
                    title=f"Our Staff | {self.site_name}")
