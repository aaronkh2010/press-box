"""What a game meant: the series it was part of and what it did to the standings.

  series     took the opener, evened the series, clinched the series, won the rubber game, completed a sweep,
             avoided a sweep, split; in the postseason: took a 2-1 series lead, evened it, forced a Game 7, won it
  standings  took over first place (or a share of it), knocked the other team out of first, moved above / fell below
             .500, 100th win or loss
  streaks    snapped a losing streak, ended the other team's winning streak

Everything is worked out as of the game itself (only games up to and including it count), so a recap from three
days ago still says what it meant on the day. To tell whether today's game finished a series, the save's OOTP
schedule pages are read for the games still to come.
"""
from __future__ import annotations

import re
from collections import defaultdict
from datetime import date
from pathlib import Path

WORDS = {2: "two", 3: "three", 4: "four", 5: "five", 6: "six", 7: "seven", 8: "eight", 9: "nine", 10: "ten"}


ORD = {2: "second", 3: "third", 4: "fourth", 5: "fifth", 6: "sixth", 7: "seventh", 8: "eighth", 9: "ninth", 10: "10th"}


def _ord_w(n):
    n = int(n)
    if n in ORD:
        return ORD[n]
    suf = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suf}"


def _aw(n):
    """'a five' / 'an eight' / 'an 11'"""
    w = _w(n)
    return ("an " if str(w)[:1].lower() in "aeiou8" or str(w) in ("11", "18") else "a ") + str(w)


def _w(n):
    return WORDS.get(int(n), str(int(n)))


# ------------------------------------------------------------------ the schedule still to come
def _future(L) -> dict:
    """{team_id: [(date, opp_id, home), ...]} for games after the last one played, from OOTP's team schedule pages."""
    try:
        src = L.q("select value from _meta where key='source'")
        root = Path(str(src.value.iloc[0])) / "teams"
    except Exception:
        return {}
    if not root.exists():
        return {}
    g = L.scored_games()
    last = g.when.max().date() if len(g) else L.today
    out = defaultdict(list)
    months = [(last.year, last.month), (last.year + (last.month == 12), last.month % 12 + 1)]
    cell = re.compile(r'class="sdl_[^"]*"(.*?)</table>\s*</td>', re.S)
    for tid in L.team_ids:
        for y, m in months:
            p = root / f"team_{int(tid)}_schedule_{m}.html"
            if not p.exists():
                continue
            try:
                html = p.read_text(errors="ignore")
            except OSError:
                continue
            if f"{y}" not in html[:3000]:
                continue
            for c in cell.findall(html):
                d = re.search(r'font-weight:bold;[^>]*>(\d{1,2})</td>', c)
                if not d:
                    continue
                try:
                    day = date(y, m, int(d.group(1)))
                except ValueError:
                    continue
                if day <= last:
                    continue
                for opp, where in re.findall(r'team_(\d+)\.html" style="font-size:13px; font-weight:bold;">(vs|@) ', c):
                    out[int(tid)].append((day, int(opp), where == "vs"))
    for k in out:
        out[k].sort()
    return dict(out)


