# Auto-Input v2.9.0 アーキテクチャ

## 概要

Auto-Input は、Excel（xlsx / xls）/ CSV の表を参照しながら Windows アプリへキーボード操作を自動送信する Tkinter GUI アプリです。モード分岐は無く、全フローをコマンド列で統一します。

- 製品／リリース版: **v2.9.0**（`src.paths.APP_VERSION`、ウィンドウタイトル）
- `config.json` スキーマ: **version 3**（`CONFIG_VERSION`。アプリ版とは別）
- 右ペイン: **テーブル** / **シート**（`data_view_mode`: `table` / `sheet`。旧 `row` は `table`）
- 列トークン: `[Table:N]`。セル: `[Data:シート,番地]`。`[CurrentSheet]` は GUI コンボ

## レイヤ構成

```
gui/          Presentation（Tkinter）
app_controller.py   Application（ユースケース・オートセーブ）
domain/       ビジネスルール（nav_parse, scope, flow_control, cell_value）
services/     実行・I/O（input_engine, input_router, data_reader）
infra/        Win32・永続化（setting_store, win_*。Win32 API の読み込みと型宣言は win32_api だけ）
```

依存方向: `gui` → `app_controller` → `domain` / `services` → `infra`

## 主要コンポーネント

| モジュール | 責務 |
| --- | --- |
| `app.py` | 2 ペイン UI、ツールバー、ステータス。タイトル `Auto-Input v{APP_VERSION}` |
| `settings_dialog.py` | ホットキー・コマンド間隔・シナリオ名。インポート／エクスポートボタン（モーダル） |
| `data_panel.py` | データファイル選択・テーブル行ナビ・テーブル/シート切替。テーブル行・シートセルの右クリック追加/挿入の中継 |
| `sheet_viewer.py` | tksheet による読取専用 Excel ビュー。表本体の右クリックで `[Data:シート,A1]` を現在フロー行へ追加、または前/後に挿入 |
| `grid_editor.py` | 5 列グリッドの編集・Alt+↑↓。スクロール後に選択枠／編集欄を追従 |
| `tree_column_fit.py` | 右ペイン列幅の比率配分。左ペイン初期配分・横スクロール判定と 80px 単位変換 |
| `app_controller.py` | 状態管理、オートセーブ、実行開始 |
| `input_engine.py` | トークン実行、クリップボードライフサイクル、フロー制御 |
| `input_router.py` | トークン種別ごとの送信入口 |
| `data_reader.py` | xlsx / xls はブック構造を保持して遅延セル参照。CSV / TSV は元ファイルを正本とする非SQLiteのCsvRowStoreで管理。全行は保持せず、256行間隔のTextIOWrapper seek cookie疎索引と最大512行・概算8MiBのLRUでランダム/連続アクセスを提供。`raw_rows` と全セル格子は生成せず、`CellWorkbook` は対象セルを遅延解決。RowStoreはCellWorkbook.close()で解放。シート表示は2,000行×100列以内 |
| `nav_parse.py` | コマンドパース・正規化（単独キー `*N` とホットキー `*N` を含む） |
| `key_names.py` | キー名の表（正式名・別名・表示名・仮想キーコード・拡張キー）。コマンドの解析・開始ホットキー（`trigger_parse`）・キー送信（`win_keyboard`）が共通で使う |
| `nav_suggestions.py` | 候補。`[Tab]` は `[tabl` まで `[Table]` と衝突しない |
| `cell_value.py` | 値型 date / datetime / time / serial / text |
| `models.py` の `CellWorkbook` | ブック単位の遅延セル解決。最大 4,096 セルの LRU キャッシュを持ち、close 時にキャッシュと遅延読込元を解放 |
| `scope.py` | 実行対象フロー数、`[Table:N]` / `[Data:sheet,A1]` 解決 |
| `setting_store.py` | `config.json` スキーマ 3 の読書・v2 移行 |
| `win32_api.py` | user32 / kernel32 / imm32 の読み込みと、使う関数の型宣言（argtypes / restype）・共有の構造体（`INPUT` / `RECT` / `POINT` / `MONITORINFO`）とコールバック型（`WNDENUMPROC` / `HOOKPROC`）。ほかのモジュールは `WinDLL` を呼ばず、型も宣言しない（`tests/test_win32_api.py` が確かめる）。64bit 版のハンドル切り詰めを防ぐため（v2.8.4） |
| `fs_safe.py` | ファイル・フォルダの有無の確認（アクセス権が無い・ネットワーク切断でも例外にしない）、中を見られるか、アクセス拒否・使用中のエラーの理由文（v2.8.3） |
| `paths.py` | データフォルダ（exe の隣。書き込めなければ `%APPDATA%\Auto-Input`）。書込可否は排他的に作成する一意な一時ファイルで判定し、既存ファイルを上書きしない。config.json の移行（v2.9.0） |
| `crash_report.py` | `sys.excepthook` / `threading.excepthook` と起動の失敗の記録・表示（v2.9.0） |
| `single_instance.py` | 名前付きミューテックスで二重起動を防ぎ、先の画面を前面に出す（v2.9.0） |
| `process_elevation.py` | 入力先が管理者として動いているか（UIPI で入力が届かない）を開始前に調べる（v2.9.0） |
| `log_privacy.py` | ログに送る値を残さない・フォルダを伏せる（docs/LOGGING_POLICY.md。v2.9.0） |
| `scenario_review.py` | 読み込むシナリオの `[Run]` / `[Window]` を洗い出す（v2.9.0） |
| `nav_parse/command.py` | 内部トークン → 型付きの `Command`（種類・送信モード・操作名と引数など）。R-35 の段階 1（v2.9.0） |
| `engine_loops.py` | 実行エンジンのループの枠（`LoopMachineMixin`）。`input_engine.py` から分割（v2.9.0） |
| `controller/hotkeys.py` / `controller/recording.py` | ホットキーの登録と操作の記録。`run_control.py` から分割（v2.9.0） |
| `loop_control.py` | `[Loop:N]` / `[Loop]`（上限なし）/ `[LoopRows]` / `[EndLoop]` の枠と検証（入れ子の規則、上限なしの中の操作、途中開始） |
| `win32_capture.py` | 仮想画面キャプチャ。DPI で user32↔画素を対応。オーバーレイ選択はウィンドウ領域内へ写像 |\n| `main_thread.py` | Tk APIを画面スレッドだけで実行する有限dispatcher。通常通知2,048件・重要通知128件＋有限spill128件、キー単位coalesce、非blocking重要通知受理、close/post同期、滞留・破棄メトリクス |

