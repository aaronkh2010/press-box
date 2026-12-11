"""Publish built sites to GitHub Pages: a free public website at https://<you>.github.io/<repository>/.

Only files that changed since the last publish are uploaded. Each publish replaces the gh-pages branch with a
single fresh commit, so the repository doesn't grow with every sim day. Uses GitHub's REST API directly
(no git needed): blobs go inline in tree requests, in batches of a few megabytes.

Settings (press.json, "publish"): repo, saves (slugs to publish), auto, every_minutes, images.
The token lives in secrets.json ("github_token").
"""
from __future__ import annotations

import base64
import hashlib
import html
import json
import re
import ssl
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from . import paths, settings_store

API = "https://api.github.com"
BRANCH = "gh-pages"
BATCH_BYTES = 2_500_000
TEXT_EXT = {".html", ".js", ".css", ".json", ".txt", ".svg", ".xml"}
IMG_RX = re.compile(r'<img\b[^>]*\bsrc="[^"]*static/img/[^"]*"[^>]*>')

_lock = threading.Lock()
_status = {}
_pending = {"since": None}


class PublishError(Exception):
    pass


def status() -> dict:
    st = dict(_status)
    if not st:
        s = _state()
        if s.get("url"):
            st = dict(state="idle", message=f"Last published {s.get('when', '')}.", url=s["url"])
    return st


def _set(state, message, **kw):
    _status.clear()
    _status.update(state=state, message=message, **kw)


def _ctx():
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


