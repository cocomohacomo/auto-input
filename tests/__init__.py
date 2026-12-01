"""テストパッケージ。Windows 以外では、src を読む前に Win32 の代用品を入れる。"""

from tests import _win_stub  # noqa: F401  src の import より先に読み込む
