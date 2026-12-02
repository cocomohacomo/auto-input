# -*- mode: python ; coding: utf-8 -*-

import os
import re

from PyInstaller.utils.hooks import collect_submodules
from PyInstaller.utils.win32 import versioninfo as vi

block_cipher = None

# exe のプロパティ（詳細タブ）に出す製品名・版・著作権。版は src/paths.py の APP_VERSION から取る。
_APP_VERSION = re.search(
    r'^APP_VERSION = "([0-9.]+)"', open(os.path.join('src', 'paths.py'), encoding='utf-8').read(), re.M
).group(1)
_numbers = tuple((list(map(int, _APP_VERSION.split('.'))) + [0, 0, 0, 0])[:4])
_strings = [
    vi.StringStruct('CompanyName', 'Auto-Input'),
    vi.StringStruct('FileDescription', 'Auto-Input'),
    vi.StringStruct('FileVersion', _APP_VERSION),
    vi.StringStruct('InternalName', 'Auto-Input'),
    vi.StringStruct('LegalCopyright', 'Copyright (c) 2026 cocomohacomo'),
    vi.StringStruct('OriginalFilename', 'Auto-Input.exe'),
    vi.StringStruct('ProductName', 'Auto-Input'),
    vi.StringStruct('ProductVersion', _APP_VERSION),
]
_version_info = vi.VSVersionInfo(
    ffi=vi.FixedFileInfo(filevers=_numbers, prodvers=_numbers),
    kids=[
        vi.StringFileInfo([vi.StringTable('041104B0', _strings)]),
        vi.VarFileInfo([vi.VarStruct('Translation', [0x0411, 1200])]),
    ],
)
os.makedirs('build', exist_ok=True)
_VERSION_FILE = os.path.join('build', 'file_version_info.txt')
with open(_VERSION_FILE, 'w', encoding='utf-8') as _handle:
    _handle.write(str(_version_info))

a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=[],
    # アイコンは exe に埋め込み、実行時にウィンドウのアイコンにも使う（src/gui/app_icon.py）。
    # 同梱ドキュメントは onefile に埋め込まず、build_exe.py が dist へコピーする。
    datas=[
        ('assets/app.ico', 'assets'),
        ('assets/app.png', 'assets'),
        ('assets/app_32.png', 'assets'),
    ],
    hiddenimports=[
        'openpyxl',
        'PIL',
        'PIL.Image',
        'PIL.ImageGrab',
        'numpy',
        'pyvda',
        'pyvda.pyvda',
        'pyvda.com_defns',
        'pyvda.com_base',
        'pyvda.const',
        'pyvda.utils',
        'tksheet',
        'xlrd',
    ] + collect_submodules('tksheet') + collect_submodules('xlrd'),
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # アプリが使わないもの。ビルド環境に入っていると、フックや間接 import で同梱されてしまう
    # （72.8 MB の exe に lxml・pythonnet・OpenSSL・yaml などが入っていた。docs/CODE_REVIEW.md R-02）。
    # pyvda は配布情報で pywin32 を要求するが、コードでは comtypes しか使わない。
    excludes=[
        # 画像マッチは numpy で行う（R-01）。
        'cv2',
        'pandas',
        'matplotlib',
        'pyautogui',
        'pyperclip',
        'pygetwindow',
        'lxml',
        'clr',
        'clr_loader',
        'pythonnet',
        'bs4',
        'soupsieve',
        'yaml',
        'setuptools',
        'pkg_resources',
        'distutils',
        'pyreadline3',
        'cffi',
        'pycparser',
        'psutil',
        'packaging',
        'cryptography',
        'pytest',
        'IPython',
        'pythoncom',
        'pywintypes',
        'win32com',
        'win32api',
        'tkinter.test',
        'lib2to3',
        'pydoc_data',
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
    # exe ファイルのアイコン（エクスプローラー・タスクバー）。tools/make_icon.py で作る。
    icon='assets/app.ico',
    # exe のプロパティに出す版情報（上で APP_VERSION から作る）。
    version=_VERSION_FILE,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