| `main_thread.py` | Tk APIを画面スレッドだけで実行する有限dispatcher。通常通知2,048件・重要通知128件、キー単位coalesce、重要通知backpressure、close/post同期、滞留・破棄メトリクス |\n\n## 実行フロー

1. ホットキー発火 → 前面ウィンドウを入力先に特定
2. フロー 1 から `command` をトークン列として実行
3. `[Table:N]` はカレント行の列 N（1 始まり）をクリップボード経由で貼り付け
   `[Data:sheet1,A2]` は csv / xlsx / xls の指定シート・セル番地を貼り付け
   `[Now:00]` は現在日時を書式展開。`[Data:[Now:00],A2]` は日付シートへ入れ子参照
   `[CurrentSheet]` は右ペイン選択中シート名。Excel のアクティブシートではない
4. ホットキー `*N`（例: `[Alt+Tab*3]`）は修飾キー長押しのまま最終キーを N 回 SendInput
5. 単独キー `*N`（例: `[Tab*5]`）は `command_interval_ms` 間隔で N 回送信
6. クリップボード更新直後にフロー制御を評価
7. 各フロー終了時、`clear_clipboard_per_flow` がオンならクリップボードを初期化
8. 正常完了時はカレント行を進める（最終行は維持）

行ナビ（`current_row_index`）はテーブルレコード用であり、シートビューの概念ではない。

### CellWorkbook のキャッシュとライフサイクル

- セル参照のキャッシュ上限はブック全体で 4,096 セル。シートごとの辞書を LRU 順で管理し、上限超過時は最も古いセル値を退避する。
- キャッシュには `CellRaw` などの生値を保持し、`display` / `date` / `datetime` / `time` / `serial` / `text` の整形は参照時に行う。
- 初期投入されたセル値も同じ上限の対象とする。
- `close()` は冪等。遅延読込 callback とセルキャッシュを解放し、以後の `resolve()` / `load_grid()` は `None` を返す。
- eviction 後の再参照は遅延読込を再実行する。値の正確性をキャッシュ保持に依存させない。

## 設定（config.json スキーマ 3）

