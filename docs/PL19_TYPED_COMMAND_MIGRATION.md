# PL-19 Typed Command Migration

基準: PL-19A main merge `b4b9644082c53b7e8d9f592118d1e2063b0b44ad`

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

## PL-19B 実装前調査

- 実行の中心は `src/services/input_engine.py` の `_execute_token_block()` と `_run_action()`。
- `InputStep.tokens` は保存・UI・既存loop helperとの互換性を保つため文字列リストのまま維持する。
- `Command.token` は元tokenを保持するため、Win32 backend等の既存文字列APIへ渡す互換境界を明示できる。
- `_execute_token_block()` はローカルindexをloop markerの位置として使用する。Command列はtoken列と1:1・同順序で生成し、indexを変換しないこと。
- `_run_action()` にはstop/skip/action/current-row/data/image/keyの複数分岐がある。最初の移行単位は制御系（delay/loop/stop/skip）とし、値送信・画像・キー送信は挙動固定テストを追加してから段階移行する。
- `_TokenGap`、clipboard sequence判定、failsafe、pause/resume、foreground追従、UI thread委譲は移行対象外の挙動として保持する。

## 完了条件

1. 既存文字列APIの互換性を維持する。
2. parser→validator→formatter→executorの内部境界がCommandベースになる。
3. 全シナリオcorpusでtoken列・正規化結果が一致する。
4. 実行経路のテストで実行順・キー列・停止理由が一致する。
5. Linux/Windowsの全CIが成功する。
6. 未実施の実機検証を完了扱いにしない。

## 進捗

- PL-19A実装完了。typed parser/formatter API、validation入口の移行、scenario reviewの二重変換除去、互換adapterの回帰テストを追加。
- 修正後のPL-19A CI Run `48924896376` はLinux/Windowsとも成功。
- PL-19Aはmainへmerge commit `b4b9644082c53b7e8d9f592118d1e2063b0b44ad` で反映済み。
- main反映後CI Run `48926905833` は検証中。
- PL-19Bの制御系移行を `refactor/pl-19b-control-command` で開始。`_execute_token_block()` はtoken列と1:1対応するCommand列を1回だけ生成し、delay/loop/current-rowの境界判定をCommandKindで行う。loop frameのindexは従来のtoken indexを維持する。
- `_run_action()` はCommandを受け取り、stop/skipをCommandKindで分岐する。action/current-row/data/image/keyの実行副作用、clipboard、IME、failsafe、pause/resume、foreground追従、UI thread委譲は従来処理を維持。
- `tests/test_token_gap.py` にCommand変換が1回であること、およびhandlerへCommandを渡す境界テストを追加。既存のrepeat/nested repeat/delay/skip/current-rowテストも実行対象。
- PL-19B制御系移行はcommit `72212c0b134a44db3d0775e41d785e2a3c461011` で実装。CI Run `48931881556` はLinux/Windowsとも成功し、mainへfast-forward merge済み。
- main反映後CI Run `48932288623` は実行中。Linuxは静的チェック・mypy・全テスト成功後に性能ベンチマークを実行中。Windowsは依存導入後のテスト実行中。
- PL-19B後半の初回段階として、`_run_action()` のACTION / CURRENT_ROW / DATA分岐をCommandKindで判定し、ACTION handlerにはCommandを渡すよう変更。handler内のaction名・引数はCommandの構造化フィールドから取得し、tokenはログ・dry-run等の互換用途に保持。
- `tests/test_token_gap.py` にACTION dispatchがCommandをそのままhandlerへ渡す境界テストを追加。
- ブランチ `refactor/pl-19b-value-action-command` で作業中。commit `f2fce5116107c4056860c8de19e71b95e0e685fa`。CI Run `48932414207` は実行中。ACTION / CURRENT_ROW / DATAの既存回帰テストを含め、CI成功後に次のIMAGE / KEY / CHORD経路へ進む。
