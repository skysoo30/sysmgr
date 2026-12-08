# -*- mode: python ; coding: utf-8 -*-

from pathlib import Path

source = Path(SPECPATH) / 'src'

a = Analysis(
    [str(source / 'sysmgr' / 'app.py')],
    pathex=[str(source)],
    binaries=[],
    datas=[],
    hiddenimports=['win32com.client', 'win32com.client.dynamic', 'pythoncom', 'pywintypes', 'win32timezone'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='SysMgr',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