- `version` … 常に `3`（アプリ版 2.6 とは別）
- 保存は `config.json.tmp` へ書いてから置換する
- JSON が壊れているときは `config.json.bak`、`config.json.broken`、`config.json.broken.1` 以降の連番へ排他的に作成して退避し、既存の復旧コピーを上書きせず初期設定で起動する
- ファイルが開けないときは上書きしない
- `flows[].command` … コマンド列（待機は `[N]` トークン）
- `flows[].label` … 任意ラベル
- `data_view_mode` … `table` / `sheet`（旧 `row` は読込時 `table`）
- `clear_clipboard_per_flow` … フロー終了時にクリップボードを空にする（既定 false）
- `stop_on_user_input` … 実行中に人のキーボード・マウス操作を検知したら停止（既定 false。旧 `pause_on_focus_loss` も読む）
- `flow_interval_ms` … フローとフローの間の待機（既定 0）。`command_interval_ms` はフロー内のコマンド間
- `notify_on_finish` … シナリオ完了・中断・エラー後に messagebox（既定 false）
- `max_skip_count` … `[Skip]` / `skip_to` の成功回数上限（既定 10。`null` は上限なし）
- `always_on_top` … メインウィンドウ最前面固定
- `image_match_full_desktop` … 画像マッチを仮想スクリーン全体で行う
- `data_folder` … ファイル選択ダイアログの初期フォルダ
- `data_file` … データファイルのフルパス。起動時に自動読込（クリアで空）
- `flow_column_widths` … 左ペイン列幅（px）。空なら起動時に既存比率で配分

## スレッド

- **メイン**: Tkinter UI、`root.after` 経由のコールバック
- **ワーカー**: `InputEngine` による SendInput シーケンス
- **ホットキー**: 登録失敗は画面へ通知する。コールバック例外では監視を止めない。停止用の `WM_QUIT` は、そのスレッドのメッセージキューを作ってから送り、届くまで送り直す。`UnregisterHotKey` は登録した監視スレッド自身だけが呼ぶ（別スレッドからは解除できない）。時間内に終わらない監視は、停止要求後のホットキーを無視し、コントローラが次の再登録・終了時にもう一度止める
- **実行中の画面**: エラー／終了通知ダイアログは実行が終わってから出す。右ペインは表示内容が変わらない限り作り直さない
- **終了通知**: `notify_on_finish` がオンのとき、完了（info）・終了（info。`[Stop]` / フロー制御 / 行の端で途中で終えた。行は進めない）・中断（warning）・エラー（error）を `pending_finish_notice` 経由で表示する

## キーボード注入アーキテクチャ（ハードウェアレベル送信）

トークン実行の本番入口は `input_router.execute_token`。キー組み合わせは記法によらず
`KeyChord`（`domain/key_chord.py`、内部トークン `chord:<押下キー>|<アクション>...`）1 形式で表し、
Win 以外のキー組み合わせは `hardware_keyboard.send_chord_from_names` に集約する。

### 送信アルゴリズム（現行）

```
input_router.execute_token
    ├─ KEY（単独キー）     → win_keyboard.press_token
    ├─ CHORD（Win 非含有） → win_keyboard.press_chord → send_chord_from_names
    └─ WIN
            ├─ WIN_TAP         → win_key（スタートメニュー）
            ├─ WINDOW_SNAP     → win_window_snap API
            ├─ VIRTUAL_DESKTOP → pyvda API
            └─ その他          → send_chord_from_names
```

`send_chord_from_names` の分岐:

| 条件 | 方式 | 例 |
| --- | --- | --- |
| アクション 1 個かつ `*N`（N>1） | `send_chord_hotkey`（修飾長押し＋タップ連打） | `[Win+Tab*2]`, `[Alt+Tab*3]` |
| Win 修飾かつアクション 1 個 | `send_chord_shell`（全部 DOWN → 逆順 UP。Home 等は EXTENDEDKEY） | `[Shift+Win+S]`, `[Win+Home]` |
| それ以外（複数アクション含む） | `send_chord_hold`（修飾長押し＋順次タップ） | `[(Win)+Tab,Left]` |

押下キーは、修飾キーを Win → Ctrl → Alt → Shift の順に押し、続けて修飾キー以外（`[A+B+C]` の A・B）を記述順に押す。

各 SendInput の前後で FAILSAFE（マウス左上）を確認する。間隔は `hardware_key_step_delay_ms`（既定 50ms）。

### API 例外（キーボード送信しない）

| コマンド例 | 送信方式 |
| --- | --- |
| `[Win]` | `win_key`（Shell / keybd 多段） |
| `[(Win)+Up]` 等 | `win_window_snap` |
| `[(Ctrl+Win)+Right*2]` | `pyvda` |

**原則: 上記 3 例外以外はすべて `send_chord` で純粋キーボード送信とする。**
デスクトップへフォーカスを移すシェルダンスは行わない（オーバーレイが閉じるため）。

### 現状メモ

