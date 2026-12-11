# P2-07: 大容量CSVのメモリ使用量削減計画

作成日: 2026-12-11
対象: Stage C / CSV・TSV読み込み
状態: Stage 1 / Stage 2A-2Eの基本実装はPR #39でmainへ反映済み。残課題のhardeningはPR準備中

## 背景

P2-04（PR #33）はファイル全体のbytes・decoded text・中間parsed rows配列を同時保持しないストリーミング読み込みを導入した。一方、読み込み後は `ExcelData.rows` と `raw_rows` を二重保持し、`_attach_table_workbook` がさらに全行の `CellRaw` セル格子を生成する。このため、CSVの最終データ量に対して複数のオブジェクト表現が重複する。

CSVにはExcelの数値・日付書式メタデータがない。CSVの `raw_rows` は表示文字列を `CellRaw` で包み直すだけであり、セル参照のために全件保持する必要はない。

## 目標と非目標

### 目標
- CSV/TSVの `raw_rows` 全件生成を廃止し、Excelのraw値・number format保持は変更しない。
- CSVの `CellWorkbook` は全セル格子を構築せず、`ExcelData.rows` / `headers` からセルを遅延解決する。
- シート表示は既存の `SHEET_VIEW_MAX_ROWS` / `SHEET_VIEW_MAX_COLS` 以内だけを materialize する。
- 既存の `resolve(sheet, address)`、セル番地、行番号、途中再開、バッチ実行の意味を維持する。
- 50,000行および100,000行の合成CSVで、機能・メモリ構造・処理時間を測定可能にする。

### 非目標
- Stage 1では `ExcelData.rows` の全件保持を廃止しない。Stage 2でCSVのみファイルバックド化する。
- 既存コードを一斉にジェネレーターへ移行しない。SQLiteは製品仕様で不採用。
- ファイルサイズ・行数・列数の上限を根拠なく追加しない。
- xlsx/xlsの `raw_rows`、日付・数値書式、結合セル動作を変更しない。

## Stage 1: 重複表現の削減（今回）

1. CSV/TSVでは `raw_rows=[]` とし、`CellRaw` の全件リストを生成しない。
2. 表データ用の遅延 `CellWorkbook` factoryを追加し、セル参照時に該当値だけ `CellRaw` 化する。
3. `load_grid` は表示上限内のセルだけ生成する。全データ行の `CellRaw` 格子は作らない。
4. 文字コード判定、区切り推定、引用符内改行、空行除去、列幅正規化、既存セル参照の回帰テストを維持する。
5. 50,000行テストを追加し、100,000行は性能測定対象とする。

## Stage 1 実装・CI測定結果（2026-12-11）

- PR #36 squash merge: `083fb4ba7067e7c72d1a3d79f751dfe258c1ad1a`。
- Linux / Windows PR CI成功。Linux pytest: 1,173 passed / 4 skipped / 161 subtests passed。
- 50,000行回帰テスト成功。CSV `raw_rows` は空、セル参照は遅延解決、表示は2,000行上限。
- Linux / Python 3.12 / 100,000行×4列の合成CSV: ファイルサイズはCIログで確認可能、read_csv時間 0.1857秒、ピークRSS high-water 50,968 KiB（読込前）→92,952 KiB（読込・表示後）、差分41,984 KiB。raw_rows=0、セルキャッシュ=1、表示行=2,000。
- この値は現行実装の単発測定であり、変更前ベースラインとの比較ではない。ru_maxrssはプロセス起動後のhigh-water値であり、読込後の現在RSSそのものではない。改善率・本番性能の合格値として扱わない。
- 合成CSVはTemporaryDirectory内で生成し、ベンチマーク終了時に削除する。永続fixtureではない。

## Stage 2: CSV専用ファイルバックドRowStore（SQLite不採用）

### 製品仕様上の決定
- SQLiteは採用しない。CSVデータの保存先・索引・キャッシュとしてSQLiteを利用する案も将来候補として扱わない。
- CSV/TSVの正本は選択された元ファイル。読み込み時に全データ行をメモリへ複製しない。
- 一時DB・sidecar DB・永続変換ファイルは作成しない。CSVを別形式へ変換して保存しない。
- Excel（xlsx/xls）の読み込み方式・raw値・number format・結合セル意味論は変更しない。
- CSVのデータアクセスは読み取り専用 Sequence[list[str]] 互換RowStoreを介し、既存の len(rows) / rows[index] / for row in rows を維持する。整数indexは0始まり、負数indexとsliceもPython Sequenceの意味に合わせる。sliceは要求範囲のみlist化する。

### 採用アーキテクチャ
1. **元ファイルを開いたまま保持**
   - CsvRowStoreが読み取り用テキストストリームを所有し、CellWorkbook.close()から同時にcloseする。
   - 文字コードは現行順序（UTF-8 BOM対応 / UTF-8 / CP932）、dialect推定、ヘッダー、空行除去、列幅正規化を維持する。
   - CSVパーサーには csv.reader を使い、引用符内改行を物理行でなく論理レコードとして扱う。