def _req(method, path, token, body=None, ok404=False):
    url = path if path.startswith("http") else API + path
    data = json.dumps(body).encode() if body is not None else None
    for attempt in range(8):
        r = urllib.request.Request(url, data=data, method=method, headers={
            "Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "PressBox", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(r, timeout=120, context=_ctx()) as resp:
                raw = resp.read()
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as e:
            txt = e.read().decode("utf-8", "replace")
            if e.code == 404 and ok404:
                return None
            limited = e.code == 429 or (e.code == 403 and ("rate limit" in txt.lower() or e.headers.get("Retry-After")))
            if limited or e.code >= 500:
                wait = int(e.headers.get("Retry-After") or 0) or (60 if limited else 5 * (attempt + 1))
                _set("running", f"GitHub asked us to slow down; continuing in {wait} seconds ...", **{k: v for k, v in _status.items() if k == "url"})
                time.sleep(wait)
                continue
            if e.code == 401:
                raise PublishError("GitHub rejected the token (401). Check it hasn't expired and paste it again.")
            try:
                msg = json.loads(txt).get("message", txt)
            except ValueError:
                msg = txt
            raise PublishError(f"GitHub said {e.code} for {method} {path.split('?')[0]}: {msg}")
        except urllib.error.URLError as e:
            if attempt >= 3:
                raise PublishError(f"Couldn't reach GitHub ({e.reason}). Check your internet connection.")
            time.sleep(5)
    raise PublishError("GitHub kept refusing requests; try again later.")


def _cfg() -> dict:
    return dict(settings_store.load().get("publish") or {})


def _state_file() -> Path:
    return paths.DATA / "publish-state.json"


def _state() -> dict:
    try:
        return json.loads(_state_file().read_text(encoding="utf-8")) if _state_file().exists() else {}
    except ValueError:
        return {}


def _blob_sha(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def _landing(saves: list) -> str:
    rows = "\n".join(f'<li><a href="{html.escape(s["slug"])}/index.html"><strong>{html.escape(s["name"])}</strong></a>'
                     f'<span>{html.escape(" · ".join(str(x) for x in (s.get("league"), s.get("season"), s.get("today") and "through " + s["today"]) if x))}</span></li>'
                     for s in saves)
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Press Box</title>
<style>
body {{ font-family: -apple-system, "Segoe UI", system-ui, sans-serif; background: #f4f5f7; margin: 0; color: #111; }}
header {{ background: #0b1f3a; color: #fff; padding: 18px 24px; font-weight: 700; font-size: 20px; }}
main {{ max-width: 720px; margin: 32px auto; padding: 0 16px; }} ul {{ list-style: none; padding: 0; }}
li {{ background: #fff; border-radius: 10px; margin: 10px 0; box-shadow: 0 1px 3px rgba(0,0,0,.08); }}
li a {{ display: block; padding: 14px 18px 2px; color: #0b1f3a; text-decoration: none; font-size: 18px; }}
li span {{ display: block; padding: 0 18px 14px; color: #666; font-size: 13px; }}
</style></head><body><header>Press Box</header><main><ul>
{rows}
</ul><p style="color:#888;font-size:12px">Generated from Out of the Park Baseball saves with Press Box.</p></main></body></html>
"""


def collect(cfg: dict) -> dict:
    """{path in the repo: bytes} for every published file."""
    from .saves_index import built_saves
    want = list(cfg.get("saves") or [])
    saves = [s for s in built_saves(paths.SITES) if s["slug"] in want]
    if not saves:
        raise PublishError("No sites picked for publishing yet. Tick \"Publish online\" next to a save (it has to be built first).")
    images = bool(cfg.get("images"))
    files = {".nojekyll": b"", "index.html": _landing(saves).encode("utf-8"),
             "saves.js": ("window.PB_SAVES = " + json.dumps([dict(slug=s["slug"], name=s["name"]) for s in saves]) + ";\n").encode("utf-8")}
    for s in saves:
        root = paths.SITES / s["slug"]
        for f in root.rglob("*"):
            if not f.is_file():
                continue
            rel = f.relative_to(paths.SITES).as_posix()
            if not images and "/static/img/" in rel:
                continue
            data = f.read_bytes()
            if not images and f.suffix == ".html":
                data = IMG_RX.sub("", data.decode("utf-8")).encode("utf-8")
            files[rel] = data
    return files


def _remote_files(owner, repo, token, tree_sha) -> dict:
    t = _req("GET", f"/repos/{owner}/{repo}/git/trees/{tree_sha}?recursive=1", token)
    if t.get("truncated"):
        return {}
    return {e["path"]: e["sha"] for e in t.get("tree", []) if e.get("type") == "blob"}


def publish(log=print) -> dict:
    """Publish now. Returns the status dict (url, message)."""
    if not _lock.acquire(blocking=False):
        return dict(state="running", message="A publish is already running.")
    try:
        _set("running", "Getting ready to publish ...")
        cfg = _cfg()
        token = settings_store.secret("github_token")
        repo = re.sub(r"[^A-Za-z0-9._-]+", "-", (cfg.get("repo") or "").strip()).strip("-")
        if not token:
            raise PublishError("Add a GitHub token first (see PUBLISHING.md).")
        if not repo:
            raise PublishError("Pick a repository name first, e.g. ootp-press-box.")
        me = _req("GET", "/user", token)
        owner = me["login"]
        r = _req("GET", f"/repos/{owner}/{repo}", token, ok404=True)
        if r is None:
            _set("running", f"Creating the repository {owner}/{repo} ...")
            _req("POST", "/user/repos", token, dict(name=repo, description="OOTP news site made with Press Box",
                                                     private=False, auto_init=True, has_issues=False, has_wiki=False))
            time.sleep(3)
        elif r.get("private"):
            raise PublishError(f"{owner}/{repo} is a private repository. GitHub Pages on a free account needs a public one: pick another name.")
        _set("running", "Reading your site ...")
        files = collect(cfg)
        total = sum(len(v) for v in files.values())
        if total > 950_000_000:
            raise PublishError(f"That's {total / 1e9:.2f} GB, over GitHub Pages' 1 GB limit. Publish fewer saves, or leave images off.")
        new = {p: _blob_sha(d) for p, d in files.items()}
        st = _state()
        old, base = {}, None
        ref = _req("GET", f"/repos/{owner}/{repo}/git/ref/heads/{BRANCH}", token, ok404=True)
        if ref:
            commit = _req("GET", f"/repos/{owner}/{repo}/git/commits/{ref['object']['sha']}", token)
            base = commit["tree"]["sha"]
            if st.get("repo") == f"{owner}/{repo}" and st.get("tree") == base:
                old = st.get("files") or {}
            else:
                old = _remote_files(owner, repo, token, base)
                if not old:
                    base = None  # couldn't list it: upload everything into a fresh tree
        changed = [p for p in new if old.get(p) != new[p]]
        deleted = [p for p in old if p not in new] if base else []
        if not changed and not deleted and base:
            url = st.get("url") or ""
            _set("done", "Already up to date: nothing changed since the last publish.", url=url)
            return status()
        # tree batches: text inline, binaries as blobs first
        entries, size, done, n = [], 0, 0, len(changed) + len(deleted)
        sent_bytes = sum(len(files[p]) for p in changed)

        def flush():
            nonlocal base, entries, size
            if not entries:
                return
            body = dict(tree=entries)
            if base:
                body["base_tree"] = base
            base = _req("POST", f"/repos/{owner}/{repo}/git/trees", token, body)["sha"]
            entries, size = [], 0
            time.sleep(0.8)  # GitHub limits content-creating requests to about 80 a minute

        for p in changed:
            data = files[p]
            text = None
            if Path(p).suffix in TEXT_EXT or p == ".nojekyll":
                try:
                    text = data.decode("utf-8")
                except UnicodeDecodeError:
                    text = None
            if text is not None:
                entries.append(dict(path=p, mode="100644", type="blob", content=text))
            else:
                b = _req("POST", f"/repos/{owner}/{repo}/git/blobs", token,
                         dict(content=base64.b64encode(data).decode(), encoding="base64"))
                entries.append(dict(path=p, mode="100644", type="blob", sha=b["sha"]))
            size += len(data) + 200
            done += 1
            if size >= BATCH_BYTES or len(entries) >= 2000:
                flush()
                _set("running", f"Uploading: {done:,} of {n:,} changed files ({sent_bytes / 1e6:.0f} MB in all) ...")
        for p in deleted:
            entries.append(dict(path=p, mode="100644", type="blob", sha=None))
            done += 1
            if len(entries) >= 2000:
                flush()
        flush()
        c = _req("POST", f"/repos/{owner}/{repo}/git/commits", token,
                 dict(message=f"Press Box update: {len(changed):,} files changed, {len(deleted):,} removed", tree=base, parents=[]))
        if ref:
            _req("PATCH", f"/repos/{owner}/{repo}/git/refs/heads/{BRANCH}", token, dict(sha=c["sha"], force=True))
        else:
            _req("POST", f"/repos/{owner}/{repo}/git/refs", token, dict(ref=f"refs/heads/{BRANCH}", sha=c["sha"]))
        pages = _req("GET", f"/repos/{owner}/{repo}/pages", token, ok404=True)
        if pages is None:
            _set("running", "Turning on GitHub Pages for the repository ...")
            try:
                pages = _req("POST", f"/repos/{owner}/{repo}/pages", token, dict(source=dict(branch=BRANCH, path="/")))
            except PublishError as e:
                raise PublishError(f"Uploaded, but couldn't turn on GitHub Pages ({e}). In the repository on github.com: "
                                   f"Settings > Pages > Branch: {BRANCH} > Save.")
        url = (pages or {}).get("html_url") or f"https://{owner}.github.io/{repo}/"
        paths.DATA.mkdir(parents=True, exist_ok=True)
        _state_file().write_text(json.dumps(dict(repo=f"{owner}/{repo}", tree=base, files=new, url=url,
                                                 when=time.strftime("%Y-%m-%d %H:%M")), indent=0), encoding="utf-8")
        first = not ref
        _set("done", f"Published {len(changed):,} changed file{'' if len(changed) == 1 else 's'}." + (" GitHub takes a minute or two to put a new site online the first time."
                                                                   if first else " The site updates in a minute or so."), url=url)
        _pending["since"] = None
        log(f"  Published to {url} ({len(changed)} changed, {len(deleted)} removed)")
        return status()
    except PublishError as e:
        _set("error", str(e))
        log(f"  Publish failed: {e}")
        return status()
    except Exception as e:  # never take the app down
        _set("error", f"Publish failed: {type(e).__name__}: {e}")
        log(f"  Publish failed: {type(e).__name__}: {e}")
        return status()
    finally:
        _lock.release()


def start():
    """Publish in the background (for the dashboard button)."""
    if _lock.locked():
        return dict(state="running", message="A publish is already running.")
    _set("running", "Starting ...")
    threading.Thread(target=publish, daemon=True).start()
    return status()


def note_built(slug: str):
    """Called after a build: if that site is published automatically, queue a publish."""
    cfg = _cfg()
    if cfg.get("auto") and slug in (cfg.get("saves") or []) and settings_store.secret("github_token"):
        _pending["since"] = _pending["since"] or time.time()


def tick(log=print):
    """Called from the updater loop: publish a queued update once the minimum interval has passed."""
    if not _pending["since"]:
        return
    cfg = _cfg()
    every = max(10, int(cfg.get("every_minutes") or 30)) * 60
    last = _state().get("when")
    try:
        last_t = time.mktime(time.strptime(last, "%Y-%m-%d %H:%M")) if last else 0
    except ValueError:
        last_t = 0
    if time.time() - last_t >= every:
        publish(log=log)
