# auto-input

[![tests](https://github.com/cocomohacomo/auto-input/actions/workflows/tests.yml/badge.svg)](https://github.com/cocomohacomo/auto-input/actions/workflows/tests.yml)

Excel / CSV の表を見ながら、Windows の別アプリへキーボード・マウス操作で入力する RPA ツールです（Tkinter・単体 exe）。

- 使い方: [readme.txt](readme.txt)（画面・設定・アップデートログ）、[user_guide_commands.txt](user_guide_commands.txt)（コマンドの書き方）
- 仕様: [SPEC.md](SPEC.md)、[docs/COMMAND_SPEC.md](docs/COMMAND_SPEC.md)
- 構成: [ARCHITECTURE.md](ARCHITECTURE.md)

## 開発

```
pip install -r requirements.lock pytest xlwt
python main.py
```

### テスト

```
python -m pytest -q tests
```

- Windows では実際の Win32 API を使います。
- Linux では `tests/_win_stub.py` が Win32 を代用品に差し替えます。画面のテストには X が要るので `xvfb-run -a python -m pytest -q tests` で動かします（pyvda は Windows 専用なので入れません）。
- 型チェック: `python -m mypy`（`mypy.ini`。Windows として検査し、エラー 0 件を保ちます。mixin が互いに使うものは `src/controller/host.py`・`src/gui/app_host.py` に型を書きます）
- 静的チェック: `python -m pyflakes src tests`（警告 0 件を保ちます。`src/domain/nav_parse` から公開する名前は `__all__` に並べます）
- GitHub Actions（`.github/workflows/tests.yml`）が push・プルリクエストごとに Linux（依存の脆弱性チェック付き）と Windows の両方で動かし、どちらも通ることを判定に使います。

### Win32 API

`ctypes.WinDLL` の読み込みと関数の型宣言（argtypes / restype）は `src/infra/win32_api.py` だけに書きます。ほかのモジュールはそこから `user32` などを import します（64bit 版でハンドルが切り詰められる不具合を防ぐため。`tests/test_win32_api.py` が確かめます）。

### ビルド

```
python build_exe.py --clean-env
```

`dist/` に Auto-Input.exe と説明書が出力されます。Windows ではビルドの後に `Auto-Input.exe --self-check` を自動で実行し、numpy・Pillow・画像マッチ・Excel/CSV の読み込み・画面の部品が exe の中で動くかを確かめます（画面は開きません。失敗するとビルドもエラーになります）。

PyInstaller の版は `requirements-build.txt` で固定しています（6.22.3）。6.11.1 は numpy 2.4 に対応しておらず、ビルドは成功しても exe が起動時に落ちました。
