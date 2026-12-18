# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_data_files

datas = []
datas += collect_data_files('tradedangerous')
datas += collect_data_files('tradedangerous.guiapp')


a = Analysis(
    ['tradegui.py'],
    pathex=[],
    binaries=[],
    datas=datas,
    # Plugins are loaded by name at run time, so PyInstaller can't see them.
    hiddenimports=[
        'tradedangerous.plugins.eddblink_plug',
        'tradedangerous.plugins.spansh_plug',
        'tradedangerous.plugins.spansh_legality',
        'tradedangerous.plugins.journal_plug',
        'tradedangerous.plugins.edmc_batch_plug',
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
    [],
    exclude_binaries=True,
    name='TradeDangerousBetterGUI',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['tradedangerouscrest.ico'],
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='TradeDangerousBetterGUI',
)
