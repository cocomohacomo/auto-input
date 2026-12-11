> **最新レビュー:** 2026-12-12時点のmain（commit `450189771051ead20365092c0cde9de5a9a6605b`）に対する非機能・品質・保守性レビューは [PRODUCT_REVIEW_MAIN_2026-12-12.md](PRODUCT_REVIEW_MAIN_2026-12-12.md) を参照。旧本文は2026-12-11時点の履歴・実装経緯として保持する。旧本文の進捗表は現行状態を示す唯一の情報源ではない。

---

# コードレビュー・アーキテクチャ検証・ダウンサイジング検討（2026-12-11）

対象: main `131ce0c`（2026-12-11、P2-05 SettingsRepository マージ後）。src 112 ファイル / tests 93 ファイル。行数・テスト件数は固定値で記載せず、CI 実行結果を参照する。
目的: 単一 exe で配布する前提で、バグ・冗長コードを除き、堅牢性と拡張性を上げる。その後に UI をリファクタする。

各項目に ID（`R-xx`）を振る。区分: 🐛 バグ / 🧹 冗長 / 🏗 構造 / 📦 サイズ。

---

## 1. ダウンサイジング（実測）

v2.6 時点で配布していた `dist/Auto-Input.exe` は **72.8 MB**（v2.8.1 でリポジトリから削除）。PyInstaller の中身を実測した内訳（圧縮後）:

| 内容 | サイズ | 必要か |
| --- | --- | --- |
| OpenCV（`cv2`） | **38.3 MB** | 使うのは 4 関数だけ（グレースケール化・拡大縮小・`matchTemplate`・`minMaxLoc`）。numpy で置き換え可能（R-01） |
| 純 Python（PYZ） | 9.5 MB | うち setuptools・distutils・bs4・soupsieve・pyreadline3・yaml・lxml・cffi・pycparser・packaging・unittest・pydoc 等、約 3 MB は不要（R-02） |
| numpy（DLL＋Python 部分） | 10.5 MB | R-01 の置き換え先として必要 |
| Tcl/Tk | 2.8 MB | 必要（画面） |
| Python 本体 DLL | 2.3 MB | 必要 |
| lxml | 3.4 MB | **不要**（openpyxl は無くても動く。ビルド環境に入っていたため同梱された） |
| pythonnet | 1.6 MB | **不要**（どこからも使っていない） |
| OpenSSL（libcrypto / libssl / `_ssl`） | 1.6 MB | **不要**（ネットワーク通信しない） |
| Pillow | 1.8 MB | 必要（画面キャプチャ・PNG） |
| pywin32（pythoncom / pywintypes） | 0.4 MB | 要確認（pyvda は comtypes を使う。spec で明示的に入れている） |
| その他（yaml / cffi / psutil / decimal / lzma …） | 約 1 MB | 多くは不要 |

### 見込み

| 段階 | 内容 | 見込みサイズ |
| --- | --- | --- |
| 現在 | | 72.8 MB |
| A. ビルドの整理（R-02） | 専用の仮想環境でビルドし、不要パッケージを spec の `excludes` に列挙。pywin32 の要否を確認 | 約 60 MB |
| B. OpenCV を外す（R-01） | 画像マッチを numpy（FFT による正規化相互相関）で再実装。結果は OpenCV の `TM_CCOEFF_NORMED` と同じ式 | **約 22〜25 MB** |
| C. さらに（任意） | tksheet を Treeview ベースの軽量ビューに置換（約 0.6 MB）、`--onefile` 起動を速くするため不要 DLL を除外 | 約 20〜22 MB |

単一 exe（onefile）は起動のたびに中身を一時フォルダへ展開するため、サイズはそのまま**起動時間**に効く（72 MB → 25 MB で展開量は約 1/3）。

UPX 圧縮（`upx=True`）でさらに 3〜4 割小さくできるが、ウイルス対策ソフトの誤検知が増えるため推奨しない。

---

## 2. バグ

状態の印: ✅ 対応済み（どの段階・番号で）／🔍 計測・確認したうえで見送り／⏸ 未対応。番号は「4.5 進捗」の行。

