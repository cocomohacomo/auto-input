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
- PL-19B Executor制御系、ACTION / DATA、IMAGE / WAIT_IMAGE、KEY / CHORDのCommand化をmainへ反映済み。
- 保存済みscenario corpusのtoken列・正規化文字列一致テストを追加。
- 高優先度対応ブランチのCI Run 48945480908はLinux / Windowsとも成功。
- main commit e3e6de0a982d880ea1884dc91f581d014cb1b129 の反映後CI Run 48950551117もLinux / Windowsとも成功。

### PL-19C 中優先度対応（実装中・CI待ち）

ブランチ refactor/pl-19c-router-win-command で以下を実装した。CI成功前のため完了扱いにはしない。

- Commandにsend_eachを追加し、TEXT / NOW / CURRENT_SHEETの送信区切りを解析時に保持。
- input_engine._press_tokenからinput_routerへCommandを渡す。既存文字列呼び出しもadapterとして維持。
- input_router.plan_tokenはCommandを正規入力としてKEY / CHORD / TEXT / NOW / CURRENT_SHEETを分類。文字列APIはto_commandへの互換adapter。
- Router dispatchはCommandの構造化フィールドを使用。CHORDは保持済みhold/actionからKeyChordを作成し、TEXTは解析済みtext/send_mode/send_eachを使用。
- WinCommandの実行計画はCommandのchord_hold/chord_actionsから構築。文字列token_planとplan_from_chord_tokenは互換adapterとして維持。
- UIスレッド委譲、Win32仮想デスクトップ・ウィンドウ配置・キーボード実行、failsafe、foreground HWNDの受け渡しを既存実装のまま維持。
- input_routerとwin_commandのtyped boundaryテストを追加。従来の文字列APIテストも維持。
- normalize_nav_line / has_data_tokens / has_nav_tokensをparse_nav_commands + CommandKind経由へ移行。
- recent_navの分割・正式表記生成をparse_nav_commands / format_commandsへ移行。
- setting_schema._is_single_commandをtyped parser / formatterへ移行。
- loop_controlの単独マーカー判定、is_loop_marker_command、フローまたぎ検証をtyped Command経由へ移行。CommandにLoopRows識別を保持。
- 既存の公開parse_nav_line / format_nav_line、InputStep.tokens、recordingのtoken列、およびdata tokenの列ID・セル参照詳細を扱う専用helperは文字列互換境界として維持。ループ添字と保存形式も維持。

### 残課題

1. PL-19CブランチのLinux / Windows CIを完走し、失敗ログを確認して修正する。
2. 残存する文字列API利用を最終棚卸しする。現時点でscopeのdata-column / cell-address解析、recordingの保存token列、InputStepのloop index互換は専用文字列境界として残している。
3. 必要な内部境界をCommand化し、既存文字列APIの互換性・実行順・送信キー列・UI thread委譲・停止理由を維持する。
4. CI成功後mainへfast-forwardし、main反映後CIを確認する。
5. 実機でWin32キー送信、仮想デスクトップ移動、ウィンドウ配置、IME、clipboard、pause/resume、failsafe、foreground追従を確認する。実機検証はCI合格と区別する。

SQLite / DB / sidecar / 一時DBは導入しない。保存済みscenario形式と公開文字列APIは維持する。
