import unittest

from edcb_anime_autoadd import DEFAULT_KEYWORD_RULES, extract_keyword

# 切り詰め以外のルールを見るテスト用。max_length に引っかかって
# 検証したい箇所が消えないようにする
NO_LIMIT = {**DEFAULT_KEYWORD_RULES, "max_length": 0}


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
                self.assertEqual(extract_keyword(title, NO_LIMIT), expected)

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
            "ラブライブ!スーパースター",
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
            extract_keyword(
                "ダンジョンに出会いを求めるのは間違っているだろうかⅤ 豊穣の女神篇", NO_LIMIT
            ),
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
            extract_keyword("New PANTY & STOCKING with GARTERBELT", NO_LIMIT),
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

    def test_アクセント付きラテン文字を区切りにする(self) -> None:
        title = "MURCIÉLAGO-ムルシエラゴ-"
        self.assertEqual(extract_keyword(title), "MURCI LAGO ムルシエラゴ")
        self.assertEqual(
            extract_keyword(title, {"latin_accents": False}), "MURCIÉLAGO ムルシエラゴ"
        )
        self.assertEqual(extract_keyword("Cafe\u0301 ガール"), "Caf ガール")
        self.assertEqual(extract_keyword("あいうガール Ελληνικά"), "あいうガール Ελληνικά")

    def test_アクセントで分けた短い語も検索条件に残す(self) -> None:
        self.assertEqual(extract_keyword("AéBCöDEF"), "A BC DEF")
        self.assertEqual(extract_keyword("ABÉCD"), "ABÉCD")
        self.assertEqual(extract_keyword("ÉÀÜ"), "ÉÀÜ")

    def test_アクセントで区切る前に文字数を制限する(self) -> None:
        self.assertEqual(extract_keyword("MURCIÉLAGO", {"max_length": 9}), "MURCI LAG")

    def test_連続スラッシュだけを区切りにする(self) -> None:
        self.assertEqual(extract_keyword("A/B／／C/D"), "A/B C/D")
        self.assertEqual(extract_keyword("A//B", {"symbols": False}), "A//B")

    def test_連続する装飾記号だけを区切りにする(self) -> None:
        self.assertEqual(extract_keyword("BanG Dream! MyGO!!!!! // Ave Mujica"),
                         "BanG Dream! MyGO Ave Mujica")
        self.assertEqual(extract_keyword("甲乙／／丙丁！？戊己？？庚辛?"), "甲乙 丙丁 戊己 庚辛?")
        self.assertEqual(extract_keyword("abc!! // def??", {"symbols": False}), "abc!! // def??")

    def test_長文を句読点で短縮する(self) -> None:
        for mark in "、。":
            title = "あ" * 10 + mark + "い" * 20
            self.assertEqual(extract_keyword(title), "あ" * 10)
            self.assertEqual(extract_keyword(title, NO_LIMIT), title)
            self.assertEqual(extract_keyword(title[:30]), title[:30])
            self.assertEqual(extract_keyword(title[1:] + "い"), title[1:])
        self.assertEqual(extract_keyword("おデブ悪女に転生したら、なぜかラスボス王子様に執着されています"),
                         "おデブ悪女に転生したら")

    def test_短縮したときだけ末尾の句読点を除く(self) -> None:
        self.assertEqual(extract_keyword("冒険者ライセンスを剥奪されたおっさんだけど、 愛娘ができたのでのんびり人生を謳歌する"),
                         "冒険者ライセンスを剥奪されたおっさんだけど")
        self.assertEqual(extract_keyword("あいうえお、 かきくけこ", {"max_length": 8}), "あいうえお")
        self.assertEqual(extract_keyword("一式さんは恋を知りたい。"), "一式さんは恋を知りたい。")

    def test_長すぎるキーワードを語の区切りで切り詰める(self) -> None:
        title = (
            "信じていた仲間達にダンジョン奥地で殺されかけたがギフト『無限ガチャ』で"
            "レベル9999の仲間達を手に入れて元パーティーメンバーと世界に復讐＆"
            "『ざまぁ！』します！"
        )

        self.assertEqual(
            extract_keyword(title),
            "信じていた仲間達にダンジョン奥地で殺されかけたがギフト",
        )

    def test_語の区切りが無い場合は途中で切り詰める(self) -> None:
        # 空白が現れないので、語の区切りでは上限まで縮められない
        title = "あ" * 40
        rules = {**DEFAULT_KEYWORD_RULES, "max_length": 30}

        self.assertEqual(extract_keyword(title, rules), "あ" * 30)

    def test_上限を0にすると切り詰めない(self) -> None:
        title = "あ" * 40

        self.assertEqual(extract_keyword(title, NO_LIMIT), title)

    def test_削れなかった波線サブタイトルは区切りへ変える(self) -> None:
        # 本編が短くサブタイトル除去が見送られる。波線を残すと番組名と一致しない
        self.assertEqual(
            extract_keyword("田中～年齢イコール彼女いない歴の魔法使い～", NO_LIMIT),
            "田中 年齢イコール彼女いない歴の魔法使い",
        )

    def test_名前の一部の短い波線は残す(self) -> None:
        self.assertEqual(
            extract_keyword("地獄先生ぬ〜べ〜", {**NO_LIMIT, "subtitle": False}),
            "地獄先生ぬ〜べ〜",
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
            extract_keyword(title, self.rules(long_description=False, max_length=0)),
            title,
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
