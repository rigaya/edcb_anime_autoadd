import unittest

from kw_extract import extract_keyword


class ExtractKeywordTest(unittest.TestCase):
    def test_括弧類の位置を空白として残す(self) -> None:
        expected = "きみを愛する気はない と言った次期公爵様がなぜか溺愛してきます"
        brackets = (
            ("「", "」"),
            ("『", "』"),
            ("【", "】"),
            ("〈", "〉"),
            ("《", "》"),
            ("(", ")"),
            ("（", "）"),
            ("[", "]"),
            ("［", "］"),
            ("{", "}"),
        )

        for opening, closing in brackets:
            with self.subTest(brackets=opening + closing):
                title = f"{opening}きみを愛する気はない{closing}と言った次期公爵様がなぜか溺愛してきます"
                self.assertEqual(extract_keyword(title), expected)

    def test_先頭と末尾の括弧は空白を残さない(self) -> None:
        self.assertEqual(extract_keyword("【推しの子】"), "推しの子")

    def test_元からある長い説明文サフィックスは従来どおり除去する(self) -> None:
        title = "才女のお世話 高嶺の花だらけな名門校で、学園一のお嬢様のお世話係になりました"

        self.assertEqual(extract_keyword(title), "才女のお世話")

    def test_末尾の括弧サフィックスは従来どおり除去する(self) -> None:
        self.assertEqual(extract_keyword("作品名（放送版）"), "作品名")


if __name__ == "__main__":
    unittest.main()
