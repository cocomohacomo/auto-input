"""遷移コマンド候補カタログ。"""

from __future__ import annotations

from dataclasses import dataclass

from src.domain.nav_parse import (
    ABBREV_TO_TOKEN,
    DISPLAY_LABELS,
    _format_token,
    chord_token,
    repeated_chord_token,
    split_repeat_suffix,
)


@dataclass(frozen=True)
class NavCommandSuggestion:
    """入力候補 1 件。"""

    token: str
    tip: str
    category: str
    caret: str = ""
    keywords: str = ""

    @property
    def display(self) -> str:
        """リスト表示用。"""
        caret_hint = f" ({self.caret})" if self.caret else ""
        return f"[{self.category}] {self.token}{caret_hint}  {self.tip}"


MODIFIER_ONLY_KEYS = frozenset({"win"})


def _movement_suggestions() -> list[NavCommandSuggestion]:
    items: list[NavCommandSuggestion] = []
    for abbrev, token in ABBREV_TO_TOKEN.items():
        formatted = _format_token(token)
        label = DISPLAY_LABELS.get(token, token)
        items.append(
            NavCommandSuggestion(
                token=formatted,
                tip=f"{label} キーを送信",
                category="移動",
                caret=abbrev,
                keywords=f"{label} {abbrev} {formatted}",
            )
        )
    for token, label in DISPLAY_LABELS.items():
        if token in ABBREV_TO_TOKEN.values():
            continue
        if token in MODIFIER_ONLY_KEYS:
            continue
        formatted = _format_token(token)
        items.append(
            NavCommandSuggestion(
                token=formatted,
                tip=f"{label} キーを送信",
                category="移動",
                keywords=f"{label} {formatted}",
            )
        )
    items.append(
        NavCommandSuggestion(
            token="[Tab*3]",
            tip="Tab を 3 回送信（間隔は設定値）",
            category="移動",
            caret="t*3",
            keywords="Tab *N repeat 繰り返し",
        )
    )
    return items


def _win_modifier_suggestions() -> list[NavCommandSuggestion]:
    """Win キー系（修飾キーカテゴリに統合）。"""
    category = "修飾キー"
    items: list[NavCommandSuggestion] = [
        NavCommandSuggestion(
            token=_format_token("win"),
            tip="スタートメニューを開く",
            category=category,
            caret="#",
            keywords="win start スタート #",
        ),
    ]
    hold_examples: tuple[tuple[list[str], list[str], str, str], ...] = (
        (["win"], ["up"], "#+Up", "ウィンドウを最大化"),
        (["win"], ["down"], "#+Down", "ウィンドウを復元 / 最小化"),
        (["win"], ["left"], "#+Left", "左半分にスナップ"),
        (["win"], ["right"], "#+Right", "右半分にスナップ"),
        (["shift", "win"], ["s"], "+#+S", "画面切り取り"),
        (["win"], ["tab"], "#+Tab", "タスクビュー（長押し）"),
        (
            ["ctrl", "win"],
            ["left", "left"],
            "^#+Left*2",
            "仮想デスクトップを2つ左へ",
        ),
        (
            ["ctrl", "win"],
            ["right", "right"],
            "^#+Right*2",
            "仮想デスクトップを2つ右へ",
        ),
    )
    for hold_mods, actions, caret, tip in hold_examples:
        token_internal = chord_token(hold_mods, actions)
        formatted = _format_token(token_internal)
        items.append(
            NavCommandSuggestion(
                token=formatted,
                tip=tip,
                category=category,
                caret=caret,
                keywords=f"{tip} {caret} {formatted}",
            )
        )
    hotkey_specs: tuple[tuple[str, str, str], ...] = (
        ("ctrl+win+left", "^#+Left", "仮想デスクトップを左へ"),
        ("ctrl+win+right", "^#+Right", "仮想デスクトップを右へ"),
    )
    for spec, caret, tip in hotkey_specs:
        base, repeat = split_repeat_suffix(spec)
        parts = base.split("+")
        token_internal = repeated_chord_token(
            parts[:-1],
            parts[-1],
            repeat=repeat,
        )
        formatted = _format_token(token_internal)
        items.append(
            NavCommandSuggestion(
                token=formatted,
                tip=tip,
                category=category,
                caret=caret,
                keywords=f"{tip} {caret} {formatted} {spec}",
            )
        )
    return items


