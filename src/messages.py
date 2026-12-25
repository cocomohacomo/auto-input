"""エラーメッセージ文言。"""

from __future__ import annotations

NO_HEADER = "ヘッダー行が見つかりません。"
CELL_REF_NO_SHEET = "セル参照できるシートがありません。"
XLS_XLRD_REQUIRED = (
    "Excel 97-2003（.xls）の読込には xlrd が必要です。"
)
NAV_PARSE_WARNING = "遷移コマンドの形式が不正です。"
FAILSAFE_STOPPED = "FAILSAFE により入力を停止しました。"
INPUT_ABORTED = "入力処理を中止しました。"
NOT_INPUT_READY = "入力条件を満たしていません。"
DATA_NOT_READY = "データ未準備"
COMMAND_NOT_SET = "コマンド未設定"
DATA_NOT_LOADED = "データが読み込まれていません。"
CURRENT_ROW_OUT_OF_RANGE = "カレント行が範囲外です。"
CURRENT_ROW_NO_DATA = "データ行がありません。"
CURRENT_ROW_SET_OUT_OF_RANGE = "カレント行の指定が範囲外です。"


# --- 実行の終わり方（終了区分）-----------------------------------------
# 完了: 全フローを最後まで実行した（カレント行を自動で進める対象）
# 終了: シナリオの指示で途中で終えた（[Stop] / フロー制御の中止 / 行操作が端を越えた）。
#       予定どおりの終わり方なのでエラーではないが、「完了」とは区別し、行は進めない。
# 中断: 利用者や安全装置が止めた（FAILSAFE / 停止要求）
# エラー: 続けられなかった


def ended_by_stop_message(flow_order: int) -> str:
    """[Stop] で終了したときの文。"""
    return f"終了（フロー{flow_order}: [Stop]）"


def ended_by_flow_control_message(flow_order: int) -> str:
    """フロー制御の「終了」条件が成立したときの文。"""
    return f"終了（フロー{flow_order}: フロー制御の条件が成立）"


def current_row_end_message(flow_order: int, *, forward: bool) -> str:
    """行操作がデータの端を越えたため、実行を終えたときの文。"""
    edge = "最終行" if forward else "先頭行"
    return f"終了（フロー{flow_order}: {edge}を越えたため）"


def skip_notice_message(from_flow: int, to_flow: int) -> str:
    """[Skip] / フロー制御でジャンプしたときの通知（終了ではない）。"""
    return f"フロー{from_flow}からフロー{to_flow}へスキップ"
CURRENT_SHEET_NOT_SELECTED = "カレントシートが選択されていません。"
IMAGE_MISS_SKIPPED = "画像が見つかりません（スキップ）"
IMAGE_MISS_REST_SKIPPED = "画像が見つかりません（このフローの残りを飛ばします）"


def invalid_command_message(flow_order: int, result: object) -> str:
    """解釈できないコマンド行の説明（実行前に止めるとき）。"""
    detail = str(getattr(result, "error_message", "") or "").strip()
    detail = detail or NAV_PARSE_WARNING
    index = getattr(result, "error_index", None)
    where = f"{int(index) + 1} 文字目: " if isinstance(index, int) else ""
    return f"フロー{flow_order}のコマンドを解釈できません（{where}{detail}）"


def invalid_commands_loaded_message(orders: list[int]) -> str:
    """読込んだシナリオに解釈できない行があったときの通知。"""
    shown = "、".join(f"フロー{order}" for order in orders[:10])
    more = f" ほか {len(orders) - 10} 件" if len(orders) > 10 else ""
    return (
        f"解釈できないコマンドがあります: {shown}{more}\n"
        "内容はそのまま残しています。修正するまで、"
        "そのフローを含むシナリオは実行できません。"
    )


def missing_data_id_message(data_id: int) -> str:
    """存在しない列 ID のエラー文言。"""
    return f"データ ID {data_id} が存在しません。"


def missing_sheet_message(name: str) -> str:
    """存在しないシートのエラー文言。"""
    return f"シート「{name}」が見つかりません。"


def invalid_sheet_name_message(name: str) -> str:
    """不正なシート名のエラー文言。"""
    return f"シート名「{name}」が不正です。"


def invalid_cell_address_message(address: str) -> str:
    """不正なセル番地のエラー文言。"""
    return f"セル番地「{address}」が不正です。"


def invalid_now_format_message(fmt: str) -> str:
    """不正な日時書式のエラー文言。"""
    return f"日時書式「{fmt}」が不正です。"


CELL_ADDRESS_REQUIRED = "セル番地がありません。"
NESTED_ADDRESS_FORBIDDEN = "セル番地に入れ子コマンドは使えません。"
NESTED_SEND_MODE_FORBIDDEN = (
    "入れ子のコマンドには送信モード（paste / type / key）を付けられません。"
    "送信モードは外側のコマンドに付けてください（例: [Data:[Now:00],A1,key]）。"
)
NESTED_SHEET_UNSUPPORTED = (
    "シート欄に使える入れ子は [Now:…] と [CurrentSheet] だけです。"
)
NO_FOREGROUND_TARGET = "対象ウィンドウを前面にしてください。"
# 前面ウィンドウが取れない: ロック画面・UAC の確認画面（セキュリティで保護されたデスクトップ）など。
NO_INPUT_DESKTOP = (
    "入力先のウィンドウを取得できません。画面がロックされているか、"
    "ユーザーアカウント制御（UAC）の確認画面が出ている可能性があります。"
    "画面を戻して入力先のアプリを前面にしてから実行してください。"
)
TARGET_ELEVATED = (
    "入力先のアプリは管理者として実行されています。Windows の制限により、"
    "Auto-Input からの入力は届きません。Auto-Input も管理者として起動してから実行してください。"
)
TARGET_NOT_FOUND = "対象ウィンドウが見つかりません。"
TARGET_IS_SELF = (
    "前面が Auto-Input のウィンドウになったため停止しました。"
    "入力先のアプリを前面にしてから実行してください。"
)
USER_INPUT_STOPPED = "キーボードまたはマウスの操作を検知したため停止しました。"
NO_FOREGROUND_WINDOW = "前面のウィンドウが見つからないため停止しました。"


