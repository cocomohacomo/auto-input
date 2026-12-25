"""AutoInputApp の mixin が互いに使う属性・メソッドの型（型チェック専用）。

AutoInputApp は FlowGridViewMixin・FlowActionsMixin・AppDialogsMixin・AppMenuMixin を合わせて作る。
ここで「合わせた後に在るもの」を宣言し、各 mixin はこれを継承する。実行時は何も足さない
（TYPE_CHECKING の中だけ）。src/controller/host.py と同じ考え方。
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import tkinter as tk
    from collections.abc import Callable
    from tkinter import font as tkfont
    from tkinter import ttk

    from src.app_controller import AppController
    from src.gui.data_panel import DataPanel
    from src.gui.flow_control_panel import FlowControlPanel
    from src.gui.grid_editor import DataGridEditor
    from src.gui.image_template_manager import ImageTemplateManager
    from src.gui.nav_palette import FlowFrame
    from src.gui.settings_dialog import SettingsForm
    from src.gui.tree_column_fit import ColumnSpec


class AppHost:
    if TYPE_CHECKING:
        # AutoInputApp が作る部品
        _GRID_COL_RATIOS: tuple[ColumnSpec, ...]
        root: tk.Tk
        controller: AppController
        grid_editor: DataGridEditor
        toolbar: FlowFrame
        tree: ttk.Treeview
        data_panel: DataPanel
        flow_panel: FlowControlPanel
        topmost_var: tk.BooleanVar
        _grid_font: tkfont.Font
        _vscroll: ttk.Scrollbar
        _hscroll: ttk.Scrollbar
        _invalid_rows: dict[int, str]
        _resize_sync_after_id: str | None
        _grid_columns_applied: bool
        # 表に今出している行（値, タグ）。変わった行だけ書き換えるため。
        _grid_rows_shown: list[tuple[tuple, tuple[str, ...]]]
        _image_manager: ImageTemplateManager | None

        # AutoInputApp
        def _on_close(self) -> None: ...
        def _toggle_always_on_top(self) -> None: ...
        def _call_on_main(self, fn: object, *, key: object | None = None, important: bool = False) -> None: ...
        def _ui_alive(self) -> bool: ...

        # FlowActionsMixin
        def _add_flow(self) -> None: ...
        def _remove_flow(self) -> None: ...
        def _move_flow_up(self) -> None: ...
        def _move_flow_down(self) -> None: ...
        def _shortcut(self, action) -> str | None: ...  # noqa: ANN001 - 呼び出し元と同じ

        # FlowGridViewMixin
        def _jump_to_first_invalid(self, _event=None) -> None: ...  # noqa: ANN001
        def _apply_grid_column_widths(self, widths: dict[str, int]) -> None: ...

        # AppDialogsMixin
        def _import_scenario(
            self, parent: tk.Misc, on_loaded: Callable[[SettingsForm], None] | None = None
        ) -> None: ...
        def _export_scenario(self, parent: tk.Misc, scenario_name: str) -> None: ...
        def _open_scenario_path(
            self, path: str, parent: tk.Misc, on_loaded: Callable[[SettingsForm], None] | None = None
        ) -> None: ...
        def _open_settings(self) -> None: ...
        def _open_image_templates(self) -> None: ...

