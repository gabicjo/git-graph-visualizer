# -*- mode: python ; coding: utf-8 -*-
"""Spec do PyInstaller: gera um bundle onedir com Qt embutido."""

from pathlib import Path

import PySide6
import shiboken6

ROOT = Path(SPECPATH).parent

# As bibliotecas do Qt/PySide6 não são resolvidas automaticamente nesta
# versão do PySide6, então entram explicitamente em _internal/.
qt_libs = sorted((Path(PySide6.__file__).parent / "Qt" / "lib").glob("*.so*"))
pyside_libs = sorted(Path(PySide6.__file__).parent.glob("*.so*"))
shiboken_libs = sorted(Path(shiboken6.__file__).parent.glob("*.so*"))
qt_binaries = [(str(p), ".") for p in qt_libs + pyside_libs + shiboken_libs]

a = Analysis(
    [str(ROOT / "packaging" / "launcher.py")],
    pathex=[str(ROOT / "src")],
    binaries=qt_binaries,
    datas=[],
    hiddenimports=[],
    hookspath=[],
    runtime_hooks=[],
    excludes=["tkinter", "unittest", "pydoc_data", "test"],
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="git-graph-visualizer",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(ROOT / "icon.png"),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="git-graph-visualizer",
)
