"""Rewrite archived articles so mid-season stats read in the present tense.

Archived articles keep only their text (not the facts they were written from), so this edits the text with the same
rules the writer now uses. An article counts as mid-season if games were played in the 10 days before its date,
the same test the story finder uses. Usage: python tools/retense.py <save-slug> [...]  (writes articles.json in place)
"""
import json
import re
import sys
from datetime import date, timedelta
from pathlib import Path

from pressbox.commentary import present
from pressbox.league import League

STAT_KINDS = ("spotlight", "rumor", "honors", "injury", "feat", "feat-box", "awards", "signing", "moves", "notebook", "fo", "trade")
NOTE_HEADS = ("**The big picture.**", "**Zooming out.**", "**Where they stand.**")
VERB_FIX = [  # singular subject -> singular verb, after present() made everything plural
    (" have been better than the results show", " has been better than the results show"),
    (" deserve better", " deserves better"), (" have run into bad luck", " has run into bad luck"),
    (" have outrun his underlying", " is outrunning his underlying"), (" have outrun their underlying", " are outrunning their underlying"),
    (" have gotten some help", " has gotten some help"),
]
SLASH = r"\.\d{3}/\.\d{3}/\.\d{3}|\d\.\d{3}/\.\d{3}/\.\d{3}"


def stat_present(text, year=None):
    """Sentence by sentence, skipping any that talk about another season or a career."""
    parts = re.split(r"(?<=[.!?])(\s+)", text)
    out = []
    for p in parts:
        years = set(re.findall(r"\b(20\d\d)\b", p))
        other = years - ({str(year)} if year else set())
        if other or re.search(r"career|last year|previous|prior|lifetime|in his first|since", p, re.I):
            out.append(p)
        else:
            out.append(_stat_present(p))
    return "".join(out)


def _stat_present(text):
    # 'hit .270/.349/.489 with' -> 'is hitting ...', 'went 7-2 with a 2.47 ERA' -> 'is 7-2 with a 2.47 ERA'
    text = re.sub(rf"\b(?:he )?hit ({SLASH}) with", lambda m: ("he " if m.group(0).startswith("he ") else "") + f"is hitting {m.group(1)} with", text)
    text = re.sub(r"\bwent (\d+-\d+ with an? \d+\.\d\d ERA)", r"is \1", text)
    # the time phrase that follows those lines
    text = re.sub(r"(\(-?\d+\.\d WAR\)|innings|RBI|homers|steals) (last season|in 20\d\d|on the season)\.", r"\1 this season.", text)
    text = re.sub(r"For the full 20\d\d season, he is", "On the season, he is", text)
    text = text.replace("leads after he is", "leads: he is")
    text = re.sub(r"\b(\w+(?: \w+)?) led the way: he is", r"\1 leads the way: he is", text)
    return text


def agree(sent):
    # fix verbs for single-player clauses in the xStats line ('X (.4 wOBA, .3 expected) have gotten' -> 'has gotten')
    out = []
    for clause in sent.split("; "):
        subj = re.split(r"\) (?=(?:have|deserve|is|are|has)\b)", clause)[0]
        single = subj.count(" expected") + subj.count(" xERA") <= 1 and " and " not in re.sub(r"\([^)]*\)", "", subj)
        if single:
            for a, b in VERB_FIX:
                clause = clause.replace(a, b)
            clause = clause.replace("The expected stats say ", "The expected stats say ")
        out.append(clause)
    return "; ".join(out)


def notebook_present(body):
    paras = body.split("\n\n")
    for i, p in enumerate(paras):
        if re.search(r"\b(has been|have been|is going|are outrunning|has produced|has gotten)\b", p):
            continue
        if p.startswith(NOTE_HEADS):
            sents = re.split(r"(?<=[.!?])\s+", p)
            sents = [agree(present(s)) if ("wOBA" in s or "xERA" in s) else present(s) for s in sents]
            paras[i] = " ".join(sents)
        elif re.match(r"\*\*(C|1B|2B|3B|SS|LF|CF|RF|DH|SP|RP)\.\*\*", p):
            head, _, rest = p.partition(". ")
            paras[i] = present(head) + ". " + rest.replace("expected stats were better than his results", "expected stats are better than his results")
        elif "wOBA" in p and "expected" in p:
            sents = re.split(r"(?<=[.!?])\s+", p)
            paras[i] = " ".join(agree(present(s)) if ("expected)" in s or "xERA)" in s) else s for s in sents)
    return "\n\n".join(paras)


LEADERS = [(" ran away with the ", " is running away with the "), (" title, ", " race, "), ("Nobody touched ", "Nobody is near "),
           (" was next at ", " is next at "), (" race was a runaway", " race is a runaway"),
           (" came down to the wire", " is going down to the wire"), (" ERA title is no fluke", " ERA lead is no fluke")]


def main(slug):
    root = Path("data") / slug
    L = League(root / "league.db")
    reg = L.scored_games(regular_only=True)
    span = {y: (g.when.min().date(), g.when.max().date()) for y, g in reg.groupby(reg.when.dt.year)}
    live = lambda d: d.year in span and span[d.year][0] < d <= span[d.year][1] + timedelta(days=1)
    # Articles are (re)written from the stats on the day of each build. If the save was first built after its season
    # ended, even its early-season articles carry final totals, and past tense is right for them.
    hist = root / "prospect_history.json"
    first = min(json.loads(hist.read_text())) if hist.exists() else None
    if not first or not live(date.fromisoformat(first[:10])):
        print(f"{slug}: first built outside the regular season; its articles already read correctly")
        return None
    path = root / "articles.json"
    arts = json.loads(path.read_text())
    changed = 0
    for k, a in arts.items():
        if a.get("ai") or not a.get("body") or not live(date.fromisoformat(a["date"][:10])):
            continue
        kind = re.sub(r"[-_]?\d.*", "", k)
        if not kind.startswith(STAT_KINDS) and kind != "leaders":
            continue
        yr = a["date"][:4]
        body = stat_present(a["body"], yr)
        if kind.startswith("notebook"):
            body = notebook_present(body)
        if kind == "leaders":
            for x, y in LEADERS:
                body = body.replace(x, y)
        ents = a.get("entries") or []
        for e in ents:
            if e.get("blurb"):
                e["blurb"] = stat_present(e["blurb"], yr)
        if body != a["body"]:
            a["body"] = body
            changed += 1
    if DRY:
        print(f"{slug}: would rewrite {changed} articles")
        return arts
    path.write_text(json.dumps(arts, default=str))
    print(f"{slug}: rewrote {changed} archived articles")


DRY = False

if __name__ == "__main__":
    DRY = "--dry" in sys.argv
    for s in [x for x in sys.argv[1:] if not x.startswith("--")]:
        main(s)