| ID | 区分 | 内容 | 影響 | 対応案 |
| --- | --- | --- | --- | --- |
| R-10（✅ 段階 1）| 🐛 | 「最近使ったコマンド」を、確定した行をカンマで区切って記録している（`setting_store.record_recent_nav_tokens`）。コマンド自体にカンマが入るため断片になる。実測: `[Table:1,氏名,key]` → `[Table:1` / `氏名` / `key]` | 候補一覧に壊れた候補が出る。`config.json` に保存される | 解析して 1 トークンずつ正式表記で記録する |
| R-11（✅ 段階 1）| 🐛 | ログが上限 5 MB に達した後は、1 行書くたびに 5 MB 全体を読み直して書き直す（`app_log._append`） | デバッグ記録時、操作ごとに数 MB の I/O が発生し、実行が遅くなる | 上限を超えたら 8 割まで一度に削る（ヒステリシス） |
| R-12（✅ 段階 1）| 🐛 | ワーカー・ホットキー監視のスレッドから Tk を直接呼んでいる（`app._call_on_main` が `root.after` と `winfo_exists` を実行） | Tk はスレッド安全ではない。終了前後の固まり・`RuntimeError: main thread is not in main loop` の原因になりうる | スレッド安全なキュー＋画面スレッドでの定期取り出しに置き換える |
| R-13（🔍 計測して見送り（#24））| 🐛 | xlsx を通常モード（`read_only=False`）で全体読み込み | 大きいブックで読込が遅く、メモリを多く使う | テーブル部分は `read_only=True` で読み、セル参照用の遅延読込と分ける（要計測） |
| R-14（🔍 確認して対応不要（#24））| 🐛（軽微） | CSV の区切りを `csv.Sniffer` に任せている | 1 列だけの CSV や、値に `;` を含む CSV で区切りを誤判定しうる | ヘッダー行での出現数を優先し、Sniffer は補助にする |
| R-15（✅ Stage A-3 / PR #28）| 🐛 | `CellWorkbook.resolve` が参照済みセルを無制限に保持し、`close()` 後もキャッシュ値が残る | 多数のユニークなセル参照でメモリが増加し続け、ブック解放後もセル値が残る | ブック単位 4,096 セルの LRU、eviction 再読込、close 時のキャッシュ破棄と post-close API 契約を追加 |
| R-16（✅ Stage A-4 / PR #29）| 🐛 | `is_writable_dir` がPID由来の固定ファイル名を `wb` で開く | 同名ファイルが残っていると既存データを切り詰める可能性 | `tempfile.mkstemp` による排他的な一意名、作成/close/unlink失敗の分離、既存名保護テストを追加。Linux / Windows CI成功 |
| R-17（✅ Stage A-5 / PR #30）| 🐛 | 破損 config の退避先 `.broken` が既存の場合に上書きする | 過去の復旧材料を失う可能性 | `O_EXCL` で `.bak` / `.broken` / 連番名を排他的に確保。既存バックアップ保持・繰り返し破損・コピー失敗を検証。Linux / Windows CI成功 |
| R-18（✅ Stage B-1 / PR #31）| ⚡ | NCC画像マッチのFFT・積分画像・倍率workerの作業配列が画面サイズに応じて増えるが、並列数にメモリ予算がない | 4K・複数画面相当でピークメモリが増大する可能性 | FFT shape / dtypeから画面保持分とworker単位の配列量を推定し、768 MiBのソフト予算でworker数を1〜3へ適応。Linux / Windows CI成功。実画面・ピークRSS測定は未実施 |
| R-19（⏳ Stage B-2）| 🐛 | MainThreadDispatcherの無制限キューとclose/post競合 | UI更新遅延・メモリ増加・close後callback残留 | 通常2,048件 / 重要128件の有限キュー、通知種別ごとのcoalesce、重要通知のbackpressure、Conditionによるclose/post同期、pending/age/dropメトリクスを追加。Linux / Windows CI待ち |

---

## 3. 冗長コード（使われていないもの）

静的解析（vulture）で 91 件の候補を出し、grep で使用箇所を確かめた。

| ID | 内容 | 規模 |
| --- | --- | --- |
| R-20（✅ 段階 2）| **ウィンドウ検索機能の一式**（`win_window.find_windows` → `search_windows` → 本文スナップショット → `win_accessible` / `win_java_bridge`、`WindowMatch`）。入口の `find_windows` がどこからも呼ばれていない（v1 の名残） | **約 1,300 行**（`win_accessible.py` 375 行、`win_java_bridge.py` 466 行、`win_window.py` の約半分）＋専用テスト 3 ファイル |
| R-21（✅ 段階 2）| Pillow 版画像マッチエンジン（`PillowImageMatchEngine`）。実行時は未使用（型 `MatchResult` / 例外だけ使われている） | 約 270 行。型と例外は残して別モジュールへ |
| R-22（✅ 段階 2）| 旧ホットキー API（`press_system_hotkey_token`・`_prepare_system_hotkey_focus`・`_restore_foreground`・`is_system_hotkey_*`・`virtual_desktop_from_chord_token`・`press_tokens`・`press_nav_token`）、`win_command.execute_win_command` / `execute_token_with_focus_restore` / `is_win_command_token` | 約 150 行 |
| R-23（✅ 段階 2）| 使われていない VK 定数（`key_names` へ移した後の残り）、`trigger_parse` の旧名エイリアス、`now_format.DEFAULT_NOW_FORMAT`、`paths.legacy_*`、`data_reader.write_sample_test_data`、`nav_lists.trim_*`、`flow_label.validate_flow_label` など | 約 150 行 |
| R-24（✅ #15）| （#15 で削除。`insert_flow_before` はテストで使うため残す）コントローラの未使用メソッド（`set_trigger_command`・`set_command_interval_ms`・`insert_flow_before`・`add_image_template`・`remove_image_template`・`is_engine_running`・`set_current_row_index`）。テストからだけ呼ばれているものは、テストを公開 API 経由に直す | 約 100 行 |

合計で src の **約 1 割（2,000 行前後）** を削れる見込み。exe サイズへの影響は小さいが、読む量・テスト量・誤って触る範囲が減る。

---

## 4. アーキテクチャ検証

### 4.1 層の依存

`gui → app_controller → domain / services → infra` の方向はおおむね守られている。例外:

