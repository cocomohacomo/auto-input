# main プロダクトレベルコードレビュー（非機能・品質・保守性）2026-12-12

## 0. 対象と結論

- Repository: `cocomohacomo/auto-input`
- Branch: `main`
- Reviewed commit: `e71d0d2dec43ae1c4d250fb8c2c009298b4c70ca`
- Product version: `2.9.0`
- Review type: 機能拡張を除外した、製品品質・堅牢性・セキュリティ・データ保全・性能・並行性・保守性・テスト・ビルド運用のレビュー
- 主要対象: `src/` 全体のうちデータ読込、設定/ログ、GUI dispatcher、Win32 lifecycle、画像decode/match、build/CI、および既存レビュー文書
- この文書はレビュー基準時点の指摘と改善計画を記録する。後続の実装状況は末尾の実装追補を参照し、実機検証項目はCI合格と分離する。

**総合判定: 基本アーキテクチャと自動検証基盤は良好。ただし、ログの個人情報保護、起動時の二重起動防止、データフォルダ移行、共有データの並行アクセス、入力サイズ上限、画像処理の実メモリ予算、CI供給網の再現性に、製品レベルで先に解消すべき項目が残る。**

### 0.1 守るべき設計制約

1. CSV/TSVの選択元ファイルを正本とする。
2. SQLite、DB、sidecar、一時DB、永続的な別形式変換は採用しない。
3. 既存のCSV/TSV、XLS/XLSX、文字コード、引用符内改行、コマンド文法、設定スキーマ、シナリオ互換を壊さない。
4. 今回は機能拡張を行わない。内部構造、異常系、リソース管理、診断、テスト、ビルド/CIの改善だけを対象にする。
5. 実機が必要な検証はCI合格に含めない。

## 1. 検証根拠と限界

### 1.1 参照した主な実装

- `.github/workflows/tests.yml`
- `requirements*.txt`、`Auto-Input.spec`、`build_exe.py`
- `src/domain/csv_row_store.py`、`src/domain/models.py`
- `src/services/data_reader.py`
- `src/controller/data_session.py`
- `src/infra/setting_store.py`、`setting_schema.py`、`fs_safe.py`
- `src/infra/app_log.py`、`debug_log.py`、`log_privacy.py`、`crash_report.py`
- `src/gui/main_thread.py`、`src/gui/app.py`
- `src/infra/single_instance.py`、`hotkey_listener.py`、`physical_keys.py`
- `src/infra/image_codec.py`、`src/infra/image_match/ncc_engine.py`、`runner.py`、`win32_capture.py`
- `SPEC.md`、`ARCHITECTURE.md`、`docs/CODE_REVIEW.md`、`docs/PRODUCT_REVIEW_MAIN_2026-12-11.md`、`docs/CSV_LARGE_DATA_PLAN_2026-12-11.md`

### 1.2 既存CIの確認範囲

main commit `4501897` はPR #40のマージコミット。PR CI Run `48810560916` はLinux/Windowsとも成功し、main post-merge CI Run `48812001510` もLinux/Windowsとも成功した記録を確認した。

- Linux: 1,189 passed / 4 skipped / 161 subtests。pyflakes、mypy、pip-audit成功。
- Windows: 1,191 passed / 2 skipped / 161 subtests。PyInstaller build、`--self-check`、ProductVersion照合成功。
- Linux合成CSVベンチマーク: 100k / 500k / 1m行まで実行済み。

これはworkflowに定義された自動検査の成功を示す。実際のDPI/複数モニター、実アプリへのSendInput/IME/UIPI、長時間のハンドル増加、悪意ある巨大XLSX、電源断耐性、コード署名・配布後のSmartScreenを保証しない。また、本レビューではActionsログを再実行しておらず、既存runの結果を根拠にしている。

### 1.3 判定区分

- **Confirmed**: 現行コードから直接確認できる実装上の性質・欠落。
- **Risk / verify**: 直ちに不具合が再現したわけではないが、構造上のリスクがあり専用テスト/計測が必要。
- 優先度: P0 = 再現した重大事故/データ損失、P1 = 製品の信頼性・安全性・プライバシーに強く影響、P2 = 性能・保守性・運用改善、P3 = 長期的な整理。

## 2. 最優先のリファクタ項目

### PL-01 [P1] 例外ログがログプライバシー方針を迂回する

**判定: Confirmed**

