# PyInstaller spec for the Press Box app (Windows .exe folder, macOS .app).
#   pip install pyinstaller
#   pyinstaller packaging/pressbox.spec --noconfirm
# Output: dist/Press Box/ (Windows: "Press Box.exe" inside) or dist/Press Box.app (macOS)
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

ROOT = Path(SPECPATH).parent
sys.path.insert(0, str(ROOT))
from pressbox import __version__  # noqa: E402

a = Analysis(
    [str(ROOT / "packaging" / "launch.py")],
    pathex=[str(ROOT)],
    datas=[(str(ROOT / "pressbox" / "templates"), "pressbox/templates"),
           (str(ROOT / "pressbox" / "static"), "pressbox/static")],
    hiddenimports=collect_submodules("pressbox") + ["certifi"],
    excludes=["tkinter", "matplotlib", "IPython", "pytest", "PyQt5", "PySide6"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [("X utf8", None, "OPTION")],  # read and write files as UTF-8 on Windows too
    exclude_binaries=True,
    name="Press Box",
    console=False,          # no terminal window: the dashboard opens in the browser
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="Press Box")

if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name="Press Box.app",
        bundle_identifier="com.pressbox.app",
        version=__version__,
        info_plist={
            "LSUIElement": True,              # a background app: no Dock icon, the dashboard opens in the browser
            "CFBundleShortVersionString": __version__,
            "NSHumanReadableCopyright": "Press Box",
        },
    )
