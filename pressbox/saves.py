"""Find OOTP saves on this machine and the CSV dumps inside them."""
from __future__ import annotations

import glob
import os
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import List, Optional

HOME = Path.home()

# Every place OOTP is known to keep its data folder (Mac App Store, Steam/direct, Windows).
BASE_PATTERNS = [
    "Library/Containers/com.ootpdevelopments.ootp*/Data/Application Support/Out of the Park Developments/OOTP Baseball *",
    "Library/Application Support/Out of the Park Developments/OOTP Baseball *",
    "Documents/Out of the Park Developments/OOTP Baseball *",
    "AppData/Roaming/Out of the Park Developments/OOTP Baseball *",
]


@dataclass
class Save:
    name: str
    path: Path
    version: str
    csv_dir: Optional[Path]
    last_played: Optional[datetime]
    csv_time: Optional[datetime]
    html_dir: Optional[Path] = None
    html_time: Optional[datetime] = None

    @property
    def slug(self) -> str:
        return slugify(f"{self.name}-ootp{self.version}")

    @property
    def ootp_base(self) -> Path:
        return self.path.parent.parent


def slugify(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def find_csv_dir(save_path: Path) -> Optional[Path]:
    """The folder holding OOTP's 'Dump league data to CSV' output (needs players.csv + teams.csv)."""
    candidates = [save_path / "import_export" / "csv", save_path / "import_export"]
    ie = save_path / "import_export"
    if ie.is_dir():
        candidates += [p for p in ie.iterdir() if p.is_dir()]
    # OOTP's automatic monthly dumps: dump/dump_2017_05/csv ...
    dd = save_path / "dump"
    if dd.is_dir():
        candidates += [p / "csv" for p in dd.iterdir() if p.is_dir()]
    ok = [c for c in candidates if (c / "players.csv").is_file() and (c / "teams.csv").is_file()]
    if not ok:
        return None
    return max(ok, key=lambda c: (c / "players.csv").stat().st_mtime)  # the newest dump wins


def _mtime(p: Path) -> Optional[datetime]:
    try:
        return datetime.fromtimestamp(p.stat().st_mtime)
    except OSError:
        return None


def box_dir(save) -> Optional[Path]:
    """The folder OOTP writes box scores to. They can appear before the full report set does (online-league mode)."""
    d = Path(save.html_dir) if save.html_dir else save.path / "news" / "html"
    return d if (d / "box_scores").is_dir() else None


def file_version(lg: Path) -> Optional[str]:
    """The OOTP version that last wrote a save, from its files' header: b'\\0OOTP' then one byte (26, 27, ...).
    A save carried over from an older version is rewritten in the new format the first time it's saved there."""
    for name in ("players.dat", "teams.dat", "world.dat"):
        try:
            with open(Path(lg) / name, "rb") as f:
                h = f.read(6)
        except OSError:
            continue
        if h[1:5] == b"OOTP" and 20 <= h[5] <= 60:
            return str(h[5])
    return None


def _make(lg: Path, version: str) -> Save:
    version = file_version(lg) or version
    from .html_import import find_report_dir
    csv_dir = find_csv_dir(lg)
    html_dir = find_report_dir(lg)
    return Save(name=lg.stem, path=lg, version=version, csv_dir=csv_dir, last_played=_mtime(lg / "players.dat"),
                csv_time=_mtime(csv_dir / "players.csv") if csv_dir else None,
                html_dir=html_dir, html_time=_mtime(html_dir / "index.html") if html_dir else None)


def _documents_dirs() -> List[Path]:
    """The user's Documents folder(s). On Windows it is often moved (OneDrive, another drive), so ask Windows."""
    out = [HOME / "Documents"]
    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes
            buf = ctypes.create_unicode_buffer(wintypes.MAX_PATH)
            if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf) == 0:  # CSIDL_PERSONAL (Documents)
                out.insert(0, Path(buf.value))
        except Exception:
            pass
        for env in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
            if os.environ.get(env):
                out.append(Path(os.environ[env]) / "Documents")
    return list(dict.fromkeys(out))


def _extra_dirs() -> List[str]:
    """Folders added in Press Box's settings ("ootp_folders"): an OOTP data folder, a saved_games folder or one .lg save."""
    try:
        from . import paths
        import json
        cfg = json.loads(paths.SETTINGS.read_text(encoding="utf-8")) if paths.SETTINGS.exists() else {}
        return [str(Path(os.path.expanduser(x))) for x in cfg.get("ootp_folders", []) if x]
    except Exception:
        return []


def _bases() -> List[Path]:
    """Every OOTP data folder ("OOTP Baseball 26", "OOTP Baseball 27", ...) on this machine."""
    found = []
    pats = [str(HOME / pat) for pat in BASE_PATTERNS]
    pats += [str(d / "Out of the Park Developments" / "OOTP Baseball *") for d in _documents_dirs()]
    for pat in pats:
        found += [Path(b) for b in glob.glob(pat)]
    return found


def list_saves() -> List[Save]:
    saves = []
    seen = set()
    extra_lg = []
    bases = _bases()
    for x in _extra_dirs():
        p = Path(x)
        if p.suffix == ".lg":
            extra_lg.append(p)
        elif (p / "saved_games").is_dir():
            bases.append(p)
        elif p.name == "saved_games":
            bases.append(p.parent)
    for lg in extra_lg:
        if (lg / "players.dat").exists() and lg.resolve() not in seen:
            seen.add(lg.resolve())
            m = re.search(r"OOTP Baseball (\d+)", str(lg))
            saves.append(_make(lg, m.group(1) if m else "?"))
    for base in bases:
        base = Path(base)
        m = re.search(r"OOTP Baseball (\d+)", base.name)
        version = m.group(1) if m else "?"
        for lg in sorted(base.glob("saved_games/*.lg")):
            real = lg.resolve()
            if real in seen or not (lg / "players.dat").exists():
                continue
            seen.add(real)
            saves.append(_make(lg, version))
    saves.sort(key=lambda s: s.last_played or datetime.min, reverse=True)
    return saves


def resolve_save(query: str) -> Save:
    """Match a save by name (case-insensitive, partial ok) or by a path to a .lg folder / CSV folder."""
    p = Path(os.path.expanduser(query))
    if p.is_dir():
        if (p / "players.csv").is_file():  # a bare CSV folder (e.g. a copied dump or the sample league)
            return Save(name=p.parent.name if p.name in ("csv", "import_export") else p.name,
                        path=p, version="x", csv_dir=p, last_played=_mtime(p / "players.csv"),
                        csv_time=_mtime(p / "players.csv"))
        m = re.search(r"OOTP Baseball (\d+)", str(p))
        return _make(p, m.group(1) if m else "?")
    saves = list_saves()
    q = query.lower().removesuffix(".lg")
    exact = [s for s in saves if s.name.lower() == q]
    partial = [s for s in saves if q in s.name.lower()]
    hits = exact or partial
    if not hits:
        names = ", ".join(sorted({s.name for s in saves})) or "none found"
        raise SystemExit(f"No save matching '{query}'. Saves I can see: {names}")
    return hits[0]  # newest version / most recently played wins ties