- 列／セル貼り付けの `hotkey_ctrl_v` は `send_chord` 経由
- 一括 SendInput（`_send_keyboard_events`）は削除済み
- `shell_fallback`（Shift+Win+S → `ms-screenclip:`）は任意の第二段として残置
- 画像マッチは `image_match/ncc_engine.py`（numpy による正規化相互相関）のみ。FFT・積分画像・worker一時配列の推定量に基づき、既定768 MiBのソフト予算で倍率の並列数を1〜3へ適応する（プロセスRSSのハード上限ではない）。結果の型と例外は `image_match/result.py`

### 設定パラメータ（将来）

| キー | 既定 | 説明 |
| --- | --- | --- |
| `hardware_key_step_delay_ms` | 50 | SendInput 間隔 |
| `command_interval_ms` | 100 | トークン間隔（既存設定） |

## v1 からの主な削除

- `AppMode`（データ入力 / コマンド送信）
- `flow_fields`、フロー末尾の暗黙貼り付け
- `step_wait_ms` 列、設定保存ボタン
- Pillow 画像マッチエンジン選択

## テストと CI（v2.8.4）

- テストは `pytest`（`tests/`）。Windows では実際の Win32 API を使う。
- Windows 以外では `tests/__init__.py` が `tests/_win_stub.py` を読み込み、`ctypes.WinDLL` を呼び出しを記録するだけの代用品に差し替える（`SendInput` は渡した数を返す、キーは押されていない、`GetMessageW` は Windows と同じく WM_QUIT が届くまで待つ、など）。`pyvda` が無ければ空のモジュールを置く。画面のテストは Xvfb で動かす。
- Windows の型の大きさ・ウィンドウマネージャの最前面に頼るテストは、Windows 以外では理由を付けて飛ばす。
- GitHub Actions（`.github/workflows/tests.yml`）
  - `linux`（判定用）: `requirements.lock`（pyvda を除く）＋ pytest ＋ xlwt を入れ、`pyflakes src tests`（使っていない import・未定義の名前を 0 件に保つ）、`mypy`（`mypy.ini`。Windows として型を検査し、エラー 0 件を保つ）、`xvfb-run pytest`。続けて `pip-audit` で固定した依存の既知の脆弱性を確かめる。
  - `windows`（判定用）: `requirements-build.txt` で入れ、実際の Win32 API でテストする。続けて exe をビルドし、`Auto-Input.exe --self-check`（`src/self_check.py`）で主要な部品が exe の中で動くかを確かめる（ビルドは成功しても起動時に import で落ちる組み合わせを捕まえる）。テスト名を 1 件ずつ出し、60 秒止まったら全スレッドの呼び出し位置を出力、120 秒で打ち切る（止まったテストを特定するため）。Actions の Windows はサーバー版で仮想デスクトップが無いので、pyvda は代用品を使う。
- テストの共通の決まり（`tests/conftest.py`）: メッセージボックスは表示せず記録し、テストが差し替えていないものが出たらその文言で失敗にする（CI で押す人がいないダイアログを永久に待たないため）。テストが止め忘れたホットキー監視はテストの後に止める（OS に登録したキーが残り、後のテストの登録が失敗するため）。

## mixin の型（host クラス）

`AppController` と `AutoInputApp` は、役割ごとの mixin を合わせて作る。mixin は単独では相手の属性やメソッドを知らないので、型チェッカーに見えるよう「合わせた後に在るもの」を宣言する土台クラスを置き、各 mixin はそれを継承する。

| 土台 | 継承する mixin | 中身 |
| --- | --- | --- |
| `src/controller/host.py` の `ControllerHost` | FlowEditing / DataSession / RunControl / Settings | `state`・`_engine` などの属性と、ほかの mixin・本体のメソッドの型 |
| `src/gui/app_host.py` の `AppHost` | FlowGridView / FlowActions / AppDialogs / AppMenu | `root`・`controller`・`tree` などの部品と、ほかの mixin・本体のメソッドの型 |

宣言は `if TYPE_CHECKING:` の中だけに書くので、実行時には何も足さない。mixin にメソッドを足して別の mixin から呼ぶときは、ここにも型を書く（定義と食い違うと mypy が知らせる）。

## 関数の中の import

ファイルの先頭ではなく関数の中で import している箇所がある。次のどれかに当たるものは、意図して残している。

- テストが部品側の名前を差し替える（`app_log.write`・`set_snap_target_hwnd`・`user_key_down_count`・`send_text` など）。先頭で `from 部品 import 名前` にすると、差し替えが効かなくなる
- 循環 import を避ける（コントローラの mixin どうし、`scope` と `loop_control` など）
- 使うときだけ読み込み、起動を軽くする（設定画面・画像の取り込みなど）

