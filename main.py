"""Auto-Input エントリポイント。"""

import sys


def main() -> None:
    """GUI アプリケーションを起動する。--self-check なら部品を確かめて終わる。"""
    if "--self-check" in sys.argv[1:]:
        from src.self_check import run_self_check

        sys.exit(run_self_check())
    from src.gui.app import run_app

    sys.exit(run_app())


if __name__ == "__main__":
    main()
