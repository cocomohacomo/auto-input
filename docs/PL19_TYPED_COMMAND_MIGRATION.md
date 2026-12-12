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

### main反映済み

- PL-19A Parser / Formatter / Validation境界をmainへ反映済み。
- PL-19B制御系（DELAY / LOOP / CURRENT_ROW / STOP / SKIP）をCommandKindで判定。
- ACTION / CURRENT_ROW / DATAのCommand移行をmainへ反映済み。ACTION handlerはCommandを受け取り、action名・引数は構造化フィールドを使う。
- main commit d3c765d584af086d392a8930ec6d0855adbf0a14 の反映後CI Run 48940123526 はLinux / Windowsとも全ジョブ成功。

### PL-19B 高優先度一括対応（実装済み・CI待ち）

ブランチ refactor/pl-19b-high-priority-batch で次を実装した。CI成功前のため、main反映済み・完了とは扱わない。

- IMAGE / WAIT_IMAGE: Command生成時にテンプレートIDと不一致時動作を構造化し、ExecutorはCommandKindで画像経路を選ぶ。画像クリック・待機の既存関数は文字列互換境界として維持。
- KEY: キー本体とrepeatをCommand生成時に解析し、Executorでtoken文字列の再解析を行わない。
- CHORD: hold/actionキー列とclipboard更新判定をCommand生成時に解析。Ctrl+C / Ctrl+Xのclipboard監視判定もCommandフィールドを使用。
- _press_token へCommandを渡し、画像実行・dry-runの画像ID取得でCommand情報を利用。Win32/routerの既存文字列APIは互換境界として維持。
- tests/test_typed_command.py にKEY / CHORD / IMAGE / WAIT_IMAGEの構造化フィールド検証を追加。
- tests/test_token_gap.py にIMAGE CommandがExecutor境界を通ることを検証するテストを追加。既存のrepeat / nested repeat / delay / skip / current-row / ACTION境界テストも維持。
- tests/test_scenario_command_corpus.py を追加。scenarios/**/scenario.json 全フローで、旧文字列token列とtyped Command token列、および正規化文字列の完全一致を検証する。
- _TokenGap、loop frameのtoken index、clipboard sequence取得、IME、failsafe、pause/resume、foreground追従、UI thread委譲、停止理由の既存処理は変更しない。

### 残課題

1. 本ブランチのLinux / Windows CIを完走させ、失敗があればログに基づき修正する。
2. CI成功後にmainへfast-forwardし、main反映後CIも確認する。
3. PL-19C: input_router / Win32 backendを含む文字列API利用箇所を棚卸しし、公開互換adapterと内部再解釈を分類する。必要な内部境界だけCommand化し、Win32/UI thread副作用を維持する。
4. 実機で画像一致・クリック座標・キー送信・IME・clipboard・pause/resume・failsafe・foreground追従を確認する。CI合格だけで実機検証済みとはしない。

SQLite / DB / sidecar / 一時DBは導入しない。保存済みscenario形式と公開文字列APIは維持する。
