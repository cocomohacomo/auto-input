"""nav_suggestions のテスト。"""

import unittest

from src.domain.nav_catalog import NAV_COMMAND_CATALOG, build_catalog
from src.domain.nav_suggestions import (
    apply_suggestion,
    context_tip_for,
    filter_suggestions,
)


def _catalog_tokens() -> set[str]:
    return {item.token for item in NAV_COMMAND_CATALOG}


class TestNavSuggestions(unittest.TestCase):
    """候補フィルタと挿入。"""

    def test_filter_empty_shows_all(self) -> None:
        self.assertGreaterEqual(len(filter_suggestions("")), len(NAV_COMMAND_CATALOG))

    def test_filter_by_token(self) -> None:
        items = filter_suggestions("[Ta")
        tokens = {item.token for item in items}
        self.assertIn("[Tab]", tokens)
        self.assertFalse(any(token.startswith("[Table") for token in tokens))
        self.assertTrue(all("Tab" in item.token for item in items))

    def test_filter_after_bracket_typing(self) -> None:
        items = filter_suggestions("[Sp")
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].token, "[Space]")

    def test_apply_to_empty(self) -> None:
        self.assertEqual(apply_suggestion("", "[Tab]"), "[Tab]")

    def test_apply_replaces_complete_fragment(self) -> None:
        """候補確定は常にカーソル位置の断片を置き換える（連結しない）。"""
        self.assertEqual(apply_suggestion("[Tab]", "[Space]"), "[Space]")
        self.assertEqual(apply_suggestion("^c", "[Ctrl+C]"), "[Ctrl+C]")
        self.assertEqual(apply_suggestion("t", "[Tab]"), "[Tab]")

    def test_filter_caret_fragment(self) -> None:
        items = filter_suggestions("tts^c")
        self.assertTrue(
            any("^c" in item.caret or "Ctrl+C" in item.token for item in items)
        )

    def test_apply_replace_partial(self) -> None:
        self.assertEqual(apply_suggestion("[Ta", "[Tab]"), "[Tab]")

    def test_catalog_includes_win_and_control_commands(self) -> None:
        tokens = _catalog_tokens()
        self.assertIn("[Win]", tokens)
        self.assertIn("[Tab*3]", tokens)
        self.assertIn("[Win+Down]", tokens)
        self.assertIn("[Shift+Win+S]", tokens)
        self.assertIn("[Ctrl+Tab]", tokens)
        self.assertIn("[Alt+F4]", tokens)
        self.assertIn("[F1]", tokens)
        self.assertIn("[Stop]", tokens)
        data_tokens = {item.token for item in build_catalog(data_column_count=1)}
        self.assertIn("[Table:1]", data_tokens)
        self.assertIn("[Table:1,type]", data_tokens)
        self.assertIn("[Table:1,key]", data_tokens)
        self.assertIn("[Data:sheet1,A1]", data_tokens)
        self.assertIn("[Now]", data_tokens)
        self.assertIn("[Now:00]", data_tokens)
        self.assertIn("[Data:[Now:00],A1]", data_tokens)
        self.assertIn("[CurrentSheet]", data_tokens)
        self.assertIn("[Data:[CurrentSheet],A1]", data_tokens)
        self.assertIn("[Table:1,date]", data_tokens)

    def test_filter_win_commands_under_modifier_category(self) -> None:
        items = filter_suggestions("[Win+")
        tokens = {item.token for item in items}
        self.assertIn("[Win+Left]", tokens)
        self.assertTrue(all(item.category == "修飾キー" for item in items if "Win" in item.token))

    def test_context_tip_for_waitimage(self) -> None:
        self.assertIn("WaitImage", context_tip_for("[WaitImage:1"))

    def test_context_tip_for_now_and_current_sheet(self) -> None:
        now_tip = context_tip_for("[Now]")
        self.assertIn("[Now]", now_tip)
        self.assertIn("yyyy/MM/dd HH:mm", now_tip)
        sheet_tip = context_tip_for("[CurrentSheet]")
        self.assertIn("貼り付け", sheet_tip)

    def test_tab_filter_excludes_table(self) -> None:
        items = filter_suggestions("[Tab")
        tokens = {item.token for item in items}
        self.assertIn("[Tab]", tokens)
        self.assertFalse(any(token.startswith("[Table") for token in tokens))

    def test_t_and_ta_filter_exclude_table(self) -> None:
        for fragment in ("[T", "[Ta", "[Tab"):
            tokens = {item.token for item in filter_suggestions(fragment)}
            self.assertFalse(
                any(token.startswith("[Table") for token in tokens),
                fragment,
            )

    def test_table_filter_includes_table(self) -> None:
        items = filter_suggestions("[Table")
        tokens = {item.token for item in items}
        self.assertTrue(any(token.startswith("[Table") for token in tokens))
        self.assertNotIn("[Tab]", tokens)


if __name__ == "__main__":
    unittest.main()


class TestCursorAwareEditing(unittest.TestCase):
    """カーソル位置のコマンドを扱う。"""

    def test_fragment_ignores_commas_inside_brackets(self) -> None:
        from src.domain.nav_suggestions import fragment_span

        text = "[Tab],[Table:1,氏名],[Data:[Now:00],A1]"
        start, end = fragment_span(text, text.index("氏名"))
        self.assertEqual(text[start:end], "[Table:1,氏名]")
        start, end = fragment_span(text, len(text) - 2)
        self.assertEqual(text[start:end], "[Data:[Now:00],A1]")
        self.assertEqual(fragment_span(text, 0), (0, 5))

    def test_fragment_ignores_commas_in_quotes(self) -> None:
        from src.domain.nav_suggestions import fragment_span

        text = '["a,b"],[Tab]'
        self.assertEqual(text[slice(*fragment_span(text, 3))], '["a,b"]')

    def test_replace_partial_in_the_middle(self) -> None:
        from src.domain.nav_suggestions import replace_fragment

        text = "[Tab],[En,[Space]"
        new, cursor = replace_fragment(text, text.index("[En") + 3, "[Enter]")
        self.assertEqual(new, "[Tab],[Enter],[Space]")
        self.assertEqual(new[:cursor], "[Tab],[Enter]")

    def test_replace_on_complete_command_replaces_fragment(self) -> None:
        from src.domain.nav_suggestions import replace_fragment

        new, cursor = replace_fragment("[Tab],[Space]", 3, "[Enter]")
        self.assertEqual(new, "[Enter],[Space]")
        self.assertEqual(cursor, len("[Enter]"))

    def test_insert_token_at_cursor(self) -> None:
        from src.domain.nav_suggestions import insert_token

        self.assertEqual(insert_token("", 0, "[Tab]"), ("[Tab]", 5))
        self.assertEqual(insert_token("[Tab],[Space]", 2, "[Enter]")[0], "[Tab],[Enter],[Space]")
        self.assertEqual(insert_token("[Tab],", 6, "[Enter]")[0], "[Tab],[Enter]")

    def test_filter_uses_cursor_fragment(self) -> None:
        text = "[Sp,[Tab]"
        tokens = {item.token for item in filter_suggestions(text, 3)}
        self.assertEqual(tokens, {"[Space]"})

    def test_search_requires_all_words(self) -> None:
        from src.domain.nav_suggestions import palette_suggestions, search_suggestions

        items = search_suggestions(palette_suggestions(), "win left")
        self.assertIn("[Win+Left]", {item.token for item in items})
        self.assertTrue(all("left" in (item.token + item.tip + item.keywords).casefold() for item in items))
