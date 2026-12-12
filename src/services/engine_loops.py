"""実行エンジンのループの扱い（[Loop] / [LoopRows] / [EndLoop]）。

1 つのフロー内（トークン位置）と、フローをまたぐループ（フロー位置）で同じ仕組みを使う。
InputEngine（src/services/input_engine.py）が継承する。Win32 には触れない。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from src.domain.loop_control import (
    LoopFrame,
    find_command_loop_end,
    marker_kind_commands,
)
from src.domain.models import ExecutionContext, InputStep
from src.domain.nav_parse.command import Command, CommandKind, to_command, to_commands
from src.services.flow_decision import FlowAction

# 送らずに試すとき、回数を書かない [Loop] を何周で打ち切るか。
DRY_RUN_UNLIMITED_LAPS = 3


@dataclass
class _RunPosition:
    """フローを順に実行するあいだの状態。"""

    pc: int
    skip_count: int = 0
    first_flow: bool = True
    loops: list[LoopFrame] = field(default_factory=list)
    # ジャンプしたことがあるか（ループに途中から入った [EndLoop] を通過させるため）。
    jumped: bool = False
    # Skip で捨てた EndLoop 位置。本体内着地後に枠なし EndLoop を踏んでも進める。
    abandoned_ends: set[int] = field(default_factory=set)


class LoopMachineMixin:
    """ループの枠を積む・1 周を終える・対応する [EndLoop] を探す。"""

    if TYPE_CHECKING:
        _dry_run: bool

        def _try_advance_row(self, context: ExecutionContext, empty_column: int = 0) -> bool: ...
        def _seek_row(self, context: ExecutionContext, start: int, empty_column: int) -> bool: ...
        def _abort_check(self) -> None: ...
        def _notice(self, message: str) -> None: ...
        def _check_data_column_control(
            self, step: InputStep, context: ExecutionContext, steps: list[InputStep], pc: int
        ) -> tuple[FlowAction, int | None, str | None]: ...
        def _handle_token_block_control(
            self,
            action: FlowAction,
            skip_index: int | None,
            message: str | None,
            *,
            frames: list[LoopFrame],
            context: ExecutionContext,
            steps: list[InputStep],
            pc: int,
        ) -> tuple[FlowAction, int | None, str | None, int | None]: ...

    def _start_loop(
        self,
        command: Command | str,
        body_start: int,
        end: int,
        frames: list[LoopFrame],
        context: ExecutionContext | None = None,
    ) -> int:
        """ループ開始の印。枠を積み、次に実行する位置を返す。

        1 つのフロー内（トークン位置）とフローをまたぐループ（フロー位置）で共通。
        回数 0 の [Loop:0] は枠を積まず、[EndLoop] の次へ進む。
        """
        if isinstance(command, str):
            command = to_command(command)
        if command.kind is not CommandKind.LOOP_START:
            raise ValueError("ループ開始コマンドではありません")
        if command.loop_rows:
            column = command.loop_empty_column
            if column and context is not None:
                # 列が空の行まで進める。1 行も無ければループを回さずに [EndLoop] の次へ。
                if not self._seek_row(context, context.current_row_index, column):
                    self._notice(f"列 {column} が空の行が無いため、[LoopRows] を飛ばしました")
                    return end + 1
            frames.append(LoopFrame("rows", body_start, end, empty_column=column))
            return body_start
        count = command.loop_count
        if count == 0:
            return end + 1
        frames.append(LoopFrame("count", body_start, end, count))
        return body_start

    def _finish_loop_lap(self, frames: list[LoopFrame], context: ExecutionContext) -> tuple[int, bool]:
        """いちばん内側の枠の [EndLoop]。（次に実行する位置, もう 1 周するか）を返す。

        行ループは次の行へ進めれば、回数ループは残り回数があれば（上限なしなら止めるまで）本体の先頭へ戻る。
        終わったら枠を降ろして [EndLoop] の次へ。
        """
        frame = frames[-1]
        again = (
            self._try_advance_row(context, frame.empty_column) if frame.is_rows else self._count_loop_again(frame)
        )
        if again:
            return frame.body_start, True
        frames.pop()
        return frame.end + 1, False

    def _rows_lap_control(
        self,
        frames: list[LoopFrame],
        *,
        context: ExecutionContext,
        steps: list[InputStep],
        pc: int,
    ) -> tuple[int | None, tuple[FlowAction, int | None, str | None] | None]:
        """1 つのフロー内の行ループの各周の始めに、データ列の条件分岐を評価する。

        （続ける位置, 呼び出し元へ返す結果）。どちらも None なら、そのまま続ける。
        「この行を飛ばす」などでループ内の別の位置から続けるときは続ける位置を、
        ループを抜けてフロー全体の動きになるときは結果を返す。
        """
        action, skip_index, message = self._check_data_column_control(steps[pc], context, steps, pc)
        if action == "continue":
            return None, None
        action, skip_index, message, resume = self._handle_token_block_control(
            action,
            skip_index,
            message,
            frames=frames,
            context=context,
            steps=steps,
            pc=pc,
        )
        if resume is not None:
            if message:
                self._notice(message)
            return resume, None
        return None, (action, skip_index, message)

    def _count_loop_again(self, frame: LoopFrame) -> bool:
        """回数ループの [EndLoop] で、もう 1 周するか。

        回数を書かない [Loop]（remaining が負）は止めるまで回る。周ごとに停止キーなどを確かめ、
        送らずに試すときは DRY_RUN_UNLIMITED_LAPS 周で打ち切る（試行は待たないので、すぐ終わらせる）。
        """
        frame.laps += 1
        if frame.remaining < 0:
            if self._dry_run and frame.laps >= DRY_RUN_UNLIMITED_LAPS:
                self._notice(
                    f"[Loop]（上限なし）は、送らずに試すときは {DRY_RUN_UNLIMITED_LAPS} 周で打ち切ります",
                )
                return False
            self._abort_check()
            return True
        frame.remaining -= 1
        return frame.remaining > 0

    def _find_loop_end(self, tokens: list[str], start: int) -> int | None:
        """対応する [EndLoop] の位置を返す。"""
        return find_command_loop_end(to_commands(tokens), start)

    @staticmethod
    def _innermost_rows_frame(frames: list[LoopFrame]) -> int | None:
        """行ループ枠のインデックス。無ければ None。"""
        for index in range(len(frames) - 1, -1, -1):
            if frames[index].is_rows:
                return index
        return None

    @staticmethod
    def _scenario_marker_kind(tokens: list[str]) -> str | None:
        """単独フローのループマーカー種別。rows / count / end / None。"""
        return marker_kind_commands(to_commands(tokens))

    def _find_scenario_loop_end(
        self,
        steps: list[InputStep],
        start_pc: int,
    ) -> int | None:
        """フローまたぎループの対応 EndLoop フロー位置。"""
        depth = 1
        for pc in range(start_pc + 1, len(steps)):
            commands = to_commands(steps[pc].tokens)
            for command in commands:
                if command.kind is CommandKind.LOOP_START:
                    depth += 1
                elif command.kind is CommandKind.LOOP_END:
                    depth -= 1
                    if depth == 0:
                        if self._scenario_marker_kind(steps[pc].tokens) == "end":
                            return pc
                        return None
        return None

    def _step_loop_marker(self, run: _RunPosition, steps: list[InputStep], exec_context: ExecutionContext) -> bool:
        """フローまたぎのループの印（開始・[EndLoop]）なら処理して True。"""
        step = steps[run.pc]
        marker = self._scenario_marker_kind(step.tokens)
        if marker in ("rows", "count"):
            end_pc = self._find_scenario_loop_end(steps, run.pc)
            if end_pc is None:
                raise ValueError(
                    "[Loop] / [LoopRows] に対応する [EndLoop] がありません",
                )
            run.abandoned_ends.discard(end_pc)
            run.pc = self._start_loop(to_command(step.tokens[0]), run.pc + 1, end_pc, run.loops, exec_context)
            return True
        if marker != "end":
            return False
        if not run.loops:
            # ジャンプでループの外から本体に入った／枠を捨てたあとの孤立 EndLoop。
            if run.jumped or run.pc in run.abandoned_ends:
                if run.jumped:
                    self._notice(
                        f"フロー{step.order}: 対応するループが動いていないため"
                        " [EndLoop] を通過しました"
                        "（ジャンプでループに途中から入った）",
                    )
                run.abandoned_ends.discard(run.pc)
                run.pc += 1
                return True
            raise ValueError(
                "[EndLoop] に対応する [Loop] / [LoopRows] がありません",
            )
        run.pc, _again = self._finish_loop_lap(run.loops, exec_context)
        return True
