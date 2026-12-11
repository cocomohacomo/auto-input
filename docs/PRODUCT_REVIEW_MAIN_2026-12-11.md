# main 全域プロダクトレベルコードレビュー（2026-12-11）

## 0. 結論

- 対象リポジトリ: `cocomohacomo/auto-input`
- 対象ブランチ: `main`
- 基準コミット: `445edf8233e7c857c5e4441cde4b0fea39a122cb`（PR #24 merge）
- アプリ版: v2.9.0
- 対象: GUI / controller / domain / services / infra / Win32 / image matching / persistence / data readers / build / CI / tests / product docs
- 実機確認が必要な操作は本レビューの合格根拠に含めない。

**総合判定: CI・基本設計は良好。ただし、メモリ上限・巨大入力・UIキュー・パス確認に製品レベルで改善すべき具体的なリスクが残る。**

基準レビュー時点の run #54 に加え、Stage B-1 / B-2 の各 PR CI が Linux / Windows とも成功。PR #32 merge 後の main CI Run #82（`48773305673`）は Linux / Windows とも成功。これは自動検証の成功を示すが、4K/複数モニターの実画面、DPI、UAC、実際の入力先アプリとの統合、長時間連続運転を保証しない。

この文書は、コードから直接確認できた問題、構造上のリスク、計測で確定させるべき仮説を分離し、実機を使わずに進められるリファクタ計画を定義する。未実施の改善を「修正済み」とは扱わない。

## 1. 検証根拠と範囲

### 1.1 参照した実装・仕様

- `SPEC.md`: コマンド文法、設定、実行意味論、データ読込、画像マッチ仕様
- `ARCHITECTURE.md`: 層構造、主要モジュール、スレッド、実行フロー
- `.github/workflows/tests.yml`: Linux / Windows CI
- `requirements.lock` / `requirements-build.txt` / `Auto-Input.spec` / `build_exe.py`: 依存固定、配布ビルド、除外設定
- `src/services/data_reader.py`, `src/domain/models.py`: Excel / CSV / XLS、遅延セル参照
- `src/infra/image_codec.py`, `src/infra/image_match/ncc_engine.py`: 画像デコード、NCC、FFT、倍率並列化
- `src/gui/main_thread.py`, `src/infra/hotkey_listener.py`: UI dispatcher、ホットキー監視
- `src/paths.py`, `src/infra/setting_store.py`, `src/infra/app_log.py`: パス解決、設定永続化、ログ
- `docs/CODE_REVIEW.md`, `docs/PRODUCT_REVIEW_2026-12-11.md`: 過去の改善履歴と既知事項

### 1.2 検証済みと未検証の境界

| 項目 | 判定 | 根拠・制限 |
|---|---|---|
| Linux CI | PASS | run #54 完了 |
| Windows CI | PASS | run #54 完了 |
| pyflakes / mypy | PASS | Linux workflow の各ステップ完了 |
| pytest | PASS | Linux / Windows workflow の各ステップ完了 |
| pip-audit | PASS | pinned requirements の監査ステップ完了 |
| PyInstaller / exe self-check | PASS | Windows workflow のビルド・起動チェック完了 |
| 実画面のDPI / 4K / 複数モニター | 未検証 | 実機が必要 |
| 実アプリへの入力・IME・UIPI | 未検証 | 実機・対象アプリが必要 |
| 長時間連続実行時のRSS / ハンドル数 | 未検証 | 専用負荷試験が必要 |
| 大容量・悪意あるExcel / PNG入力 | 未網羅 | 現状のCI成功だけでは保証しない |

CI成功は「そのコミットの workflow に定義された検査が通った」という意味に限定する。実機検証済み、全入力サイズに対して安全、性能目標達成とは表現しない。

## 2. アーキテクチャ健全度

### 2.1 良好な点

