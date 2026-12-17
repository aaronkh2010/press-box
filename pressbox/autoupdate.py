"""Background auto-update: keep several saves' sites current without a window open.

    python -m pressbox auto remove "Marlins"       # stop updating one (every save is included by default)
    python -m pressbox auto add "Marlins"          # include it again
    python -m pressbox auto on                     # start now and at every login (macOS LaunchAgent)
    python -m pressbox auto off                    # stop and don't start at login
    python -m pressbox auto status                 # what's included, whether it's running, recent log

The background process (`python -m pressbox daemon`) checks each included save every minute. When OOTP has
written new reports (after a sim day) and stopped writing for a moment, it rebuilds that save's site. It also
serves every built site at http://localhost:8000/ (each save under /<save>/, with the ⇄ switcher in the header).
Every OOTP save is included by default, including saves you create later; the ones you've left out are listed in
press.json at the top of the Press Box folder ("auto_update_exclude"). Set "auto_update_all": false there to go back to
an explicit list ("auto_update").
"""
from __future__ import annotations

from .compat import fmt

import argparse
import functools
import http.server
import json
import os
import plistlib
import socketserver
import subprocess
import sys
import threading
import time
from pathlib import Path

LABEL = "com.pressbox.autoupdate"
PLIST = Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"
WEB_LABEL = "com.pressbox.web"
WEB_PLIST = Path.home() / "Library" / "LaunchAgents" / f"{WEB_LABEL}.plist"


def _root():
    from . import __main__ as cli
    return cli.ROOT


def _sites():
    from . import paths
    return paths.SITES


def _code_root():
    from . import paths
    return paths.CODE_ROOT


def log_path() -> Path:
    return _root() / "data" / "autoupdate.log"


def _settings() -> dict:
    from . import settings_store
    return settings_store.load()


def _write_settings(**vals):
    from . import settings_store
    settings_store.update(**vals)


def excluded() -> list:
    return list(_settings().get("auto_update_exclude", []))


def everything() -> bool:
    """By default every OOTP save is kept up to date (new saves too); `auto remove` opts one out."""
    return bool(_settings().get("auto_update_all", True))


def included() -> list:
    if everything():
        from .saves import list_saves
        out = []
        for s in list_saves():
            if s.name not in out and s.name not in excluded():
                out.append(s.name)
        return out
    return list(_settings().get("auto_update", []))


def port() -> int:
    return int(_settings().get("auto_update_port", 8000))


def add(save_name: str):
    from .saves import resolve_save
    save = resolve_save(save_name)
    if save.name in excluded():
        _write_settings(auto_update_exclude=[n for n in excluded() if n != save.name])
    names = list(_settings().get("auto_update", []))
    if save.name not in names:
        names.append(save.name)
        _write_settings(auto_update=names)
    if not source_of(save):
        print(f"Note: {save.name} has no OOTP HTML reports or CSV dump yet. In OOTP, press Create Reports for it once "
              "(Create Reports & FTP Upload); Press Box will pick it up then.")
    return save


def remove(save_name: str):
    from .saves import resolve_save
    try:
        name = resolve_save(save_name).name
    except SystemExit:
        name = save_name
    _write_settings(auto_update=[n for n in _settings().get("auto_update", []) if n != name])
    if name not in excluded():
        _write_settings(auto_update_exclude=excluded() + [name])


# ---------------------------------------------------------------------------- the background process
def source_of(save):
    """What a save's site is built from: OOTP's HTML reports, or failing that a CSV dump. None if it has neither."""
    if save.html_dir and save.html_time:
        return "html"
    if save.csv_dir and save.csv_time:
        return "csv"
    return None


def _box(save):
    from .saves import box_dir
    return box_dir(save)


def _stamp(save):
    from .html_import import report_stamp
    root = _root()
    conf = root / "data" / save.slug / "press.json"
    from .html_incremental import newest_box
    from .csv_overlay import dump_time
    from .access_dump import find_dir, stamp
    html = source_of(save) == "html"
    return (report_stamp(save.html_dir) if html else None, int(newest_box(_box(save))) if _box(save) else 0,
            int(max(dump_time(save.csv_dir) or 0, stamp(find_dir(save.path)) or 0)),
            conf.stat().st_mtime if conf.exists() else 0, _draft_stamp(save),
            (root / "press.json").stat().st_mtime if (root / "press.json").exists() else 0, _code_stamp(),
            _dat_stamp(save, conf))