# ------------------------------------------------------------------ index of every game
def _index(L):
    ix = getattr(L, "_gctx", None)
    if ix is not None:
        return ix
    g = L.scored_games()
    if "game_type" in g.columns:
        g = g[g.game_type.isin([0, 3])]
    g = g.sort_values(["when", "game_id"])
    future = _future(L)
    games = []
    for r in g.itertuples(index=False):
        games.append(dict(gid=int(r.game_id), day=r.when.date(), season=r.when.year, type=int(getattr(r, "game_type", 0) or 0),
                          home=int(r.home_team), away=int(r.away_team), hr=int(r.home_runs), ar=int(r.away_runs)))
    by_team = defaultdict(list)
    for x in games:
        by_team[x["home"]].append(x)
        by_team[x["away"]].append(x)

    # series: a run of a team's consecutive games against one opponent in one park (postseason: one opponent)
    series = {}
    for tid, lst in by_team.items():
        cur = []

        def close(cur, tid=tid, lst=lst):
            if not cur:
                return
            first = cur[0]
            opp = first["away"] if first["home"] == tid else first["home"]
            # is there more to come? (next played game of this team, or the schedule after the last played game)
            nxt = lst[lst.index(cur[-1]) + 1] if lst.index(cur[-1]) + 1 < len(lst) else None
            more = False
            if nxt is None and first["type"] == 0:
                sched = future.get(tid, [])
                if sched:
                    d, o, home = sched[0]
                    more = o == opp and home == (first["home"] == tid) and (d - cur[-1]["day"]).days <= 2
                else:
                    more = None  # unknown
            elif nxt is None:
                more = None
            key = tuple(x["gid"] for x in cur)
            for x in cur:
                series.setdefault((x["gid"], tid), dict(games=key, open=more))

        for x in lst:
            if cur:
                p = cur[-1]
                same = {p["home"], p["away"]} == {x["home"], x["away"]} and p["type"] == x["type"] and p["season"] == x["season"]
                if x["type"] == 0:
                    same = same and p["home"] == x["home"] and (x["day"] - p["day"]).days <= 2
                if not same:
                    close(cur)
                    cur = []
            cur.append(x)
        close(cur)

    # standings and streaks after every regular-season game
    rec = defaultdict(lambda: [0, 0])     # (season, tid) -> [w, l]
    streak = defaultdict(int)             # (season, tid) -> +n won n straight, -n lost n straight
    above = defaultdict(bool)             # (season, tid) -> has been above .500 this season
    below = defaultdict(bool)
    div = {}
    for tid in L.team_ids:
        t = L.team(tid) or {}
        div[int(tid)] = (int(t.get("sub_league_id") or 0), int(t.get("division_id") or 0))
    members = defaultdict(list)
    for tid, d in div.items():
        members[d].append(tid)
    state = {}
    # longest streaks so far: in the league this season, and each team's since the game logs begin
    lg_best = defaultdict(lambda: [0, 0])      # season -> [longest winning, longest losing]
    team_best = defaultdict(lambda: [0, 0])    # tid -> [longest winning, longest losing], all seasons
    team_best_when = {}                        # (tid, 'w'|'l') -> (season, last game date) of that streak
    first_season = min((x["season"] for x in games), default=None)
    for x in games:
        if x["type"] != 0:
            continue
        s = x["season"]
        win, lose = (x["home"], x["away"]) if x["hr"] > x["ar"] else (x["away"], x["home"])

        def div_view(tid):
            d = div.get(tid)
            if not d:
                return None
            best = max(rec[(s, m)][0] - rec[(s, m)][1] for m in members[d])
            lead = [m for m in members[d] if rec[(s, m)][0] - rec[(s, m)][1] == best]
            mine = rec[(s, tid)][0] - rec[(s, tid)][1]
            return dict(first=mine == best, alone=lead == [tid], gb=(best - mine) / 2, leaders=lead)

        before = {t: dict(rec=tuple(rec[(s, t)]), streak=streak[(s, t)], div=div_view(t), above=above[(s, t)], below=below[(s, t)])
                  for t in (win, lose)}
        rec[(s, win)][0] += 1
        rec[(s, lose)][1] += 1
        streak[(s, win)] = streak[(s, win)] + 1 if streak[(s, win)] > 0 else 1
        streak[(s, lose)] = streak[(s, lose)] - 1 if streak[(s, lose)] < 0 else -1
        after = {t: dict(rec=tuple(rec[(s, t)]), div=div_view(t)) for t in (win, lose)}
        for t in (win, lose):
            w, l = rec[(s, t)]
            if w > l:
                above[(s, t)] = True
            if w < l:
                below[(s, t)] = True
        ws, ls_ = streak[(s, win)], -streak[(s, lose)]
        streaks = dict(win=ws, lose=ls_, lg_best_w=lg_best[s][0], lg_best_l=lg_best[s][1],
                       team_best_w=team_best[win][0], team_best_l=team_best[lose][1],
                       team_best_w_when=team_best_when.get((win, "w")), team_best_l_when=team_best_when.get((lose, "l")),
                       first_season=first_season)
        lg_best[s][0] = max(lg_best[s][0], ws)
        lg_best[s][1] = max(lg_best[s][1], ls_)
        if ws > team_best[win][0]:
            team_best[win][0] = ws
            team_best_when[(win, "w")] = (s, x.get("date"))
        if ls_ > team_best[lose][1]:
            team_best[lose][1] = ls_
            team_best_when[(lose, "l")] = (s, x.get("date"))
        state[x["gid"]] = dict(win=win, lose=lose, before=before, after=after, streaks=streaks)
    ix = L._gctx = dict(games={x["gid"]: x for x in games}, series=series, state=state, div=div)
    return ix