| ID | 内容 | 対応案 |
| --- | --- | --- |
| R-30（✅ 層の整理）| `domain/recent_nav.py` が `infra.setting_store` を import（domain → infra の逆流） | 保存はコントローラが行い、domain は純粋な関数にする |

### 4.2 モジュールの大きさと責務

| ID | モジュール | 行数 | 問題 | 対応案 |
| --- | --- | --- | --- | --- |
| R-31（✅ 段階 5）| `app_controller.py` | 1,527 | 設定・フロー編集・データ読込・実行・終了通知・ホットキー・画像テンプレートを 1 クラスで持つ | 「フロー編集」「データ」「実行」「設定・保存」の 4 つに分け、`AppController` は窓口だけにする（UI リファクタの前提） |
| R-32（✅ 段階 5）| `nav_parse/__init__.py` | 2,313 | 全コマンドの解析・書き出し・検証が 1 ファイル | コマンドの種類ごと（キー・値・画像・制御）に分割。公開 API は `nav_parse` に残す |
| R-33（✅ 段階 5・#17・#22）| `input_engine.py` | 1,166 | 実行ループ・待機・データ解決・画像・フロー制御・クリップボード | 「値の解決」と「フロー制御の評価」を外へ出す |
| R-34（✅ 段階 5・#18）| `setting_store.py` | 846 | 読込・移行・検証・保存・インポート・最近使ったコマンド | 移行（v1/v2 → v3）と検証を分ける |

### 4.3 拡張性

| ID | 内容 | 対応案 |
| --- | --- | --- |
| R-35（✅ 段階 1（v2.9.0: `nav_parse/command.py` の型付き Command。実行・書き出し・検証の分岐の移行は段階 2 以降））| コマンドは解析後も文字列（`chord:ctrl|c`、`table:1:key:each=tab`）のまま扱われ、実行・書き出し・検証のたびに接頭辞で分岐・再分解している | 解析結果を型付きのデータ（dataclass）にする。新しいコマンドの追加が「型 1 つ＋解析＋実行」で済むようになる（大きい変更。段階的に） |
| R-36（✅ 一部（ラベル提供元・キー打鍵間隔はテストごとに戻す。v2.9.0 で Win+矢印の対象を引数に。`setting_store` の可変状態は Stage C / P2-05（PR #34）で SettingsRepository instance に移行済み））| 状態がモジュール全体の変数に分散（`nav_parse` のラベル提供元、キー打鍵間隔、`setting_store._active`、Win 配置の対象、候補の提供元） | 実行時の設定は `ExecutionContext` 経由で渡す。テストが前のテストの状態に左右される問題（実際に Q-02 で発生）も減る |
| R-37（✅ 段階 4）| 画像マッチのエンジンは `factory` で切り替える形だが、実際は OpenCV 固定 | R-01 の numpy 版に一本化し、切り替えの仕組みは削る |

### 4.4 堅牢性

| ID | 内容 | 対応案 |
| --- | --- | --- |
| R-38（✅ Xvfb・CI）| 画面まわりのテスト（7 ファイル）は tkinter が無い環境で実行されていない | ビルド・テスト環境に tkinter と仮想ディスプレイ（Xvfb）を用意し、UI リファクタ前に画面テストを動かす |
| R-40（✅ テスト共通の後始末）| 画面テストが残した Tk の部品を別スレッドの GC が回収すると、Tcl が強制終了する（テスト環境で発生）。アプリは Tk の親ウィンドウを最後まで保持するので同じ形では起きないが、Tk の部品を別スレッドで手放さないこと | テストの共通設定で、各テストの後に画面スレッドで GC する |
| R-39（✅ --clean-env・#23）| 依存は `requirements.lock` で固定しているが、ビルド環境の余分なパッケージが exe に入っている（R-02） | ビルド専用の仮想環境と、それを作るスクリプトを用意 |

---

## 4.5 進捗