1. `gui → app_controller → domain/services → infra` の依存方向が明示され、層境界テストも存在する。
2. Win32 DLL ロードと API 型宣言を `win32_api.py` に集約している。64bit HWND / LPARAM の切り詰め防止は重要な基盤改善。
3. 入力エンジン、controller、parser、設定スキーマを段階的に分割し、既存公開 import を維持する互換レイヤーを置いている。
4. コマンドの解析・正規化・検証が独立した domain 層に寄せられ、画像未検出と照合エラーも例外型で区別する。
5. 設定保存は同一ディレクトリの一時ファイルから replace する方式で、破損設定の退避、ログ個人情報方針、二重起動防止、クラッシュフックが実装済み。
6. Linux の Win32 stub と Xvfb、Windows の実 Win32 API を使う CI の二系統がある。Windows job も判定対象になっている。
7. 画像NCCの次点ピーク計算で相関配列全体のコピーを避けるなど、実測に基づく速度・メモリ改善の履歴がある。

### 2.2 健全度上の注意

- `nav_parse/command.py` の型付き Command は導入段階であり、実行・書き出し・検証のすべてが型付き表現へ移行したわけではない。文字列トークンと型付きCommandの二重表現を長期化させない。
- `setting_store._active`、候補提供元、ラベル提供元などモジュールグローバル状態が残る。テスト順序依存・複数インスタンス・再初期化の境界を引き続き固定する。
- `CellWorkbook` は遅延読込コールバックとキャッシュを持つ可変オブジェクトであり、close と resolve のライフサイクル契約を明文化する必要がある。
- CI は正しさの回帰を検査するが、NCCの大画面メモリ、Excelの巨大な結合範囲、UIキュー滞留、長時間のリソース増加を継続的に測定するベンチマークではない。

## 3. 確認できた具体的な改善項目

優先度: P0 = データ損失・重大な誤動作の可能性、P1 = 製品の安定性・リソース上限に影響、P2 = 保守性・性能・診断性の改善。

### P1-01: PNGデコードキャッシュのメモリ上限が実質的に大きい

**場所:** `src/infra/image_codec.py` の `_decode_png_cached`

現状は `@lru_cache(maxsize=32)` でデコード済みRGB画像を保持する。読み込み上限は 1辺4096px、展開後PNGデータ32MiB、入力文字列8MiB。4096×4096 RGBの画素バッファだけで約48MiBとなるため、32件保持すると画素領域だけで約1.5GiBに達し得る。これは上限値から導ける理論値であり、実測RSSではない。キャッシュキーの文字列も保持される。

**影響:** 複数の大きなテンプレートを含むシナリオを読み込むと、一般的なPCでメモリ圧迫・ページング・OOMの可能性がある。

**推奨リファクタ:**
- 件数LRUを廃止し、デコード画像の `width × height × channels` を基準にした総バイト予算LRUへ変更する。
- 既定予算を小さく設定し、予算超過時は古い項目から退避。1件だけでも予算を超える場合はキャッシュせず返す。
- キャッシュ返却値は共有変更されないよう、現行どおり呼び出し側へ copy を返す契約を維持する。
- `cache_info` 相当の件数・保持バイト・hit/missをテスト用に観測可能にする。
- 4096px境界、複数画像、キャッシュeviction、返却画像の変更がキャッシュ元へ波及しないテストを追加する。

### P1-02: Excel / XLS結合セルマップが結合範囲の面積に比例して膨張する

**場所:** `src/services/data_reader.py` の `_merge_origin_map` / `_xls_merge_origin_map` / `extract_cell_workbook`

xlsxは `merged.cells` を全列挙し、各座標を辞書へ登録する。xlsも各結合範囲の全セルを二重ループで辞書へ登録する。xlsxは全ワークシートについて読込時にマップを作る。したがって、結合範囲が広い場合、表示上限（2000行×100列）とは無関係に結合範囲の全セル分の時間・メモリを消費する。

**影響:** 巨大な結合範囲を含むブックで読込遅延またはメモリ枯渇。通常の小さな結合範囲では顕在化しない。

**推奨リファクタ:**
- 全セル展開辞書をやめ、結合矩形（min_row/max_row/min_col/max_col/origin）のリストを保持する。
- 座標照会は範囲検索で原点へ解決する。シート内の範囲数が多い場合は行インデックスまたは区間木を使い、単純な全範囲走査を避ける。
- xlsx / xls で共通の抽象化を使い、1セル・境界・重複・隣接範囲・巨大範囲を検証する。
- 既存の結合セル参照意味論を変えない。ブック全体の読込時間とピークRSSを比較する。

### P1-03: NCC画像マッチのメモリ作業量に画面サイズベースの予算がない