2. **疎なレコード索引**
   - 初回読込でCSVを1回ストリーミング走査し、ヘッダー・論理データ行数・一定間隔のチェックポイントだけを記録する。
   - 既定チェックポイント間隔は256データ行。保存量は O(行数 / 256)。
   - チェックポイントはバイトoffsetではなく、同じTextIOWrapper / encodingに対してseek可能な不透明cookie（tell()の戻り値）を保持する。CP932等を含む文字コードでバイト位置を誤解釈しない。
   - TextIOWrapperの通常イテレーションはtell()を無効化し得るため、readline()を呼ぶ明示的な行iteratorを使い、論理レコード境界でcookieを採取する。実装前に引用符内改行を含むseek再現テストでこの前提を固定する。
   - 全行offsetを持たない。ランダムアクセスは直前チェックポイントへseekし、最大255論理データ行を再走査する。連続走査は専用iteratorで先頭から1回読む。
3. **上限付きLRUキャッシュ**
   - 直近の行をキャッシュし、行数上限と概算メモリ上限の両方でevictionする。
   - 初期値案: 最大512行、概算8 MiB。単一行が上限を超える場合はキャッシュせず返す。
   - この上限はキャッシュの概算制御であり、プロセスRSSの厳密な上限とは表現しない。ベンチマークで調整する。
   - CellWorkbookの既存4,096セルLRUは維持し、RowStoreの行キャッシュとは別予算にする。
4. **ファイル変更・ライフサイクル**
   - オープン時のst_dev / st_ino / st_size / st_mtime_nsと、開いたハンドルのfstatを保持する。
   - 行取得前にパスとハンドルの状態を検査し、削除・置換・サイズ/更新時刻変化を検知したら古い索引で読み続けず、明示的なデータ変更エラーとして停止し再読込を要求する。
   - 同一サイズ・同一mtimeを意図的に偽装した内容変更まで完全検知する保証はしない。必要なら先頭/末尾サンプルhash等の費用対効果を測定する。
   - close()は冪等。close後の行アクセス・セル参照は明確なclosedエラーまたは既存API契約に合わせた無効値とし、黙って古いキャッシュ値を返さない。
   - 読込中のキャンセル・例外・encoding再試行ではストリームを必ず閉じ、部分索引を外へ公開しない。
5. **既存API接続**
   - ExcelData.rowsの型を list[list[str]] から読み取り専用 Sequence[list[str]] に広げる。Excelはlistのまま。
   - ExcelDataのheaders / column_count、CellWorkbook.resolve()、load_grid()、データ行index、バッチ・途中再開の意味を維持する。
   - CSV用cell_workbook_from_table_dataはSequenceを受け取り、シート表示時は最大2,000行×100列だけ取得する。
   - data_sessionがCellWorkbook.close()を呼ぶ既存ライフサイクルを利用し、RowStoreのclose責務をCellWorkbookに集約する。
   - rows参照を全件監査し、リスト固有操作（append / sort / 代入 / list比較 / 複数回走査）に依存していないことを確認する。必要な変更はアクセス境界に限定する。

### 実装ステップ
- **2A: 契約と監査**: ExcelData.rowsの全参照、行変更、走査回数、データ解放箇所を列挙。Sequence互換性とclose契約のテストを先行追加。
- **2B: Reader/Index**: CsvRowStore、明示readline iterator、疎index、文字コード再試行を実装。引用符内改行を含むseek再現性を最優先で検証。
- **2C: Cache/Mutation**: LRU二重上限、ファイル変更検知、close/例外/キャンセルを実装。
- **2D: Adapter統合**: ExcelData.rowsとCellWorkbookを接続し、全利用箇所をSequence互換にする。Excel側に差分がないことをテストする。
- **2E: 性能・回帰**: 10k / 50k / 100k / 500k行を同一生成条件で測定。ランダムアクセス・連続走査・バッチ・表示・セル参照・再読込を計測し、Linux / Windows CIで回帰する。

### Stage 2で必須のテスト
- UTF-8 BOM / UTF-8 / CP932、CSV / TSV、CRLF / LF、空行、列数不揃い、末尾改行なし。
- 引用符内のLF/CRLF改行、エスケープされた引用符、引用符を含むセルを含め、全行indexとseek後の行が完全一致。
- 先頭・中間・末尾・負数index・slice・範囲外index、同一行の反復取得、ランダム順アクセス。
- 256行境界の前後（255/256/257、511/512/513）でcheckpointが正しい。
- 連続iteratorとランダムアクセスを交互に使っても結果が混線しない。
- キャッシュ上限超過、巨大単一行、LRU eviction後の再取得。
- ファイル削除・置換・追記・同サイズ編集・close後アクセス・close二重呼出し。
- encoding候補の失敗途中でのストリームclose、CSV parse error、I/O error時の部分index非公開。
- Excel/xls/xlsxのraw_rows、数値/日付書式、結合セル、シート切替に差分がない。