| 段階 | 状態 | メモ |
| --- | --- | --- |
| 1 | ✅ | R-10 / R-11 / R-12 を修正。画面テストを Xvfb＋tkinter で動かせるようにした（R-38 の前倒し） |
| 2 | ✅ | R-20〜R-23 を削除（src 約 940 行、専用テスト 3 ファイル）。R-24 のうちテストが使う小さな API は残した。SPEC の「setting.txt を移行」は実装が無かったため記述を直した。テストの後に画面スレッドで GC する設定を追加（Tk 部品が別スレッドで回収されて Tcl が強制終了する問題、R-40） |
| 3 | ✅ | spec の `excludes` に不要パッケージ（lxml・pythonnet・bs4・yaml・setuptools・cffi・psutil・pywin32 など）を列挙。pyvda は comtypes だけを使うため pywin32 は外した。`requirements-build.txt` と `build_exe.py --clean-env`（専用仮想環境）を追加。Linux でのビルドで、アーカイブにそれらが入らないことを確認（Windows の exe サイズは要実測） |
| 4 | ✅ | 画像マッチを numpy 版（`ncc_engine.py`、FFT による `TM_CCOEFF_NORMED`）へ置き換え、OpenCV・Pillow 版・エンジン切り替え（`factory`・`engine_name` 引数・`image_match_engine` 設定）を削除（R-01 / R-21 / R-37）。乱数画像 40 件で OpenCV との差は最大 1.3e-5、位置は全一致。倍率違いの合成画面 150 件でも位置・倍率が全一致。単色テンプレートは OpenCV でも結果が揺れるため、こちらは常に「曖昧」で失敗させる。速度は Full HD・16 倍率すべて不一致で 0.62 秒（OpenCV 0.5〜0.8 秒）、100% で一致なら 0.15 秒。Linux onefile は 101 MB → **37.8 MB** |
| 5 | ✅ | R-31: AppController を責務ごとの 4 つ（フロー編集・データ・実行・設定）に分割（`src/controller/*`、公開 API は不変）。R-30: domain → infra・infra → services の逆流を解消し、層の向きをテストで固定（`test_architecture_layers.py`）。R-32: nav_parse を tokens / parser / parse_keys / parse_image / formatting / validation に分割（名前空間は不変）。R-33: 値の取り出し（`services/data_values.py`）とフロー制御の行き先（`services/flow_decision.py`）を純粋関数として分離。R-34: config.json と SettingFile の変換・検証・v1/v2 からの移行を `setting_schema.py` へ分離（`setting_store` はファイル入出力とキャッシュだけ。名前は従来どおり `setting_store` から import 可）。R-36: キー送信間隔は設定読込で書き換えず、実行の間だけ ExecutionContext の値を使い終了時に既定へ戻す。候補・ラベルの提供元に既定へ戻す関数を用意し、テストごとに戻す |

| 6 | ✅ | UI: コマンド入力補助・パレットの作り直し（カーソル位置のコマンドを対象、検索、実幅の折り返し）。第1弾（データパネル 2 段化・コマンド列が残り幅を使う・誤りのある行の強調・ツールバー整理とショートカット）、第2弾（ステータスバーに状態・開始/停止方法・対象範囲、原因へのクリック移動、未読込・未入力の案内、評価値の予定表示）、第3弾（フロー制御ダイアログを廃止して表の下の詳細欄へ、設定をタブ化、`app.py` を 988 行 → 498 行＋3 モジュールに分割） |

| 7 | ✅ | 機能追加（v2.7）: 停止・一時停止キー、`[IME]`、`[WaitImageGone]` / `[WaitWindow]`、クリップボード復元、行ごとの結果と失敗行への移動、`[Click]` / `[Move]` / `[Drag]` / `[Scroll]`、`[Run]` / `[Window]`、連続実行、フロー制御「データ列の値」と「この行を飛ばす」、`[Save]` / `[Load]`、選んだフローから実行・ステップ実行、送らずに試す、エラー時の画面保存、シナリオメニューと最近使ったシナリオ、操作の記録。操作コマンドは `nav_parse/actions.py` の表 1 つで解析・書き出し・検証 |

