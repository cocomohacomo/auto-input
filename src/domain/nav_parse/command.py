"""解析済みトークンの型付きの表現（R-35 / P2-15 の段階 1）。

コマンドは解析後も文字列（`chord:ctrl|c`、`act:["run","a.exe"]` など）のまま流れ、使う側が
接頭辞を見て分岐していた。ここで「種類」と「中身」を持つ Command に 1 か所で変換する。

段階 1（このモジュール）: 変換の入口を用意し、新しいコード（シナリオの確認・ログの加工）から使う。
段階 2 以降: 実行エンジン・書き出し・検証の分岐を、順に Command の種類での分岐へ移す。
文字列のトークンは当面そのまま残す（Command.token で元に戻せる）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
from enum import Enum

from src.domain.key_chord import is_chord_token, parse_chord_token
from src.domain.nav_parse.actions import action_parts, is_action_token
from src.domain.nav_parse.tokens import (
    delay_token_ms,
    is_current_row_token,
    is_current_sheet_token,
    is_data_token,
    is_join_token,
    join_template,
    is_delay_token,
    image_token_miss_mode,
    image_token_parts,
    is_image_token,
    is_loop_end_token,
    is_loop_start_token,
    is_loop_rows_token,
    loop_rows_empty_column,
    loop_token_count,
    is_now_token,
    is_skip_token,
    is_stop_token,
    is_text_token,
    is_wait_image_token,
    split_send_mode,
    text_token_content,
    value_send_each,
    value_send_mode,
)
from src.domain.nav_parse.parse_keys import key_token_base, key_token_repeat


class CommandKind(Enum):
    KEY = "key"  # 単独のキー（[Tab]、[Enter]*3）
    CHORD = "chord"  # 修飾キー付き（[Ctrl+C]、[(Win)+Up]）
    TEXT = "text"  # シナリオに書いた文字列
    NOW = "now"  # 日時
    CURRENT_SHEET = "current_sheet"
    DATA = "data"  # データファイルの値（[Table] / [Data]）
    JOIN = "join"  # いまの行の列をつなげた値（[Join:"{1} {2}"]）
    IMAGE = "image"  # 画像をクリック
    WAIT_IMAGE = "wait_image"  # 画像が出るまで待つ
    DELAY = "delay"  # この後の送信間隔
    ACTION = "action"  # 操作コマンド（[Run]・[Window]・[Click] など）
    CURRENT_ROW = "current_row"  # 行の移動
    SKIP = "skip"
    STOP = "stop"
    LOOP_START = "loop_start"
    LOOP_END = "loop_end"


@dataclass(frozen=True)
class Command:
    """解析済みトークン 1 つ。token は元の内部表現（実行・書き出しは当面これを使う）。"""

    kind: CommandKind
    token: str
    # 値コマンドの送信モード（paste / type / key。省略時の既定を当てはめた値）
    send_mode: str | None = None
    send_each: str | None = None
    # ACTION: 操作名（run / window / click …）と引数
    action: str = ""
    args: tuple[str, ...] = field(default_factory=tuple)
    # TEXT: 送る文字列 / DELAY: ミリ秒
    text: str = ""
    ms: int = 0
    # KEY / CHORD: 解析済みキー情報。IMAGE: テンプレートIDと不一致時の動作。
    key: str = ""
    repeat: int = 1
    chord_hold: tuple[str, ...] = field(default_factory=tuple)
    chord_actions: tuple[str, ...] = field(default_factory=tuple)
    clipboard_update: bool = False
    image_template_id: str = ""
    image_miss_mode: str = ""
    loop_rows: bool = False
    # LOOP_START: -1 は上限なし、0 は本体を実行しない。
    loop_count: int = 0
    # LOOP_START（行ループ）: この列が空の行だけ回す。0 は絞り込みなし。
    loop_empty_column: int = 0

    @property
    def is_value(self) -> bool:
        """入力先へ値（文字列）を送るコマンドか。"""
        return self.kind in (
            CommandKind.TEXT,
            CommandKind.NOW,
            CommandKind.CURRENT_SHEET,
            CommandKind.DATA,
            CommandKind.JOIN,
        )


@lru_cache(maxsize=4096)
def to_command(token: str) -> Command:
    """内部トークン → Command。判定の順番は実行エンジンの分岐と同じ。

    結果はトークンの文字列だけで決まり、Command は変更できない（frozen）ので、
    同じトークンの結果は覚えて使い回す（実行中は 1 行ごとに同じトークンを何度も解析するため）。
    """
    inner, _prefix_mode = split_send_mode(token)
    mode = value_send_mode(token)
    each = value_send_each(token)
    if is_join_token(inner):
        return Command(CommandKind.JOIN, token, send_mode=mode, send_each=each, text=join_template(token))
    if is_text_token(inner):
        return Command(CommandKind.TEXT, token, send_mode=mode, send_each=each, text=text_token_content(inner))
    if is_now_token(inner):
        return Command(CommandKind.NOW, token, send_mode=mode, send_each=each, text=inner)
    if is_current_sheet_token(inner):
        return Command(CommandKind.CURRENT_SHEET, token, send_mode=mode, send_each=each)
    if is_data_token(token):
        return Command(CommandKind.DATA, token, send_mode=mode)
    if is_action_token(token):
        name, args = action_parts(token)
        return Command(CommandKind.ACTION, token, action=name, args=tuple(args))
    if is_wait_image_token(token):
        image_id = image_token_parts(token)[0]
        return Command(
            CommandKind.WAIT_IMAGE,
            token,
            image_template_id=image_id,
            image_miss_mode=image_token_miss_mode(token),
        )
    if is_image_token(token):
        image_id = image_token_parts(token)[0]
        return Command(
            CommandKind.IMAGE,
            token,
            image_template_id=image_id,
            image_miss_mode=image_token_miss_mode(token),
        )
    if is_delay_token(token):
        return Command(CommandKind.DELAY, token, ms=delay_token_ms(token))
    if is_current_row_token(token):
        return Command(CommandKind.CURRENT_ROW, token)
    if is_skip_token(token):
        return Command(CommandKind.SKIP, token)
    if is_stop_token(token):
        return Command(CommandKind.STOP, token)
    if is_loop_start_token(token):
        return Command(
            CommandKind.LOOP_START,
            token,
            loop_rows=is_loop_rows_token(token),
            loop_count=0 if is_loop_rows_token(token) else loop_token_count(token),
            loop_empty_column=loop_rows_empty_column(token),
        )
    if is_loop_end_token(token):
        return Command(CommandKind.LOOP_END, token)
    if is_chord_token(token):
        chord = parse_chord_token(token)
        return Command(
            CommandKind.CHORD,
            token,
            key=token,
            chord_hold=chord.hold,
            chord_actions=chord.actions,
            clipboard_update=chord.updates_clipboard,
        )
    return Command(
        CommandKind.KEY,
        token,
        key=key_token_base(token),
        repeat=key_token_repeat(token),
    )


def to_commands(tokens: list[str]) -> list[Command]:
    return [to_command(token) for token in tokens]
