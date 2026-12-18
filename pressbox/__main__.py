"""Press Box: an MLB.com-style news site generated from any OOTP save.

    python -m pressbox                            # interactive menu: pick any save, favorite team, build or watch
    python -m pressbox saves                      # list saves and whether they have a CSV dump
    python -m pressbox build "Angels Rebuild"     # import, find stories, write articles, render site
    python -m pressbox serve "Angels Rebuild"     # view it at http://localhost:8000
    python -m pressbox watch "Angels Rebuild"     # rebuild after every sim day + serve, leave it running
    python -m pressbox team "Angels Rebuild" Dodgers   # change the favorite team
    python -m pressbox auto add "Angels Rebuild"  # keep a save updated in the background ...
    python -m pressbox auto on                    # ... starting now and at every login, no window needed
"""
from __future__ import annotations

import argparse
import functools
import http.server
import json
import os
import socketserver
import sqlite3
import sys
import time
import webbrowser
from pathlib import Path

from .html_import import import_html_reports
from .importer import import_csv_dir
from .league import League
from .saves import list_saves, resolve_save
from .site import SiteBuilder
from .staff import Staff
from .stories import StoryFinder
from .writer import Writer

from . import paths

ROOT = paths.HOME          # settings (press.json) and data/ live here; see paths.py
SITE_DIR = paths.SITES     # built sites (a .noindex folder on macOS, so Spotlight skips ~20,000 pages per build)
DUMP_HELP = ("Turn on OOTP's online-league HTML reports for this save (they go to news/html and update after "
             "each sim day), or ")
DUMP_HELP_CSV = ("Open the save in OOTP and run its 'Dump league data to CSV' tool (on the Game Settings screen, in the "
             "database tools section). It writes to the save's import_export/csv folder. Then run this again.")

DEFAULT_CONFIG = {
    "site_name": None,             # defaults to "<league abbr> Press Box"
    "writing": "templates",        # "templates" (free, offline) or "ai" (Claude API, needs ANTHROPIC_API_KEY)
    "model": "claude-opus-5-5",    # claude-sonnet-5-5 / claude-haiku-5-5 are cheaper
    "effort": "low",
    "max_articles": 25,            # new AI-written articles per build
    "allow_quotes": False,         # let writers invent quotes from players/managers
    "recap_days": 3,
    "max_rumors": 6,
    "fa_board_size": 20,
    "prospect_list_size": 25,
    "concurrency": 4,
    "my_team": None,               # team to feature ("none" for league-wide); defaults to a team named in the save name
    "staff": {},                   # e.g. {"LAA": {"name": "Jane Doe"}, "insider": {"name": "..."}}
    "save_files": True,            # also read the save's own .dat files, so everything is current to the save date
}


def load_config(slug: str) -> dict:
    cfg = dict(DEFAULT_CONFIG)
    for p in (ROOT / "press.json", ROOT / "data" / slug / "press.json"):
        if p.exists():
            cfg.update(json.loads(p.read_text()))
    return cfg


def save_settings(slug: str, **values) -> Path:
    """Per-save settings (favorite team, writing mode ...) live in data/<save>/press.json."""
    p = ROOT / "data" / slug / "press.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    cur = json.loads(p.read_text()) if p.exists() else {}
    cur.update({k: v for k, v in values.items()})
    p.write_text(json.dumps(cur, indent=2))
    return p


def _season_of(db_path) -> int:
    import sqlite3
    con = sqlite3.connect(db_path)
    try:
        return int(con.execute("select max(year) from players_career_batting_stats").fetchone()[0])
    finally:
        con.close()


