# PL-19 Typed Command Migration

基準 main: `e71d0d2dec43ae1c4d250fb8c2c009298b4c70ca`

## 目的と不変条件

内部処理の正規表現を `Command` に統一し、文字列tokenの再解釈と分岐の重複を減らす。新機能追加、公開仕様変更、保存形式変更は行わない。

- `parse_nav_line()` / `format_nav_line()` 等の既存文字列APIと戻り値を維持する。
- 保存済みscenarioの記法、token順、実行順、送信キー列、停止理由を変更しない。
- `InputStep.tokens` とrecordingのtoken列は既存UI・保存形式・loop indexとの互換境界として文字列を維持する。
- DATAの列ID・シート名・セル番地はCommandKindで種別判定し、値の抽出だけを専用DATA parserに委ねる。
- SQLite、DB、sidecar、一時DBを導入しない。
- Linux/Windows CIと実機Windows検証を区別する。

## 移行履歴

### PL-19A: Parser / Formatter / Validation
- `parse_nav_commands(line)` を型付きCommandの正規parser APIにした。
- `parse_nav_line(line)` と `format_nav_line(tokens)` は互換adapterとして維持。
- 正規化プレビュー、validation、scenario reviewの内部経路をCommand化。
- golden scenario corpusのtoken列・正規化表記一致テストを追加。

### PL-19B: Executor
- InputEngineのtoken blockを実行開始時にCommand列へ変換。
- loop marker、skip、stop、delay、data、image、action、key/chordの分岐をCommandKindへ移行。
- input_router / Win32 backendは公開文字列APIを残し、内部からCommandを渡す。
- 実行順、clipboard、IME、UI thread委譲、failsafe、foreground trackingを既存テストで保護。

### PL-19C: Router / Win32 / 共通consumer
- RouterとWin32 backendのKEY / CHORD / TEXT / NOW / CURRENT_SHEET経路を構造化Commandで処理。
- recent_nav、setting_schema、loop_controlの共通consumerをCommand化。
- normalize_nav_line / has_data_tokens / has_nav_tokensをCommandKind経由へ移行。
- CI run `48951979103` とmain CI run `48952300616` はLinux / Windowsとも成功。

## PL-19D: 残存境界の監査と整理

### scope.py
- フロー単位の判定とloop構造検査は `parse_nav_commands` / `CommandKind` を正規入力にする。
- DATAの列ID・セル番地・シート名抽出は、種別をCommandKind.DATAで確認した後に専用DATA parserを使う。
- Loop構造検査・回数制約検査は型付きCommand列で処理し、既存loop_controlの文字列APIは互換adapterとして残す。
- `InputStep.tokens` はループ位置・実行位置の添字互換を維持するため文字列のまま保持する。

### flow_editing.py / engine_loops.py
- フロー編集画面の予定値評価は `parse_nav_commands` と `CommandKind.DATA` を使い、DATA tokenだけを値解決へ渡す。
- `engine_loops.py` のmarker判定、同一フローEndLoop探索、フローまたぎ探索、Loop開始回数はCommandのkind / loop_rows / loop_countを使う。
- scopeのLoopRows禁止組み合わせ・上限なしLoop検査もCommand列で処理し、旧文字列関数は互換adapterとして残す。
- `nav_parse.validation` のLoop / EndLoop残数検査とLoopRows内禁止行操作検査もCommand列で処理し、旧文字列helperはadapterとして維持。
- `find_token_loop_end` と文字列tokenを受ける `_start_loop` は互換adapterとして維持。

### recording.py / InputStep
- recordingの入力・repeat圧縮は `parse_nav_commands` を使い、外部へ返すtoken listとscenario表記は従来どおり文字列で維持。
- recordingは既存scenario形式へ書き出す文字列token列が成果物であり、Command列を保存すると再シリアライズ・正規化差分のリスクがあるため文字列を維持。
- `InputStep.tokens` は実行時のtoken index、ループジャンプ先、既存UI参照の互換境界。Command列へ置換せず、実行ブロック開始時に一度解析する。
- したがって、この2領域の文字列は不要な再解釈ではなく、意図した互換境界である。

## 完了判定
- 既存文字列API・保存形式・token indexの互換性を維持。
- Parser→validator→formatter→executorとscope / flow editing / loop engineの内部分類がCommandベース。
- DATA payloadの専用parserは種別確認後に限定使用。
- 全scenario corpus、Linux/Windows CIが成功。
- 実機WindowsのWin32キー送信、仮想デスクトップ、IME、clipboard、pause/resume、failsafe、foreground trackingは別途実機確認し、未実施なら未完了として明記。

## 現在の実機検証残件
- Win32キー送信、仮想デスクトップ移動、ウィンドウ配置
- IME / clipboard
- pause / resume / failsafe / foreground追従

これらはGitHub ActionsのLinux/Windows CIだけでは完了判定しない。
