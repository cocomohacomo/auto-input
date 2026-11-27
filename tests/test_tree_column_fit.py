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