**場所:** `src/infra/image_match/ncc_engine.py`

`_Screen` は画面配列、FFTスペクトル、2つの積分画像を保持する。さらに倍率照合は最大3 workerで並列化され、各workerはテンプレートFFT、分子配列、窓統計などの一時配列を生成する。画像マッチは4K・複数モニターを想定している一方、実行前に画素数・FFT shape・推定作業メモリから同時実行数を決める予算制御は確認できない。

**判定:** メモリ枯渇が現行CIで再現したわけではない。大画面・複数画面での高リスク設計項目。

**Stage B-1 実装結果（PR #31、CI Run `48769203469` Linux / Windows 全ジョブ成功）:**
- FFTスペクトル・積分画像・倍率ごとのFFT/相関/窓統計配列から、画面保持分とworker 1個分の概算メモリを算出。
- 既定予算768 MiBを目安に、倍率worker数を最大3から1〜3へ適応。予算超過時も正確性を優先して最低1 workerで処理する。
- 1080p / 4K の推定値増加、予算に応じた1/2/3 worker選択、逐次・並列の結果一致を自動テストで検証。
- Linux: pyflakes / mypy / pytest / pip-audit 成功。Windows: pytest / PyInstaller build / `--self-check` 成功。PR #31 は squash merge 済み（`437c960`）。
- 768 MiBはworker並列数の制御用ソフト予算であり、プロセス全体のRSS上限・実画面でのピークRSS削減を保証しない。実画面・4K・複数画面相当の計測は未実施。

**推奨リファクタ:**
- `_Screen` と各倍率の一時配列の最大shape・dtypeから推定メモリ量を計算する。
- 推定値に応じて並列数を1〜3へ適応させる。大画面で逐次化しても結果順序・最高スコア選択は維持する。
- FFT shape、画素数、worker数、所要時間、ピークRSSを測定するベンチマークを追加する。
- abort / timeout 時にworker完了を待つこと、前回照合の配列が次回へ残らないことを確認する。
- 実画面の照合精度・座標は実機検証に分離する。

### P1-04: CellWorkbookの遅延セルキャッシュが無制限

**場所:** `src/domain/models.py` の `CellWorkbook.resolve`

シートごとに参照済みセルを `cells` 辞書へ蓄積し、上限・evictionがない。大量のユニークな `[Data:sheet,cell]` 参照を長時間実行すると、セルキャッシュが増え続ける。

**推奨リファクタ:**
- 実行中に再参照される頻度と、シートビューが参照するセル数を計測する。
- bounded LRU、または実行単位キャッシュへの移行を検討する。
- キャッシュ削除で遅延読込の正確性や値型（日付・数値書式）が変わらないテストを追加する。
- ブックclose時にキャッシュも確実に解放する。close後resolve/load_gridの動作を契約化する。

**Stage A-3 実装結果（PR #28、CI Run `48763984682` 全ジョブ成功）:**
- `CellWorkbook` のセルキャッシュをブック全体で最大 4,096 セルの LRU に変更。初期投入セルも上限対象とする。
- eviction 後は元の遅延読込 callback から再取得し、`CellRaw` 等の生値を保持して値型変換の意味を維持する。
- `close()` は冪等とし、セルキャッシュ・遅延読込 callback を解放。close 後の `resolve()` / `load_grid()` は `None` を返す。
- LRU 順序、複数シート間の上限、初期キャッシュ、日付書式、close 後の動作を自動テストへ追加。
- Linux: pyflakes / mypy / pytest / pip-audit が成功。Windows: pytest / PyInstaller build / `--self-check` が成功。
- 4,096 は初期の安全上限。実データにおける再参照頻度・RSSの測定値は未取得であり、性能実測の合格とは扱わない。