**場所**
- `src/gui/app.py: AutoInputApp._report_callback_exception`
- `src/infra/crash_report.py: log_exception / failure_message`
- `src/infra/app_log.py: write_exception / _format_line`
- `src/infra/debug_log.py: debug_log`
- `src/infra/log_privacy.py`
- `docs/LOGGING_POLICY.md`

**確認内容**
- GUI callback例外では `repr(exc)` とtraceback全体を `app_log.write` と `debug_log` に渡している。
- crash hookも例外の文言とtracebackを記録する。
- `mask_paths` が伏せるのは一部の絶対パス形式だけで、例外メッセージ内の業務データ、セル値、コマンド文字列、クリップボード値を一般的に秘匿するものではない。
- `debug_log` の環境変数出力と `AUTO_INPUT_DEBUG_LOG` への直接出力は、`app_log` のパス加工を通らない。
- これは `LOGGING_POLICY.md` の「送った値を書かない」「値は自動で伏せられない」という規約と不整合。

**影響**
問い合わせ用ログやデバッグログに、例外文言へ含まれたセル値・ユーザー入力・パス等が混入する可能性がある。現時点で漏えい実例を確認したという意味ではないが、機密性の観点で優先度が最も高い。

**推奨**
1. ログAPIをイベント名＋型付きの安全なフィールド許可リスト方式へ統一する。
2. 既定ログでは例外型・固定イベントID・ソース位置だけを記録し、例外文言を無条件に書かない。
3. tracebackはローカル開発時の明示的な診断モードに分離し、ユーザーデータを含み得る引数/例外文字列のredactionを行う。
4. `debug_log` のstdout/独自ファイル出力も同じredaction経路を通す。
5. Windowsパス、UNC、POSIX各種、相対パス、セル文字列、長いコマンド、クリップボード文字列を含む例外で、全出力先に値が出ないことをテストする。

### PL-02 [P1] 旧データフォルダからのconfig移行が非原子的

**判定: Confirmed**

**場所:** `src/paths.py: migrate_legacy_data`

**確認内容**
- 移行先にファイルがなければ `shutil.copy2(old, new)` で直接コピーする。
- コピー途中でプロセス終了・OS停止・ストレージ障害が起きると、不完全な `config.json` が移行先に残る可能性がある。
- 次回起動では `new.exists()` が真になり、元ファイルを再コピーしない。元ファイルは残す設計だが、移行先の不完全ファイルが優先される。

**影響:** 設定が壊れた状態で起動し、元設定の自動復旧が行われない可能性。

**推奨**
- 移行先ディレクトリ内に排他的な一意tempを作り、コピー完了・flush・close後に検証してから `os.replace`。
- 元ファイルと移行先のハッシュ/サイズを比較し、移行完了を確認する。
- 失敗時はtempのみ削除し、既存移行先・元ファイルを変更しない。
- コピー途中失敗、replace失敗、移行先に既存ファイル、連続起動をfault-injectionで検証する。
- CSV/TSVには適用しない。対象は設定ファイル移行だけ。

### PL-03 [P1] 二重起動mutex取得失敗時にfail-openする

**判定: Confirmed（意図的なfail-open設計）**

**場所:** `src/infra/single_instance.py: SingleInstance.acquire`

**確認内容**
- `CreateMutexW` が失敗してhandleが返らない場合、例外/警告を出さずに `True` を返し、通常起動を続ける。
- コメントにも「起動を止めないため True」と明記されている。
- mutexが取得できない環境では、二重起動防止の保証が失われる。
- 複数プロセスが同じ設定ファイル・ログ・ホットキーを扱うと、設定上書きやログrotate競合が起き得る。

**推奨**
- mutex作成失敗を「単独起動確認不能」として明示する。
- 安全側の既定は起動を中止するか、代替ロックを確立できた場合だけ起動する。
- fail-openを残す場合は、ユーザー確認と明確な警告を必須にし、設定保存を制限する。
- API失敗・アクセス拒否・既存mutex・所有handle closeをWindows CIで検証する。

### PL-04 [P1] CellWorkbookの可変キャッシュに同期契約がない

**判定: Risk / verify**

**場所:** `src/domain/models.py: CellWorkbook.resolve / load_grid / validate_source / close`

**確認内容**
- `cells`、`_cell_cache_order`、`_closed` を複数メソッドが変更するが、内部Lockはない。
- `resolve` はキャッシュを更新し、LRU evictionを行う。closeは同じ辞書・LRUをclearしcallbackを破棄する。
- CSVのRowStore自身はRLockを持つが、その外側のCellWorkbookキャッシュは別の同期対象。
- GUIのシート表示と実行ワーカーのセル解決/closeが同時に起こり得る経路があるか、全呼び出し元のthread-affinityを明文化できていない。