| 8 | ✅ | v2.8: Loop / LoopRows（Cursor 実装）のレビューと修正（同じフロー内の行ループの行飛ばし、本体内ジャンプでループを保つ、後方ジャンプだけを上限に数える、`[Loop:N]` 内の `[LoopRows]` を禁止、印だけのフローに間隔を入れない）、詳細レビュー（Win32 の型宣言、一時停止からの再開、連続実行の競合、フローまたぎ行ループの行端）、ツールバー・メニューの再配置。サイズ: Linux onefile 38.0 MB、Windows exe は見込み 23〜27 MB（Windows で要実測） |
| 9 | ✅ | v2.8.1: 脆弱性確認（pip-audit・bandit）。Pillow 10.0.0 の既知脆弱性 70 件 → 13.0.0 へ更新。画像テンプレの読み込みを PNG 限定・展開サイズ上限つきに。readme に他人のシナリオ・エラー時の画面保存・記録の注意を追記。bandit の中〜高の指摘は 0 件（低の指摘は誤検出か意図した起動処理） |
| 10 | ✅ | v2.8.2: Cursor の `feature/if-loop-control`（65ccb45）を検証して取り込み。main で再現した不具合は「入れ子の内側ループ開始から途中実行するとキー送信後に [EndLoop] エラー」。ほかはマーカー行の条件分岐欄のロック（選択肢・編集時の即時無効化・読込時のお知らせ）。データファイル解決・空白行での検査打ち切り・捨てたループの [EndLoop] 通過は main と同じ動作（自動生成シナリオ約 800 件で結果一致）。関数内 import をファイル先頭へ移動 |
| 11 | ✅ | v2.8.3: 設定のデータファイルが見つからないときにファイル選択が開かない件。`Path.is_dir()` はアクセス拒否・ネットワーク切断などで例外を投げ、Tk のコールバック例外は exe では見えないため「押しても何も起きない」になる。初期フォルダを残っている親フォルダから安全に選ぶ・TclError なら指定なしで再試行・失敗は表示、`report_callback_exception` でログとステータスバーへ。未読込のファイルは「（読み込めません）」と案内を表示。ダイアログ縮小スレッドの Win32 型宣言を追加 |
| 12 | ✅ | v2.8.3（追加）: アクセス権の評価と対策。`Path.exists/is_file/is_dir` は PermissionError などで例外を投げるため `src/infra/fs_safe.py` に安全な確認をまとめた。ファイル選択の開始フォルダは `os.scandir` で中を見られるフォルダだけ（実例: アクセス権の無いフォルダに実在するデータファイル）。読込・シナリオの読み書き・config 保存で、アクセス権・使用中（WinError 32/33）を利用者向けの理由で表示。config を保存できないとき同じエラーを毎回画面に出さない。アクセス権の無いシナリオを最近の一覧から消さない。config 読込・一時ファイル掃除・退避の確認で例外にしない。上限なし `[Loop]` を追加（中に操作必須・試行は 3 周で打ち切り） |
| 13 | ✅ | v2.8.4: リファクタ候補 1・2。(1) Win32 API の読み込み（`WinDLL` 20 か所）と型宣言（90 行・13 ファイル）を `src/infra/win32_api.py` に集約。`INPUT`（2 重定義）・`RECT`（3 重定義）・`POINT`・`MONITORINFO`・`WNDENUMPROC`・`HOOKPROC` を共有。宣言の無かったモジュール（`win_window` の前面ウィンドウ取得など）の 64bit ハンドル切り詰めも解消。`tests/test_win32_api.py` で集約を強制。(2) Linux のテストを全件通るように（Win32 代用品を `tests/_win_stub.py` へ。`SendInput` の戻り値、pyvda の代用、Windows の実 API の戻り値に頼るテストを明示化、Windows 専用の 3 件は理由付きスキップ）。GitHub Actions（Linux 判定＋pip-audit、Windows 参考）と README.md を追加 |
| 14 | ✅ | Windows の CI が 48% で止まる件。診断（テスト名・60 秒でスタック出力・120 秒で打ち切り）で、`TestV27Gui` 中の「開始ホットキーを登録できません」のメッセージボックス待ちと特定。原因は `tests/test_data_file_missing.py` が画面を閉じるだけで `controller.shutdown()` を呼ばず、ホットキー監視スレッドがキーを登録したまま残ったこと。修正: 後始末の追加、止め忘れた監視を止める共通フィクスチャ、メッセージボックスを記録して想定外なら失敗にする共通フィクスチャ、pyvda を読めない Windows（Server）で代用品。Windows の CI も 988 件成功し、判定に加えた |
| 15 | ✅ | リファクタ候補 E・C・F。(E) `nav_parse/__init__.py` の import 192 個のうち、外から使う 69 個＋定数 8 個を `__all__` で明示し、使っていない 126 個とスター import を削除。setting_store の再公開 4 個、テストの不要な import / 変数も整理し、pyflakes の警告 197 件 → 0 件。(C) どこからも使われていない 14 件（R-24 のコントローラのメソッド 6 個、旧 `[Repeat]` 用の `repeat_token_count` / `_repeat_balance_error` / `_find_repeat_end`、`_is_incomplete_bracket`・`append_token`・`SENT_DATA_COL`・未使用の WM 定数）を削除。vulture の残りは誤検出（ctypes の項目・コールバックの参照保持）かテストで確かめている公開関数。(F) CI の actions を Node.js 24 対応版へ、linux ジョブに pyflakes を追加 |
| 16 | ✅ | リファクタ候補 A。mypy のエラー 850 件（Windows として検査）→ 0 件。8 つの mixin が互いに使う属性・メソッドを、型チェック専用の土台 `ControllerHost`・`AppHost` に宣言（実行時は何も足さない）。あわせて直した型の誤り: `pending_finish_notice`・`_recorder`・`_image_manager` は None を入れるのに注釈が None を許していなかった、同じ変数を別の型で使い回し（キー名・送信モード・フォーカス行）、`int()` に任意の値を渡す箇所の型の絞り込み、Tkinter の型定義との食い違い（列の寄せ方・スクロールのコールバック・イベント・メニュー項目・親ウィンドウ）、ラムダの既定引数を `functools.partial` に。`mypy.ini` を追加し、CI の linux ジョブで型チェック |
| 17 | ✅ | リファクタ候補 B。ループの処理を 1 か所に。`_start_loop`（開始の印で枠を積む。`[Loop:0]` は飛ばす）と `_finish_loop_lap`（`[EndLoop]` で次の周か、枠を降ろすか）を、1 つのフロー内（トークン位置）とフローをまたぐループ（フロー位置）で共通に使う。1 つのフロー内の行ループで 2 回書いていた「周の始めのデータ列の条件分岐」を `_rows_lap_control` に。ジャンプ後の孤立した `[EndLoop]` など、フローをまたぐ側だけの決まりは `_run` に残す。自動生成シナリオ約 800 件・事例 28 件・ジャンプの事例で、結果が変更前と一致 |
| 18 | ✅ | リファクタ候補 D。`save_settings` の 25 個以上の引数を 1 つずつ書き分けていた約 120 行を、項目ごとの正規化の表 `_FIELD_NORMALIZERS` に沿って処理する形に（渡さなかった項目は今の値を引き継ぐ。None を「引き継ぐ」と読む項目と「上限なし」の意味を持つ項目を区別）。知らない名前は TypeError。アプリ本体の保存も `STATE_FIELDS` から状態を取り出す形にし、設定の項目を足すときの変更は SettingFile と表の 2 か所に。変更前と変更後で 9 通りの呼び出しの config.json が完全に一致することを確認 |
| 19 | ✅ | リファクタ候補 G。長い画面組み立て関数を役割ごとのメソッドに: `DataPanel.__init__`（184 行 → `_build_header` / `_build_preview` / `_build_status_bar`）、`AutoInputApp._build_ui`（116 行 → `_build_flow_pane` / `_build_flow_grid` / `_build_data_pane` / `_apply_tree_style`）、`FlowControlPanel.__init__`（115 行 → `_build_condition_rows` / `_build_action_row`）、`ImageTemplateManager.__init__`（111 行 → `_build_top_bar` / `_build_content`）。変更前と変更後でメイン画面と画像管理画面の部品 156 個の種類・位置・大きさ・表示が完全に一致することを確認。残る 80 行超は `SettingsDialog._commit_form`（95）、`ImageTemplateFormDialog.__init__`（93）、`SettingsDialog._build_data_section`（81） |
| 20 | ✅ | CI の linux でたまに「開始ホットキーを登録できません」のダイアログが出てテストが失敗した件。Linux の Win32 代用品の `GetMessageW` がすぐ戻るため、ホットキー監視のスレッドが登録の直後に終わり、`start()` が結果を読む順番しだいで成否が変わっていた（実際の Windows では止めるまで戻らないので起きない）。代用品の `GetMessageW` を、`PostThreadMessageW` の WM_QUIT が届くまで待つ形にし（スレッド番号の使い回しに備え、生きているスレッドに結び付ける）、`GetCurrentThreadId` も実際のスレッド番号を返すように。問題のテスト群 20 回・全体 3 回で失敗なし |
| 21 | ✅ | UI の速度。画面の更新 1 回ごとにコマンド行の解析が約 2,200 回（フロー 200 行）走り、更新の 8 割以上を占めていた。(1) `parse_nav_line` は同じ文字列の結果を覚える（画像コマンドは登録済みのラベルで解釈が変わるので毎回解析。毎回新しいリストを返す）。(2) 検査を「誤りだけ」（`nav_line_error`、覚えておける）と「正規化した表記つき」（`validate_nav_line`、列名・ラベルで変わるので覚えない）に分け、実行可否・誤りの行の表示は前者を使う。(3) `find_invalid_command` はフロー一式ごとに結果を覚える（画像コマンドを含むときを除く）。(4) フローの表は、行数が同じなら変わった行だけ書き換える（全行の作り直しをやめる）。計測（データ 1 万行、更新 1 回）: フロー 50 行 34→7 ms、200 行 115→8 ms、500 行 285→13 ms。自動生成シナリオ・事例の結果は変更前と一致 |
| 22 | ✅ | 長い関数の分割（続き）。`InputEngine._run`（246 行）を準備 `_prepare_run`・フローの繰り返し `_run_flows`・ループの印 `_step_loop_marker`・フロー 1 つ `_run_flow`・結果に応じた次の位置 `_follow_flow_result` / `_jump`・後片付け `_finish_run` に分け、実行位置などの状態を `_RunPosition` にまとめた。`SettingsDialog._commit_form`（整数欄 3 つの同じ処理を `_read_non_negative_int` に）、`_build_data_section`、`ImageTemplateFormDialog.__init__` も分割。自動生成シナリオ約 800 件・事例 28 件・ジャンプの事例の結果、設定画面と登録ダイアログの部品が変更前と一致 |
| 23 | ✅ | v2.8.5: `build_exe.py --clean-env` で作った exe が起動時に `ImportError: No module named numpy._core._exceptions` で落ちる件。v2.8.1 で numpy 2.4.2 に上げた一方、`requirements-build.txt` の PyInstaller は 6.11.1（2024-11）のままで、numpy 2.4 の構成に対応していなかった。クリーンな環境で同じ spec を使って再現し、除外設定（excludes）を外しても失敗、PyInstaller 6.22.3 では成功することを確認。PyInstaller を 6.22.3 に。再発防止として `Auto-Input.exe --self-check`（`src/self_check.py`）を追加し、`build_exe.py` は Windows でビルド後に自動実行、CI の windows ジョブも exe をビルドして確認する |
| 24 | ✅ | v2.8.6: リファクタ項目の精査（複雑度・カバレッジ・重複・関数内 import・未対応項目を計測）。(1) Q-05 修正: `[Table]` / `[Data:N]` の送信方法・値の型を順不同・どの位置でも受け付ける（以前は `[Table:1,type,date]` の type、`[Table:1,date,氏名]` の date が黙って捨てられ、キー入力のつもりが貼り付けになった）。同じ種類の重複は検証エラー。(2) 画面テスト 16 件（画像管理・フロー操作・セル編集・シナリオの読み書き）でカバレッジ 78%→82%（画像管理 12%→84%）。(3) 複雑な関数の分割: 画像コマンドの解析 47→18、操作の記録の変換 33→11、シナリオの検査 32→分割、ステータス表示 26→12。新旧比較（画像 12 万・記録 2 万・シナリオ 2 万・状態 5 万通り）で結果一致。(4) R-13 xlsx: 1 万行で 1.0 秒（openpyxl 0.63 秒、読み取り専用でも 0.52 秒）。結合セル・任意セルの参照を失うわりに効果が小さいので見送り。(5) R-14 CSV: 区切り・値の組み合わせ 3,000 通りで Sniffer の誤判定 0 件。対応不要。(6) 関数内 import 71 か所のうち、テストで差し替える・循環回避・起動時の負担のものは残し、`input_engine` の 7 か所を先頭へ。(7) この表の状態の印を実態に合わせた |
| 25 | ✅ | v2.9.0: 製品レベルのレビュー（19 項目）のうち、利用者の操作・実機での確認が要るもの（コード署名、DPI 対応、実機の通し試験、更新の通知）を除いて対応。P0: 第三者ライセンス表示（`tools/make_notices.py`・ヘルプから開く）、設定・ログ・エラー画面は exe の隣を既定とし、書き込めなければ `%APPDATA%\Auto-Input` へ（config.json の移行）、例外フックと起動失敗の表示、二重起動の防止、exe の版情報。P1: 管理者として動く入力先の検出、ロック画面・UAC 時の案内、コントローラー層の文言を `messages.py` へ（画面部品のラベルは対象外）、広い except の握りつぶし解消（テストで固定）、ログの個人情報の方針（`docs/LOGGING_POLICY.md`）、`[Run]` / `[Window]` を含むシナリオの読込確認。P2: R-35 段階 1（`nav_parse/command.py`）、`input_engine` からループの枠・`run_control` からホットキーと記録を分割、Win+矢印の対象をスレッド変数から引数へ（R-36 の一部）、画面テスト 44 件（GUI カバレッジ 75%→84%、全体 83%→85%）、評価値の名前の統一（Q-21 の一部） |
| 26 | ✅ | v2.9.0: 画像の待ち・検索の不具合（利用者の報告からのコードレビュー）。(1) `[WaitImageGone]` が確認用トークンを `[WaitImage:ID,0]` の解析で作っており、v2.8.6 の厳しい解析（Q-13）で「0」が一致度として不正になり IndexError で必ず停止していた。内部トークンを直接作る。(2) 確認は待ち時間 0 で呼ぶが、検索の繰り返しが「期限まで」で 1 回も調べず「消えた」と判定していた。少なくとも 1 回は調べる。(3) 照合 1 回の上限 3 秒を超えると待ち時間が残っていても `ImageMatchTimeout` で停止していた（全倍率の不一致は 4 コアで Full HD 0.86 秒・4K 3.3 秒・3 画面 2.1 秒）。上限を画素数に比例させ（Full HD 3 秒〜最大 30 秒）、待ち時間で削らず、超えても待ち時間までは再検索する。最後の理由は照合の結果（最高一致度）を優先する。回帰テスト `tests/test_image_wait_fixes.py` |
| 27 | ✅ | v2.9.0: `[Image:ID,rest]` / `[WaitImage:ID,rest]`（見つからなければフローの残りを飛ばす）。「出たときだけ実行」をフロー制御とジャンプの 2 フロー無しで書けるようにした。エンジンでは `_run_image_token` が印を立て、`_run_action` が `rest` を返し、`_execute_token_block` がフローの終わり（フロー内ループの中ならその周の終わり）へ進める。`rest` はトークン列の外へ出ないので、ジャンプ・ループの状態（`_RunPosition`）には触れない。テスト `tests/test_image_rest.py` |