**Stage B-2 実装結果（PR #32、merge `28db1db`、CI Run #81 Linux / Windows 成功）:**\n- 通常UI通知2,048件、重要通知128件の有限キューへ分離。通常通知の上限超過は破棄数を記録し、重要通知は画面スレッド側のinline実行またはworker側のbackpressureで保持する。\n- `progress` / `current_row` / `status` / `refresh` / 評価値を意味キーでcoalesce。完了・終了・エラー・停止・警告・ホットキー・同期UI呼出しは重要通知として優先。\n- `Condition`でpost/close/popを同期し、close後のpostを拒否。pending数・最大滞留時間・破棄数を公開。上限・coalesce・優先度・close競合のテストを追加。\n- Linux: pyflakes / mypy / pytest / pip-audit 成功。Windows: pytest / PyInstaller build / `--self-check` 成功。Tk APIは引き続き画面スレッドだけから呼ぶ。\n\n### P2-01: MainThreadDispatcherのキューが無制限（完了: PR #32）

**場所:** `src/gui/main_thread.py`

旧実装では `queue.SimpleQueue` が無制限で、1 tickあたり最大200件を20ms周期で処理していた。producerがUI消費速度を上回るとキューが伸び続け、メモリ増加とUI更新遅延につながる。close/post競合で閉じたdispatcher内に未処理callbackが残る可能性もあった。これらはPR #32で修正済み。

**推奨リファクタ:**
- 更新種別ごとに最新値へ集約できるUI通知はcoalesceする。
- キューの最大件数、破棄方針、重要イベントの優先度を定義する。重要な完了・エラー通知は単純に捨てない。
- close/postの同期をLockまたはclose sentinelで保証する。
- キュー滞留数、最大滞留時間、破棄数をテスト用に計測する。
- TkのAPIは引き続き画面スレッドだけから呼ぶ。

### P2-02: 書込可否プローブが固定ファイル名を上書きする

**場所:** `src/paths.py` の `is_writable_dir`

`.auto-input-write-test-{pid}` という予測可能な名前を `open(..., "wb")` で作る。PID再利用や同名ファイル残存時に、既存ファイルを切り詰めてから削除する可能性がある。

**推奨リファクタ:**
- `tempfile.NamedTemporaryFile(delete=False, dir=folder)` 等で排他的に一意なファイルを作る。
- 作成・close・unlinkの各失敗を安全に処理し、書込可否の判定と後始末を分離する。
- 同名の既存ファイルが保護されるテスト、アクセス拒否・読み取り専用・削除失敗テストを追加する。

**Stage A-4 実装結果（PR #29、CI Run `48766063441` Linux / Windows 全ジョブ成功）:**
- `tempfile.mkstemp` で排他的な一意ファイルを作成し、既存のPID固定名ファイルを上書きしない。
- 作成/close失敗は書込不可、unlink失敗は書込可否の判定と分離し、後始末失敗で起動判定を誤らせない。
- 既存名保護、作成拒否、close失敗、unlink失敗の回帰テストを追加。
- Linux: pyflakes / mypy / pytest / pip-audit 成功。Windows: pytest / PyInstaller build / `--self-check` 成功。
- unlink失敗時は一時ファイルが残る可能性がある。書込可否の判定自体は、排他的な作成とcloseが成功した事実に基づく。

### P2-03: 破損configの退避ファイルが再度上書きされ得る

**場所:** `src/infra/setting_store.py` の `_backup_unreadable_config`

`.bak` が存在すると `.broken` を選ぶが、`.broken` 自体が既に存在する場合の衝突回避がない。繰り返し破損configを処理すると、以前の復旧材料を上書きする可能性がある。

**推奨リファクタ:**
- `.bak` / `.broken` に加え、連番または一意なtimestamp付き退避名を使い、既存ファイルを絶対に上書きしない。
- 退避成功・失敗・複数回起動のテストを追加する。
- 元configを読めない場合に上書き保存を止める現行の安全動作を維持する。

**Stage A-5 実装結果（PR #30、CI Run `48767897509` Linux / Windows 全ジョブ成功）:**
- `os.open(..., O_CREAT | O_EXCL)` で退避先を排他的に確保し、`.bak` → `.broken` → `.broken.1` 以降の順で衝突を回避。
- コピーは確保済みファイル記述子へ行い、コピーまたはメタデータ複製に失敗した場合は不完全ファイルを可能な範囲で削除。
- 既存の `.bak` / `.broken` / 連番ファイルの内容保持と、繰り返し破損時の新規退避をテスト。読み取れない config を自動上書きしない既存動作も維持。
- Linux: pyflakes / mypy / pytest / pip-audit 成功。Windows: pytest / PyInstaller build / `--self-check` 成功。PR #30 は squash merge 済み（`b965b9a`）。

