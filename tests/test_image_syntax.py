"""画像コマンドの書き方の厳密化（Q-13）のテスト。

推測で読み替えない: 一致度・タイムアウトの範囲、offset の明示、知らない語の拒否、
ラベルが指定と同じ字面でも意味が変わらないこと。
"""

import unittest

from src.domain.nav_parse import (
    image_token_parts,
    normalize_nav_line,
    parse_nav_line,
    set_nav_label_providers,
    validate_nav_line,
)


def parts(text: str) -> tuple:
    tokens = parse_nav_line(text)
    assert tokens, validate_nav_line(text).error_message
    return image_token_parts(tokens[0])


def error(text: str) -> str:
    result = validate_nav_line(text)
    assert not result.ok, text
    return result.error_message


class _NoLabels(unittest.TestCase):
    def setUp(self) -> None:
        set_nav_label_providers(image_label=lambda _id: None, data_name=lambda _id: None)

    def tearDown(self) -> None:
        set_nav_label_providers(image_label=lambda _id: None, data_name=lambda _id: None)


class TestCanonicalSyntax(_NoLabels):
    def test_full_form(self) -> None:
        self.assertEqual(
            parts("[Image:1,0.8,5000,right,offset,10,-5,skip]"),
            ("1", 0.8, 5000, "right", 10, -5, True),
        )

    def test_optional_fields(self) -> None:
        self.assertEqual(parts("[Image:1]"), ("1", None, None, "left", 0, 0, False))
        self.assertEqual(parts("[Image:1,double]")[3], "double")
        self.assertEqual(parts("[Image:1,1,3000]")[1:3], (1.0, 3000))
        self.assertEqual(parts("[Image:1,0.9,0]")[2], 0)

    def test_label_is_ignored(self) -> None:
        self.assertEqual(parts("[Image:btn,送信,0.9,3000]")[:3], ("btn", 0.9, 3000))
        self.assertEqual(parts('[Image:1,"right",0.8]')[3], "left")

    def test_normalized_round_trip(self) -> None:
        for text in (
            "[Image:1,0.8,5000,right,offset,10,-5,skip]",
            "[WaitImage:1,0.9,3000,skip]",
            "[Image:1,offset,0,5]",
        ):
            normalized = normalize_nav_line(text)
            self.assertEqual(parse_nav_line(normalized), parse_nav_line(text), text)


class TestNoGuessing(_NoLabels):
    """以前は黙って別の意味に読み替えていた書き方。"""

    def test_confidence_out_of_range(self) -> None:
        # 以前: 一致度 10（永遠に見つからない）/ 0 や負（何にでも一致してクリック）
        for text in ("[Image:1,10,5]", "[Image:1,5]", "[Image:1,-0.5]", "[Image:1,0,3000]"):
            self.assertIn("一致度", error(text), text)

    def test_too_many_numbers(self) -> None:
        # 以前: [Image:1,0.9,3000,1] は黙って offset(3000,1) になっていた
        for text in ("[Image:1,0.9,3000,1]", "[Image:1,0.9,10,5]"):
            self.assertIn("offset,x,y", error(text), text)

    def test_timeout_must_be_integer(self) -> None:
        self.assertIn("タイムアウト", error("[Image:1,0.8,2.5]"))

    def test_unknown_word(self) -> None:
        self.assertIn("abc", error("[Image:1,0.8,abc]"))

    def test_conflicting_click(self) -> None:
        # 以前: 後に書いた left が勝ち、右クリックのつもりが左クリックになった
        self.assertIn("2 つ", error("[Image:1,right,left]"))

    def test_typo_of_keyword(self) -> None:
        # 以前: rigth はラベル扱いで黙って左クリックになった
        message = error("[Image:1,rigth]")
        self.assertIn("right", message)
        self.assertIn('"rigth"', message)
        self.assertEqual(parts('[Image:1,"rigth"]')[3], "left")

    def test_incomplete_offset(self) -> None:
        self.assertIn("offset", error("[Image:1,offset,1]"))

    def test_empty_field(self) -> None:
        self.assertIn("空の欄", error("[Image:1,,0.8]"))


class TestLegacyForms(_NoLabels):
    """意味が一通りに決まる旧形式だけ受け付け、正規化で offset を明示する。"""

    def test_click_then_two_ints(self) -> None:
        self.assertEqual(parts("[Image:1,right,10,5]")[3:6], ("right", 10, 5))
        self.assertEqual(
            normalize_nav_line("[Image:1,right,10,5]"),
            "[Image:1,right,offset,10,5]",
        )
        self.assertEqual(parts("[Image:1,right,0,5]")[4:6], (0, 5))

    def test_four_numbers(self) -> None:
        self.assertEqual(
            normalize_nav_line("[Image:1,0.9,3000,10,5]"),
            "[Image:1,0.9,3000,offset,10,5]",
        )

    def test_wait_image_drops_click_and_offset(self) -> None:
        self.assertEqual(
            normalize_nav_line("[WaitImage:1,0.9,right,offset,1,2]"),
            "[WaitImage:1,0.9]",
        )


class TestLabelsNeverChangeMeaning(unittest.TestCase):
    """登録ラベルが right / skip / 100 でも、正規化で意味が変わらない。"""

    def tearDown(self) -> None:
        set_nav_label_providers(image_label=lambda _id: None)

    def test_round_trip_with_tricky_labels(self) -> None:
        for label in ("100", "right", "skip", "offset", "Lefty", "保存ボタン", "a,b"):
            set_nav_label_providers(image_label=lambda _id, label=label: label)
            for text in ("[Image:1,0.8]", "[Image:1,0.8,3000,double,skip]"):
                normalized = normalize_nav_line(text)
                self.assertEqual(
                    parse_nav_line(normalized),
                    parse_nav_line(text),
                    f"{label}: {normalized}",
                )

    def test_param_like_label_is_quoted(self) -> None:
        set_nav_label_providers(image_label=lambda _id: "right")
        self.assertEqual(normalize_nav_line("[Image:1]"), '[Image:1,"right"]')

    def test_registered_label_near_keyword_is_not_a_typo(self) -> None:
        set_nav_label_providers(image_label=lambda _id: "Lefty")
        self.assertTrue(validate_nav_line("[Image:1,Lefty]").ok)


if __name__ == "__main__":
    unittest.main()
