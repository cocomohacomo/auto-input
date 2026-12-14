# auto-input

[![tests](https://github.com/cocomohacomo/auto-input/actions/workflows/tests.yml/badge.svg)](https://github.com/cocomohacomo/auto-input/actions/workflows/tests.yml)

Excel / CSV の表を見ながら、Windows の別アプリへキーボード・マウス操作で入力する RPA ツールです（Tkinter・単体 exe）。

## 利用者向けドキュメント

- **配布用マニュアル:** [Auto-Input 利用ガイド（HTML）](docs/USER_GUIDE.html)
  - 画面・設定・データファイルの扱いと全コマンドガイドを1ファイルに統合しています。
  - CSS・JavaScript・外部フォント等に依存せず、オフラインで閲覧できます。
- 配布物には `dist/README.html` と `THIRD_PARTY_NOTICES.txt` を同梱します。
- `readme.txt` と `user_guide_commands.txt` はHTML生成用のリポジトリ内原稿であり、配布物には含めません。

## 開発者向け資料

- 仕様: [SPEC.md](SPEC.md)、[docs/COMMAND_SPEC.md](docs/COMMAND_SPEC.md)
- 構成: [ARCHITECTURE.md](ARCHITECTURE.md)
- HTML生成元: `readme.txt`、`user_guide_commands.txt`
- HTML生成: `python tools/build_user_guide.py`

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
- 型チェック: `python -m mypy`（`mypy.ini`。Windows として検査し、エラー 0 件を保ちます）。
- 静的チェック: `python -m pyflakes src tests`。
- GitHub Actions（`.github/workflows/tests.yml`）が Linux と Windows の両方でテストし、Windows では exe のビルドと起動チェックも行います。

### Win32 API

`ctypes.WinDLL` の読み込みと関数の型宣言（argtypes / restype）は `src/infra/win32_api.py` だけに書きます。

### ビルド

```
python build_exe.py --clean-env
```

`dist/` に Auto-Input.exe、単一の利用ガイドHTML、第三者ライセンス表示が出力されます。ビルドの追跡情報（manifest）は配布物に含めず、`build/build-manifest.json` に出力します。Windows ではビルド後に `Auto-Input.exe --self-check` を実行します。

PyInstaller の版は `requirements-build.txt` で固定しています。