### P2-04: CSV読込がファイル全体を複数表現で保持する

**Stage C 実装完了（PR #33、merge `8f24808`、CI Run `48775996622` Linux / Windows 全ジョブ成功。main CI Run `48776972939` も両環境成功）:** `read_csv` をストリーミング化し、全バイト列・全デコード文字列・中間行配列を同時に保持しない。最終 `ExcelData.rows` は保持するが、CSV/TSVの `raw_rows` は生成せず、擬似Workbookも全セル格子を複製しない（P2-07で実装中）。UTF-8 BOM / UTF-8 / CP932、Sniffer、引用符内改行、空行除去、列幅正規化、TSVを回帰テストで確認。TSVフォールバックとmypy型エラーを修正後、Linux / Windows CIが成功。入力サイズ／行数／列数の上限は未導入であり、別途仕様決定が必要。

**場所:** `src/services/data_reader.py` の `read_csv`

`read_bytes` で全バイトを読み、decodeした文字列、CSV readerの行配列、正規化後の行配列を順次作る。大容量CSVではピークメモリがファイルサイズの数倍になり得る。

**推奨リファクタ:**
- 対応する最大ファイルサイズ・最大行数・最大列数を製品仕様として決める。
- 文字コード判定のための先頭サンプルと、実データのストリーミング処理を分ける。
- ExcelDataが全行を必要とする現行仕様を維持する場合も、重複中間配列を減らす。
- BOM、UTF-8、CP932、引用符内改行、空行、区切り判定の互換性テストを維持する。

### P2-07: 数万行CSVでのデータ表現重複

**Stage 1 実装・マージ済み（PR #36 / merge `083fb4b`）。** CSV/TSVの `raw_rows` 全件生成を廃止し、`CellWorkbook` は `headers` / `rows` からセルを遅延解決する。シート表示は2,000行×100列以内だけmaterialize。Excel/xls/xlsxのraw値・number formatは変更しない。

**検証:** Linux / Windows PR CI成功。Linuxは1,173 passed / 4 skipped / 161 subtests passed。50,000行回帰テスト成功。100,000行×4列の合成CSVは読込0.1857秒、ピークRSS high-water 50,968 KiB（読込前）→92,952 KiB（読込・表示後）、差分41,984 KiB。raw_rows=0、セルキャッシュ=1、表示行=2,000。これは単発の現行実装測定であり、変更前比較ではないため、削減率や改善量は未確定。

**残課題:** `ExcelData.rows` は全行をメモリ保持する。入力ファイルサイズ・行数・列数の上限も未定義。製品仕様としてSQLiteは不採用であり、DB/sidecar/一時DBも作成しない。Stage 2は元CSVを正本とするファイルバックドCsvRowStoreへ移行する。設計は `docs/CSV_LARGE_DATA_PLAN_2026-12-11.md` に確定済み。256行間隔の不透明seek cookie疎索引、最大512行・概算8MiBのLRU、Sequence互換API、ファイル変更検知、CellWorkbook.close()連動を実装する。実装前にrows参照の全監査とTextIOWrapper tell/seek + quoted newlineの再現テストが必要。10k/50k/100k/500k行の同一条件性能比較と変更前ベースライン、current RSS、ランダムアクセス・長時間処理の計測も未実施。

**場所:** `src/services/data_reader.py` の `read_csv` / `_attach_table_workbook`、`cell_workbook_from_table_data`

### P2-05: 設定ストアの可変グローバル状態

<badge color="success">完了</badge> **PR #34 / merge `131ce0c`。** SettingsRepository が可変状態を instance 内に所有し、モジュール関数は既定 instance への互換 facade とした。複数 instance のパス・キャッシュ・警告・書込禁止状態の独立性を検証済み。Linux / Windows CI とも成功し、main post-merge CI Run `48788335606` も両環境で成功。旧来の「推奨リファクタ」記述は完了済みのため削除し、未完了課題として扱わない。

### P2-06: 固定名一時ファイルの書込競合・後始末

