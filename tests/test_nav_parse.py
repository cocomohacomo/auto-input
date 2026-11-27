"""nav_parse のテスト。"""

import unittest

from src.domain.nav_parse import (
    delay_token_ms,
    format_nav_line,
    has_nav_tokens,
    hotkey_token_repeat,
    hotkey_token_spec,
    is_clipboard_update_hotkey,
    is_delay_token,
    is_hotkey_token,
    key_token_base,
    key_token_repeat,
    normalize_nav_line,
    parse_nav_line,
)


class TestNavParse(unittest.TestCase):
    """遷移コマンドパース。"""

    def test_comma_separated(self) -> None:
        self.assertEqual(
            parse_nav_line("[Tab],[Tab],[Space]"),
            ["tab", "tab", "space"],
        )

    def test_empty_line(self) -> None:
        self.assertEqual(parse_nav_line(""), [])
        self.assertEqual(parse_nav_line("   "), [])

    def test_abbrev_without_delimiter(self) -> None:
        self.assertEqual(parse_nav_line("ttS"), ["tab", "tab", "space"])
        self.assertEqual(parse_nav_line("TtE"), ["tab", "tab", "enter"])

    def test_normalize_abbrev(self) -> None:
        self.assertEqual(
            normalize_nav_line("ttS"),
            "[Tab],[Tab],[Space]",
        )

    def test_invalid_text_has_no_tokens(self) -> None:
        self.assertFalse(has_nav_tokens("invalid"))
        self.assertFalse(has_nav_tokens("[Unknown]"))

    def test_mixed_bracket_and_abbrev(self) -> None:
        self.assertEqual(parse_nav_line("[Tab]t"), ["tab", "tab"])
        self.assertEqual(
            normalize_nav_line("[Tab]t"),
            "[Tab],[Tab]",
        )

    def test_caret_after_bracket(self) -> None:
        self.assertEqual(
            parse_nav_line("[Tab]^c"),
            ["tab", "hotkey:ctrl+c"],
        )
        self.assertEqual(
            normalize_nav_line("[Tab]^c"),
            "[Tab],[Ctrl+C]",
        )
        self.assertEqual(
            normalize_nav_line("[Tab],[Space]^v"),
            "[Tab],[Space],[Ctrl+V]",
        )
        self.assertEqual(
            normalize_nav_line("[Tab]^c[Space]"),
            "[Tab],[Ctrl+C],[Space]",
        )
        self.assertEqual(
            normalize_nav_line("[^C][Tab]"),
            "[Ctrl+C],[Tab]",
        )

    def test_invalid_caret_after_bracket(self) -> None:
        from src.domain.nav_parse import validate_nav_line

        self.assertFalse(has_nav_tokens("[Tab]invalid"))
        result = validate_nav_line("[Tab]invalid")
        self.assertFalse(result.ok)

    def test_delay_token_bracket_only(self) -> None:
        self.assertEqual(
            parse_nav_line("[Tab],[200],[Space]"),
            ["tab", "delay:200", "space"],
        )
        self.assertEqual(normalize_nav_line("[500]"), "[500]")
        self.assertTrue(has_nav_tokens("[300]"))
        self.assertTrue(is_delay_token("delay:200"))
        self.assertEqual(delay_token_ms("delay:200"), 200)

    def test_legacy_ms_suffix_normalized(self) -> None:
        self.assertEqual(
            normalize_nav_line("[Tab],[500(ms)]"),
            "[Tab],[500]",
        )

    def test_format_nav_line(self) -> None:
        self.assertEqual(
            format_nav_line(["tab", "space"]),
            "[Tab],[Space]",
        )

    def test_caret_bracket_hotkey(self) -> None:
        tokens = parse_nav_line("[^C],[!Tab],[^+Tab]")
        self.assertEqual(
            tokens,
            ["hotkey:ctrl+c", "hotkey:alt+tab", "hotkey:ctrl+shift+tab"],
        )
        self.assertTrue(is_hotkey_token(tokens[0]))
        self.assertEqual(hotkey_token_spec(tokens[0]), "ctrl+c")

    def test_caret_stream_hotkeys(self) -> None:
        self.assertEqual(
            parse_nav_line("tts^c^v"),
            [
                "tab",
                "tab",
                "space",
                "hotkey:ctrl+c",
                "hotkey:ctrl+v",
            ],
        )
        self.assertEqual(
            normalize_nav_line("tts^c^v"),
            "[Tab],[Tab],[Space],[Ctrl+C],[Ctrl+V]",
        )

    def test_legacy_ctrl_bracket_parses_as_hold(self) -> None:
        from src.domain.nav_parse import is_hold_token

        tokens = parse_nav_line("[Ctrl+C],[Ctrl+Shift+Tab]")
        self.assertTrue(all(is_hold_token(token) for token in tokens))
        self.assertEqual(tokens[0], "hold:ctrl|c")
        self.assertEqual(tokens[1], "hold:ctrl+shift|tab")
        self.assertEqual(
            parse_nav_line("[Ctrl+5]"),
            ["hold:ctrl|5"],
        )
        self.assertEqual(
            normalize_nav_line("[Ctrl+C]"),
            "[Ctrl+C]",
        )
        self.assertEqual(
            normalize_nav_line("^c"),
            "[Ctrl+C]",
        )

    def test_extended_keys(self) -> None:
        self.assertEqual(
            parse_nav_line("[Esc],[Home],[End],[PrtSc]"),
            ["esc", "home", "end", "prtsc"],
        )

    def test_win_modifier(self) -> None:
        self.assertEqual(
            parse_nav_line("[#Tab]"),
            ["hotkey:win+tab"],
        )

    def test_hotkey_repeat_suffix(self) -> None:
        from src.domain.nav_parse import is_hold_token

        tokens = parse_nav_line("[Alt+Tab*3],[Ctrl+Win+Right*3]")
        self.assertTrue(is_hold_token(tokens[0]))
        self.assertTrue(is_hold_token(tokens[1]))
        self.assertEqual(hotkey_token_spec(tokens[0]), "alt+tab")
        self.assertEqual(hotkey_token_repeat(tokens[0]), 3)
        self.assertEqual(
            normalize_nav_line("[Alt+Tab*3]"),
            "[Alt+Tab*3]",
        )
        self.assertEqual(
            normalize_nav_line("[Ctrl+Win+Right*2]"),
            "[Ctrl+Win+Right*2]",
        )
        self.assertEqual(
            parse_nav_line("[!Tab*3]"),
            parse_nav_line("[Alt+Tab*3]"),
        )
        self.assertFalse(has_nav_tokens("[Alt+Tab*0]"))
        self.assertTrue(has_nav_tokens("[Tab*3]"))
        self.assertFalse(has_nav_tokens("[Tab*0]"))
        self.assertFalse(has_nav_tokens("[Ctrl*2+Win+Right]"))
        self.assertFalse(has_nav_tokens("[Ctrl+Win*2+Right]"))

    def test_standalone_key_repeat(self) -> None:
        self.assertEqual(parse_nav_line("[Tab*5]"), ["tab*5"])
        self.assertEqual(normalize_nav_line("[Tab*5]"), "[Tab*5]")
        self.assertEqual(normalize_nav_line("t*5"), "[Tab*5]")
        self.assertEqual(parse_nav_line("[Tab*1]"), ["tab"])
        self.assertEqual(key_token_base("tab*5"), "tab")
        self.assertEqual(key_token_repeat("tab*5"), 5)
        self.assertEqual(key_token_repeat("tab"), 1)
        self.assertEqual(parse_nav_line("[Win*2]"), ["win*2"])
        self.assertEqual(normalize_nav_line("[Win*2]"), "[Win*2]")
        self.assertEqual(parse_nav_line("[a*3]"), ["a*3"])
        self.assertEqual(normalize_nav_line("[Enter*2]"), "[Enter*2]")
        self.assertFalse(has_nav_tokens("a*3"))
        self.assertFalse(has_nav_tokens("[Tab*]"))
        self.assertEqual(
            normalize_nav_line("[Tab*5],[Space]"),
            "[Tab*5],[Space]",
        )

    def test_hold_plus_syntax(self) -> None:
        from src.domain.nav_parse import is_hold_token

        token = parse_nav_line("[Ctrl+Win+Right*2]")[0]
        self.assertTrue(is_hold_token(token))
        self.assertEqual(hotkey_token_repeat(token), 2)
        self.assertEqual(
            normalize_nav_line("[(Win)+Up]"),
            "[Win+Up]",
        )
        self.assertEqual(
            normalize_nav_line("[Ctrl+Win→Right→Right]"),
            "[Ctrl+Win+Right*2]",
        )
        self.assertEqual(
            parse_nav_line("#+Up"),
            parse_nav_line("[Win+Up]"),
        )
        self.assertEqual(
            parse_nav_line("(#)+Up"),
            parse_nav_line("[Win+Up]"),
        )
        token_abc = parse_nav_line("[a+b+c]")[0]
        self.assertTrue(is_hold_token(token_abc))
        self.assertEqual(token_abc, "hold:a+b|c")

    def test_shift_standalone(self) -> None:
        self.assertEqual(parse_nav_line("[Shift]"), ["shift"])
        self.assertEqual(normalize_nav_line("[Shift]"), "[Shift]")
        self.assertEqual(parse_nav_line("[Shift+Tab]"), ["hold:shift|tab"])

    def test_repeat_applies_to_last_key_only_in_multi_key_hotkey(self) -> None:
        from src.domain.nav_parse import is_hold_token

        token = parse_nav_line("[Ctrl+Win+Right*2]")[0]
        self.assertTrue(is_hold_token(token))
        self.assertEqual(hotkey_token_spec(token), "ctrl+win+right")
        self.assertEqual(hotkey_token_repeat(token), 2)
        token4 = parse_nav_line("[Ctrl+Alt+Shift+Tab*5]")[0]
        self.assertTrue(is_hold_token(token4))
        self.assertEqual(hotkey_token_spec(token4), "ctrl+alt+shift+tab")
        self.assertEqual(hotkey_token_repeat(token4), 5)

    def test_quoted_text_token(self) -> None:
        self.assertEqual(
            parse_nav_line('["hello"]'),
            ["text:hello"],
        )
        self.assertEqual(parse_nav_line('[""]'), ["text:"])
        self.assertEqual(
            parse_nav_line('["a,b"],[Tab]'),
            ["text:a,b", "tab"],
        )

    def test_quoted_text_normalize(self) -> None:
        self.assertEqual(
            normalize_nav_line('["Hello"]'),
            '["Hello"]',
        )
        self.assertEqual(
            normalize_nav_line('["say \\"hi\\""]'),
            '["say \\"hi\\""]',
        )

    def test_quoted_vs_key_tab(self) -> None:
        self.assertEqual(parse_nav_line("[Tab]"), ["tab"])
        self.assertEqual(parse_nav_line('["Tab"]'), ["text:Tab"])

    def test_invalid_quoted_text(self) -> None:
        self.assertFalse(has_nav_tokens('["unclosed]'))
        self.assertFalse(has_nav_tokens('["extra" junk]'))

    def test_image_token(self) -> None:
        from src.domain.nav_parse import image_token_parts, is_image_token

        tokens = parse_nav_line("[Image:btn_ok],[Image:btn_ok,0.85,3000]")
        self.assertEqual(tokens[0], "image:btn_ok")
        self.assertEqual(tokens[1], "image:btn_ok:0.85:3000")
        self.assertTrue(is_image_token(tokens[0]))
        self.assertEqual(
            image_token_parts(tokens[1]),
            ("btn_ok", 0.85, 3000, "left", 0, 0, False),
        )
        self.assertEqual(
            normalize_nav_line("[Image:btn_ok,0.9]"),
            "[Image:btn_ok,0.9]",
        )

    def test_image_token_preserves_timeout_and_offset(self) -> None:
        from src.domain.nav_parse import image_token_parts

        normalized = normalize_nav_line(
            "[Image:btn,0.9,3000,10,-20]",
        )
        self.assertEqual(
            normalized,
            "[Image:btn,0.9,3000,offset,10,-20]",
        )
        token = parse_nav_line(normalized)[0]
        self.assertEqual(
            image_token_parts(token),
            ("btn", 0.9, 3000, "left", 10, -20, False),
        )

    def test_incomplete_modifier_does_not_crash(self) -> None:
        from src.domain.nav_parse import preview_normalize, validate_nav_line

        self.assertEqual(preview_normalize("^+"), "")
        result = validate_nav_line("^+")
        self.assertFalse(result.ok)

    def test_normalize_with_display_labels(self) -> None:
        from src.domain.nav_parse import (
            normalize_nav_line,
            set_nav_label_providers,
        )

        set_nav_label_providers(
            data_name=lambda data_id: "氏名" if data_id == 1 else None,
            image_label=lambda template_id: (
                "OKボタン" if template_id == "1" else None
            ),
        )
        self.assertEqual(
            normalize_nav_line("[Data:1]"),
            "[Table:1,氏名]",
        )
        self.assertEqual(
            normalize_nav_line("[Image:1,0.85]"),
            "[Image:1,OKボタン,0.85]",
        )
        set_nav_label_providers(data_name=lambda _: None, image_label=lambda _: None)

    def test_parse_data_and_image_with_display_labels(self) -> None:
        tokens = parse_nav_line("[Data:2,年齢],[Image:btn,送信,0.9,3000]")
        self.assertEqual(tokens[0], "table:2")
        self.assertEqual(tokens[1], "image:btn:0.9:3000")

    def test_phase_b_tokens(self) -> None:
        from src.domain.nav_parse import (
            data_token_mode,
            image_token_parts,
            is_repeat_end_token,
            is_repeat_start_token,
            is_skip_token,
            is_stop_token,
            is_wait_image_token,
        )

        tokens = parse_nav_line(
            "[Data:1,type],[WaitImage:btn],[Image:btn,right,10,20],"
            "[Stop],[Skip:3],[Repeat:2],[EndRepeat]"
        )
        self.assertEqual(tokens[0], "table:1:type")
        self.assertEqual(data_token_mode(tokens[0]), "type")
        self.assertTrue(is_wait_image_token(tokens[1]))
        self.assertEqual(
            image_token_parts(tokens[2]),
            ("btn", None, None, "right", 10, 20, False),
        )
        self.assertTrue(is_stop_token(tokens[3]))
        self.assertTrue(is_skip_token(tokens[4]))
        self.assertTrue(is_repeat_start_token(tokens[5]))
        self.assertTrue(is_repeat_end_token(tokens[6]))
        from src.domain.nav_parse import set_nav_label_providers

        set_nav_label_providers(data_name=lambda _: None, image_label=lambda _: None)
        self.assertEqual(
            normalize_nav_line("[Data:1,氏名,type]"),
            "[Table:1,type]",
        )

    def test_now_and_current_sheet_parse_normalize(self) -> None:
        self.assertEqual(parse_nav_line("[Now]"), ["now:"])
        self.assertEqual(normalize_nav_line("[Now]"), "[Now]")
        self.assertEqual(parse_nav_line("[Now:00]"), ["now:00"])
        self.assertEqual(
            parse_nav_line("[CurrentSheet]"),
            ["currentsheet"],
        )
        self.assertEqual(
            normalize_nav_line("[currentsheet]"),
            "[CurrentSheet]",
        )


class TestClipboardUpdateDetection(unittest.TestCase):
    """クリップボード更新トークン判定。"""

    def test_hotkey_ctrl_c_and_x(self) -> None:
        self.assertTrue(is_clipboard_update_hotkey("hotkey:ctrl+c"))
        self.assertTrue(is_clipboard_update_hotkey("hotkey:ctrl+x"))

    def test_hold_ctrl_c(self) -> None:
        token = parse_nav_line("[Ctrl+C]")[0]
        self.assertTrue(is_clipboard_update_hotkey(token))

    def test_ctrl_v_is_not_clipboard_update(self) -> None:
        self.assertFalse(is_clipboard_update_hotkey("hotkey:ctrl+v"))

    def test_data_paste_is_clipboard_update(self) -> None:
        self.assertTrue(is_clipboard_update_hotkey("data:1"))
        self.assertTrue(is_clipboard_update_hotkey("table:1"))

    def test_now_and_sheet_do_not_update_evaluation(self) -> None:
        self.assertFalse(is_clipboard_update_hotkey("now:"))
        self.assertFalse(is_clipboard_update_hotkey("currentsheet"))
        self.assertFalse(is_clipboard_update_hotkey("now:00"))


if __name__ == "__main__":
    unittest.main()
