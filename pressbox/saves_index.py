"""The list of built saves, shared by every site so the header can switch between them.

Each build writes site/<slug>/pressbox-save.json, then refreshes two files at the top of site/:
  saves.js    window.PB_SAVES = [...], loaded by every page (a <script> works over file:// too)
  index.html  a landing page listing every save, for `serve` and for opening the folder directly
"""
from __future__ import annotations

import html
import json
from pathlib import Path


def record(site_root: Path, slug: str, name: str, league: str = "", season=None, today=None, team: str = ""):
    meta = dict(slug=slug, name=name, league=league, season=season, today=str(today) if today else "", team=team)
    d = site_root / slug
    if d.exists():
        (d / "pressbox-save.json").write_text(json.dumps(meta))
    refresh(site_root)


def built_saves(site_root: Path) -> list:
    out = []
    if not site_root.exists():
        return out
    for d in sorted(site_root.iterdir()):
        if not d.is_dir() or d.name.endswith((".building", ".old")) or not (d / "index.html").exists():
            continue
        meta = dict(slug=d.name, name=d.name.replace("-", " ").title())
        f = d / "pressbox-save.json"
        if f.exists():
            try:
                meta.update(json.loads(f.read_text()))
            except ValueError:
                pass
        out.append(meta)
    out.sort(key=lambda m: m["name"].lower())
    return out


def refresh(site_root: Path):
    saves = built_saves(site_root)
    (site_root / "saves.js").write_text("window.PB_SAVES = " + json.dumps(
        [dict(slug=s["slug"], name=s["name"]) for s in saves]) + ";\n")
    rows = "\n".join(
        f'<li><a href="{html.escape(s["slug"])}/index.html"><strong>{html.escape(s["name"])}</strong></a>'
        f'<span>{html.escape(" · ".join(str(x) for x in (s.get("league"), s.get("season"), s.get("team") and "★ " + s["team"], s.get("today") and "through " + s["today"]) if x))}</span></li>'
        for s in saves)
    (site_root / "index.html").write_text(f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Press Box: your saves</title>
<style>
body {{ font-family: -apple-system, system-ui, sans-serif; background: #f4f5f7; margin: 0; color: #111; }}
header {{ background: #0b1f3a; color: #fff; padding: 18px 24px; font-weight: 700; font-size: 20px; }}
main {{ max-width: 720px; margin: 32px auto; padding: 0 16px; }}
ul {{ list-style: none; padding: 0; }}
li {{ background: #fff; border-radius: 10px; margin: 10px 0; box-shadow: 0 1px 3px rgba(0,0,0,.08); }}
li a {{ display: block; padding: 14px 18px 2px; color: #0b1f3a; text-decoration: none; font-size: 18px; }}
li span {{ display: block; padding: 0 18px 14px; color: #666; font-size: 13px; }}
</style></head><body><header>Press Box</header><main><h1>Your saves</h1><ul>
{rows}
</ul><p><a class="btn" href="add.html">Manage saves and settings</a></p>
<p style="color:#666;font-size:13px">Switch any time from the menu in each site's header.</p></main></body></html>
""".replace("</style>", ".btn { display:inline-block; background:#c8102e; color:#fff; padding:10px 16px; border-radius:8px; font-weight:700; text-decoration:none; }</style>"))
    (site_root / "add.html").write_text((Path(__file__).parent / "static" / "dashboard.html").read_text(encoding="utf-8"), encoding="utf-8")