# ------------------------------------------------------------------ one game
def for_game(L, g) -> list:
    """Context notes for one game: [{'kind', 'team_id', 'text' (winner/loser-perspective clause), 'pri'}]."""
    try:
        ix = _index(L)
    except Exception:
        return []
    gid = int(g.game_id)
    x = ix["games"].get(gid)
    if not x or x["home"] in getattr(L, "allstar_ids", ()) or x["away"] in getattr(L, "allstar_ids", ()):
        return []
    team = lambda t: (L.team(t) or {}).get("full", "")  # noqa: E731
    from .prose import nick as _nick
    nick = lambda t: _nick(team(t)) if team(t) else ""  # noqa: E731
    win, lose = (x["home"], x["away"]) if x["hr"] > x["ar"] else (x["away"], x["home"])
    W, Lo = nick(win), nick(lose)
    out = []

    def add(kind, tid, text, pri):
        out.append(dict(kind=kind, team_id=tid, text=text, pri=pri))

    # ---- series
    sr = ix["series"].get((gid, win))
    if sr:
        ids = list(sr["games"])
        k = ids.index(gid) + 1
        so_far = [ix["games"][i] for i in ids[:k]]
        wins = sum(1 for y in so_far if (y["hr"] > y["ar"]) == (y["home"] == win))
        losses = k - wins
        done = sr["open"] is False
        if x["type"] == 3:
            if wins > losses and ((done and k == len(ids)) or wins == 4):
                add("ps_clinch", win, f"won the series against the {Lo}, {wins}-{losses}", 6)
            elif wins > losses:
                add("ps_lead", win, f"took a {wins}-{losses} lead in the series", 3 if wins == losses + 1 else 2.5)
            elif wins == losses:
                add("ps_even", win, f"evened the series at {wins}-{losses}" + (" and forced a Game 7" if wins == 3 else ""), 4 if wins == 3 else 3)
            else:
                add("ps_alive", win, f"stayed alive, pulling within {losses}-{wins} in the series", 3)
        else:
            n = len(ids) if done else None          # series length, when we know it's over
            if done and k == n:
                if n >= 2 and wins == n:
                    add("sweep", win, f"completed {_aw(n)}-game sweep of the {Lo}", 4 + (n >= 4))
                elif n >= 3 and losses == n - 1:
                    add("avoid_sweep", win, f"avoided {_aw(n)}-game sweep by the {Lo}", 3)
                elif n >= 3 and n % 2 == 1 and wins == losses + 1:
                    add("rubber", win, f"won the rubber game of the {_w(n)}-game series against the {Lo}", 3)
                elif n % 2 == 0 and wins == losses:
                    add("split", win, f"earned a split of the {_w(n)}-game series with the {Lo}", 2)
                elif wins > losses:
                    add("series_win", win, f"took the {_w(n)}-game series from the {Lo}, {wins}-{losses}", 2)
            elif n and wins * 2 > n and (wins - 1) * 2 <= n:
                add("series_clinch", win, f"clinched the {_w(n)}-game series against the {Lo}", 2)
            elif k == 1:
                add("opener", win, f"took the opener of the series with the {Lo}", 1)
            elif wins == losses:
                add("even", win, f"evened the series with the {Lo} at {wins}-{losses}", 1.5)
            elif wins == k:
                add("two_oh", win, f"have won the first {_w(k)} games of the series with the {Lo}", 1.5)

    # ---- standings and streaks
    st = ix["state"].get(gid)
    if st:
        bw, bl = st["before"][win], st["before"][lose]
        aw, al = st["after"][win], st["after"][lose]
        played = sum(bw["rec"])
        ready = played >= 15
        dn = L.division_names()
        tw = L.team(win) or {}
        dname = dn["div"].get((int(tw.get("sub_league_id") or 0), int(tw.get("division_id") or 0)), "division")
        sub = dn["sub"].get(int(tw.get("sub_league_id") or 0), "")
        if ready and aw["div"] and bw["div"]:
            same_div = ix["div"].get(win) == ix["div"].get(lose)
            if aw["div"]["alone"] and not bw["div"]["alone"]:
                knocked = same_div and bl["div"] and bl["div"]["first"]
                add("first_place", win, f"took sole possession of first place in the {sub} {dname}".replace("  ", " ")
                    + (f", knocking the {Lo} out of the top spot" if knocked and bl["div"]["alone"] else ""), 4)
            elif aw["div"]["first"] and not bw["div"]["first"]:
                add("first_place", win, f"moved into a tie for first place in the {sub} {dname}".replace("  ", " "), 3)
        if ready and bl["div"] and al["div"] and bl["div"]["alone"] and not al["div"]["alone"] and not any(o["kind"] == "first_place" and "knocking" in o["text"] for o in out):
            add("lost_first", lose, "fell out of sole possession of first place" if al["div"]["first"] else "fell out of first place", 3)
        w, l = aw["rec"]
        if ready and w == l + 1 and not bw["above"]:
            add("above_500", win, "moved above .500 for the first time this season", 2.5)
        lw, ll = al["rec"]
        if ready and ll == lw + 1 and not bl["below"]:
            add("below_500", lose, "fell below .500 for the first time this season", 2.5)
        if w == 100:
            add("w100", win, "won their 100th game of the season", 4)
        if ll == 100:
            add("l100", lose, "lost their 100th game of the season", 3)
        if bw["streak"] <= -4:
            add("snap", win, f"snapped {_aw(-bw['streak'])}-game losing streak", 2 + min(-bw["streak"] - 4, 4) * 0.4)
        if bl["streak"] >= 5:
            add("end_streak", win, f"ended the {Lo}' {_w(bl['streak'])}-game winning streak", 2.5 + min(bl["streak"] - 5, 5) * 0.4)
        sk = st.get("streaks") or {}
        n = sk.get("win", 0)
        if n >= 5:
            note = ""
            if n >= 9 and n > sk.get("team_best_w", 0):
                note = f", their longest winning streak since at least {sk['first_season']}"
            elif n > sk.get("lg_best_w", 0):
                note = ", the longest winning streak in baseball this season"
            elif n == sk.get("lg_best_w", 0):
                note = ", matching the longest winning streak in baseball this season"
            add("win_streak", win, f"won their {_ord_w(n)} straight game{note}", 2.2 + min(n - 5, 8) * 0.45 + (1 if note else 0))
        n = sk.get("lose", 0)
        if n >= 5:
            note = ""
            if n > sk.get("lg_best_l", 0):
                note = ", the longest losing streak in baseball this season"
            add("lose_streak", lose, f"lost their {_ord_w(n)} straight game{note}", 1.8 + min(n - 5, 8) * 0.35 + (0.8 if note else 0))
    out.sort(key=lambda o: -o["pri"])
    return out
