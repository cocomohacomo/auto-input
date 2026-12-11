# P2-07: 大容量CSVのメモリ使用量削減計画

作成日: 2026-12-11
対象: Stage C / CSV・TSV読み込み
状態: Stage 1 実装・PRマージ済み。実測比較とStage 2判断は未完了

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
- 今回は `ExcelData.rows` の全件保持を廃止しない。
- 既存コードを一斉にSQLite/ジェネレーターへ移行しない。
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

## Stage 2: 大規模データストアの評価（Stage 1測定後に判断）

Stage 1の後もRSSが許容できない場合、CSVだけを対象にSQLite一時DBを使う `RowStore` を検討する。必要なAPIは行数、指定行取得、順次走査、close/cleanup。UI・実行エンジンから直接SQLiteへ依存させず、既存の `ExcelData` 相当のprotocol/adapterで隔離する。

移行前に以下を比較する。
- 10k / 50k / 100k行の読込時間・ピークRSS・読込後RSS
- ランダム行アクセスのp50/p95
- 連続行アクセス・バッチ実行時間
- 一時DB容量、close時削除、例外・キャンセル時の後始末
- UTF-8 BOM / UTF-8 / CP932 / TSV / quoted newline互換性

SQLite導入はStage 1の測定結果と実行エンジンの全件リスト依存を調査した後に別PRで判断する。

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