## 5. 進め方（提案）

UI リファクタの前に、壊れにくい順に進める。各段階でテスト全体を前後比較する（これまでと同じ方法）。

| 段階 | 内容 | ID | リスク |
| --- | --- | --- | --- |
| 1 | バグ修正（最近使ったコマンド・ログ・Tk のスレッド安全） | R-10, R-11, R-12 | 低 |
| 2 | 使われていないコードの削除 | R-20〜R-24 | 低 |
| 3 | ビルドの整理（専用仮想環境・excludes） | R-02, R-39 | 低（exe の動作確認は Windows で必要） |
| 4 | 画像マッチを numpy 版へ置き換え（OpenCV 除去） | R-01, R-21, R-37 | **中**。合成画像で OpenCV と結果を突き合わせて確認できるが、実画面での確認は Windows で必要 |
| 5 | 構造の分割（コントローラ・解析・エンジン・設定） | R-30〜R-34, R-36 | 中。挙動は変えない |
| 6 | 画面テスト環境の用意 → UI リファクタ | R-38 | — |
| 後回し可 | コマンドの型付き表現 | R-35 | 大 |
| 後回し可 | xlsx 読込の高速化、CSV 区切り判定 | R-13, R-14 | 中（計測してから） |

| R-18（✅ Stage B-1 / PR #31）| ⚡ | NCC画像マッチのFFT・積分画像・倍率workerの作業配列が画面サイズに応じて増えるが、並列数にメモリ予算がない | 4K・複数画面相当でピークメモリが増大する可能性 | FFT shape / dtypeから画面保持分とworker単位の配列量を推定し、768 MiBのソフト予算でworker数を1〜3へ適応。Linux / Windows CI成功。実画面・ピークRSS測定は未実施 |
| R-19（✅ Stage B-2 / PR #32）| 🐛 | MainThreadDispatcherの無制限キューとclose/post競合 | UI更新遅延・メモリ増加・close後callback残留 | 通常2,048件 / 重要128件の有限キュー、意味キーcoalesce、重要通知backpressure、Conditionによるclose/post同期、pending/age/dropメトリクスを実装。CI Run #81 Linux / Windows 成功 |
| R-20（✅ Stage C / P2-04 / PR #33）| ⚡ | CSV読込でファイル全体のbytes・decoded text・中間行配列を重複保持 | 大容量CSVでピークメモリがファイルサイズの数倍になる可能性 | csv.reader のストリーミング読込へ変更し、最終ExcelData.rows / raw_rowsを同時生成。UTF-8 BOM / UTF-8 / CP932、TSV、引用符内改行、空行・列幅正規化をテスト。PR #33 merge `8f24808`、CI Run #83 Linux / Windows成功、main CI Run `48776972939` も成功。入力上限は未決定 |
| R-21（✅ Stage C / P2-05 / PR #34）| 🧩 | setting_store の設定パス・キャッシュ・読込警告・書込禁止状態がモジュールに結合 | 複数設定パス・再初期化・テスト間で状態が混線する | SettingsRepositoryへ可変状態を集約。Path / provider 注入、既定repository互換facade、複数インスタンス分離テスト。モジュールグローバルの可変状態を除去。PR #34 merge `131ce0c`、Linux / Windows CI Run `48787659510` 成功、main post-merge Run `48788335606` も両環境成功。 |
| R-25（✅ Stage C / P2-06 / PR #35）| 🛡️ | `_atomic_write_text` が固定名 `.tmp` を共有し、作成・書込例外後の一時ファイル残存も限定的にしか処理しない | 複数writerの衝突、他の一時ファイル上書き、失敗時の残骸 | `mkstemp` で同一ディレクトリに一意作成し、flush / close後にreplace。fdopen / replace失敗時の旧ファイル保持とtemp cleanup、既存 `.tmp` 保護、並行writerテストを追加。PR #35 squash merge `ca37837`、PR CIおよびmain post-merge Run `48794697227` のLinux / Windows成功。fsyncは行わず、電源断耐久性は対象外。 |