**Stage C 完了（PR #35 / merge `ca37837`）。** `_atomic_write_text` を `tempfile.mkstemp` による同一ディレクトリ内の排他的な一意ファイルへ変更。UTF-8で書いて flush / close 後に `os.replace` する。replace失敗やstream open失敗では一時ファイルを削除し、元の保存先を保持する。固定名 `.tmp` は作らず、既存の同名ファイルも触らない。PR CIおよびmain post-merge CI Run `48794697227` のLinux / Windows両ジョブ成功。fsync / ディレクトリ同期は行わず、電源断時の永続化保証は対象外。

**場所:** `src/infra/setting_store.py` の `_atomic_write_text`

**検証上の留意点:**
- 同じディレクトリに一意なファイルを排他的に作成し、Windowsでもreplace前にcloseする。
- 書込・close・replace失敗で既存configを残し、一時ファイルの削除を試みる。削除自体が拒否された場合は残存し得るが、元の例外は維持する。
- flush / close は行うが fsync は行わない。突然の電源断・ストレージ障害に対する完全な耐久性は保証しない。

## 4. 性能・安定性の追加検証項目

| ID | 領域 | 検証内容 | 成果物・合格条件 |
|---|---|---|---|
| PERF-01 | NCC | 1080p / 4K / 3画面相当の合成配列、全倍率・不一致・早期一致 | p50/p95、ピークRSS、worker数。メモリ予算を超えない |
| PERF-02 | PNG cache | 最大サイズ画像を複数件 decode / eviction | キャッシュ保持バイトが設定予算以下 |
| PERF-03 | Excel merge | 巨大な結合範囲、複数シート、xls/xlsx | 時間・ピークRSSが結合面積に比例して爆発しない |
| PERF-04 | CellWorkbook | ユニークセルを大量解決、close、再参照 | キャッシュ上限、close後の明示的動作 |
| PERF-05 | Dispatcher | 高頻度producer、遅いUI consumer、close競合 | キュー上限、滞留時間、終了後callback残存なし |
| PERF-06 | CSV | 100MB級の合成入力、引用符内改行、各文字コード | ピークRSS・読込時間・互換性 |
| STAB-01 | 設定 | 書込途中失敗、replace失敗、破損・復旧の連続 | 元データ保全、退避ファイル非上書き |
| STAB-02 | Thread | hotkey start/stop、dispatcher close、workbook closeの競合 | deadlock / leaked thread / callback後出しなし |
| STAB-03 | 長時間 | 画像照合・データ解決を繰り返す | RSS、thread、handle、cacheの単調増加なし |
| SEC-01 | 入力境界 | PNG decompression、巨大merge、異常CSV/XLSX | 明示エラーで終了し、プロセス全体を落とさない |

## 5. 実機なしで進めるリファクタの推奨順

### Stage A: データ保全・メモリ上限（最優先）

1. P1-01 PNGキャッシュをbyte-budget化。
2. P1-02 xlsx/xls結合セルマップを矩形ベースへ変更。
3. P1-04 CellWorkbookキャッシュの上限・close契約を追加。
4. P2-02 書込プローブを一意な一時ファイル方式へ変更。
5. P2-03 破損configの退避を非上書き化。

各項目は単独PRまたは小さなコミットに分け、既存形式の読み書き・値解決結果を前後比較する。

### Stage B: 実行時の負荷制御

1. P1-03 NCCメモリ推定とworker適応制御。
2. P2-01 dispatcherのcoalesce / bounded queue / close競合対策。
3. PERF-01〜05のベンチマークをCIとは別の性能workflowまたは手動workflowへ追加。

### Stage C: データ読込・構造整理

1. P2-04 CSV中間配列を削減（完了。入力上限の仕様決定は残課題）。
2. P2-05 setting storeをrepository instanceへ段階移行（完了。PR #34 merge `131ce0c`、Linux / Windows CI成功）。
3. P2-06 atomic writeの一意tmp・障害回復テスト（完了。PR #35 / merge `ca37837`）。
4. 型付きCommandをparser → validator → formatter → engineの順に段階移行。文字列APIは互換層として残す。

### Stage D: 品質ゲート

- pyflakes / mypy / pytest / pip-auditを継続必須とする。
- Windows build + `--self-check` + ProductVersion照合を必須とする。
- 性能テストは通常のunit testと分け、実行時間・RSSの基準値を記録する。
- 既存のscenario corpusをgolden testとして保存し、フロー結果・送信順・停止理由・行移動・クリップボード状態を比較する。
- リファクタごとに公開API、設定schema v3、シナリオ互換、コマンド正規化の差分を検証する。