## 検証マトリクス

| 行数 | 用途 | 必須検証 |
|---:|---|---|
| 1,000 | 回帰基準 | 内容・セル参照・表示（専用ベンチマーク未実施） |
| 10,000 | 中規模 | 読込時間・RSS（未実施） |
| 50,000 | 主要負荷 | 機能テスト済み。専用時間/RSS測定は未実施 |
| 100,000 | 大容量 | 単発CI測定済み。読込0.1857秒、ピークRSS差分41,984 KiB。変更前比較・読込後current RSS・複数回統計は未実施 |

環境、Python/OS、入力ファイルサイズ、列数、セル文字列長、実行コマンドを記録する。性能値は実測していない限り合格扱いにしない。現行CIではLinux job内で100,000行の合成CSVベンチマークも実行する。より大規模な複数条件・反復測定は専用または手動workflowへ分離する。

## 完了条件

- Linux / Windows CIの全ジョブ成功。
- CSV/TSVの既存互換テスト成功。Excelのraw値・number format関連テストに差分なし。
- 50,000行の自動テスト成功。100,000行の性能測定結果を記録。
- 変更前後のピークRSS・読込後RSSを同一環境・同一データで比較（未実施。Stage 2判断前に必要）。
- SPEC / ARCHITECTURE / CODE_REVIEW / PRODUCT_REVIEWを同時更新。
- 実測していない性能目標や未実施の検証を完了扱いしない。


## Stage 2 hardening implementation (PR review in progress)

Implementation branch: `hardening/csv-rowstore-residuals`, PR #40. Linux / Windows CI Run `48810560916` succeeded; merge is pending.

- Source mutation checks now compare device/inode/size/mtime/ctime and a BLAKE2b digest over fixed samples at the beginning, middle, and end of the source. This catches ordinary replacement, append/truncate, timestamp-restored edits at sampled regions, and common same-size edits. It is deliberately **not** a cryptographic proof that every byte is unchanged; arbitrary edits outside sampled regions on filesystems with weak metadata remain a documented residual limit.
- Opened read streams are checked against current path metadata to close the stat/open race. The header captured by the initial encoding/dialect pass is compared with the header seen by index construction and iteration.
- Iterators revalidate the source every 256 yielded logical records and on completion. Thus mutation detection during a long scan is bounded to at most one validation interval, not every row.
- CellWorkbook now validates its backing source before returning even a cached cell or cached sheet grid. This closes the stale-value path that row-only checks could not detect.
- Cache accounting uses shallow Python object sizes without UTF-8 re-encoding/copying values. A single row larger than the 8 MiB cache budget is returned but never retained. Parsing and returning that one field still requires memory proportional to the field size; the cache is not a hard process-RSS limit.
- Added tests for restored-mtime edits, atomic replacement, mutation during iteration, concurrent sequential/random reads, oversized-row eviction, idempotent close, cached-cell invalidation, reverse iteration, stepped slices, and bounds errors.
- Linux CI Run `48810560916` measured 100k / 500k / 1m rows. Environment: Ubuntu 26.04, Python 3.12, 4 columns. Results are below; values are one CI run, not a statistical benchmark.
- The existing 100k benchmark is a post-change measurement only. No same-host/same-input legacy baseline is currently available, so no speedup percentage or memory-reduction ratio is claimed.
- The rows usage audit found no production `append` / `extend` / item-assignment dependency in the searched call sites; production use is indexed access, length checks, iteration, and Sequence-based workbook access. CI type checks and the full suite remain the final compatibility gate.
- The CSV source is reopened for bounded reads rather than holding a long-lived Windows file handle. Replacement behavior is exercised with `os.replace`; actual interactive Windows desktop behavior is outside this automated test.

### Stage 2 completion status
- Implementation and targeted regression tests: committed to the feature branch.
- Linux: 1,189 passed / 4 skipped / 161 subtests; pyflakes, mypy, pip-audit passed. Windows: 1,191 passed / 2 skipped / 161 subtests; EXE build, `--self-check`, and ProductVersion `2.9.0` passed.
- Linux performance (single CI run):

| Rows | CSV bytes | Index/read (s) | Random 1,000 reads (s) | Peak RSS delta (KiB) | Checkpoints |
|---:|---:|---:|---:|---:|---:|
| 100,000 | 8,288,914 | 1.6091 | 0.3427 | 1,792 | 391 |
| 500,000 | 41,888,914 | 8.1186 | 0.3452 | 2,176 | 1,954 |
| 1,000,000 | 83,888,914 | 16.2679 | 0.3419 | 2,176 | 3,907 |

Cache estimate remained 185,856 bytes / 512 rows in all three runs. `ru_maxrss` delta is a process high-water delta, not post-read current RSS. No same-environment legacy baseline exists, so relative memory reduction and speedup remain unquantified.
- PR #40 merge is pending final diff review.