def _hotkey_suggestions() -> list[NavCommandSuggestion]:
    items: list[NavCommandSuggestion] = list(_win_modifier_suggestions())
    specs: list[tuple[str, str, str]] = [
        ("ctrl+c", "^c", "コピー"),
        ("ctrl+v", "^v", "貼り付け"),
        ("ctrl+x", "^x", "切り取り"),
        ("ctrl+z", "^z", "元に戻す"),
        ("ctrl+y", "^y", "やり直し"),
        ("ctrl+s", "^s", "保存"),
        ("ctrl+f", "^f", "検索"),
        ("ctrl+tab", "^Tab", "次のタブへ"),
        ("ctrl+shift+tab", "^+Tab", "前のタブへ"),
        ("shift+tab", "+Tab", "逆方向の Tab"),
        ("alt+tab", "!Tab", "Alt+Tab"),
        ("alt+tab*3", "!Tab*3", "Alt 長押しで Tab×3"),
        ("alt+f4", "!F4", "ウィンドウを閉じる"),
        ("ctrl+a", "^a", "全選択"),
    ]
    for spec, caret, tip in specs:
        base, repeat = split_repeat_suffix(spec)
        parts = base.split("+")
        token_internal = repeated_chord_token(
            parts[:-1],
            parts[-1],
            repeat=repeat,
        )
        formatted = _format_token(token_internal)
        items.append(
            NavCommandSuggestion(
                token=formatted,
                tip=tip,
                category="修飾キー",
                caret=caret,
                keywords=f"{tip} {caret} {formatted} {spec}",
            )
        )
    for number in range(1, 13):
        token_internal = chord_token(["ctrl"], [f"f{number}"])
        formatted = _format_token(token_internal)
        items.append(
            NavCommandSuggestion(
                token=formatted,
                tip=f"Ctrl+F{number}",
                category="修飾キー",
                caret=f"^f{number}",
                keywords=f"ctrl f{number} {formatted}",
            )
        )
    for number in range(1, 13):
        formatted = _format_token(f"f{number}")
        items.append(
            NavCommandSuggestion(
                token=formatted,
                tip=f"F{number} キーを送信",
                category="修飾キー",
                keywords=f"f{number} {formatted}",
            )
        )
    return items


def _delay_suggestions() -> list[NavCommandSuggestion]:
    presets = (50, 100, 200, 300, 500, 1000, 2000)
    return [
        NavCommandSuggestion(
            token=f"[{ms}]",
            tip=f"次キーまで {ms}ms",
            category="待機",
            keywords=f"{ms} delay 待機",
        )
        for ms in presets
    ]


def _text_suggestions() -> list[NavCommandSuggestion]:
    return [
        NavCommandSuggestion(
            token='[""]',
            tip="引用符内の文字列をキー入力として送信",
            category="文字列",
            keywords='"" text 文字列 テキスト',
        ),
        NavCommandSuggestion(
            token='["",key]',
            tip="文字列を実キーで 1 文字ずつ打鍵（1 文字 1 欄のコード入力など）",
            category="文字列",
            keywords='"" text key 打鍵 ワンタイム パスコード',
        ),
        NavCommandSuggestion(
            token='["",key,each=Tab]',
            tip="文字列を 1 文字ずつ打鍵し、文字の間で Tab を押す（欄が自動で移らない入力）",
            category="文字列",
            keywords='"" text key each tab 1文字1欄',
        ),
        NavCommandSuggestion(
            token='["",paste]',
            tip="文字列をクリップボード経由で貼り付け",
            category="文字列",
            keywords='"" text paste 貼り付け',
        ),
        NavCommandSuggestion(
            token="[Image:",
            tip="画像マッチ指定の開始（ID を続けて入力）",
            category="画像",
            caret="[I",
            keywords="image [image: 画像",
        ),
        NavCommandSuggestion(
            token="[Image:1,skip]",
            tip="見つからなければクリックせず続行",
            category="画像",
            keywords="image skip スキップ 見つからない 任意",
        ),
        NavCommandSuggestion(
            token="[Image:1,rest]",
            tip="見つからなければ、このフローの残りを飛ばして次のフローへ",
            category="画像",
            keywords="image rest 残り 飛ばす 次のフロー 条件 もし",
        ),
        NavCommandSuggestion(
            token="[WaitImage:",
            tip="画像出現待ち（クリックしない）",
            category="画像",
            keywords="waitimage 画像 待機",
        ),
        NavCommandSuggestion(
            token="[WaitImage:1,skip]",
            tip="出現しなければ待たずに続行",
            category="画像",
            keywords="waitimage skip スキップ 待機",
        ),
        NavCommandSuggestion(
            token="[WaitImage:1,rest]",
            tip="出なければ、このフローの残りを飛ばして次のフローへ（出たときだけ後ろを実行）",
            category="画像",
            keywords="waitimage rest 残り 飛ばす 次のフロー 条件 もし ポップアップ",
        ),
    ]


