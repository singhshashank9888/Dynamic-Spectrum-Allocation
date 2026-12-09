# -*- mode: python ; coding: utf-8 -*-
# PyInstaller recipe for the installed CogniShield app.
# Build with:  build_installer.bat   (or:  pyinstaller installer/cognishield.spec --noconfirm --clean)
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = Path(SPECPATH).parent

datas = [(str(ROOT / "assets"), "assets"), (str(ROOT / "config"), "config")]
if (ROOT / "drivers").is_dir():
    datas.append((str(ROOT / "drivers"), "drivers"))      # rtlsdr.dll + dependencies
datas += collect_data_files("pyqtgraph")

def _skip_junk(name: str) -> bool:
    """Leave out example/test packages (pyqtgraph.examples would open a Qt window while scanning)."""
    return not (name.startswith("pyqtgraph.examples") or name.startswith("pyqtgraph.opengl") or ".tests" in name or name.endswith(".conftest"))


hiddenimports = (
    collect_submodules("pyqtgraph", filter=_skip_junk)
    + collect_submodules("sklearn.ensemble", filter=_skip_junk)
    + collect_submodules("sklearn.tree", filter=_skip_junk)
    + collect_submodules("scipy.signal", filter=_skip_junk)
    + ["rtlsdr"]
)

a = Analysis(
    [str(ROOT / "app" / "main.py")],
    pathex=[str(ROOT)],
    datas=datas,
    hiddenimports=hiddenimports,
    # scapy monitor mode only works on Linux, so the Windows build leaves it out
    excludes=["scapy", "tkinter", "matplotlib", "IPython", "pytest", "PyQt5", "PyQt6", "PySide2"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="CogniShield",
    console=False,                                   # no black console window
    icon=str(ROOT / "assets" / "cognishield.ico"),
    disable_windowed_traceback=False,
)

coll = COLLECT(
    exe, a.binaries, a.datas,
    strip=False, upx=False,
    name="CogniShield",
)