**影響:** 同時アクセス時にLRU順序・キャッシュ値・close状態が不整合になる可能性。再現した競合があるという断定ではない。

**推奨**
- すべてのCellWorkbook APIをUIスレッドへ閉じ込めるか、短いcritical sectionを持つLockで保護する。両方式を混ぜない。
- I/O callback中にLockを保持するかどうかを決め、deadlockを避ける。
- resolve/resolve、resolve/load_grid、resolve/close、load_grid/closeをbarrier付きで反復する競合テストを追加。
- close後APIの戻り値/例外契約を維持する。

### PL-05 [P1] シート表示グリッドのキャッシュがシート数に比例して増える

**判定: Confirmed**

**場所:** `src/controller/data_session.py: current_sheet_grid` と `AppController` の `_sheet_grid_cache`

**確認内容**
- シートを表示すると `SheetGrid` を辞書へ保存し、データ読込/クリア時まで保持する。
- 1シートあたり最大2,000行×100列の表示値を保持する。キャッシュの件数/合計バイト上限/evictionは確認できない。
- Excelブックのシート数が多い場合、各シートを一度開くだけでキャッシュが累積する。

**影響:** 巨大な多シートブックで、シート切替のたびにメモリが単調増加する。

**推奨**
- 現在表示中の1シートだけ保持するか、少数シートのLRUへ変更する。
- キャッシュ上限はセル数だけでなく、Python文字列の概算サイズで測る。
- sheet switch、同一sheet再表示、data reload/clear/closeで解放されるテストを追加する。

### PL-06 [P1] 画像マッチのtimeoutは処理停止を保証しない

**判定: Confirmed（既知の制約を持つ設計）**

**場所:** `src/infra/image_match/runner.py: run_locate`

**確認内容**
- timeout時にabort Eventを立てて短時間joinした後、呼び出し側へtimeoutを返す。
- NumPy FFTなど実行中のnative処理は途中で強制停止できない。workerが生存している間はglobal `_LOCATE_LOCK` を保持する。
- その間、後続の画像照合は `ImageMatchBusy` となる。コードはこの状態をメッセージとして説明している。

**影響:** 異常に長い照合がabort checkpointへ戻らない場合、アプリ全体の画像照合が一時的に利用不能になる。daemon threadなのでプロセス終了時の強制停止も保証しない。

**推奨**
- timeoutを「停止期限」ではなく「呼び出し側の待機期限」と仕様化する。
- FFT前後だけでなく大きな処理段階の境界でabortを確認する。
- timeout後のworker生存時間、busy期間、連続発生回数を安全なメトリクスで記録する。
- 2回目の照合を並行起動しない現行のglobal lockは維持する。
- workerの強制終了を目的にプロセス/スレッドを乱暴にkillしない。画像・NumPy配列の寿命と解放を優先する。

## 3. メモリ・性能・入力耐性

### PL-07 [P1] Excel/XLSX入力のサイズ・複雑度上限が未定義

**判定: Confirmed**

**場所:** `src/services/data_reader.py: read_excel / read_xls / extract_cell_workbook`

**確認内容**
- XLSXは `load_workbook(read_only=False)` で開き、active sheetの全行を `display_rows` / `raw_rows` に読み込む。
- CSV/TSVはRowStore化されたが、Excel/XLSは引き続きメモリ上に展開される。
- 入力ファイルサイズ、シート数、行数、列数、総セル数、結合範囲数の明示的な上限が見当たらない。

**影響:** 巨大/異常なブックで長時間停止やメモリ枯渇を起こし得る。Excelの全読込方針自体は既存の互換要件があるため、read_only化を即断しない。

**推奨**
- 製品がサポートする最大ファイルサイズ/シート数/行数/列数/総セル数を決める。
- 読込前にZIP展開後サイズ・XMLエントリ数・圧縮比を検査し、過剰な展開を拒否する。
- 読込中の進捗/キャンセルを検討する場合も、既存UI契約を変えず内部制御として実装する。
- 既存の結合セル・値型・書式・遅延参照の意味論を固定したテストを先に置く。

### PL-08 [P1] CSVのメモリ安全性は「全体保持なし」だが、単一フィールド/列数の上限がない

**判定: Confirmed（限界は既存仕様書にも記載）**

**場所:** `src/domain/csv_row_store.py`、`src/services/data_reader.py: read_csv`