def _control_suggestions() -> list[NavCommandSuggestion]:
    return [
        NavCommandSuggestion(
            token="[Stop]",
            tip="実行を意図的に中止する",
            category="制御",
            keywords="stop abort 中止",
        ),
        NavCommandSuggestion(
            token="[Skip:2]",
            tip="指定フロー番号へジャンプ（回数は設定の上限）",
            category="制御",
            keywords="skip スキップ ジャンプ",
        ),
        NavCommandSuggestion(
            token="[Loop:3]",
            tip="回数ループ開始（[EndLoop] で閉じる。旧 [Repeat] と同じ）",
            category="制御",
            keywords="loop repeat 繰り返し ループ for",
        ),
        NavCommandSuggestion(
            token="[Loop]",
            tip="上限なしループ開始（停止キーか、条件分岐でループの外へ飛ぶまで回る）",
            category="制御",
            keywords="loop 無限 上限なし ずっと 繰り返し ループ while",
        ),
        NavCommandSuggestion(
            token="[LoopRows]",
            tip="データ行ループ開始（最終行のあと [EndLoop] の次へ進む）",
            category="制御",
            keywords="looprows 行ループ foreach 繰り返し データ",
        ),
        NavCommandSuggestion(
            token="[EndLoop]",
            tip="ループブロックの終了（旧 [EndRepeat] も可）",
            category="制御",
            keywords="endloop endrepeat 繰り返し ループ",
        ),
    ]


def _operation_suggestions() -> list[NavCommandSuggestion]:
    """マウス・ウィンドウ・IME・値の保存（v2.7）。"""
    rows = (
        ("[IME:off]", "日本語入力をオフにする（英数字をそのまま送る前に）", "ウィンドウ", "ime 日本語 半角 英数"),
        ("[IME:on]", "日本語入力をオンにする", "ウィンドウ", "ime 日本語 全角"),
        ('[Window:"メモ帳"]', "タイトルにこの文字を含むウィンドウを前面にする", "ウィンドウ", "window 切り替え 前面 アクティブ"),
        ('[WaitWindow:"保存",5000]', "タイトルにこの文字を含むウィンドウが前面に来るまで待つ（ms）", "ウィンドウ", "wait window 待つ ダイアログ"),
        ('[Run:"notepad.exe"]', "アプリ・ファイルを起動する", "ウィンドウ", "run 起動 実行 アプリ"),
        ("[Click:100,50]", "入力先ウィンドウ左上から (100,50) をクリック", "マウス", "click クリック マウス 座標"),
        ("[Click:100,50,right]", "右クリック", "マウス", "click 右クリック マウス"),
        ("[Click:100,50,double]", "ダブルクリック", "マウス", "click ダブルクリック マウス"),
        ("[Move:100,50]", "マウスを移す（ポイントして表示されるメニュー用）", "マウス", "move hover マウス 移動"),
        ("[Drag:10,10,200,10]", "ドラッグ（始点 → 終点、入力先ウィンドウ左上から）", "マウス", "drag ドラッグ マウス"),
        ("[Scroll:-3]", "マウスホイールで下へ 3 ノッチ（正の数で上へ）", "マウス", "scroll wheel スクロール ホイール"),
        ("[WaitImageGone:1,10000]", "画像が消えるまで待つ（読込中の表示など。ms）", "画像", "wait gone 消える 待つ 読込"),
        ("[Save:値1]", "クリップボードの内容を名前を付けて覚える", "制御", "save 保存 変数 覚える"),
        ("[Load:値1]", "[Save] で覚えた内容を貼り付ける", "制御", "load 貼り付け 変数 呼び出し"),
        ('[WaitWindowGone:"保存中",10000]', "タイトルにこの文字を含むウィンドウが閉じるまで待つ（ms）", "ウィンドウ", "wait window gone 閉じる 消える 待つ"),
        ("[Confirm]", "ここで止めて確認ダイアログを出す（OK で続け、キャンセルで終了）", "制御", "confirm 確認 一時停止 半自動 承認"),
        ('[Confirm:"金額を確認してください"]', "確認の文を付けて止める", "制御", "confirm 確認 メッセージ 半自動"),
        ("[Screenshot]", "画面全体を出力フォルダの screenshots に保存（証跡）", "出力", "screenshot 画面 保存 証跡 エビデンス キャプチャ"),
        ('[Screenshot:"{行}_{日付}"]', "名前を付けて画面を保存（{行} {日付} {時刻} {フロー}）", "出力", "screenshot 画面 保存 証跡 名前"),
        ("[WriteBack:受付番号]", "クリップボードの値を結果ファイル（CSV）に書く", "出力", "writeback 書き戻し 結果 記録 csv 控え"),
        ('[WriteBack:状態,"済"]', "決まった文字を結果ファイル（CSV）に書く", "出力", "writeback 書き戻し 結果 済 処理済み"),
        ('[Join:"{1} {2}"]', "いまの行の列をつなげて送る（例: 姓 名）", "データ", "join つなげる 結合 連結 姓 名 住所"),
        ("[LoopRows:empty=5]", "列 5 が空の行だけ、最終行まで 1 行ずつ繰り返す", "制御", "looprows empty 未処理 空 絞り込み 行ループ"),
        ("[Table:1,date=yyyyMMdd]", "日付の書式を指定して送る", "整形", "date 書式 日付 フォーマット"),
        ("[Table:1,date=gggee年M月d日]", "和暦で送る（令和08年12月1日）", "整形", "和暦 元号 令和 wareki"),
        ("[Now:yyyy/MM/dd,+1d]", "明日の日付（-1d 昨日・+1m 来月・monthend 月末）", "整形", "now 翌日 昨日 前後 月末 月初"),
        ("[Now:yyyy/MM/dd,monthend]", "今月末の日付", "整形", "now 月末 締め日 monthend"),
        ("[Table:1,half]", "全角を半角にして送る（英数・カナ・空白）", "整形", "half 半角 変換"),
        ("[Table:1,full]", "半角を全角にして送る（英数・カナ・空白）", "整形", "full 全角 変換"),
        ("[Table:1,digits]", "数字だけを送る（ハイフン・記号を除く）", "整形", "digits 数字 ハイフン 郵便番号 電話"),
        ("[Table:1,trim]", "前後の空白を削って送る（nospace は全部の空白）", "整形", "trim 空白 削除 nospace"),
        ("[Table:1,pad=7]", "左を 0 で埋めて 7 桁にする", "整形", "pad ゼロ埋め 桁 社員番号"),
        ("[Table:1,comma]", "3 桁ごとにカンマを付ける", "整形", "comma 桁区切り カンマ 金額"),
    )
    return [
        NavCommandSuggestion(token=token, tip=tip, category=category, keywords=keywords)
        for token, tip, category, keywords in rows
    ]


