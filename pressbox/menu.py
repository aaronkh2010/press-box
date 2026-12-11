"""Interactive menu: `python -m pressbox` with no arguments, or double-click "Press Box.command".

Pick any OOTP save, choose its favorite team and writing mode, then build it once or keep it
updating after every sim day. Choices are remembered per save in data/<save>/press.json.
"""
from __future__ import annotations

from .compat import fmt

import argparse
import json
import os
import sys
import webbrowser

from . import __main__ as cli
from .saves import list_saves


def ask(prompt, default=""):
    try:
        v = input(f"{prompt}{f' [{default}]' if default else ''}: ").strip()
    except EOFError:
        sys.exit(0)
    return v or default


def pick(options, prompt, allow_quit=True):
    """options: list of labels. Returns the chosen index, or None to go back."""
    for i, label in enumerate(options, 1):
        print(f"  {i:>2}) {label}")
    while True:
        v = ask(prompt).lower()
        if allow_quit and v in ("q", "quit", "b", "back", ""):
            return None
        if v.isdigit() and 1 <= int(v) <= len(options):
            return int(v) - 1
        print("  Type one of the numbers above" + (", or press Enter to go back." if allow_quit else "."))


def settings(slug):
    p = cli.ROOT / "data" / slug / "press.json"
    return json.loads(p.read_text()) if p.exists() else {}


def choose_save():
    saves = list_saves()
    if not saves:
        print("No OOTP saves found. Press Box looks in OOTP's usual saved_games folders.\n"
              "You can also run: python -m pressbox build /path/to/YourSave.lg")
        sys.exit(1)
    f = lambda t: fmt(t, "%b %-d %H:%M") if t else "never"
    labels = []
    for s in saves:
        cfg = settings(s.slug)
        src = "reports " + f(s.html_time) if s.html_dir else ("CSV dump " + f(s.csv_time) if s.csv_dir else "no data yet")
        built = "built" if (cli.SITE_DIR / s.slug / "index.html").exists() else "not built"
        fav = f", ★ {cfg['my_team']}" if cfg.get("my_team") else ""
        labels.append(f"{s.name}  (OOTP {s.version}, {src}, {built}{fav})")
    print("\nYour OOTP saves:")
    i = pick(labels, "Pick a save (number, Enter to quit)")
    return saves[i] if i is not None else None


def choose_team(save, first_time=False):
    """Pick the favorite team by number or by typing a name, nickname or abbreviation."""
    import pandas as pd
    from .league import League
    cfg = cli.load_config(save.slug)
    print(f"\nLoading teams for {save.name} (the first import of a save takes a few minutes) ...")
    db = cli.ensure_imported(save, log=lambda m: print(m))
    L, teams = cli.mlb_teams(db, dict(cfg, my_team=cfg.get("my_team") or save.name))
    cur = L.team(L.human_team_id)["full"] if L.human_team_id else None
    print("\nFavorite team: it gets the most coverage, a beat writer's notebook and a season review up top, "
          "and the site opens to its news.")
    if first_time:
        print(f"Press Box guessed: {cur}." if cur else "Press Box couldn't tell which team is yours from the save.")
    else:
        print(f"Now: {cur or 'none'}")
    for i, (tid, name) in enumerate(teams, 1):
        print(f"  {i:>2}) {name} ({L.team(tid)['abbr']})")
    print("   0) No favorite (league-wide coverage)")
    table = pd.DataFrame([dict(L.team(t)) for t, _ in teams])
    while True:
        v = ask("Type a number or a team name (Enter to keep " + (cur or "none") + ")")
        if not v:
            if first_time and cur:
                cli.save_settings(save.slug, my_team=cur)
            return
        if v == "0":
            cli.save_settings(save.slug, my_team="none")
            print("  No favorite team: coverage will be league-wide.")
            return
        tid = teams[int(v) - 1][0] if v.isdigit() and 1 <= int(v) <= len(teams) else League.match_team(table, v)
        if tid is None:
            print(f"  No team matches '{v}'. Try a city, nickname or abbreviation (e.g. Angels, LAA).")
            continue
        name = L.team(tid)["full"]
        cli.save_settings(save.slug, my_team=name)
        print(f"  ★ Favorite team: {name}")
        return


