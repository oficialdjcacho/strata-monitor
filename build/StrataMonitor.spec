# -*- mode: python ; coding: utf-8 -*-
import os

# Repo root = parent of the spec's folder (build/). Keeps the spec relocatable
# (no hard-coded absolute paths); works regardless of the current directory.
_ROOT = os.path.dirname(os.path.abspath(SPECPATH))

# Exe Rust del monitor (ventana nativa). Se busca en la raíz del repo y en
# dist/; si no existe, el build NO se bloquea (el tray usa fallback pywebview).
_rs_candidates = [os.path.join(_ROOT, 'strata-monitor-rs.exe'),
                  os.path.join(_ROOT, 'dist', 'strata-monitor-rs.exe')]
_rs_src = next((p for p in _rs_candidates if os.path.exists(p)), None)
_rs_datas = [(_rs_src, '.')] if _rs_src else []

a = Analysis(
    [os.path.join(_ROOT, 'monitor_app.py')],
    pathex=[],
    binaries=[],
    datas=[
        (os.path.join(_ROOT, 'index.html'), '.'),
        (os.path.join(_ROOT, 'i18n.js'), '.'),
        (os.path.join(_ROOT, 'manifest.webmanifest'), '.'),
        (os.path.join(_ROOT, 'sw.js'), '.'),
        (os.path.join(_ROOT, 'icon-192.png'), '.'),
        (os.path.join(_ROOT, 'icon-512.png'), '.'),
        (os.path.join(_ROOT, 'apple-touch-icon.png'), '.'),
    ] + _rs_datas,
    hiddenimports=[
        'pystray', 'pywebview', 'pywebview.platforms.win32',
        'clr', 'clr_loader', 'pythonnet', 'bottle', 'proxy_tools',
        'psutil',
    ],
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
    name='StrataMonitor',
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