def _data_column_suggestions(column_count: int) -> list[NavCommandSuggestion]:
    from src.domain.nav_parse import lookup_data_name

    items: list[NavCommandSuggestion] = []
    for data_id in range(1, max(0, column_count) + 1):
        name = lookup_data_name(data_id)
        if name:
            token = f"[Table:{data_id},{name}]"
            tip = f"表の列 {data_id} ({name}) の値を貼り付け"
        else:
            token = f"[Table:{data_id}]"
            tip = f"表の列 {data_id} の値を貼り付け"
        items.append(
            NavCommandSuggestion(
                token=token,
                tip=tip,
                category="表",
                keywords=(
                    f"table data 列 表 {data_id} {token} "
                    f"[data:{data_id}] {name or ''}"
                ),
            )
        )
        items.append(
            NavCommandSuggestion(
                token=f"[Table:{data_id},type]",
                tip=f"表の列 {data_id} を Unicode 直接入力",
                category="表",
                keywords=f"table data type {data_id}",
            )
        )
        items.append(
            NavCommandSuggestion(
                token=f"[Table:{data_id},key]",
                tip=(
                    f"表の列 {data_id} を実キーで 1 文字ずつ打鍵"
                    "（1 文字 1 欄のコード入力など）"
                ),
                category="表",
                keywords=f"table data key 打鍵 ワンタイム パスコード {data_id}",
            )
        )
        items.append(
            NavCommandSuggestion(
                token=f"[Table:{data_id},key,each=Tab]",
                tip=(
                    f"表の列 {data_id} を 1 文字ずつ打鍵し、文字の間で Tab を押す"
                    "（欄が自動で移らない 1 文字 1 欄の入力）"
                ),
                category="表",
                keywords=f"table data key each tab 1文字1欄 パスコード {data_id}",
            )
        )
    return items