def _layer_csv(save, data, log=print, base_csv=False):
    """Reports are the base; a newer CSV dump updates contracts, rosters and injuries on top (see csv_overlay).
    base_csv: the CSV dump is itself the base (a save with no reports), so only a newer MS Access dump is layered."""
    from . import csv_overlay, access_dump, draft_files
    try:
        from .html_incremental import refresh_draft_log
        if save.html_dir:
            refresh_draft_log(save.html_dir, data / "league.db", log=log)
    except Exception as e:
        log(f"  ! couldn't read the draft log: {type(e).__name__}: {e}")
    try:
        draft_files.copy_in(save.path, data)  # OOTP's draft-screen export: official order, picks, signability
    except Exception as e:
        log(f"  ! couldn't copy the draft export: {type(e).__name__}: {e}")
    csv_dir = save.csv_dir
    acc = access_dump.find_dir(save.path)
    try:
        if acc and (access_dump.stamp(acc) or 0) > (csv_overlay.dump_time(csv_dir) or 0):
            csv_dir = access_dump.to_csv(acc, data / "dump_csv", log=log)  # the 'MS Access' dump, read as CSV
    except Exception as e:
        log(f"  ! couldn't read the MS Access data dump: {type(e).__name__}: {e}")
    if base_csv and csv_dir == save.csv_dir:
        return  # nothing newer than the dump the site is built from
    if not csv_dir:
        return
    base_time = save.html_time.timestamp() if save.html_time else (save.csv_time.timestamp() if base_csv and save.csv_time else None)
    try:
        csv_overlay.apply(csv_dir, data / "league.db", data, base_time, log=log)
    except Exception as e:  # a half-written or odd dump shouldn't stop the build
        log(f"  ! couldn't use the CSV dump: {type(e).__name__}: {e}")


def ensure_imported(save, slug=None, log=print) -> Path:
    """Import the save's reports (or CSV dump) into data/<save>/league.db if needed, and return the db path."""
    data = ROOT / "data" / (slug or save.slug)
    if save.html_dir and save.html_time:
        import_html_reports(save.html_dir, data / "league.db", log=log)
        _layer_csv(save, data, log)
    elif save.csv_dir:
        import_csv_dir(save.csv_dir, data / "league.db", log=log)
    else:
        sys.exit(f"No OOTP reports or CSV dump found for {save.name}.\n{DUMP_HELP}{DUMP_HELP_CSV}")
    return data / "league.db"


def mlb_teams(db: Path, cfg: dict):
    """(team_id, full name) for the clubs in the save's main league, sorted by name."""
    L = League(db, my_team=cfg.get("my_team"))
    return L, sorted(((int(t), L.team(t)["full"]) for t in L.team_ids), key=lambda x: x[1])


def cmd_team(args):
    """Show or change the favorite team for a save."""
    save = resolve_save(args.save)
    slug = args.slug or save.slug
    cfg = load_config(slug)
    db = ensure_imported(save, slug)
    L, teams = mlb_teams(db, dict(cfg, my_team=cfg.get("my_team") or save.name))
    cur = L.team(L.human_team_id)["full"] if L.human_team_id else "none"
    if not args.team:
        print(f"Favorite team for {save.name}: {cur}\n")
        for tid, name in teams:
            print(f"  {L.team(tid)['abbr']:4} {name}")
        print(f'\nChange it with: python -m pressbox team "{args.save}" <team name or abbreviation>')
        return
    import pandas as pd
    if args.team.strip().lower() == "none":
        save_settings(slug, my_team="none")
        print(f"{save.name} now has no favorite team (league-wide coverage). Rebuild to apply it.")
        return
    tid = League.match_team(pd.DataFrame([dict(L.team(t)) for t, _ in teams]), args.team)
    if tid is None:
        sys.exit(f"No team matches '{args.team}'. Run without a team name to see the list.")
    save_settings(slug, my_team=L.team(tid)["full"])
    print(f"Favorite team for {save.name} is now the {L.team(tid)['full']} (was {cur}).")
    print(f'Rebuild to apply it: python -m pressbox build "{args.save}"  (watch mode picks it up on its own)')


def cmd_saves(args):
    saves = list_saves()
    if not saves:
        print("No OOTP saves found.")
        return
    print(f"{'Save':28} {'OOTP':5} {'Last played':17} {'HTML reports':17} CSV dump")
    for s in saves:
        f = lambda t: t.strftime("%Y-%m-%d %H:%M") if t else "none"
        print(f"{s.name:28} {s.version:5} {f(s.last_played):17} {f(s.html_time):17} {f(s.csv_time)}")