**確認内容**
- 100万行ベンチマークで疎インデックス＋限定LRUが機能することは確認済み。
- ただしcsv parserが一つの巨大フィールドを処理する際の一時メモリはフィールド長に比例する。
- 列数/ヘッダー幅/最大フィールド長/ファイルサイズ上限が製品仕様として定義されていない。
- `_normalize` は全列をstripしてtuple化するため、非常に幅の広い行はキャッシュ外でも一時的に大きなオブジェクトを作る。

**推奨**
- `csv.field_size_limit` をプロセスグローバルに不用意に変更せず、読み込み専用境界で明示的に扱う。
- 列数、ヘッダー幅、最大ファイルサイズを定義し、超過時はユーザー向けエラーで拒否する。
- Python標準CSVの引用符内改行、UTF-8 BOM/UTF-8/CP932、TSV、空行除去、seek cookieの互換テストを維持する。
- SQLite/DB/sidecar/一時DBは使用しない。

### PL-09 [P1] CSVの固定サンプルhashは完全な内容整合性検証ではない

<badge color="success">対応済み・保証範囲を限定</badge>

**判定: Confirmed（設計上の限界を明示したうえで採用）**

**場所:** `src/domain/csv_row_store.py: _sample_fingerprint / _stat_fingerprint / _ensure_valid`

**実装・検証結果**
- inode/device/size/mtime/ctimeと、先頭・中央・末尾の固定サンプルhashを照合する。
- stream open前後のpath metadata、初期ヘッダー、イテレーター中の定期検証、CellWorkbookのcache hit前検証を実装済み。
- 同サイズ・mtime復元編集、atomic replace、走査中変更、cache hit後の変更を回帰テストで検証済み。
- PR #40のCI Run `48810560916` およびPR #46のLinux/Windows CIで成功。
- 全ファイルhashを毎回実行する方式は採用しない。大容量CSVの各アクセスで全バイトI/Oを発生させ、疎index/LRUの性能特性を損なうため。完全な暗号学的整合性が必要な利用環境は現時点の保証対象外とする。

**残る制限**
- メタデータまで偽装され、固定サンプル外だけを変更した場合は検知を保証しない。
- この制限は仕様・サポート文書で明示し、完全検証済みとは表現しない。
- 通常の変更検知と変更中の読み込み失敗・再読込案内は既存テストで維持する。

### PL-10 [P2] 画像decode LRUの64MiBはプロセス実メモリ上限ではない

**判定: Confirmed**

**場所:** `src/infra/image_codec.py: _image_nbytes / _decode_png_cached`

**確認内容**
- 画像の `width × height × channels` の画素バッファだけで保持サイズを計算する。
- PIL Imageオブジェクト、Python tuple、OrderedDict、キャッシュキー文字列等のオーバーヘッドは含まない。
- キャッシュLockを一度解放してからdecodeするため、同一キーが複数スレッドから同時要求されると、キャッシュ登録前に同じ画像を複数回decodeし、一時的なピークメモリが増える可能性がある。

**推奨**
- 64MiBは「画像画素バッファの概算保持予算」と名称/文書を限定する。
- 同一キーのdecodeをsingle-flight化するか、decode semaphoreで同時デコード数を制御する。
- 実測RSSとキャッシュ見積りの差を、最大画像・複数テンプレート・同時要求で測定する。
- 公開APIが返す画像copyの独立性を維持する。

### PL-11 [P2] NCCのworkerメモリ見積りに未計上の配列がある

**判定: Risk / verify**

**場所:** `src/infra/image_match/ncc_engine.py: _estimate_screen_memory_bytes / _estimate_worker_memory_bytes / _worker_count`

**確認内容**
- 画面FFT・積分画像・workerごとのFFT/相関/窓統計を概算し、768MiBのソフト予算でworker数を調整する。
- この値はプロセス全体のRSS上限ではない。
- 画面RGB/gray変換、テンプレートvariant配列、Python/NumPy allocator、FFTライブラリ内部work area、式評価時の一時配列など、推定関数に直接現れない領域がある。
- 既存コメントもソフト上限と明示しているため、実装バグと断定せず実測不足として扱う。

**推奨**
- 1080p/4K/複数画面相当でp50/p95/max RSSを計測し、推定値との差を記録する。
- 不一致全倍率、100%早期一致、timeout、連続実行を分ける。
- worker数決定の入力・推定値・実worker数を安全な診断メトリクスとして出す。
- 推定が実測を下回る場合は安全係数を見直す。実機の照合精度・座標検証は別枠。

### PL-12 [P2] 結合セル矩形indexの最悪検索コストが範囲数に比例する