def choose_writing(save):
    cfg = cli.load_config(save.slug)
    print(f"\nHow should articles be written? Now: {cfg.get('writing', 'templates')}")
    i = pick(["Templates (free, offline, instant)",
              "Claude API (richer writing, needs ANTHROPIC_API_KEY, a few cents per article)"], "Pick one")
    if i is None:
        return
    mode = ["templates", "ai"][i]
    if mode == "ai" and not os.environ.get("ANTHROPIC_API_KEY"):
        print("  Note: ANTHROPIC_API_KEY isn't set in this window, so builds will fall back to templates until it is.")
    cli.save_settings(save.slug, writing=mode)


def build(save, open_after=True):
    out = cli.cmd_build(argparse.Namespace(save=str(save.path), no_ai=False, ai=False, max_articles=None, model=None,
                                           rewrite=False, reimport=False, league=None, slug=save.slug,
                                           source="auto", team=None, quiet_end=True))
    if open_after and out:
        index = out / "index.html"
        print(f"\nOpening {index}")
        webbrowser.open(index.as_uri())


def watch(save):
    port = ask("Port for the local site", "8000")
    print(f"\nKeeping {save.name} up to date. Sim in OOTP as usual; the site at http://localhost:{port}/{save.slug}/ rebuilds "
          "after each sim day. Leave this window open (Ctrl+C to stop).\n")
    webbrowser.open(f"http://localhost:{port}/{save.slug}/")
    cli.cmd_watch(argparse.Namespace(save=str(save.path), port=int(port), interval=60, settle=90, no_ai=False, ai=False,
                                     max_articles=None, no_serve=False, slug=save.slug))


def background(save):
    from . import autoupdate as A
    if save.name in A.included():
        A.remove(save.name)
        print(f"\n{save.name} won't be updated in the background anymore.")
        if not A.included() and A.PLIST.exists():
            A.turn_off()
            print("No saves left, so background updates are off.")
        return
    A.add(save.name)
    if not (A.PLIST.exists() and A.running()):
        A.turn_on()
    print(f"\n{save.name} now updates in the background after every sim day, even with this window closed, and "
          f"starts on its own when you log in.\nAll your sites: http://localhost:{A.port()}/   "
          f"Saves included: {', '.join(A.included())}")
    if input("Open the sites now? [Y/n]: ").strip().lower() in ("", "y", "yes"):
        webbrowser.open(f"http://localhost:{A.port()}/{save.slug}/")


def run():
    print("=" * 60 + "\n  PRESS BOX: a newsroom for your OOTP save\n" + "=" * 60)
    from . import autoupdate as A
    A.ensure_on()
    save = choose_save()
    while save:
        cfg = cli.load_config(save.slug)
        if not cfg.get("my_team"):
            choose_team(save, first_time=True)
            cfg = cli.load_config(save.slug)
        fav = cfg.get("my_team") or "none"
        fav = "none (league-wide)" if fav == "none" else fav
        from . import autoupdate as A
        bg = save.name in A.included() and A.PLIST.exists()
        print(f"\n{save.name}  ·  ★ {fav}  ·  writing: {cfg.get('writing', 'templates')}"
              + ("  ·  updating in the background" if bg else ""))
        i = pick(["Build the site and open it",
                  ("Stop background updates for this save" if bg else
                   "Keep it updated in the background (every sim day, no window needed, starts at login)"),
                  "Change favorite team",
                  "Change writing mode (templates / Claude API)",
                  "Pick a different save"], "What next? (number, Enter to quit)")
        if i is None:
            break
        if i == 0:
            build(save)
        elif i == 1:
            if not (save.html_dir and save.html_time) and not bg:
                print("\nThis save needs one full set of OOTP's HTML reports first. In OOTP, press Create Reports "
                      "(Create Reports & FTP Upload) once; after that, every sim day updates the site.")
            else:
                background(save)
        elif i == 2:
            choose_team(save)
        elif i == 3:
            choose_writing(save)
        elif i == 4:
            save = choose_save()
    print("Bye!")