def _data_cell_suggestions(
    sheet_names: list[str],
) -> list[NavCommandSuggestion]:
    items: list[NavCommandSuggestion] = [
        NavCommandSuggestion(
            token="[Data:sheet1,A1]",
            tip="指定シートのセル値を貼り付け",
            category="データ",
            keywords="data cell sheet シート セル番地",
        ),
        NavCommandSuggestion(
            token="[Data:sheet1,A1,type]",
            tip="指定シートのセルを Unicode 直接入力",
            category="データ",
            keywords="data cell type シート",
        ),
        NavCommandSuggestion(
            token="[Data:sheet1,A1,key]",
            tip="指定シートのセルを実キーで 1 文字ずつ打鍵",
            category="データ",
            keywords="data cell key 打鍵 シート",
        ),
        NavCommandSuggestion(
            token="[Now]",
            tip="現在日時を yyyy/MM/dd HH:mm で入力",
            category="データ",
            keywords="now date 日付 現在 日時 datetime",
        ),
        NavCommandSuggestion(
            token="[Now:00]",
            tip="本日の日（2桁）を入力。日付シート名向け",
            category="データ",
            keywords="now date 日付 本日 00 dd",
        ),
        NavCommandSuggestion(
            token="[Now:yyyyMMdd]",
            tip="本日を yyyyMMdd で入力",
            category="データ",
            keywords="now date 日付 yyyymmdd",
        ),
        NavCommandSuggestion(
            token="[Data:[Now:00],A1]",
            tip="日付シート（01〜31）のセルを貼り付け",
            category="データ",
            keywords="data now 入れ子 日付シート 日替わり",
        ),
        NavCommandSuggestion(
            token="[CurrentSheet]",
            tip="右ペインで選択中のシート名を入力",
            category="データ",
            keywords="currentsheet カレントシート 現在シート",
        ),
        NavCommandSuggestion(
            token="[Data:[CurrentSheet],A1]",
            tip="選択中シートのセルを貼り付け",
            category="データ",
            keywords="data currentsheet 入れ子 カレントシート",
        ),
        NavCommandSuggestion(
            token="[CurrentRowUp:1]",
            tip="テーブルのカレント行を 1 行戻す（先頭行を越えるときは実行を終える）",
            category="データ",
            keywords="currentrow up カレント行 行戻す",
        ),
        NavCommandSuggestion(
            token="[CurrentRowDown:1]",
            tip="テーブルのカレント行を 1 行進める（最終行を越えるときは実行を終える）",
            category="データ",
            keywords="currentrow down カレント行 行送り",
        ),
        NavCommandSuggestion(
            token="[CurrentRowSet:1]",
            tip="テーブルのカレント行を 1 行目に設定（1 始まり）",
            category="データ",
            keywords="currentrow set カレント行 行指定",
        ),
        NavCommandSuggestion(
            token="[Table:1]",
            tip="カレント行の列 1 を貼り付け（テーブル）",
            category="表",
            keywords="table data 列 表 [data:1]",
        ),
        NavCommandSuggestion(
            token="[Table:1,date]",
            tip="表の列 1 を日付 (yyyy/MM/dd) として送信",
            category="表",
            keywords="table data date 日付 シリアル 列",
        ),
        NavCommandSuggestion(
            token="[Data:sheet1,A1,datetime]",
            tip="セルを日時として送信",
            category="データ",
            keywords="data datetime 日時 シリアル",
        ),
        NavCommandSuggestion(
            token="[Data:sheet1,A1,serial]",
            tip="セルを Excel シリアル値として送信",
            category="データ",
            keywords="data serial シリアル",
        ),
        NavCommandSuggestion(
            token="[Data:sheet1,A1,text]",
            tip="セルを型変換せず文字列送信",
            category="データ",
            keywords="data text 文字列",
        ),
    ]
    for name in sheet_names:
        label = name.strip() or name
        token = f"[Data:{label},A1]"
        if token in {item.token for item in items}:
            continue
        items.append(
            NavCommandSuggestion(
                token=token,
                tip=f"シート「{label}」の A1 を貼り付け",
                category="データ",
                keywords=f"data cell {label} シート",
            )
        )
    return items


def data_suggestions_for(
    column_count: int,
    sheet_names: list[str] | None = None,
) -> list[NavCommandSuggestion]:
    """読込済み列・シートに応じた [Table:…] / [Data:…] 候補。"""
    return _data_column_suggestions(column_count) + _data_cell_suggestions(
        sheet_names or [],
    )


def build_catalog(*, data_column_count: int = 0) -> tuple[NavCommandSuggestion, ...]:
    """全候補を構築する。"""
    items = (
        _movement_suggestions()
        + _hotkey_suggestions()
        + _delay_suggestions()
        + _text_suggestions()
        + _control_suggestions()
        + _operation_suggestions()
        + _data_column_suggestions(data_column_count)
        + _data_cell_suggestions([])
    )
    return tuple(items)


NAV_COMMAND_CATALOG: tuple[NavCommandSuggestion, ...] = build_catalog()