<badge color="success">実装・CI性能計測完了</badge>

**判定: Confirmed（累積prefix maxによる不要走査を修正）**

**場所:** `src/services/data_reader.py: _MergeOriginIndex.get`

**確認内容と修正**
- 旧実装はmin_rowで二分探索した後、累積prefix max rowを使って後方走査していた。
- 先頭に全行へ及ぶ縦結合があるとprefix maxが最後まで高いままになり、対象行より前に終了した無関係な矩形も全件走査する。
- 固定長16件ブロックごとのmax_rowへ変更し、max_rowが対象行未満のブロックを飛ばす。矩形保持と範囲数比例の基本メモリ特性は維持。
- 10,001件の adversarial regression testを追加。通常の隣接範囲、巨大範囲、境界、miss/hitの意味論を検証。
- `scripts/benchmark_merge_origin_index.py` を追加し、旧prefix走査と新indexのmiss p50/p95、hit p50/p95を10k/100k件で比較するCIステップを追加。

**検証結果（PR #47 / CI Run `48907170032`）**
- Linux/Windows両方の全jobが成功。10,001範囲ではmiss p50 0.465ms→0.046ms（約10.1倍）、miss p95 0.486ms→0.053ms。100,001範囲ではmiss p50 5.059ms→0.496ms（約10.2倍）、miss p95 5.253ms→0.560ms。
- 新方式hit p50は10,001範囲で0.00046ms、100,001範囲で0.00237ms。hit p95はそれぞれ0.00065ms、0.00366ms。
- Windowsでは同じ回帰テストを含む全テストが成功。既存xlsx/xls結合セルの意味論を維持。
- benchmarkはGitHub-hosted Linux runner上の単発計測であり、性能閾値を設けず、環境横断の保証とはしない。

## 4. 並行性・リソースライフサイクル

### PL-13 [P2] SettingsRepositoryがmutable SettingFileを共有参照で返す

**判定: Confirmed（競合の実害は未確認）**

**場所:** `src/infra/setting_store.py: load_settings / record_recent_nav_tokens / save_settings`

**確認内容**
- `load_settings` は内部の `_active` をそのまま返す。
- `SettingFile` とその内部list/dictはmutableで、`record_recent_nav_tokens` も同じオブジェクトを直接変更する。
- repository内部にLockはない。現在の主なGUI操作が画面スレッドに集約されていれば顕在化しない可能性があるが、スレッド契約はAPI上保証されない。

**推奨**
- Repositoryを画面スレッド専用とするならassert/thread-affinityを設ける。
- 複数スレッド利用を許すならLockとsnapshot/copy境界を設ける。
- `load_settings` の戻り値を外部が変更したとき内部状態へ波及するかをテストし、契約を明文化する。
- 設定schema v3・シナリオ互換を維持する。

### PL-14 [P2] MainThreadDispatcherの重要通知backpressureはUI停止時にproducerを待たせる

**判定: Risk / verify**

**場所:** `src/gui/main_thread.py: post`

**確認内容**
- important queueが上限に達すると、画面スレッド以外のproducerはCondition.waitで空きを待つ。
- UIスレッドが通常のイベント処理に戻ればqueue drainで解消する設計。
- ただし、画面スレッドが待機producerの完了を待つ依存関係を持つとデッドロックし得る。現状その循環依存が存在すると確認したわけではない。

**推奨**
- important投稿元とUI側join/waitの依存関係を全検索し、循環待ちを禁止する。
- queue満杯、close、callback例外、UI停止中のproducer挙動をbarrier付きテストで検証する。
- 重要通知を捨てずに保持する現行の優先順位は維持する。

### PL-15 [P2] ログrotateの一時ファイル名と排他制御がプロセス内に限定される

**判定: Confirmed**

**場所:** `src/infra/app_log.py: _append`

**確認内容**
- rotate時に固定名 `Auto-Input.log.tmp` を使い、排他Lockはプロセス内のthreading.Lock。
- SingleInstance mutexが通常成功すれば競合は抑制されるが、PL-03のmutex fail-open時や外部ツールによる同時書込では競合保護がない。

**推奨**
- rotate用tempも同一ディレクトリの一意ファイルにする。
- 複数プロセスでのログ書込を許すならOSレベルの排他を導入する。許さないなら単独起動失敗時に起動を制限する。
- 既存ログの保持、5MiB上限、行境界、rotate失敗時の元ログ保全をテストする。

## 5. セキュリティ・依存・ビルド供給網