def _dat_stamp(save, conf):
    """The save files themselves (on unless a save's or the main press.json sets "save_files": false)."""
    try:
        on = True
        for p in (_root() / "press.json", conf):  # the save's own setting wins
            if p.exists():
                on = json.loads(p.read_text()).get("save_files", on)
        if not on:
            return 0
        from .ootpdat.sync import stamp
        return int(stamp(save.path))
    except (OSError, ValueError):
        return 0


def _draft_stamp(save):
    """OOTP's draft-screen export (order, picks so far, signability)."""
    from .draft_files import FILES
    ts = [(save.path / "import_export" / f).stat().st_mtime for f in FILES if (save.path / "import_export" / f).exists()]
    if save.html_dir:  # the draft log page, rewritten when it's viewed in the game
        ts += [f.stat().st_mtime for f in (Path(save.html_dir) / "leagues").glob("league_*_draft_log_*.html")]
    return int(max(ts)) if ts else 0


def _code_stamp():
    """Changes when Press Box itself is updated, so every site is rebuilt with the new writers."""
    from . import __version__, paths
    if paths.FROZEN:  # the packaged app has no source files to date: its version number marks an update
        return __version__
    pkg = Path(__file__).parent
    return int(max((p.stat().st_mtime for p in [*pkg.rglob("*.py"), *pkg.rglob("*.html"), *pkg.rglob("*.css"), *pkg.rglob("*.js")]), default=0))


def _settled(save, settle):
    manifest = save.path / "import_export" / "reports_set_online_league_files.txt"
    from .html_incremental import newest_box
    from .access_dump import find_dir
    acc = find_dir(save.path)
    csv_files = (list(save.csv_dir.glob("*.csv")) if save.csv_dir else []) + (list(acc.glob("*.sql")) if acc else [])  # wait for OOTP to finish writing a dump
    html = source_of(save) == "html"
    extra = [save.html_dir / "index.html"] if html else []
    dat = [save.path / "players.dat", save.path / "world.dat"] if _dat_stamp(save, _root() / "data" / save.slug / "press.json") else []
    last = max([p.stat().st_mtime for p in (manifest, *extra, *csv_files, *dat) if p.exists()] + ([newest_box(_box(save))] if _box(save) else []))
    return time.time() - last >= settle


def _serve(site: Path, p: int):
    """Serve every site on port p. If the port is busy (say, an old watch window), keep retrying in the background."""
    def run():
        warned = False
        while True:
            try:
                httpd = make_server(site, p)
            except OSError as e:
                if not warned:
                    print(f"Port {p} is busy ({e}); will keep trying. Sites still rebuild meanwhile.", flush=True)
                    warned = True
                time.sleep(20)
                continue
            print(f"Serving all sites at http://localhost:{p}/", flush=True)
            httpd.serve_forever()
    threading.Thread(target=run, daemon=True).start()


APP_MODE = False          # True inside the packaged app: one process serves the sites and runs the updater
QUIT = threading.Event()  # set by the dashboard's Quit button (app mode)


def _local_host(h: str) -> bool:
    host = (h or "").rsplit(":", 1)[0].strip("[]").lower()
    return host in ("localhost", "127.0.0.1", "::1")