## 2026-12-11 追加レビュー: P2-07 大容量CSV

**Stage 1 完了（PR #36 / squash merge `083fb4b`）。** CSV/TSVは `raw_rows` を生成せず、`CellWorkbook` は `headers` / `rows` から対象セルを遅延解決する。シート表示は2,000行×100列以内。Excel/xls/xlsxのraw値・number formatの処理は変更していない。

**検証結果:** Linux / Windows PR CI成功。Linux pytest 1,173 passed / 4 skipped / 161 subtests passed。50,000行回帰テスト成功。Linux / Python 3.12の100,000行×4列合成CSVは読込0.1857秒、ピークRSS high-waterは読込前50,968 KiB、読込・表示後92,952 KiB（差分41,984 KiB）。raw_rows=0、キャッシュ1セル、シート表示2,000行。単発の現行測定であり、変更前比較・読込後current RSSではないため、メモリ削減率は未確定。

**残課題:** `ExcelData.rows` は全件メモリ保持のまま。製品仕様としてSQLiteは不採用。次段階は元CSVを正本とするファイルバックドCsvRowStore（256行間隔の不透明seek cookie疎索引、最大512行・概算8MiBのLRU、Sequence互換API、ファイル変更検知、CellWorkbook.close()連動）。設計・必須テストは `docs/CSV_LARGE_DATA_PLAN_2026-12-11.md` を参照。rows参照監査とquoted newlineを含むtell/seek実証が未完了のため、まだ実装済みとは扱わない。