それ以外はファイルの先頭に置く。テストで差し替えるときは、使う側の名前（例: `src.services.input_engine.win_actions`）を差し替える。

## SettingsRepository（設定ストア）

`src/infra/setting_store.py` の `SettingsRepository` が、設定ファイルパスと次の可変状態をインスタンス単位で所有する。

- 読込済み `SettingFile` キャッシュ
- 一度だけ通知する読込警告
- 読込不能時の書込禁止状態

コンストラクタには `Path` または `Path` を返す provider を渡せる。既定インスタンスは `config_path()` を遅延評価するため、パス決定ロジックとテスト時の patch を維持できる。公開済みのモジュール関数（`load_settings` / `save_settings` / `reset_cache` 等）は既定インスタンスへの互換 facade であり、既存 controller の呼び出し方を変えない。モジュール側には可変状態ミラーを置かず、既定 instance の `clear_cache()` / `reset_cache()` を互換窓口として提供する。

複数インスタンスはパス・キャッシュ・警告・書込禁止状態を共有しない。schema v3 の変換、破損 config の非上書き退避、読込不能時の保存停止は従来どおり維持する。実装検証は Linux / Windows CI の両方が成功してから完了とする。

## Background saving（保存で画面を止めない）

`config.json` は編集のたびに保存する。exe や設定の置き場所が共有フォルダ・同期フォルダで、ウイルス対策のスキャンも入ると、1 回の書き込みに数百ミリ秒から数秒かかる。これを画面スレッドで行うと、そのたびに画面が固まる。

- `src/infra/background_writer.py` の `BackgroundWriter` が、1 本の裏スレッドで書き込みを順に行う。まだ書いていない依頼は最新の 1 件だけ残すので、連続した編集は 1〜2 回の書き込みにまとまる。
- `SettingsRepository.enable_background_writes()` で有効にする。GUI が `AppController.set_main_thread_runner()` を呼んだときに有効になり、テストや GUI なしの利用では従来どおり同期で書く。
- `save_settings(..., background=True)`（自動保存）は JSON の文字列化までを呼び出し元で済ませ、書き込みを頼んですぐ戻る。メモリ上の設定（`load_settings`）は先に新しくする。
- 同期の保存（終了時の `try_save(force=True)`、シナリオ取り込みの `replace_settings`）も同じ書き込み役に並べて書き終わりを待つ。裏で待っている古い内容に上書きされない。
- 裏で失敗したときは画面スレッドへ渡して知らせる。同じ失敗は 1 回だけダイアログに出し、あとはステータスバーに出す。一度保存できたら、次の失敗はまた知らせる。
- シナリオのエクスポートは、メモリ上の設定から JSON を作る（`config.json` の書き終わりを待たない）。書き出し先への書き込みも裏スレッドで行い、終わったら画面スレッドで結果を出す。

## Atomic file replacement（設定・シナリオ保存）

`src/infra/setting_store.py` の `_atomic_write_text` は、保存先と同じディレクトリに `tempfile.mkstemp` で一意な一時ファイルを排他的に作る。テキストはUTF-8で書き、flushしてハンドルを閉じてから `os.replace` する。固定名 `<name>.tmp` を使わないため、複数writerが同じ一時ファイルを共有せず、既存の固定名ファイルも上書きしない。

作成後のopen/write/close/replaceが失敗した場合は、作成した一時ファイルの削除を試みて元の例外を再送出する。置換前の保存先は維持される。削除自体が拒否されたときは一時ファイルが残る可能性がある。flush / close は行うが fsync や親ディレクトリ同期は行わないため、これは電源断・ストレージ障害に対する完全な耐久性保証ではなく、同一ボリューム内での原子的な置換と失敗時の元ファイル保全を目的とする。


## CSV RowStore integrity and memory boundaries

`CsvRowStore` revalidates path metadata (device, inode, size, mtime, ctime) plus fixed content samples from the beginning, middle, and end. New read streams are compared with the current path before use. Logical iterators revalidate every 256 records and at completion. `CellWorkbook` validates its source before returning cached cells or sheet grids, so its cell LRU cannot silently mask a changed CSV.

The row cache has a 512-row / 8 MiB shallow Python-object-size budget. An individually oversized row is returned but not cached. This limits retained cache objects, not transient parser memory or total process RSS. A single huge CSV field must still be parsed and materialized. Sampled content hashing is best-effort and does not guarantee detection of arbitrary edits outside the samples when all metadata is also forged. No database, sidecar, or temporary database is used.
