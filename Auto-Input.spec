# -*- mode: python ; coding: utf-8 -*-

from PyInstaller.utils.hooks import collect_submodules

block_cipher = None

a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=[],
    datas=[],
    # 同梱ドキュメントは onefile に埋め込まず、build_exe.py が dist へコピーする。
    hiddenimports=[
        'openpyxl',
        'PIL',
        'PIL.Image',
        'PIL.ImageGrab',
        'cv2',
        'numpy',
        'pyvda',
        'pyvda.pyvda',
        'pyvda.com_defns',
        'pyvda.com_base',
        'pyvda.const',
        'pyvda.utils',
        'pythoncom',
        'pywintypes',
        'tksheet',
        'xlrd',
    ] + collect_submodules('tksheet') + collect_submodules('xlrd'),
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'pandas',
        'matplotlib',
        'pyautogui',
        'pyperclip',
        'pygetwindow',
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name='Auto-Input',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
