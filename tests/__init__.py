"""テストパッケージ。Windows 以外では、src を読む前に Win32 の代用品を入れる。"""

import importlib

importlib.import_module("tests._win_stub")  # src の import より先に読み込む
