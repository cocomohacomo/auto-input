# PL-19 Typed Command Migration

基準: main `83d45c6044cda6d5f40797f3b0af2fbf72a57c2d`

## 目的

内部処理の正規表現を `Command` に段階的に統一し、文字列tokenの再解釈と分岐の重複を減らす。新機能追加、公開仕様変更、保存形式変更は行わない。

## 不変条件

- `parse_nav_line()`、`format_nav_line()` など既存の文字列APIとその戻り値を維持する。
- シナリオの正規化結果、実行順、送信キー列、停止理由を変更しない。
- token文字列は互換境界でのみ扱う。保存済みシナリオの記法は変更しない。
- SQLite、DB、sidecar、一時DBを導入しない。
- Linux/Windows CIの両方を通す。実機操作が必要な精度・座標検証はCI合格と混同しない。

## 段階

### PL-19A: Parser / Formatter / Validation境界

- `parse_nav_commands(line)` を型付きCommandの正規parser APIとする。
- `parse_nav_line(line)` は `parse_nav_commands` の `token` を返す互換adapterに限定する。
- `format_commands(commands)` を追加し、既存 `format_nav_line(tokens)` は互換adapterとして維持する。
- 正規化プレビューとvalidationの入口を型付きCommandへ移す。既存loop-control helperが文字列を要求する箇所は明示的なadapter境界に残す。
- scenario reviewなど既に型付きCommandを使う内部コードから二重変換を除く。
- 既存カタログ・golden scenario corpusでtoken列と正規化表記の完全一致を検証する。

### PL-19B: Executor境界

- `InputEngine` のtoken blockを、実行開始時にCommand列へ一度だけ変換する。
- loop marker、skip、stop、delay、data、image、action、key/chordの各経路をCommandKindで分岐する。
- `input_router` とWin32 backendの公開文字列APIはadapterとして維持し、内部呼び出しはCommandを渡す。
- 実行順、待機時間、clipboard、IME、Win32/UI thread委譲、failsafe、停止理由を既存テストで固定する。
- ループジャンプ先とtoken indexの対応が変わらないことを境界・nested loopテストで検証する。

### PL-19C: 文字列APIの整理

- parser/validator/formatter/executorの内部利用箇所を検索し、残存文字列API利用を分類する。
- 公開互換adapter以外の不要な文字列再解釈を除く。
- 全シナリオcorpusとLinux/Windows CIを通して完了判定する。

## 完了条件

1. 既存文字列APIの互換性を維持する。
2. parser→validator→formatter→executorの内部境界がCommandベースになる。
3. 全シナリオcorpusでtoken列・正規化結果が一致する。
4. 実行経路のテストで実行順・キー列・停止理由が一致する。
5. Linux/Windowsの全CIが成功する。
6. 未実施の実機検証を完了扱いにしない。

## 進捗

- PL-19Aを実装中。
- Parserのtyped API、formatterのtyped API、validation入口の移行、scenario reviewの二重変換除去を追加。
- 互換adapterの回帰テストを追加。CI結果待ち。