## 2026-12-12 follow-up: CsvRowStore residual hardening

PR implementation is in progress on `hardening/csv-rowstore-residuals`. Added source metadata plus sampled-content fingerprints, open/path race checks, expected-header consistency, periodic iterator validation, and source validation before cached CellWorkbook values/grids are returned. Cache size accounting no longer re-encodes strings, and individually oversized rows are not retained.

Regression coverage now includes same-size edits with restored mtime, atomic replace, edits during a long iterator, parallel iterator/random reads, oversized cache rows, close idempotency, cached-cell invalidation, and Sequence reverse/slice behavior. Linux CI adds 500,000- and 1,000,000-row benchmark runs after the existing 100,000-row run.

**Limitations stated explicitly:** sampled hashing does not detect arbitrary modifications outside sampled regions when filesystem metadata is also forged; parsing a huge individual field still requires proportional transient memory; 8 MiB is a shallow cache estimate, not an RSS cap. PR CI Run `48810560916` succeeded on Linux and Windows. Linux: 1,189 passed / 4 skipped / 161 subtests; pyflakes, mypy, and pip-audit passed. Windows: 1,191 passed / 2 skipped / 161 subtests; EXE build, `--self-check`, and ProductVersion `2.9.0` passed. Linux 100k / 500k / 1m read times were 1.6091 / 8.1186 / 16.2679 seconds; random 1,000-access times were 0.3427 / 0.3452 / 0.3419 seconds; peak RSS high-water deltas were 1,792 / 2,176 / 2,176 KiB. These are single-run CI values, not current RSS. No same-environment legacy baseline exists, so no relative improvement claim is made. SQLite, DB, sidecar, and temporary DB remain excluded.