def target_switched_message(title: str) -> str:
    """入力先（前面ウィンドウ）が切り替わったときの通知。"""
    shown = title.strip() or "（タイトルなし）"
    return f"入力先: {shown}"
CLIPBOARD_UNCHANGED = "クリップボードが変わりませんでした"
MODIFIER_RELEASE_FAILED = "修飾キーの解放に失敗した可能性があります"
NO_EXECUTION_TARGET = "実行対象がありません。"
INPUT_COMPLETE_LAST_ROW = "入力完了（最終行）"
CONFIG_SAVE_ERROR = "設定ファイルの保存に失敗しました。"
ENGINE_BUSY = (
    "直前の実行が終了していません。少し待ってから再実行してください。"
)
ENGINE_STILL_RUNNING = (
    "入力処理が終了しません。しばらく待ってから再度お試しください。"
)
CLOSE_WHILE_RUNNING = "入力を実行中です。停止して終了しますか？"
INPUT_STOPPED_ON_CLOSE_CANCEL = (
    "入力は停止しました。必要なら再度ホットキーで開始してください。"
)
HOTKEY_PREVIOUS_STILL_RUNNING = (
    "前の開始ホットキーの監視が終了していないため、新しいホットキーを登録できません。"
    "しばらく待ってから設定をもう一度 OK するか、アプリを再起動してください。"
)
HOTKEY_REGISTER_FAILED = (
    "開始ホットキーを登録できません。"
    "同じキーが他で使われている可能性があります。"
)
KEY_STILL_HELD = (
    "開始キーが押されたままです。キーを離してから再実行してください。"
)
UI_THREAD_TIMEOUT = "画面の処理が終わらないため入力を止めました。"
FINISH_NOTIFY_COMPLETE_TITLE = "実行完了"
FINISH_NOTIFY_ENDED_TITLE = "実行終了"
FINISH_NOTIFY_STOPPED_TITLE = "実行中断"
FINISH_NOTIFY_ERROR_TITLE = "実行エラー"
FINISH_NOTIFY_COMPLETE_DEFAULT = "シナリオの実行が完了しました。"
FINISH_NOTIFY_STOPPED_DEFAULT = "シナリオの実行を中断しました。"


# --- 画面の状態・コントローラーの案内（P1-10 で集約） ---
DATA_LOAD_BLOCKED_RUNNING = "実行中はデータを読み込めません。"
DATA_FILE_NOT_FOUND = "ファイルが見つかりません。"
DATA_NO_SHEET = "シートがありません。"
DATA_LOADED = "データ読込完了"
DATA_CLEARED = "データをクリアしました"
RECORD_BLOCKED_RUNNING = "実行中は記録できません"
RECORD_START_FAILED = "操作の記録を始められませんでした"
RECORD_EMPTY = "記録した操作はありません"
RUN_BLOCKED_RECORDING = "記録中は実行できません"
DRY_RUN_FINISHED = "送らずに試しました（行は進めていません）"
BATCH_RUN_FINISHED = "連続実行が終わりました"
STATUS_RUNNING = "実行中..."
STATUS_STOPPED = "停止中"
STATUS_PAUSED = "一時停止中"
STATUS_WAITING = "待機中"
SCENARIO_RENAME_BLOCKED_RUNNING = "実行中はシナリオ名を変更できません。"
SCENARIO_IMPORT_BLOCKED_RUNNING = "実行中はシナリオを読み込めません。"
SCENARIO_IMPORTED = "シナリオを読み込みました。"
SETTINGS_BLOCKED_RUNNING = "実行中は設定を変更できません。"
SCENARIO_NOT_A_SCENARIO_FILE = "シナリオファイルの形式ではありません。"
SCENARIO_EXPORT_BLOCKED_RUNNING = "実行中はシナリオを書き出せません。"
SCENARIO_EXPORTING = "シナリオを書き出しています"
SCENARIO_EXPORTED = "シナリオを書き出しました"
SCENARIO_EXPORT_WRITE_FAILED = "ファイルを保存できません。"
SCENARIO_LOADING = "シナリオを読み込んでいます"
DATA_LOADING = "データファイルを読み込んでいます"
RUN_BLOCKED_LOADING = "読み込み中です。終わるまでお待ちください。"
BUSY_ELAPSED = "経過 {seconds} 秒"
BUSY_TITLE_LOADING = "読み込み中"
BACKGROUND_TASK_FAILED = "処理中に想定外のエラーが起きました（{name}）。ログに記録しました。"
XLSX_CHANGED_AFTER_LOAD = "Excelファイルが読み込み後に変更されました。読み込み直してください。"
