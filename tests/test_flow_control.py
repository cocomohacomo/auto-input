"""flow_control のテスト。"""

import unittest

from src.domain.flow_control import (
    DEFAULT_MAX_SKIP_COUNT,
    FlowControl,
    evaluate_flow_control,
    flow_control_from_dict,
    flow_control_to_dict,
    format_flow_control_summary,
    normalize_max_skip_count,
    operator_from_display,
)


class TestFlowControl(unittest.TestCase):
    """フロー制御評価。"""

    def test_equals_case_insensitive(self) -> None:
        control = FlowControl(
            enabled=True,
            operator="equals",
            value="Done",
            case_insensitive=True,
        )
        self.assertTrue(evaluate_flow_control(control, "done"))

    def test_contains(self) -> None:
        control = FlowControl(
            enabled=True,
            operator="contains",
            value="ERR",
        )
        self.assertTrue(evaluate_flow_control(control, "ERROR:123"))

    def test_empty_operator(self) -> None:
        control = FlowControl(enabled=True, operator="empty", value="")
        self.assertTrue(evaluate_flow_control(control, "   "))
        self.assertFalse(evaluate_flow_control(control, "x"))

    def test_disabled(self) -> None:
        control = FlowControl(enabled=False, operator="equals", value="x")
        self.assertFalse(evaluate_flow_control(control, "x"))

    def test_dict_roundtrip(self) -> None:
        original = FlowControl(
            enabled=True,
            operator="not_equals",
            value="skip",
            on_match="skip_to",
            target_flow=3,
        )
        restored = flow_control_from_dict(flow_control_to_dict(original))
        self.assertEqual(restored.on_match, "skip_to")
        self.assertEqual(restored.target_flow, 3)

    def test_operator_from_japanese_label(self) -> None:
        self.assertEqual(operator_from_display("含む"), "contains")
        self.assertEqual(operator_from_display("equals"), "equals")
        self.assertEqual(operator_from_display("nope"), "nope")

    def test_string_bool_parsing(self) -> None:
        disabled = flow_control_from_dict(
            {"enabled": "false", "case_insensitive": "0"},
        )
        self.assertFalse(disabled.enabled)
        self.assertFalse(disabled.case_insensitive)
        enabled = flow_control_from_dict(
            {"enabled": "yes", "case_insensitive": "off"},
        )
        self.assertTrue(enabled.enabled)
        self.assertFalse(enabled.case_insensitive)
        fallback = flow_control_from_dict(
            {"enabled": "maybe", "case_insensitive": "maybe"},
        )
        self.assertFalse(fallback.enabled)
        self.assertTrue(fallback.case_insensitive)

    def test_unknown_operator_does_not_match(self) -> None:
        control = FlowControl(enabled=True, operator="nope", value="a")
        self.assertFalse(evaluate_flow_control(control, "a"))

    def test_disallowed_numeric_operator_does_not_match(self) -> None:
        control = FlowControl(
            enabled=True,
            source="numeric",
            operator="contains",
            value="1",
        )
        self.assertFalse(evaluate_flow_control(control, "10"))

    def test_format_flow_control_summary_japanese(self) -> None:
        control = FlowControl(
            enabled=True,
            operator="contains",
            value="ERR",
            on_match="skip_to",
            target_flow=2,
        )
        text = format_flow_control_summary(control)
        self.assertIn("含む", text)
        self.assertIn("フロー2へスキップ", text)
        self.assertNotIn("contains", text)

    def test_numeric_gte(self) -> None:
        control = FlowControl(
            enabled=True,
            source="numeric",
            operator="gte",
            value="100",
        )
        self.assertTrue(evaluate_flow_control(control, "150"))
        self.assertFalse(evaluate_flow_control(control, "50"))

    def test_image_source_equals(self) -> None:
        control = FlowControl(
            enabled=True,
            source="image",
            operator="equals",
            value="btn_ok",
        )
        self.assertTrue(
            evaluate_flow_control(control, "", image_template_id="btn_ok"),
        )
        self.assertFalse(
            evaluate_flow_control(control, "", image_template_id="other"),
        )

    def test_dict_includes_source(self) -> None:
        original = FlowControl(enabled=True, source="numeric", operator="gt", value="0")
        data = flow_control_to_dict(original)
        self.assertEqual(data["source"], "numeric")
        restored = flow_control_from_dict(data)
        self.assertEqual(restored.source, "numeric")


class TestMaxSkipCount(unittest.TestCase):
    """スキップ上限の正規化。"""

    def test_none_is_unlimited(self) -> None:
        self.assertIsNone(normalize_max_skip_count(None))

    def test_positive_int(self) -> None:
        self.assertEqual(normalize_max_skip_count(3), 3)
        self.assertEqual(normalize_max_skip_count("12"), 12)
        self.assertEqual(normalize_max_skip_count(1.0), 1)

    def test_invalid_falls_back_to_default(self) -> None:
        self.assertEqual(normalize_max_skip_count(0), DEFAULT_MAX_SKIP_COUNT)
        self.assertEqual(normalize_max_skip_count(-1), DEFAULT_MAX_SKIP_COUNT)
        self.assertEqual(normalize_max_skip_count("x"), DEFAULT_MAX_SKIP_COUNT)
        self.assertEqual(normalize_max_skip_count(True), DEFAULT_MAX_SKIP_COUNT)
        self.assertEqual(normalize_max_skip_count(1.5), DEFAULT_MAX_SKIP_COUNT)


if __name__ == "__main__":
    unittest.main()
