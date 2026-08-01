import unittest

from edcb_anime_autoadd import DEFAULT_KEYWORD_RULES, extract_keyword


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

    def test_第Nシリーズを除去する(self) -> None:
        self.assertEqual(extract_keyword("キングダム 第6シリーズ"), "キングダム")

    def test_スペース区切りの単独ローマ数字を除去する(self) -> None:
        self.assertEqual(
            extract_keyword("デート・ア・ライブ V"), "デート・ア・ライブ"
        )
        self.assertEqual(extract_keyword("無職転生 III"), "無職転生")

    def test_末尾の編サブタイトルを除去する(self) -> None:
        self.assertEqual(extract_keyword("鬼滅の刃 柱稽古編"), "鬼滅の刃")
        self.assertEqual(
            extract_keyword("東京リベンジャーズ 天竺編"), "東京リベンジャーズ"
        )

    def test_1桁の続編番号だけを除去する(self) -> None:
        self.assertEqual(extract_keyword("薬屋のひとりごと 2"), "薬屋のひとりごと")
        self.assertEqual(
            extract_keyword("乙女ゲー世界はモブに厳しい世界です2"),
            "乙女ゲー世界はモブに厳しい世界です",
        )

    def test_2桁以上の数字はタイトルの一部として残す(self) -> None:
        # 「00」はダブルオー、「100」も作品名の一部
        self.assertEqual(extract_keyword("機動戦士ガンダム00"), "機動戦士ガンダム00")
        self.assertEqual(
            extract_keyword("ゾン100～ゾンビになるまでにしたい100のこと～"),
            "ゾン100",
        )

    def test_サフィックス除去は新しい末尾にも適用される(self) -> None:
        # 「後編」を削ると末尾が「2」になり、さらに続編番号として削れる
        self.assertEqual(
            extract_keyword("地縛少年花子くん2 後編"), "地縛少年花子くん"
        )
        # 「STAGE」を削ると末尾が「2nd」になる
        self.assertEqual(
            extract_keyword("弱キャラ友崎くん 2nd STAGE"), "弱キャラ友崎くん"
        )

    def test_第なしの算用数字の期を除去する(self) -> None:
        self.assertEqual(
            extract_keyword("ラブライブ！スーパースター!! 3期"),
            "ラブライブ!スーパースター!!",
        )
        self.assertEqual(
            extract_keyword("まぁるい彼女と残念な彼氏 2期"), "まぁるい彼女と残念な彼氏"
        )

    def test_Act表記を除去する(self) -> None:
        self.assertEqual(extract_keyword("Unnamed Memory Act.2"), "Unnamed Memory")

    def test_話数以降のサブタイトルを除去する(self) -> None:
        self.assertEqual(
            extract_keyword("Fate/strange Fake 第1話「英霊事件」"),
            "Fate/strange Fake",
        )

    def test_全角ローマ数字は途中にあっても除去する(self) -> None:
        # NFKCで「Ⅴ」は「V」へ潰れるため、正規化前に落とす必要がある
        self.assertEqual(
            extract_keyword("ダンジョンに出会いを求めるのは間違っているだろうかⅤ 豊穣の女神篇"),
            "ダンジョンに出会いを求めるのは間違っているだろうか 豊穣の女神篇",
        )

    def test_末尾の山括弧サフィックスを除去する(self) -> None:
        self.assertEqual(
            extract_keyword("新幹線変形ロボ シンカリオン＜特別ダイヤ版＞"),
            "新幹線変形ロボ シンカリオン",
        )
        self.assertEqual(
            extract_keyword("とーがね！クロニクル＜再編集版＞"), "とーがね!クロニクル"
        )

    def test_装飾記号の位置を空白として残す(self) -> None:
        self.assertEqual(
            extract_keyword("銀河特急 ミルキー☆サブウェイ"),
            "銀河特急 ミルキー サブウェイ",
        )
        self.assertEqual(
            extract_keyword("New PANTY & STOCKING with GARTERBELT"),
            "New PANTY STOCKING with GARTERBELT",
        )
        # 「…」はNFKCで「...」になる
        self.assertEqual(
            extract_keyword("「1分間だけ触れてもいいよ…」シェアハウスの秘密ルール｡"),
            "1分間だけ触れてもいいよ シェアハウスの秘密ルール。",
        )

    def test_囲みサブタイトルの中身は語の区切りとして残す(self) -> None:
        self.assertEqual(
            extract_keyword("るろうに剣心 -明治剣客浪漫譚- 京都動乱"),
            "るろうに剣心 明治剣客浪漫譚 京都動乱",
        )
        self.assertEqual(
            extract_keyword("マッシュル-MASHLE- 神覚者候補選抜試験編"),
            "マッシュル MASHLE",
        )

    def test_中身が短い括弧以降を除去する(self) -> None:
        self.assertEqual(
            extract_keyword("最強の職業は勇者でも賢者でもなく鑑定士（仮）らしいですよ？"),
            "最強の職業は勇者でも賢者でもなく鑑定士",
        )

    def test_短すぎるブロックを除去する(self) -> None:
        self.assertEqual(
            extract_keyword("女神「異世界転生何になりたいですか」俺「勇者の肋骨で」"),
            "異世界転生何になりたいですか 勇者の肋骨で",
        )

    def test_長すぎるキーワードを語の区切りで切り詰める(self) -> None:
        title = (
            "信じていた仲間達にダンジョン奥地で殺されかけたがギフト『無限ガチャ』で"
            "レベル9999の仲間達を手に入れて元パーティーメンバーと世界に復讐＆"
            "『ざまぁ！』します！"
        )

        self.assertEqual(
            extract_keyword(title),
            "信じていた仲間達にダンジョン奥地で殺されかけたがギフト 無限ガチャ",
        )


