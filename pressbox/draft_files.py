"""OOTP's draft-screen export (Draft > Export in the game): the official order with compensation picks, who's been
picked so far, and how signable each amateur is for each team.

Files (in the save's import_export folder; copied into data/<slug>/ at build time):
  draft.csv                   round, supplemental, pick in round, team name, team id, player id (0 until picked)
  draft_signability.csv       player id, name, team id, team name, signability (1 hardest .. 5 easiest, 0 unknown), demand
  draft_eligible_players.csv  player id, name, bonus demand
"""
from __future__ import annotations

import shutil
from pathlib import Path

import pandas as pd

FILES = ("draft.csv", "draft_signability.csv", "draft_eligible_players.csv")
SIGN_WORDS = {1: "a tough sign", 2: "a difficult sign", 3: "a coin flip to sign", 4: "likely to sign", 5: "an easy sign"}


def copy_in(save_path: Path, data_dir: Path):
    src = Path(save_path) / "import_export"
    for f in FILES:
        s = src / f
        if s.is_file() and (not (data_dir / f).exists() or (data_dir / f).stat().st_mtime < s.stat().st_mtime):
            data_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(s, data_dir / f)


def _read(path, names):
    try:
        return pd.read_csv(path, skiprows=1, header=None, names=names + ["_x"], usecols=range(len(names)))
    except Exception:
        return pd.DataFrame()


def order(data_dir: Path) -> pd.DataFrame:
    """Every pick in order: overall, round, supplemental, pick (in round), team_id, player_id (0 = not made yet), label."""
    d = _read(Path(data_dir) / "draft.csv", ["round", "supplemental", "pick", "team", "team_id", "player_id"])
    if not len(d):
        return d
    d = d.dropna(subset=["round", "team_id"]).copy()
    for c in ("round", "supplemental", "pick", "team_id", "player_id"):
        d[c] = pd.to_numeric(d[c], errors="coerce").fillna(0).astype(int)
    d = d.reset_index(drop=True)
    d["overall"] = range(1, len(d) + 1)
    d["label"] = [f"Round {r}" + (" (supplemental)" if s else "") for r, s in zip(d["round"], d.supplemental)]
    return d


def signability(data_dir: Path) -> dict:
    """{(player_id, team_id): (signability 0-5, bonus demand or 0)}"""
    s = _read(Path(data_dir) / "draft_signability.csv", ["player_id", "name", "team_id", "team", "sig", "demand"])
    if not len(s):
        return {}
    return {(int(p), int(t)): (int(g), max(0, int(dm))) for p, t, g, dm in
            zip(s.player_id, s.team_id, pd.to_numeric(s.sig, errors="coerce").fillna(0), pd.to_numeric(s.demand, errors="coerce").fillna(0))}


def eligible(data_dir: Path) -> set:
    e = _read(Path(data_dir) / "draft_eligible_players.csv", ["player_id", "name", "demand"])
    return set(pd.to_numeric(e.player_id, errors="coerce").dropna().astype(int)) if len(e) else set()