def cmd_build(args):
    t0 = time.time()
    save = resolve_save(args.save)
    print(f"Save: {save.name} (OOTP {save.version})")
    from . import autoupdate as _A
    _A.ensure_on(quiet=getattr(args, "quiet_end", False))
    source = args.source
    if source == "auto":
        if save.html_dir and save.html_time:
            source = "html"  # the reports are the base; a newer CSV dump is layered on top below
        elif save.csv_dir:
            source = "csv"
        else:
            sys.exit(f"No OOTP reports or CSV dump found for {save.name}.\n{DUMP_HELP}{DUMP_HELP_CSV}")
    slug = args.slug or save.slug
    data = ROOT / "data" / slug
    cfg = load_config(slug)
    if args.model:
        cfg["model"] = args.model
    if getattr(args, "team", None):
        cfg["my_team"] = args.team
    if source == "html":
        if not save.html_time:
            sys.exit(f"{save.name} has only partial OOTP reports (no league index page yet). In OOTP, press "
                     "Create Reports (Create Reports & FTP Upload) for this save once, then try again.")
        print(f"  Source: OOTP HTML reports (updated {save.html_time:%Y-%m-%d %H:%M})")
        from .html_incremental import catch_up, mark_full_import
        if import_html_reports(save.html_dir, data / "league.db", force=args.reimport):
            mark_full_import(data / "league.db", save.html_dir)
        else:
            catch_up(save.html_dir, data / "league.db")
        _layer_csv(save, data)
    else:
        print("  Source: CSV dump")
        fresh = import_csv_dir(save.csv_dir, data / "league.db", force=args.reimport)
        # OOTP keeps writing each sim day's box scores (online-league mode, or after any Create Reports): add the ones
        # newer than the dump, so games, recaps and standings move forward between dumps
        from .saves import box_dir
        bd = box_dir(save)
        if bd:
            from .html_incremental import catch_up, start_after
            if fresh and save.csv_time:
                start_after(data / "league.db", save.csv_time.timestamp())
            catch_up(bd, data / "league.db")
        _layer_csv(save, data, base_csv=True)  # a newer MS Access dump: contracts, extensions, rosters, injuries
        if bd:
            try:  # the box scores give this season's counting stats but not WAR; a newer MS Access dump has it
                from . import access_dump
                acc = access_dump.find_dir(save.path)
                if acc and (access_dump.stamp(acc) or 0) > save.csv_time.timestamp():
                    access_dump.fill_season_values(acc, data / "league.db", _season_of(data / "league.db"))
            except Exception as e:
                print(f"  ! couldn't read this season's WAR from the MS Access dump: {type(e).__name__}: {e}")

    if cfg.get("save_files", True) and not getattr(args, "no_save_files", False):
        # bring stats, game logs, schedule, results and news up to the save's own date from its .dat files
        try:
            from .ootpdat import sync as dat_sync
            dat_sync.apply(save.path, data / "league.db")
        except Exception as e:
            print(f"  ! couldn't read the save files: {type(e).__name__}: {e}")

    if str(save.version).isdigit():  # which OOTP wrote the save: newer versions export more (Statcast data in 27)
        try:
            con = sqlite3.connect(data / "league.db")
            con.execute("create table if not exists _meta(key text primary key, value text)")
            con.execute("insert or replace into _meta values('ootp_version', ?)", (str(save.version),))
            con.commit()
            con.close()
        except sqlite3.Error:
            pass
    league = League(data / "league.db", league_id=args.league, my_team=cfg.get("my_team") or save.name)
    print(f"  League: {league.name} ({len(league.team_ids)} teams), season {league.season}, date {league.today}")
    if league.human_team_id:
        print(f"  Your team: {league.team(league.human_team_id)['full']} (gets extra coverage)")
    staff = Staff(league, cfg.get("staff"))
    finder = StoryFinder(league, staff, cfg)
    stories = finder.find()
    print(f"  Found {len(stories)} stories")

    use_ai = (cfg.get("writing") == "ai" or getattr(args, "ai", False)) and not args.no_ai
    if use_ai and not (os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN")
                       or (Path.home() / ".config" / "anthropic").exists()):
        print("  No ANTHROPIC_API_KEY set, so using templates instead of AI writing. "
              "Set the key (or pass --no-ai to silence this).")
        use_ai = False
    writer = Writer(data / "articles.json", league.name, cfg, use_ai)
    articles = writer.write_all(stories, max_new=args.max_articles or cfg["max_articles"], rewrite=args.rewrite)
    if writer.usage["calls"]:
        print(f"  Claude usage: {writer.usage['calls']} calls, {writer.usage['input']:,} in / "
              f"{writer.usage['output']:,} out tokens, about ${writer.cost():.2f}")

    print(f"  {len(articles)} articles in the archive")
    out = SITE_DIR / slug
    SiteBuilder(league, staff, articles, finder, out, cfg, save=save).build()
    from . import saves_index
    saves_index.record(out.parent, slug, save.name, league=league.name, season=league.season, today=league.today,
                       team=league.team(league.human_team_id)["full"] if league.human_team_id else "")
    print(f"Done in {time.time() - t0:.0f}s.")
    if not getattr(args, "quiet_end", False):
        print(f"Open it with:\n  python -m pressbox serve \"{args.save}\"")
    return out