class KeywordRulesTest(unittest.TestCase):
    """[keyword_rules] でルールグループを個別に無効化できることを確認する。"""

    def rules(self, **disabled: bool | int) -> dict:
        rules = dict(DEFAULT_KEYWORD_RULES)
        rules.update(disabled)
        return rules

    def test_既定ではすべてのルールが有効(self) -> None:
        self.assertTrue(
            all(
                value
                for name, value in DEFAULT_KEYWORD_RULES.items()
                if name != "max_length"
            )
        )
        # rules を省略した場合も既定と同じ結果になること
        title = "地縛少年花子くん2 後編"
        self.assertEqual(
            extract_keyword(title), extract_keyword(title, DEFAULT_KEYWORD_RULES)
        )

    def test_未指定のルールは有効として扱う(self) -> None:
        # 部分的な辞書を渡しても、書かれていないルールは有効なまま動く
        self.assertEqual(
            extract_keyword("地縛少年花子くん2 後編", {"symbols": False}),
            "地縛少年花子くん",
        )

    def test_series_numberを無効にすると続編番号が残る(self) -> None:
        self.assertEqual(
            extract_keyword("地縛少年花子くん2 後編", self.rules(series_number=False)),
            "地縛少年花子くん2",
        )

    def test_episode_numberを無効にすると話数が残る(self) -> None:
        self.assertEqual(
            extract_keyword(
                "Fate/strange Fake 第1話「英霊事件」", self.rules(episode_number=False)
            ),
            "Fate/strange Fake 第1話 英霊事件",
        )

    def test_subtitleを無効にすると末尾サブタイトルが残る(self) -> None:
        self.assertEqual(
            extract_keyword(
                "新幹線変形ロボ シンカリオン＜特別ダイヤ版＞", self.rules(subtitle=False)
            ),
            "新幹線変形ロボ シンカリオン<特別ダイヤ版>",
        )

    def test_long_descriptionを無効にすると説明文が残る(self) -> None:
        title = "才女のお世話 高嶺の花だらけな名門校で、学園一のお嬢様のお世話係になりました"

        self.assertEqual(
            extract_keyword(title, self.rules(long_description=False)), title
        )

    def test_symbolsを無効にすると装飾記号が残る(self) -> None:
        self.assertEqual(
            extract_keyword("銀河特急 ミルキー☆サブウェイ", self.rules(symbols=False)),
            "銀河特急 ミルキー☆サブウェイ",
        )

    def test_bracketsを無効にすると括弧が残る(self) -> None:
        self.assertEqual(
            extract_keyword("【推しの子】", self.rules(brackets=False)), "【推しの子】"
        )

    def test_short_blocksを無効にすると短い断片が残る(self) -> None:
        self.assertEqual(
            extract_keyword(
                "女神「異世界転生何になりたいですか」俺「勇者の肋骨で」",
                self.rules(short_blocks=False),
            ),
            "女神 異世界転生何になりたいですか 俺 勇者の肋骨で",
        )

    def test_max_lengthに0を指定すると切り詰めない(self) -> None:
        title = (
            "信じていた仲間達にダンジョン奥地で殺されかけたがギフト『無限ガチャ』で"
            "レベル9999の仲間達を手に入れて元パーティーメンバーと世界に復讐＆"
            "『ざまぁ！』します！"
        )

        keyword = extract_keyword(title, self.rules(max_length=0))

        self.assertGreater(len(keyword), 50)
        self.assertTrue(keyword.startswith("信じていた仲間達に"))

    def test_max_lengthを縮めるとその長さで切り詰める(self) -> None:
        keyword = extract_keyword(
            "るろうに剣心 -明治剣客浪漫譚- 京都動乱", self.rules(max_length=10)
        )

        self.assertEqual(keyword, "るろうに剣心")


if __name__ == "__main__":
    unittest.main()
