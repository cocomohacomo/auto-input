"""フロー制御・[Skip] の行き先を決める（純粋な関数。R-33）。

実行エンジンは、ここで決めた結果（続ける・終える・指定フローへ飛ぶ）に従うだけにする。
クリップボードの読み取りや通知はエンジン側で行う。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from src.domain.flow_control import (
    ON_MATCH_NEXT_ROW,
    ON_MATCH_SKIP_TO,
    FlowControl,
    evaluate_flow_control,
)
from src.domain.models import InputStep
from src.messages import ended_by_flow_control_message, skip_notice_message

# continue: 次へ / end: シナリオの指示で終了 / skip: 指定フローへジャンプ
# next_row: この行を飛ばす（この行の実行を完了として終え、次の行へ）
# row_edge: 行操作がデータの端を越えた（LoopRows 内ならループ脱出、外なら終了）
# rest: このフローの残りを飛ばす（[Image:…,rest] が見つからなかった。_execute_token_block だけが扱う）
FlowAction = Literal["continue", "end", "skip", "next_row", "row_edge", "rest"]


@dataclass(frozen=True)
class FlowDecision:
    """フローをどう進めるか。notice は利用者へ知らせる注意（無効なスキップなど）。"""

    action: FlowAction = "continue"
    skip_index: int | None = None
    message: str | None = None
    notice: str | None = None

    def as_tuple(self) -> tuple[FlowAction, int | None, str | None]:
        return self.action, self.skip_index, self.message


CONTINUE = FlowDecision()


def find_step_index(steps: list[InputStep], target_flow: int) -> int | None:
    """フロー番号に対応する実行順の位置。無ければ None。"""
    for index, step in enumerate(steps):
        if step.order == target_flow:
            return index
    return None


def invalid_skip_notice(target_flow: int, current_flow: int) -> str:
    if target_flow == current_flow:
        return f"無効なスキップ: フロー{target_flow}（自フローへのスキップ）"
    return f"無効なスキップ: フロー{target_flow}（存在しません）"


def decide_skip(steps: list[InputStep], pc: int, target_flow: int) -> FlowDecision:
    """[Skip:N] / フロー制御の「指定フローへ」の行き先。自分自身・存在しない先は続行＋注意。"""
    target_index = find_step_index(steps, target_flow)
    if target_index is None or target_index == pc:
        return FlowDecision(notice=invalid_skip_notice(target_flow, steps[pc].order))
    return FlowDecision(
        action="skip",
        skip_index=target_index,
        message=skip_notice_message(steps[pc].order, steps[target_index].order),
    )


def decide_flow_control(
    control: FlowControl | None,
    *,
    actual: str = "",
    image_template_id: str | None = None,
    steps: list[InputStep],
    pc: int,
) -> FlowDecision:
    """フロー制御の条件を評価し、一致したときの動作を返す。"""
    if not evaluate_flow_control(control, actual, image_template_id=image_template_id):
        return CONTINUE
    assert control is not None
    item = control.normalized()
    if item.on_match == ON_MATCH_NEXT_ROW:
        return FlowDecision(action="next_row", message=f"フロー{steps[pc].order} の条件によりこの行を飛ばしました")
    if item.on_match != ON_MATCH_SKIP_TO:
        return FlowDecision(action="end", message=ended_by_flow_control_message(steps[pc].order))
    return decide_skip(steps, pc, item.target_flow)