### PL-16 [P2] CI actionと検査ツールの版が再現可能な形で固定されていない

**判定: Confirmed**

**場所:** `.github/workflows/tests.yml`

**確認内容**
- `actions/checkout@v5`、`actions/setup-python@v6` はtag参照で、commit SHA固定ではない。
- CI中のpip upgrade、pytest、pyflakes、pip-audit等に固定されていない版がある。
- アプリ依存は `requirements.lock` に固定されているが、CIツールチェーンまで同じ再現性ではない。

**対応中（PR #48で実装、CI待ち）**
- actions/checkout v5を `fbc6f3992d24b796d5a048ff273f7fcc4a7b6c09`、actions/setup-python v6を `ece7cb06caefa5fff74198d8649806c4678c61a1` に固定。GitHub公式リポジトリのv5/v6 tag refが指すcommit SHAを使用。
- CI専用依存を `requirements-ci.txt` に分離し、pytest/pytest-timeout/xlwt/pyflakes/mypy/pip-auditを明示固定。pipも26.3.1に固定。
- Linux/Windows両方で同一のCIツールlockを使用。

**残る確認**
- Linux/Windows CIを通し、既存テスト・benchmark・Windows exe build/self-checkが維持されることを確認する。
- 更新PRではLinux/Windowsの両方を実行し、更新理由・差分を記録する。

### PL-17 [P2] pip-auditの対象がビルド依存を網羅しない

**判定: Confirmed**

**場所:** `.github/workflows/tests.yml`、`requirements-build.txt`

**確認内容**
- Linux CIのpip-auditは `requirements.lock` を対象にしている。
- exeビルドには `requirements-build.txt` 経由でPyInstaller 6.22.3等を追加する。
- したがって、ビルド専用依存とその推移依存は現在のaudit対象に含まれない。

**推奨**
- runtime / build / testの依存グループごとにaudit対象を明示する。
- PyInstallerと推移依存も脆弱性監査する。
- build依存をruntime exeへ含めないことと、build依存を安全監査することを別のゲートにする。

### PL-18 [P2] 依存固定はあるがビルド環境の完全再現性は未達

**判定: Confirmed**

**場所:** `build_exe.py: prepare_clean_env`、`requirements-build.txt`

**確認内容**
- clean envはrequirements-buildをインストールするが、pip自体は最新へ更新される。
- requirements-buildのPyInstallerは固定だが、ベースPython patch version、pip resolver、index artifact、OS imageは固定されていない。
- これは一般的なCI運用ではあるが、同一バイナリの再現ビルドを保証しない。

**推奨**
- 「依存解決の再現性」と「バイナリbit-for-bit再現性」を分けて定義する。
- まずPython patch、pip、build依存を固定し、ビルドmanifest（OS/Python/依存lock/commit）を成果物へ記録する。
- bit-for-bit再現を求める場合は時刻・パス・PyInstaller archive差分も検証してから宣言する。

**実装開始（branch `build/pl-18-reproducible-manifest`）**
- `tools/write_build_manifest.py` を追加。OS/release/architecture、Python実装・patch version、pip version、source commit、requirements lock SHA-256、インストール済みdistribution/versionを記録する。
- Manifestは `dist/build-manifest.json` にUTF-8 JSONとして出力し、timestamp/絶対パスは含めない。依存入力の追跡可能性を改善するが、bit-for-bit再現性は主張しない。
- `build_exe.py --clean-env` は毎回venvを再作成し、pip 26.3.1を先に固定してからbuild lockを導入し、ビルド成功後にmanifestを生成する。既存venvの残留依存を排除する。
- `tests/test_build_manifest.py` を追加し、lock hash、環境情報、commit、パス非記録、git情報欠落時の動作を検証する。
- CIはPython 3.12.10をLinux/Windowsで固定し、Linux manifest生成とWindows clean-env buildの双方でcommit・Python patch・lock hash・非bit-for-bit宣言を検証する。

## 6. アーキテクチャ・保守性・テスト品質

### PL-19 [P2] 型付きCommandと文字列tokenの二重表現が残る

**判定: Confirmed（既存レビューから継続）**

**場所:** `src/domain/nav_parse/command.py` と `src/services/input_engine.py`、parser/validator/formatter周辺

**確認内容**
- typed Command導入後も、実行・検証・書き出しのすべてが型付き表現へ一本化された状態ではない。
- 文字列tokenを実行時に再解釈する経路が残り、表現間の変換・分岐が重複する。