def cmd_serve(args):
    save = resolve_save(args.save)
    out = SITE_DIR / (args.slug or save.slug)
    if not (out / "index.html").exists():
        sys.exit(f"Nothing built yet for {save.name}. Run: python -m pressbox build \"{args.save}\"")
    from . import saves_index
    saves_index.refresh(out.parent)
    # serve the whole site folder, so the header's save switcher can reach every built save
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(out.parent))
    socketserver.TCPServer.allow_reuse_address = True
    with socketserver.TCPServer(("127.0.0.1", args.port), handler) as httpd:
        url = f"http://localhost:{args.port}/{out.name}/"
        print(f"Serving {save.name} at {url} (all saves: http://localhost:{args.port}/) (Ctrl+C to stop)")
        if not args.no_open:
            webbrowser.open(url)
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass


def cmd_watch(args):
    """Rebuild whenever OOTP rewrites the save's HTML reports (after each sim day), and serve the site."""
    import threading
    from .html_import import report_stamp
    save = resolve_save(args.save)
    if not save.html_dir:
        sys.exit(f"{save.name} has no HTML reports yet. Turn on OOTP's online-league reports for it first.")
    out = SITE_DIR / (args.slug or save.slug)
    if not args.no_serve:
        out.mkdir(parents=True, exist_ok=True)
        class Quiet(http.server.SimpleHTTPRequestHandler):
            def log_message(self, *a):
                pass
        handler = functools.partial(Quiet, directory=str(out.parent))
        socketserver.TCPServer.allow_reuse_address = True
        httpd = socketserver.ThreadingTCPServer(("127.0.0.1", args.port), handler)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        print(f"Serving at http://localhost:{args.port}/{out.name}/ (all saves: http://localhost:{args.port}/)")
    manifest = save.path / "import_export" / "reports_set_online_league_files.txt"
    built = None
    print(f"Watching {save.html_dir} (checks every {args.interval}s). Ctrl+C to stop.")
    try:
        while True:
            conf = ROOT / "data" / (args.slug or save.slug) / "press.json"
            stamp = (report_stamp(save.html_dir), conf.stat().st_mtime if conf.exists() else 0,
                     (ROOT / "press.json").stat().st_mtime if (ROOT / "press.json").exists() else 0)
            age = time.time() - max((p.stat().st_mtime for p in (manifest, save.html_dir / "index.html") if p.exists()), default=0)
            if stamp != built and age >= args.settle:
                why = "New reports from OOTP" if built is None or stamp[0] != built[0] else "Settings changed"
                print(f"\n[{time.strftime('%H:%M')}] {why}, rebuilding ...")
                try:
                    cmd_build(argparse.Namespace(save=args.save, no_ai=args.no_ai, ai=args.ai, max_articles=args.max_articles,
                                                 model=None, rewrite=False, reimport=False, league=None,
                                                 slug=args.slug, source="html", team=None, quiet_end=True))
                    built = stamp
                except (Exception, SystemExit) as e:
                    print(f"  Build failed: {e}. Will retry on the next change.")
                    built = stamp
            time.sleep(args.interval)
    except KeyboardInterrupt:
        print("Stopped.")


def _utf8_mode():
    """Windows reads and writes files in its old code page unless Python runs in UTF-8 mode; restart in it."""
    if os.name == "nt" and not sys.flags.utf8_mode and not getattr(sys, "frozen", False) and not os.environ.get("PRESSBOX_NO_REEXEC"):
        import subprocess
        env = dict(os.environ, PRESSBOX_NO_REEXEC="1")
        raise SystemExit(subprocess.call([sys.executable, "-X", "utf8", "-m", "pressbox", *sys.argv[1:]], env=env))