## 6. 実機検証へ残す項目（本計画の対象外）

1. DPI 100/125/150/200%、異なるDPIの複数モニターでのキャプチャ・クリック座標。
2. 4K・3画面での実画面キャプチャとNCC一致精度。
3. 実アプリへのSendInput、IME、日本語入力、UIPI / 管理者権限、ロック画面。
4. 実際のポップアップ・画面遷移に対するWaitImage / WaitImageGone / skip / rest。
5. 長時間の実操作でのCPU・RSS・GDI/User handle・ホットキー解除。
6. 署名済み配布物、SmartScreen、ウイルス対策ソフト、インストール先ACL、更新通知。

これらは合成データ・CI成功で代替しない。

## 7. 既存候補の扱い

- xlsxをread_only=Trueへ変更する案（過去R-13）は、既存記録で1万行の比較があり、結合セル・任意セル参照とのトレードオフから見送り済み。再検討は今回の結合マップ改善後に、同じ実データ・メモリ計測を行ってからとする。
- CSV Snifferの置換（過去R-14）は、3,000組み合わせで誤判定0件という既存記録があり、現時点で優先度を上げない。
- OpenCV除去、Win32宣言集約、controller/parser分割、mypy/pyflakes導入、画像未検出例外分類、zlib完全性検証、NCC次点ピークの全配列コピー除去は既存実装・履歴を尊重し、同じ改善を重複実装しない。
- コード署名・実画面DPI・更新通知は実機または配布工程の課題であり、実機不要のリファクタと混ぜない。

## 8. 完了条件

本ドキュメントのマージは「全課題の修正完了」を意味しない。レビュー計画の確定を意味する。

実装PRごとの完了条件:
1. 変更前の挙動を固定する回帰テストがある。
2. 新旧結果比較または明示的な仕様テストがある。
3. Linux / Windows CIが成功する。
4. 性能・メモリ項目は測定値と環境を記録する。
5. 実機が必要な検証は未実施として明示し、合格扱いにしない。
6. SPEC / ARCHITECTURE / CODE_REVIEW / PRODUCT_REVIEW間の記述を同期する。

**このレビューで確定した最優先実装は P1-01、P1-02、P1-04、P2-02、P2-03。** これらは実機を使わず、合成データと自動テストで修正・検証できる。次段階でP1-03とP2-01を計測ベースで改善する。


## 2026-12-12 follow-up: CsvRowStore residual hardening

PR implementation is in progress on `hardening/csv-rowstore-residuals`. Added source metadata plus sampled-content fingerprints, open/path race checks, expected-header consistency, periodic iterator validation, and source validation before cached CellWorkbook values/grids are returned. Cache size accounting no longer re-encodes strings, and individually oversized rows are not retained.

Regression coverage now includes same-size edits with restored mtime, atomic replace, edits during a long iterator, parallel iterator/random reads, oversized cache rows, close idempotency, cached-cell invalidation, and Sequence reverse/slice behavior. Linux CI adds 500,000- and 1,000,000-row benchmark runs after the existing 100,000-row run.

**Limitations stated explicitly:** sampled hashing does not detect arbitrary modifications outside sampled regions when filesystem metadata is also forged; parsing a huge individual field still requires proportional transient memory; 8 MiB is a shallow cache estimate, not an RSS cap. PR CI Run `48810560916` succeeded on Linux and Windows. Linux: 1,189 passed / 4 skipped / 161 subtests; pyflakes, mypy, and pip-audit passed. Windows: 1,191 passed / 2 skipped / 161 subtests; EXE build, `--self-check`, and ProductVersion `2.9.0` passed. Linux 100k / 500k / 1m read times were 1.6091 / 8.1186 / 16.2679 seconds; random 1,000-access times were 0.3427 / 0.3452 / 0.3419 seconds; peak RSS high-water deltas were 1,792 / 2,176 / 2,176 KiB. These are single-run CI values, not current RSS. No same-environment legacy baseline exists, so no relative improvement claim is made. SQLite, DB, sidecar, and temporary DB remain excluded.