**推奨**
- 新機能は追加せず、内部境界を段階的にtyped Commandへ寄せる。
- parser → validator → formatter → executorの順に移行し、既存文字列APIは互換adapterに限定する。
- 全シナリオcorpusで正規化結果・実行順・送信キー列・停止理由が同値であることを検証する。

### PL-20 [P2] テストの量は十分だが、長時間/競合/メモリ回帰の継続ゲートが不足

**判定: Confirmed / verify**

**場所:** `.github/workflows/tests.yml` と `tests/`

**確認内容**
- Linux/Windowsのpytest、pyflakes/mypy、pip-audit、Windows build/self-checkは整備されている。
- CSVの100k/500k/1mベンチマークはLinuxのみ。画像NCCの4K/複数画面、Excel巨大ブック、長時間RSS/handle、hotkey start-stop競合の定量ベンチマークは通常CIにない。
- coverageの最低閾値、property-based/fuzz、mutation testの必須ゲートはworkflowから確認できない。

**推奨**
- 通常CIを遅くしすぎないよう、短い競合/境界テストと、手動/夜間stress workflowを分ける。
- CSV、NCC、画像decode、CellWorkbook、dispatcher、hotkey lifecycleについてp50/p95/RSS/thread/handleを記録する。
- 既存シナリオのgolden corpusを維持し、機能変更なしのrefactorで差分が出ないことを比較する。
- 失敗したstress runを再現できるseed・入力条件・環境情報を保存する。

### PL-21 [P3] 旧レビュー文書の状態・基準コミットがmainと乖離

**判定: Confirmed**

**場所:** `docs/CODE_REVIEW.md`、`docs/PRODUCT_REVIEW_MAIN_2026-12-11.md`

**確認内容**
- CODE_REVIEWはmain `131ce0c` 時点を対象としており、Stage B-2の状態など一部の記述が古い。
- 12/11レビューの冒頭基準commitは `445edf8` で、CSV RowStore hardening（PR #40）後のmain `4501897` を反映していない。
- 12/12 follow-upは追記されているが、旧残課題の一覧と後段の完了状態が混在し、現在の未完了項目を一目で把握しづらい。

**推奨**
- 本文書を最新のレビュー入口とし、旧文書は履歴として保持する。
- CODE_REVIEWの進捗表で完了済みIDを同期し、同じ課題を未完了として再掲しない。
- 各項目に状態、根拠commit/PR、CI run、残る検証制限を記録する。

## 7. 優先順位付き実施計画

### Stage 0: データ/プライバシー保護（最優先）

1. PL-01 例外ログのredaction一元化。
2. PL-02 config移行をatomic化。
3. PL-03 mutex取得失敗時の安全な起動方針。
4. PL-15 ログrotateの一意temp化とプロセス間競合の整理。

**完了条件:** 入力値を含む例外を故意に発生させ、app log/debug log/stdoutすべてに値が出ない。config移行fault injectionで元/移行先のいずれも破損しない。mutex取得失敗で二重起動が無警告に許可されない。

### Stage 1: 並行性とライフサイクル

1. PL-04 CellWorkbook thread-affinityまたは同期。
2. PL-05 SheetGrid cacheの上限。
3. PL-06 image match timeout後のworker lifecycleを可視化。
4. PL-14 dispatcherの循環待ち監査。
5. PL-13 SettingsRepositoryの共有可変状態契約。

**完了条件:** close/reload/worker/UIの同時実行でdeadlock、古い値返却、callback後出し、thread/handle漏れがない。キャッシュは明示上限内。

### Stage 2: 入力・画像メモリ予算

1. PL-07 XLS/XLSXの入力複雑度上限と展開前検査。
2. PL-08 CSVフィールド/列数/ファイル上限の仕様化。
3. PL-09 CSVサンプルhashの保証範囲を維持・明文化。
4. PL-10 PNG cacheのsingle-flightと実RSS計測。
5. PL-11 NCC推定値と実RSSの誤差計測。
6. PL-12 MergeOriginIndexのlookup benchmark。

**完了条件:** 上限値・拒否条件・メモリ計測を文書化し、境界値と異常入力が明示エラーで終了する。既存データ互換を維持。

### Stage 3: 供給網・品質ゲート・構造整理

1. PL-16 Actions/CIツールのversion pin。
2. PL-17 build依存を含む脆弱性監査。
3. PL-18 build manifestと再現性向上。
4. PL-19 typed Commandの内部移行。
5. PL-20 stress/benchmark workflow。
6. PL-21 レビュー文書の状態同期。

**完了条件:** 更新理由と実行環境を追跡でき、CIが機能互換・静的解析・脆弱性・build/self-check・性能境界を適切に分けて評価する。