def main(argv=None):
    if argv is None:
        _utf8_mode()
        if paths.FROZEN:  # the packaged app: double-click starts the app; "--background" is how login starts it
            argv = sys.argv[1:]
            if not argv or argv[0].startswith("-psn"):
                argv = ["app"]
            elif argv[0] == "--background":
                argv = ["app", "--background"]
    ap = argparse.ArgumentParser(prog="pressbox", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("saves", help="list OOTP saves").set_defaults(fn=cmd_saves)
    b = sub.add_parser("build", help="build the site for a save")
    b.add_argument("save", help="save name (partial is fine) or a path to a .lg folder / CSV folder")
    b.add_argument("--no-ai", action="store_true", help="templates only, no API calls")
    b.add_argument("--ai", action="store_true", help="write with the Claude API even if press.json says templates")
    b.add_argument("--max-articles", type=int, help="max new AI articles this run (default 25)")
    b.add_argument("--model", help="Claude model id (default claude-opus-5-5)")
    b.add_argument("--rewrite", action="store_true", help="rewrite current stories even if already written")
    b.add_argument("--reimport", action="store_true", help="re-import the CSVs even if unchanged")
    b.add_argument("--league", type=int, help="league_id to cover (default: your team's league)")
    b.add_argument("--source", choices=["auto", "html", "csv"], default="auto",
                   help="read OOTP's HTML reports or a CSV dump (default: whichever is newer)")
    b.add_argument("--team", help="favorite team for this build (to change it for good, use the team command)")
    b.add_argument("--no-save-files", action="store_true",
                   help="don't read the save's own .dat files (only the reports or dumps)")
    b.add_argument("--slug", help=argparse.SUPPRESS)
    b.set_defaults(fn=cmd_build)
    tm = sub.add_parser("team", help="show or change a save's favorite team")
    tm.add_argument("save")
    tm.add_argument("team", nargs="?", help="team name, nickname or abbreviation (omit to list teams)")
    tm.add_argument("--slug", help=argparse.SUPPRESS)
    tm.set_defaults(fn=cmd_team)
    mn = sub.add_parser("menu", help="interactive menu: pick a save, favorite team and what to do")
    mn.set_defaults(fn=lambda a: __import__("pressbox.menu", fromlist=["run"]).run())
    w = sub.add_parser("watch", help="rebuild automatically whenever OOTP updates its reports, and serve the site")
    w.add_argument("save")
    w.add_argument("--port", type=int, default=8000)
    w.add_argument("--interval", type=int, default=60, help="seconds between checks (default 60)")
    w.add_argument("--settle", type=int, default=90, help="wait until OOTP has stopped writing for this many seconds")
    w.add_argument("--no-ai", action="store_true")
    w.add_argument("--ai", action="store_true")
    w.add_argument("--max-articles", type=int)
    w.add_argument("--no-serve", action="store_true")
    w.add_argument("--slug", help=argparse.SUPPRESS)
    w.set_defaults(fn=cmd_watch)
    au = sub.add_parser("auto", help="background updates for several saves, started at login")
    au.add_argument("action", choices=["add", "remove", "on", "off", "status"])
    au.add_argument("save", nargs="*")
    au.set_defaults(fn=lambda a: __import__("pressbox.autoupdate", fromlist=["cmd_auto"]).cmd_auto(a))
    wb = sub.add_parser("web", help="serve every site at http://localhost:8000 (normally started by `auto on`)")
    wb.add_argument("--port", type=int, default=None)
    wb.set_defaults(fn=lambda a: __import__("pressbox.autoupdate", fromlist=["web"]).web(a.port))
    dm = sub.add_parser("daemon", help="the background updater itself (normally started by `auto on`)")
    dm.add_argument("--interval", type=int, default=60)
    dm.add_argument("--settle", type=int, default=90)
    dm.add_argument("--no-serve", action="store_true")
    dm.set_defaults(fn=lambda a: __import__("pressbox.autoupdate", fromlist=["daemon"]).daemon(a.interval, a.settle, not a.no_serve))
    s = sub.add_parser("serve", help="view a built site in your browser")
    s.add_argument("save")
    s.add_argument("--port", type=int, default=8000)
    s.add_argument("--no-open", action="store_true")
    s.add_argument("--slug", help=argparse.SUPPRESS)
    s.set_defaults(fn=cmd_serve)
    ap_ = sub.add_parser("app", help="run Press Box as an app: serve every site, rebuild after each sim day, open the dashboard")
    ap_.add_argument("--background", action="store_true", help="don't open the browser")
    ap_.add_argument("--port", type=int, default=None)
    ap_.set_defaults(fn=lambda a: __import__("pressbox.app", fromlist=["run"]).run(open_browser=not a.background, port=a.port))
    args = ap.parse_args(argv)
    if not args.cmd:  # no command: the interactive menu
        from .menu import run
        return run()
    args.fn(args)


if __name__ == "__main__":
    main()
