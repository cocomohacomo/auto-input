"""tree_column_fit のテスト。"""

import tkinter as tk
import unittest

from src.gui.tree_column_fit import (
    compute_column_widths,
    fit_treeview_columns,
    needs_horizontal_scroll,
    scale_xview_scroll_args,
)


class TestComputeColumnWidths(unittest.TestCase):
    """列幅比率配分。"""

    def setUp(self) -> None:
        self.specs = (
            ("a", 0.12, tk.W),
            ("b", 0.38, tk.W),
            ("c", 0.50, tk.W),
        )

    def test_distributes_visible_width_by_ratio(self) -> None:
        widths = compute_column_widths(self.specs, 500)
        assert widths is not None
        self.assertEqual(sum(widths), 500)
        self.assertEqual(widths, [60, 190, 250])

    def test_resizes_when_visible_width_changes(self) -> None:
        small = compute_column_widths(self.specs, 300)
        large = compute_column_widths(self.specs, 600)
        assert small is not None
        assert large is not None
        self.assertEqual(sum(large), 600)
        self.assertGreater(large[2], small[2])

    def test_flow_grid_ratios_fill_width(self) -> None:
        specs = (
            ("order", 0.08, tk.CENTER),
            ("label", 0.14, tk.W),
            ("command", 0.34, tk.W),
            ("sent", 0.18, tk.W),
            ("flow", 0.26, tk.W),
        )
        widths = compute_column_widths(specs, 640)
        assert widths is not None
        self.assertEqual(sum(widths), 640)


class TestNeedsHorizontalScroll(unittest.TestCase):
    """横スクロール判定。"""

    def test_needed_when_total_exceeds_visible(self) -> None:
        self.assertTrue(needs_horizontal_scroll(500, 400))
        self.assertFalse(needs_horizontal_scroll(400, 400))
        self.assertFalse(needs_horizontal_scroll(300, 400))


class TestScaleXviewScrollArgs(unittest.TestCase):
    """横スクロール units のピクセル変換。"""

    def test_scales_unit_steps(self) -> None:
        self.assertEqual(
            scale_xview_scroll_args(("scroll", "1", "units")),
            ("scroll", "80", "units"),
        )
        self.assertEqual(
            scale_xview_scroll_args(("scroll", "-1", "units")),
            ("scroll", "-80", "units"),
        )

    def test_keeps_moveto_and_pages(self) -> None:
        self.assertEqual(
            scale_xview_scroll_args(("moveto", "0.4")),
            ("moveto", "0.4"),
        )
        self.assertEqual(
            scale_xview_scroll_args(("scroll", "1", "pages")),
            ("scroll", "1", "pages"),
        )

    def test_custom_unit_pixels(self) -> None:
        self.assertEqual(
            scale_xview_scroll_args(
                ("scroll", "2", "units"),
                unit_pixels=40,
            ),
            ("scroll", "80", "units"),
        )


class _FakeTree:
    """列幅書き込み回数を数える Treeview 代替。"""

    def __init__(self, widths: dict[str, int]) -> None:
        self.widths = dict(widths)
        self.set_count = 0
        self.xview_calls = 0

    def column(self, name: str, option: str | None = None, **kwargs) -> int:
        if option == "width":
            return self.widths[name]
        if "width" in kwargs:
            self.set_count += 1
            self.widths[name] = int(kwargs["width"])
        return self.widths.get(name, 0)

    def xview_moveto(self, _pos: float) -> None:
        self.xview_calls += 1


class TestFitTreeviewColumns(unittest.TestCase):
    """列幅適用の再描画抑制。"""

    def test_skips_unchanged_widths(self) -> None:
        tree = _FakeTree({"a": 60, "b": 190, "c": 250})
        specs = (
            ("a", 0.12, tk.W),
            ("b", 0.38, tk.W),
            ("c", 0.50, tk.W),
        )
        fit_treeview_columns(tree, specs, 500)
        self.assertEqual(tree.set_count, 0)
        self.assertEqual(tree.xview_calls, 0)

    def test_writes_only_when_width_changes(self) -> None:
        tree = _FakeTree({"a": 24, "b": 24, "c": 24})
        specs = (
            ("a", 0.12, tk.W),
            ("b", 0.38, tk.W),
            ("c", 0.50, tk.W),
        )
        fit_treeview_columns(tree, specs, 500)
        self.assertEqual(tree.set_count, 3)
        self.assertEqual(tree.xview_calls, 1)
        self.assertEqual(tree.widths, {"a": 60, "b": 190, "c": 250})


class TestInitialWindowWidth(unittest.TestCase):
    """起動時ウィンドウ幅。"""

    def test_initial_width_is_one_and_half_of_half_screen(self) -> None:
        from src.gui.app import AutoInputApp

        self.assertEqual(AutoInputApp._INITIAL_WIDTH_RATIO, 0.75)


if __name__ == "__main__":
    unittest.main()


class TestLayoutWidths(unittest.TestCase):
    """コマンド列が残りの幅を埋め、ほかの列は利用者の幅を保つ。"""

    def setUp(self) -> None:
        from src.gui.tree_column_fit import layout_widths

        self.layout = layout_widths
        self.preferred = {"order": 60, "label": 100, "command": 300, "sent": 100, "flow": 120}

    def test_fill_column_takes_remaining_width(self) -> None:
        widths = self.layout(self.preferred, "command", 1000)
        self.assertEqual(widths["command"], 1000 - 380)
        self.assertEqual(widths["label"], 100)
        self.assertEqual(list(widths), list(self.preferred))

    def test_narrow_window_shrinks_others_but_keeps_fill_minimum(self) -> None:
        widths = self.layout(self.preferred, "command", 500, min_fill=160)
        self.assertEqual(sum(widths.values()), 500)
        self.assertGreaterEqual(widths["command"], 160)
        self.assertTrue(all(widths[name] >= 48 for name in widths))
        self.assertLess(widths["flow"], 120)

    def test_too_narrow_falls_back_to_floors(self) -> None:
        widths = self.layout(self.preferred, "command", 200, min_fill=160)
        self.assertEqual(widths["command"], 160)
        self.assertTrue(all(widths[name] == 48 for name in widths if name != "command"))