def handler_class(site: Path):
    """Serves the built sites plus the small JSON API behind the dashboard (add.html)."""
    class Handler(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *a, **kw):
            super().__init__(*a, directory=str(site), **kw)

        def log_message(self, *a):
            pass

        def _json(self, code, obj):
            body = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            route, _, query = self.path.partition("?")
            if route.startswith("/api/"):
                if not _local_host(self.headers.get("Host")):  # no DNS-rebinding tricks from other sites
                    return self._json(403, dict(error="forbidden"))
                try:
                    if route == "/api/ping":
                        return self._json(200, dict(pressbox=True, app=APP_MODE))
                    if route == "/api/saves":
                        return self._json(200, saves_status())
                    if route == "/api/settings":
                        return self._json(200, settings_view())
                    if route == "/api/publish-status":
                        from . import publish
                        return self._json(200, publish.status())
                    if route == "/api/teams":
                        from urllib.parse import parse_qs
                        return self._json(200, teams_for((parse_qs(query).get("name") or [""])[0]))
                    return self._json(404, dict(error="unknown"))
                except (Exception, SystemExit) as e:
                    return self._json(500, dict(error=f"{type(e).__name__}: {e}"))
            return super().do_GET()

        def do_POST(self):
            # only the dashboard can call these: browsers won't send this header cross-site without asking first
            if self.headers.get("X-PressBox") != "1" or not _local_host(self.headers.get("Host")):
                return self._json(403, dict(error="forbidden"))
            try:
                n = int(self.headers.get("Content-Length") or 0)
                data = json.loads(self.rfile.read(n) or b"{}")
                name = str(data.get("name") or "")
                act = self.path.split("?")[0]
                if act == "/api/include":
                    add(name)
                elif act == "/api/exclude":
                    remove(name)
                elif act == "/api/build":
                    request_build(name)
                elif act == "/api/settings":
                    return self._json(200, change_settings(data))
                elif act == "/api/save-settings":
                    return self._json(200, change_save_settings(name, data))
                elif act == "/api/publish":
                    from . import publish
                    return self._json(200, publish.start())
                elif act == "/api/quit" and APP_MODE:
                    QUIT.set()
                    return self._json(200, dict(ok=True))
                else:
                    return self._json(404, dict(error="unknown action"))
                return self._json(200, saves_status())
            except (Exception, SystemExit) as e:
                return self._json(400, dict(error=str(e)))
    return Handler


class _Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = os.name != "nt"  # on Windows this would let a second copy grab the same port
    daemon_threads = True


def make_server(site: Path, p: int):
    site.mkdir(parents=True, exist_ok=True)
    return _Server(("127.0.0.1", p), handler_class(site))


def settings_view() -> dict:
    from . import login_item, paths, publish, settings_store
    s = settings_store.load()
    pub = dict(s.get("publish") or {})
    pub["token_set"] = bool(settings_store.secret("github_token"))
    pub.pop("token", None)
    return dict(writing=s.get("writing", "templates"), api_key_set=bool(settings_store.secret("anthropic_api_key")
                                                                       or os.environ.get("ANTHROPIC_API_KEY")),
                ootp_folders=s.get("ootp_folders", []), start_at_login=login_item.enabled() if login_item.supported() else False,
                can_start_at_login=login_item.supported() and (APP_MODE or paths.FROZEN), publish=pub,
                publish_status=publish.status(), app=APP_MODE, home=str(paths.HOME))


def change_settings(data: dict) -> dict:
    from . import login_item, settings_store
    vals = {}
    if data.get("writing") in ("templates", "ai"):
        vals["writing"] = data["writing"]
    if isinstance(data.get("ootp_folders"), list):
        vals["ootp_folders"] = [str(x) for x in data["ootp_folders"] if str(x).strip()]
    if data.get("api_key"):
        settings_store.set_secret("anthropic_api_key", data["api_key"].strip())
        os.environ["ANTHROPIC_API_KEY"] = data["api_key"].strip()
    if isinstance(data.get("publish"), dict):
        pub = dict(data["publish"])
        tok = pub.pop("token", None)
        if tok:
            settings_store.set_secret("github_token", tok.strip())
        keep = {k: pub[k] for k in ("repo", "auto", "images", "every_minutes", "saves") if k in pub}
        if keep:
            vals["publish"] = keep
    if vals:
        settings_store.update(**vals)
    if "start_at_login" in data and login_item.supported() and (APP_MODE or __import__("pressbox.paths").paths.FROZEN):
        (login_item.enable if data["start_at_login"] else login_item.disable)()
    return settings_view()


