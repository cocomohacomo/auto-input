"""AppController の一部: フロー（コマンド・ラベル・フロー制御）と画像テンプレートの編集、一覧表示用の行。

AppController（src/app_controller.py）が継承する。状態は AppController.__init__ が用意する
（self.state・self._engine など）。docs/CODE_REVIEW.md R-31。
"""

from __future__ import annotations

from src.controller.app_state import MIN_FLOWS
from src.controller import nav_lists
from src.domain.image_template import ImageTemplate, MAX_IMAGE_TEMPLATES, validate_template_id
from src.domain.flow_control import FlowControl, format_flow_control_summary
from src.domain.nav_parse import normalize_nav_line, validate_nav_line
from src.domain.scope import header_name_to_data_id, is_blank_command
from src.messages import NAV_PARSE_WARNING


class FlowEditingMixin:
    """フロー（コマンド・ラベル・フロー制御）と画像テンプレートの編集、一覧表示用の行。"""

    def _image_template_label(self, template_id: str) -> str | None:
        """画像テンプレート ID に対応するラベルを返す。"""
        for template in self.state.image_templates:
            if template.template_id == template_id:
                label = template.label.strip()
                return label or None
        return None

    def insert_flow_after(self, row_index: int) -> int | None:
        """指定行の直下にフローを挿入する。"""
        return self._insert_flow_at(row_index + 1)

    def insert_flow_before(self, row_index: int) -> int | None:
        """指定行の直前にフローを挿入する。"""
        return self._insert_flow_at(row_index)

    def insert_flow_command(
        self,
        row_index: int,
        command: str,
        *,
        before: bool = False,
    ) -> int | None:
        """指定行の前または後にコマンド付きフローを挿入する。"""
        insert_at = row_index if before else row_index + 1
        return self._insert_flow_at(insert_at, command=command)

    def append_flow_command(self, row_index: int, token: str) -> int | None:
        """現在フロー行にトークンを追加する。

        行が空ならそのまま置き、既存コマンドがあればカンマでつなぐ。
        """
        if self.state.is_inputting:
            return None
        addition = token.strip()
        if not addition:
            return None
        count = len(self.state.commands)
        if count < 1:
            return None
        index = max(0, min(int(row_index), count - 1))
        current = self.state.commands[index].strip()
        combined = addition if not current else f"{current},{addition}"
        self.set_command(index, combined)
        return index

    def _insert_flow_at(
        self,
        insert_at: int,
        *,
        command: str = "",
        label: str = "",
    ) -> int | None:
        """指定位置にフローを挿入する。"""
        if self.state.is_inputting:
            return None
        count = len(self.state.commands)
        insert_at = max(0, min(insert_at, count))
        nav_lists.ensure_length(
            self.state.flow_sent_data,
            count,
            "",
        )
        nav_lists.insert_at(
            self.state.commands,
            insert_at,
            flow_labels=self.state.flow_labels,
            flow_controls=self.state.flow_controls,
            flow_sent_data=self.state.flow_sent_data,
        )
        self.state.migration_fields.insert(insert_at, "")
        text = command.strip()
        if text:
            self.state.commands[insert_at] = self._normalized_or_raw(text)
        label_text = label.strip()
        if label_text:
            nav_lists.set_at(
                self.state.flow_labels,
                insert_at,
                label_text,
                fill="",
            )
        self._recalc_scope()
        self._autosave()
        self.notify_change()
        return insert_at

    def remove_flow_at(self, row_index: int) -> int | None:
        """指定行のフローを削除する。"""
        if self.state.is_inputting:
            return None
        if row_index < 0 or row_index >= len(self.state.commands):
            return None
        if len(self.state.commands) <= MIN_FLOWS:
            return None
        nav_lists.ensure_length(
            self.state.flow_sent_data,
            len(self.state.commands),
            "",
        )
        nav_lists.remove_at(
            self.state.commands,
            row_index,
            flow_labels=self.state.flow_labels,
            flow_controls=self.state.flow_controls,
            flow_sent_data=self.state.flow_sent_data,
        )
        if row_index < len(self.state.migration_fields):
            del self.state.migration_fields[row_index]
        self._recalc_scope()
        self._autosave()
        self.notify_change()
        return min(row_index, len(self.state.commands) - 1)

    def move_flow_up(self, row_index: int) -> bool:
        """フローを上へ入れ替える。"""
        if self.state.is_inputting:
            return False
        if row_index <= 0 or row_index >= len(self.state.commands):
            return False
        nav_lists.ensure_length(
            self.state.flow_labels,
            len(self.state.commands),
            "",
        )
        nav_lists.ensure_length(
            self.state.migration_fields,
            len(self.state.commands),
            "",
        )
        nav_lists.ensure_flow_controls(
            self.state.flow_controls,
            len(self.state.commands),
        )
        nav_lists.ensure_length(
            self.state.flow_sent_data,
            len(self.state.commands),
            "",
        )
        nav_lists.swap_at(
            self.state.commands,
            row_index - 1,
            row_index,
            flow_labels=self.state.flow_labels,
            flow_controls=self.state.flow_controls,
            flow_sent_data=self.state.flow_sent_data,
        )
        if row_index < len(self.state.migration_fields):
            fields = self.state.migration_fields
            fields[row_index - 1], fields[row_index] = (
                fields[row_index],
                fields[row_index - 1],
            )
        self._recalc_scope()
        self._autosave()
        self.notify_change()
        return True

    def move_flow_down(self, row_index: int) -> bool:
        """フローを下へ入れ替える。"""
        if self.state.is_inputting:
            return False
        if row_index < 0 or row_index >= len(self.state.commands) - 1:
            return False
        nav_lists.ensure_length(
            self.state.flow_labels,
            len(self.state.commands),
            "",
        )
        nav_lists.ensure_length(
            self.state.migration_fields,
            len(self.state.commands),
            "",
        )
        nav_lists.ensure_flow_controls(
            self.state.flow_controls,
            len(self.state.commands),
        )
        nav_lists.ensure_length(
            self.state.flow_sent_data,
            len(self.state.commands),
            "",
        )
        nav_lists.swap_at(
            self.state.commands,
            row_index,
            row_index + 1,
            flow_labels=self.state.flow_labels,
            flow_controls=self.state.flow_controls,
            flow_sent_data=self.state.flow_sent_data,
        )
        if row_index + 1 < len(self.state.migration_fields):
            fields = self.state.migration_fields
            fields[row_index], fields[row_index + 1] = (
                fields[row_index + 1],
                fields[row_index],
            )
        self._recalc_scope()
        self._autosave()
        self.notify_change()
        return True

    def _apply_field_migration(self) -> None:
        if self.state.excel is None:
            return
        headers = self.state.excel.headers
        changed = False
        for idx, field_name in enumerate(self.state.migration_fields):
            if not field_name or idx >= len(self.state.commands):
                continue
            command = self.state.commands[idx]
            if "[data:" in command.casefold():
                continue
            data_id = header_name_to_data_id(headers, field_name)
            if data_id is None:
                continue
            suffix = f"[Table:{data_id}]"
            self.state.commands[idx] = (
                f"{command},{suffix}" if command.strip() else suffix
            )
            self.state.migration_fields[idx] = ""
            changed = True
        if changed:
            self._recalc_scope()

    def set_command(self, row_index: int, value: str) -> None:
        """コマンド定義を更新する。"""
        if self.state.is_inputting:
            return
        text = value.strip()
        nav_lists.set_at(
            self.state.commands,
            row_index,
            self._normalized_or_raw(text) if text else "",
            fill="",
        )
        # マーカー行へ変えたら条件分岐をその場で無効化する（C1 と揃える）
        from src.domain.loop_control import is_loop_marker_command

        command = (
            self.state.commands[row_index]
            if 0 <= row_index < len(self.state.commands)
            else ""
        )
        if is_loop_marker_command(command):
            nav_lists.ensure_flow_controls(
                self.state.flow_controls,
                row_index + 1,
            )
            self.state.flow_controls[row_index].enabled = False
        self._recalc_scope()
        self._autosave()
        self.notify_change()

    @staticmethod
    def _normalized_or_raw(text: str) -> str:
        """正規化した行。解釈できない行は消さずに原文のまま残す。

        空にすると、そこが実行対象の終わりになり後続フローが黙って実行されなくなる。
        原文を残し、実行前チェック（input_block_reason）で止める。
        """
        return normalize_nav_line(text) or text

    def set_label(self, row_index: int, value: str) -> None:
        """ラベル列を更新する。"""
        if self.state.is_inputting:
            return
        nav_lists.set_at(
            self.state.flow_labels,
            row_index,
            value.strip(),
            fill="",
        )
        self._autosave()
        self.notify_change()

    def set_flow_control(self, row_index: int, control: FlowControl) -> None:
        """フロー制御設定を更新する。"""
        if self.state.is_inputting:
            return
        nav_lists.ensure_flow_controls(
            self.state.flow_controls,
            row_index + 1,
        )
        self.state.flow_controls[row_index] = control.normalized()
        self._autosave()
        self.notify_change()

    def get_flow_control(self, row_index: int) -> FlowControl:
        """フロー制御設定を取得する。"""
        if row_index < 0 or row_index >= len(self.state.flow_controls):
            return FlowControl()
        return self.state.flow_controls[row_index].normalized()

    def image_template_map(self) -> dict[str, ImageTemplate]:
        """画像テンプレート ID → オブジェクト。"""
        return {item.template_id: item for item in self.state.image_templates}

    def set_image_templates(self, templates: list[ImageTemplate]) -> None:
        """画像テンプレート一覧を置き換える。"""
        if self.state.is_inputting:
            return
        self.state.image_templates = templates[:MAX_IMAGE_TEMPLATES]
        self._autosave()
        self.notify_change()

    def add_image_template(self, item: ImageTemplate) -> str | None:
        """画像テンプレートを追加する。エラー時はメッセージ。"""
        if self.state.is_inputting:
            return "実行中は画像テンプレートを変更できません。"
        if len(self.state.image_templates) >= MAX_IMAGE_TEMPLATES:
            return f"画像テンプレートは最大{MAX_IMAGE_TEMPLATES}件です。"
        ok, message = validate_template_id(item.template_id)
        if not ok:
            return message
        for existing in self.state.image_templates:
            if existing.template_id == item.template_id:
                return "同じ ID の画像が既に登録されています。"
        self.state.image_templates.append(item)
        self._autosave()
        self.notify_change()
        return None

    def remove_image_template(self, template_id: str) -> None:
        """画像テンプレートを削除する。"""
        if self.state.is_inputting:
            return
        self.state.image_templates = [
            item
            for item in self.state.image_templates
            if item.template_id != template_id
        ]
        self._autosave()
        self.notify_change()

    def set_image_default_confidence(self, value: float) -> None:
        """画像マッチの規定一致度（共通）を設定する。"""
        if self.state.is_inputting:
            return
        try:
            num = float(value)
        except (TypeError, ValueError):
            return
        normalized = max(0.1, min(1.0, num))
        self.state.image_default_confidence = normalized
        for template in self.state.image_templates:
            template.default_confidence = normalized
        self._autosave()
        self.notify_change()

    def _format_flow_control(self, control: FlowControl | None) -> str:
        return format_flow_control_summary(control)

    def invalid_flow_errors(self) -> dict[int, str]:
        """書き方に誤りがあるフロー（0 始まりの行番号 → エラーの説明）。"""
        errors: dict[int, str] = {}
        for index, line in enumerate(self.state.commands):
            if is_blank_command(line):
                continue
            result = validate_nav_line(line)
            if not result.ok:
                errors[index] = result.error_message or NAV_PARSE_WARNING
        return errors

    def _planned_values(self, line: str, context) -> str:
        """実行前の評価値の見込み（カレント行で [Table:…] / [Data:…] が送る値）。"""
        from src.domain.nav_parse import is_data_token, parse_nav_line
        from src.services.data_values import resolve_data_token_value

        try:
            tokens = parse_nav_line(line)
        except ValueError:
            return ""
        values: list[str] = []
        for token in tokens:
            if not is_data_token(token):
                continue
            try:
                value = resolve_data_token_value(token, context)
            except ValueError:
                continue
            if value:
                values.append(str(value))
        return f"予定: {' / '.join(values)}" if values else ""

    def grid_rows(self) -> list[tuple[int, str, str, str, str]]:
        """グリッド表示用（フロー / ラベル / コマンド / 評価値 / フロー制御）。"""
        result: list[tuple[int, str, str, str, str]] = []
        flow_count = max(MIN_FLOWS, len(self.state.commands))
        excel = self.state.excel
        preview_context = (
            self._build_execution_context()
            if excel is not None and excel.rows and not self.state.is_inputting
            else None
        )
        for idx in range(flow_count):
            label = (
                self.state.flow_labels[idx]
                if idx < len(self.state.flow_labels)
                else ""
            )
            command = (
                self.state.commands[idx]
                if idx < len(self.state.commands)
                else ""
            )
            sent = (
                self.state.flow_sent_data[idx]
                if idx < len(self.state.flow_sent_data)
                else ""
            )
            if not sent and preview_context is not None and command.strip():
                sent = self._planned_values(command, preview_context)
            control = (
                self.state.flow_controls[idx]
                if idx < len(self.state.flow_controls)
                else FlowControl()
            )
            result.append(
                (
                    idx + 1,
                    label,
                    command,
                    sent,
                    self._format_flow_control(control),
                )
            )
        return result
