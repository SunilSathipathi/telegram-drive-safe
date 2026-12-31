# -*- mode: python ; coding: utf-8 -*-


from pathlib import Path
from importlib.metadata import distribution

notices = []
for pkg in ('cryptography', 'telethon', 'refuse', 'cffi', 'pycparser', 'rsa', 'pyasn1', 'pyaes'):
    dist = distribution(pkg)
    for file in dist.files or ():
        if file.name.lower().startswith(('license', 'copying', 'notice')):
            notices.append((str(dist.locate_file(file)), 'licenses/' + pkg))

a = Analysis(
    ['hybrid_app.py'],
    pathex=['src'],
    binaries=[],
    datas=notices,
    hiddenimports=[],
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
    name='TeleSafeDriveHybrid',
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