def teams_for(name: str) -> dict:
    """The favorite-team choices for a built save."""
    from . import __main__ as cli
    from .saves import resolve_save
    from .league import League
    save = resolve_save(name)
    db = cli.ROOT / "data" / save.slug / "league.db"
    if not db.exists():
        return dict(error="Build this save once first, then pick a favorite team.")
    cfg = cli.load_config(save.slug)
    L = League(db, my_team=cfg.get("my_team") or save.name)
    teams = sorted(L.team(t)["full"] for t in L.team_ids)
    cur = L.team(L.human_team_id)["full"] if L.human_team_id else "none"
    return dict(teams=teams, current=cur)


def change_save_settings(name: str, data: dict) -> dict:
    from . import __main__ as cli
    from .saves import resolve_save
    save = resolve_save(name)
    if "my_team" in data:
        cli.save_settings(save.slug, my_team=str(data["my_team"]) or "none")
    return dict(ok=True)


def web(p=None):
    """The web server on its own: a tiny process that only serves files, so updater restarts never take the site down."""
    p = p or port()
    site = _sites()
    warned = False
    while True:
        try:
            httpd = make_server(site, p)
        except OSError as e:
            if not warned:
                print(f"[{time.strftime('%Y-%m-%d %H:%M')}] Web: port {p} is busy ({e}); retrying every 5 seconds.", flush=True)
                warned = True
            time.sleep(5)
            continue
        print(f"[{time.strftime('%Y-%m-%d %H:%M')}] Web: serving all sites at http://localhost:{p}/ (pid {os.getpid()})", flush=True)
        warned = False
        try:
            httpd.serve_forever()
        except Exception as e:
            print(f"[{time.strftime('%Y-%m-%d %H:%M')}] Web: server stopped ({type(e).__name__}: {e}); restarting it.", flush=True)
        finally:
            httpd.server_close()
        time.sleep(1)


def _build_requests():
    return _root() / "data" / "build-requests.json"


def request_build(name):
    from .saves import resolve_save
    resolve_save(name)  # must exist
    f = _build_requests()
    cur = json.loads(f.read_text()) if f.exists() else []
    if name not in cur:
        cur.append(name)
    f.write_text(json.dumps(cur))


def _take_build_requests():
    f = _build_requests()
    if not f.exists():
        return []
    try:
        cur = json.loads(f.read_text())
    except ValueError:
        cur = []
    f.unlink(missing_ok=True)
    return cur


def _current_file():
    return _root() / "data" / "autoupdate-current.json"


def saves_status():
    """Every OOTP save Press Box can see, and what each one is waiting on (for the Add a save page)."""
    from .saves import list_saves
    saves = None
    for _ in range(3):  # macOS sometimes interrupts reads of OOTP's folder; just try again
        try:
            saves = list_saves()
            break
        except InterruptedError:
            time.sleep(0.3)
    saves = saves or []
    root = _root()
    ex = set(excluded())
    if not everything():
        inc = set(_settings().get("auto_update", []))
        ex |= {sv.name for sv in saves if sv.name not in inc}
    cur = {}
    try:
        cur = json.loads(_current_file().read_text()) if _current_file().exists() else {}
    except ValueError:
        pass
    queued = set(json.loads(_build_requests().read_text())) if _build_requests().exists() else set()
    out = []
    for sv in saves:
        meta = {}
        mf = _sites() / sv.slug / "pressbox-save.json"
        if mf.exists():
            try:
                meta = json.loads(mf.read_text())
            except ValueError:
                pass
        built = (_sites() / sv.slug / "index.html").exists()
        reports = bool(source_of(sv))
        if sv.name in ex:
            state = "skipped"
        elif cur.get("name") == sv.name:
            state = "building"
        elif not reports:
            state = "needs_reports"
        elif sv.name in queued:
            state = "queued"
        elif built:
            state = "ready"
        else:
            state = "waiting"
        out.append(dict(name=sv.name, version=sv.version, slug=sv.slug, state=state, built=built, reports=reports,
                        source=source_of(sv),
                        through=meta.get("today", ""), team=meta.get("team", ""),
                        last_played=fmt(sv.last_played, "%b %-d, %Y %-I:%M %p") if sv.last_played else ""))
    return dict(saves=out, updater=running(), enabled=_settings().get("auto_update_enabled") is not False)