## 8. 今回は実装対象にしない実機検証

- DPI 100/125/150/200%と異なるDPIの複数モニターでの座標精度
- 4K/3画面実キャプチャの照合精度と実RSS
- 実アプリへのSendInput、IME、日本語入力、UIPI/管理者権限
- 実画面遷移とWaitImage/WaitWindow/skip/restの統合
- 長時間実操作時のCPU/RSS/GDI/User handle
- 署名済み配布物、SmartScreen、ウイルス対策、インストール先ACL

合成データ・CI成功でこれらを合格扱いにしない。

## 9. 完了定義とレビュー上の注意

- 本文書の追加は「指摘事項の実装完了」を意味しない。
- 優先度P0/P1はStage 0/1の前に機能拡張を始めない。
- リファクタPRは小さく分割し、既存動作を固定するテストを先に追加する。
- Linux/Windows CIの両方を必須とする。Windows固有コードをLinux stubだけで合格にしない。
- データ読込・ログ・設定・画像処理の変更ではfault injectionとリソース解放テストを含める。
- SQLite、DB、sidecar、一時DBは引き続き不採用。
- 「性能改善」は同一環境・同一データ・同一計測方法の変更前後比較がある場合にのみ主張する。

**進捗（2026-12-12、main `37ac3d4`）:** PL-01はPR #42、PL-02/03/15およびPL-04/05/06/07/08/10/11/13/14はPR #46、PL-09/12はPR #47でmainへ反映済み。PL-12のLinux benchmarkでは10,001範囲のmiss p50が旧方式0.465msから新方式0.046msへ、100,001範囲では5.059msから0.496msへ改善。Stage 2は完了。Stage 3を開始し、最初にPL-16（Actions SHA pinとCIツール固定）を実施中。


## 10. 実装追補（2026-12-12、branch fix/product-hardening-non-device）

### 実装済み（CI検証待ち）
- P1-01: app log / debug logの任意文字列フィールドに message、window_title、title、text、value、clipboard、command、token、urlを追加し、値をredaction。合成秘密文字列を使ったdebug stdout漏えい回帰テストを追加。
- P1-02: InputRecorder.stop() はWM_QUIT送信を再試行し、thread終了とUnhookWindowsHookEx成功を確認できない場合に例外を返す。hook setup中の例外でもready/stoppedを通知し、部分的に導入されたhookをfinallyで解除する。RecordingMixinは停止成功後にだけ記録状態・参照を解除し、アプリ終了時も記録停止に失敗した場合は終了を中断する。
- P1-03: MainThreadDispatcherに有限の重要通知spill領域（追加128件）を追加。workerをblockせず重要通知を一時的な集中から保護し、全予約枠満杯時の拒否数をログへ記録。主キュー、spill、通常キューの優先順位とclose同期をテスト。
- P2-記録メモリ: InputRecorderの保持イベント数を100,000件に制限。上限到達後は追加保持を停止し、記録結果のステータスに未記録イベントがあることを明示。
- P2-供給網: requirements-build.txt全体を対象とするpip-auditをCIへ追加。
- CI push対象に本ブランチを追加。

### 未実装・要追加作業
- MainThreadDispatcherは通常128件の重要通知キューに加え128件のspill枠を持つ。両方の枠が同時に満杯になる極端な過負荷では拒否が起こり得るため、拒否数を監視し、UI threadのblockingを避けたまま必要に応じて容量・イベント集約方針を見直す。
- Excel巨大ブックの実RSS閾値、NCC timeout後のnative workerの実リソース残留、長時間のRSS/GDI/User handle、繰返しフック競合は合成CIのみで実機合格としない。
- 現在の実装ブランチのLinux/Windows CIおよびmain反映後CIは未確認。

### 実機検証として残す項目
- DPI / 複数モニター / 4K実キャプチャ精度・ピークRSS
- 実アプリへのSendInput、IME、UIPI、仮想デスクトップ、foreground追従
- 実環境での長時間CPU/RSS/GDI/User handle
- 署名・SmartScreen・ウイルス対策・インストール先ACL


### main反映記録
- main fast-forward: `e71d0d2` → `4ed0522acd4034956d1e2e107df257c2c7f5f8c5`（2026-12-12）。
- 反映直前の対象コミットCI Run #282（Linux / Windows、テスト・性能benchmark・依存監査・Windows exe build/self-check）は両方success。
- main反映後の最終CIはこの追補コミットに対する新規Runで再確認する。