def python_app() -> str:
    """The real Python app behind the venv, which is what macOS asks permission for."""
    real = Path(os.path.realpath(_python()))
    for parent in real.parents:
        if parent.suffix == ".app":
            return str(parent)
    app = real.parent.parent / "Resources" / "Python.app"
    return str(app if app.exists() else real)


def blocked() -> str:
    """If macOS won't let this process read OOTP's folder, say so (empty string when access is fine)."""
    import glob
    for base in glob.glob(str(Path.home() / "Library/Containers/com.ootpdevelopments.ootp*")):
        try:
            os.listdir(Path(base) / "Data")
        except PermissionError:
            from . import paths
            who = "Press Box" if paths.FROZEN else python_app()
            return (f"macOS is blocking access to OOTP's saves ({base}). Allow it: System Settings > Privacy & Security > "
                    f"Full Disk Access (or App Management / Files and Folders) > turn on {who}.")
        except OSError:
            pass
    return ""


def daemon(interval=60, settle=90, serve=True):
    global IN_DAEMON
    IN_DAEMON = True
    from . import __main__ as cli
    from .saves import resolve_save
    root = _root()
    print(f"[{time.strftime('%Y-%m-%d %H:%M')}] Press Box auto-update started (pid {os.getpid()})", flush=True)
    if serve:
        _serve(_sites(), port())
    built = {}
    fails = {}
    warned = set()
    was_blocked = False
    last_err = None
    code = _code_stamp()
    while True:
        if APP_MODE and QUIT.is_set():
            return
        if not APP_MODE and _code_stamp() != code:
            # Press Box was updated: exit so launchd restarts this process with the new code (and rebuilds)
            print(f"[{time.strftime('%Y-%m-%d %H:%M')}] Press Box was updated; restarting to load it.", flush=True)
            time.sleep(5)
            sys.exit(0)
        try:
            why = blocked()
            if why:
                if not was_blocked:
                    print("  " + why + "\n  (Checking again every minute; it starts working as soon as access is granted.)", flush=True)
                    was_blocked = True
                time.sleep(interval)
                continue
            if was_blocked:
                print(f"[{time.strftime('%Y-%m-%d %H:%M')}] Access to OOTP's saves is working now.", flush=True)
                was_blocked = False
            names = included()
            wanted = set(_take_build_requests())
            names += [n for n in wanted if n not in names]
            for name in names:
                try:
                    save = resolve_save(name)
                except SystemExit:
                    if name not in warned:
                        print(f"  Can't find a save named {name!r}; skipping it.", flush=True)
                        warned.add(name)
                    continue
                if not source_of(save):
                    if name not in warned:
                        print(f"  {name}: no OOTP HTML reports or CSV dump yet (press Create Reports in OOTP once); waiting.", flush=True)
                        warned.add(name)
                    continue
                try:
                    st = _stamp(save)
                except OSError as e:
                    if name not in warned:
                        print(f"  {name}: can't read the reports ({e}). macOS may be blocking access; see `auto status`.", flush=True)
                        warned.add(name)
                    continue
                if name in wanted:
                    built.pop(name, None)
                first = name not in built and name not in wanted
                if first and (_sites() / save.slug / "index.html").exists() and _last_built(save.slug) == repr(st):
                    built[name] = st  # already current from an earlier run
                    continue
                if not APP_MODE and _code_stamp() != code:
                    break
                if (st != built.get(name) and _settled(save, settle)) or name in wanted:
                    how = "build requested from the site" if name in wanted else ("new CSV dump, rebuilding" if source_of(save) == "csv" else "new reports, rebuilding")
                    print(f"\n[{time.strftime('%Y-%m-%d %H:%M')}] {save.name}: {how} ...", flush=True)
                    _current_file().write_text(json.dumps(dict(name=save.name, since=time.time())))
                    try:
                        cli.cmd_build(argparse.Namespace(save=str(save.path), no_ai=False, ai=False, max_articles=None,
                                                         model=None, rewrite=False, reimport=False, league=None,
                                                         slug=save.slug, source=source_of(save), team=None, quiet_end=True))
                        _mark_built(save.slug, st)
                        fails.pop(name, None)
                        try:
                            from . import publish
                            publish.note_built(save.slug)
                        except Exception:
                            pass
                    except (Exception, SystemExit) as e:
                        fails[name] = fails.get(name, 0) + 1
                        again = fails[name] < 3
                        print(f"  Build failed: {type(e).__name__}: {e}. " + ("Retrying in a minute." if again else "Will retry on the next change."), flush=True)
                    finally:
                        _current_file().unlink(missing_ok=True)
                    if fails.get(name):
                        if again:
                            continue
                    built[name] = st
                    sys.stdout.flush()
            try:
                from . import publish
                publish.tick(log=lambda m: print(m, flush=True))
            except Exception:
                pass
        except Exception as e:  # one bad pass (macOS interrupting a folder read, say) must never stop the service
            msg = f"{type(e).__name__}: {e}"
            if msg != last_err:
                print(f"[{time.strftime('%Y-%m-%d %H:%M')}] Skipped a check ({msg}); trying again in a minute.", flush=True)
                last_err = msg
        else:
            last_err = None
        # wait for the next check, but start right away when someone asks for a build from the site
        for _ in range(max(1, interval // 5)):
            if _build_requests().exists() or (APP_MODE and QUIT.is_set()):
                break
            time.sleep(5)


def _state_file():
    return _root() / "data" / "autoupdate-state.json"


def _last_built(slug):
    f = _state_file()
    return (json.loads(f.read_text()) if f.exists() else {}).get(slug)


def _mark_built(slug, st):
    f = _state_file()
    cur = json.loads(f.read_text()) if f.exists() else {}
    cur[slug] = repr(st)
    f.write_text(json.dumps(cur, indent=2))


# ---------------------------------------------------------------------------- start at login (launchd)
def _python() -> str:
    venv = _code_root() / ".venv" / "bin" / "python"
    return str(venv if venv.exists() else Path(sys.executable))


def _launchctl(*args):
    return subprocess.run(["launchctl", *args], capture_output=True, text=True)


def running() -> bool:
    if APP_MODE:
        return True
    if sys.platform != "darwin":
        return False
    r = _launchctl("print", f"gui/{os.getuid()}/{LABEL}")
    return r.returncode == 0 and "state = running" in r.stdout


def turn_on():
    if sys.platform != "darwin":
        sys.exit("Start-at-login is set up for macOS. Elsewhere, run `python -m pressbox daemon` from your startup programs.")
    root = _code_root()
    log_path().parent.mkdir(parents=True, exist_ok=True)
    # Start Python.app's own binary rather than the venv's python launcher: macOS judges Full Disk Access by the
    # program launchd starts, and Python.app is what people find and grant in System Settings. The venv's packages
    # come along via PYTHONPATH.
    exe, env = _python(), dict(PYTHONUNBUFFERED="1", PATH="/usr/bin:/bin:/usr/sbin:/sbin")
    app = Path(python_app())
    app_bin = app / "Contents" / "MacOS" / "Python"
    site = sorted((root / ".venv" / "lib").glob("python3*/site-packages"))
    if app.suffix == ".app" and app_bin.exists() and site:
        exe = str(app_bin)
        env.update(PYTHONPATH=os.pathsep.join([str(root)] + [str(x) for x in site]), PYTHONNOUSERSITE="1")
    # the site is served by its own small process, so the updater can restart (new code, a crash) without the site going down
    web_plist = dict(Label=WEB_LABEL, ProgramArguments=[exe, "-m", "pressbox", "web"],
                     WorkingDirectory=str(root), RunAtLoad=True, KeepAlive=True, ProcessType="Interactive", ThrottleInterval=5,
                     StandardOutPath=str(log_path()), StandardErrorPath=str(log_path()), EnvironmentVariables=env)
    plist = dict(Label=LABEL, ProgramArguments=[exe, "-m", "pressbox", "daemon", "--no-serve"],
                 WorkingDirectory=str(root), RunAtLoad=True, KeepAlive=True, ProcessType="Standard", Nice=5, ThrottleInterval=10,
                 StandardOutPath=str(log_path()), StandardErrorPath=str(log_path()), EnvironmentVariables=env)
    _install(WEB_LABEL, WEB_PLIST, web_plist, restart=not web_running())
    _install(LABEL, PLIST, plist)
    _write_settings(auto_update_enabled=True)


def _install(label, path, plist, restart=True):
    path.parent.mkdir(parents=True, exist_ok=True)
    same = path.exists() and plistlib.loads(path.read_bytes()) == plist
    if same and not restart:
        return
    _launchctl("bootout", f"gui/{os.getuid()}/{label}")
    with open(path, "wb") as f:
        plistlib.dump(plist, f)
    # launchd needs a moment after bootout before the same label can be bootstrapped again
    r = None
    for _ in range(20):
        r = _launchctl("bootstrap", f"gui/{os.getuid()}", str(path))
        if r.returncode == 0:
            break
        time.sleep(0.5)
    if r.returncode != 0:
        r2 = _launchctl("load", "-w", str(path))
        if r2.returncode != 0 and _launchctl("print", f"gui/{os.getuid()}/{label}").returncode != 0:
            sys.exit(f"launchctl couldn't start {label}: {r.stderr.strip() or r2.stderr.strip()}")


def web_running() -> bool:
    if sys.platform != "darwin":
        return False
    r = _launchctl("print", f"gui/{os.getuid()}/{WEB_LABEL}")
    return r.returncode == 0 and "state = running" in r.stdout


IN_DAEMON = False


def ensure_on(quiet=False):
    """Background updates are on by default: start the service unless someone turned it off with `auto off`."""
    from . import paths
    if IN_DAEMON or APP_MODE or paths.FROZEN or sys.platform != "darwin" or _settings().get("auto_update_enabled") is False:
        return
    if PLIST.exists() and running() and WEB_PLIST.exists() and web_running() and "--no-serve" in PLIST.read_text():
        return
    try:
        turn_on()
        if not quiet:
            print(f"Background updates are on: every save's site rebuilds after each sim day (http://localhost:{port()}/). "
                  "Turn off with: python -m pressbox auto off")
    except (SystemExit, Exception) as e:
        if not quiet:
            print(f"(Couldn't start background updates: {e})")


def turn_off():
    if sys.platform != "darwin":
        _write_settings(auto_update_enabled=False)
        return
    for label, path in ((LABEL, PLIST), (WEB_LABEL, WEB_PLIST)):
        _launchctl("bootout", f"gui/{os.getuid()}/{label}")
        if path.exists():
            path.unlink()
    _write_settings(auto_update_enabled=False)


def status_text(lines=12) -> str:
    out = []
    names = included()
    out.append(("Saves kept up to date (all saves by default): " if everything() else "Saves kept up to date: ")
               + (", ".join(names) if names else "none yet"))
    if excluded():
        out.append("Left out: " + ", ".join(excluded()) + '  (add one back with: python -m pressbox auto add "Name")')
    on = PLIST.exists()
    out.append(f"Background updates: {'on' if on else 'off'}" + (f" ({'running' if running() else 'not running'})" if on else ""))
    if on:
        out.append(f"Sites: http://localhost:{port()}/ (web server {'running' if web_running() else 'not running'})")
    lp = log_path()
    if lp.exists():
        tail = lp.read_text(errors="replace").splitlines()[-lines:]
        out.append(f"\nRecent log ({lp}):\n" + "\n".join("  " + t for t in tail))
    return "\n".join(out)


def cmd_auto(args):
    act = args.action
    if act == "add":
        if not args.save:
            sys.exit('Which save? e.g. python -m pressbox auto add "Angels Rebuild"')
        for name in args.save:
            s = add(name)
            print(f"Added {s.name}.")
        if not PLIST.exists():
            print("Turn on background updates with: python -m pressbox auto on")
        elif not running():
            turn_on()
        # a running updater re-reads the list every minute, so no restart (which would cut off a build)
    elif act == "remove":
        for name in args.save or []:
            remove(name)
            print(f"Removed {name}.")
    elif act == "on":
        if not included():
            sys.exit('No saves added yet. First: python -m pressbox auto add "Your Save"')
        turn_on()
        print(f"Background updates are on: {', '.join(included())}.\n"
              f"They start by themselves at login. Sites: http://localhost:{port()}/  Log: {log_path()}")
    elif act == "off":
        turn_off()
        print("Background updates are off and won't start at login.")
    print()
    print(status_text())
