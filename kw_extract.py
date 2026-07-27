import re
import unicodedata

# 揺れやすいサフィックスのパターン（各パスで順に適用、変化がなくなるまで繰り返す）
_VOLATILE_PATTERNS: list[str] = [
    # シーズン・クール表記
    r"\s*第[0-9０-９一二三四五六七八九十百千万]+期$",
    r"\s*第[0-9０-９一二三四五六七八九十百千万]+クール$",
    # 3期 / 十七期 など（「第」なし）。「第2期」は上のパターンに任せる
    r"\s*(?<!第)[0-9０-９一二三四五六七八九十百千万]+[期目]$",
    r"\s*[0-9]+(st|nd|rd|th)\s+[Ss]eason\s+.+$",       # 4th season 奪還編 など（後続あり）
    r"\s*[0-9]+(st|nd|rd|th)\s*[Ss]eason$",             # 2nd Season（末尾のみ）
    r"\s+[0-9]+(st|nd|rd|th)\s.*$",                      # 2nd STAGE など（序数以降すべて）
    r"\s+[0-9]+(st|nd|rd|th)$",                          # 末尾の序数 "2nd" 単体（スペース必須）
    r"\s*[Ss](eason|EASON)\s*[IVXivx]*[0-9]*[IVXivx]*$",
    r"\s*第[0-9０-９一二三四五六七八九十百千万]*シーズン$",  # 第2シーズン
    r"\s*シーズン[0-9０-９]*$",                           # シーズン2
    r"\s*第[0-9０-９一二三四五六七八九十百千万]+シリーズ$",  # 第6シリーズ
    r"\s*[Tt]he\s+\S+\s+[Ss]eason$",
    r"\s*[Pp]art\s*[0-9IVXivx]+$",
    r"\s+[Aa]ct\.?\s*[0-9IVXivx]+$",                     # Act.2 / Act II
    # 話数表記（EPGでは各話ごとに別のサブタイトルが付くため、以降はまとめて捨てる）
    r"\s*第[0-9０-９一二三四五六七八九十百千万]+話.*$",
    # 囲みサブタイトル
    r"\s*[〜~].+[〜~]$",                                  # ～arc名～ / NFKC後の ~arc名~
    r"\s*<[^>]+>$",                                       # ＜再編集版＞（NFKC後の半角<>）
    # その他サフィックス
    r"\s+[：:].+$",   # "タイトル ：サブタイ" （スペース必須 → "Re:ゼロ"等は除外）
    r"\s*（[^）]+）$",  # 末尾の全角括弧
    r"\s*\([^)]+\)$",  # 末尾の半角括弧
]

# 日本語タイトル末尾の揺れやすい表記（VOLATILE同様、安定するまで繰り返し適用される）
_JAPANESE_SUFFIX_PATTERNS: list[str] = [
    # (a) 末尾の英語サブタイトル。英数字の途中から削って中途半端な語を残さないよう、
    #     英数字以外（＝日本語や境界）の直後に始まる英単語の並びだけをまとめて削る
    #     例: "進撃の巨人 The Final Season" → "進撃の巨人"
    #         "ざつ旅 -That's Journey-" → "ざつ旅 That's Journey"（Journeyだけ削らない）
    r"(?<![0-9A-Za-z-])(?:\s+[A-Za-z][A-Za-z0-9'.\-]*)+$",
    # (b) 末尾のローマ数字（II, III, IV, VI ... / スペースあり・なし両方）
    #     1文字のI・V・Xは、直前にスペースがある場合のみ続編表記とみなす
    #     例: "幼女戦記II" → "幼女戦記"、"デート・ア・ライブ V" → "デート・ア・ライブ"
    r"(\s*[IVXivx]{2,}|\s+[IVX])$",
    # (c) 末尾の1桁の数字（2, 3 など単独の続編番号）
    #     2桁以上はタイトルの一部とみなして残す。続編が10期以上になる作品は
    #     「第10期」のような表記になり、上のサフィックスパターンで処理される
    #     例: "乙女ゲー世界はモブに厳しい世界です2" → "乙女ゲー世界はモブに厳しい世界です"
    #         "機動戦士ガンダム00" → そのまま（00はタイトルの一部）
    r"\s*(?<![0-9])[0-9]$",
    # (d) 末尾の「〜編」サブタイトル
    #     EPG側の区切り文字（全角/半角スペース）の違いで一致しなくなるため、
    #     シリーズで共通する部分だけを残す
    #     例: "東京リベンジャーズ 天竺編" → "東京リベンジャーズ"
    r"\s+\S{1,10}編$",
]

_HAS_JAPANESE = re.compile(r"[ぁ-んァ-ン一-鿿]")
# NFKCで「…」は「...」へ、「＆」は「&」へ潰れる。どちらも語の区切りとして扱う
_DECORATION_SYMBOL = re.compile(r"[★☆♪♡◆◇▶▷■□&]|\.{2,}")
_DECORATIVE_BRACKET_OPEN = re.compile(r"[【『「〈《]")
_DECORATIVE_BRACKET_CLOSE = re.compile(r"[】』」〉》]")
# "-サブタイトル-" 形式。中身は語の区切りとして残す（るろうに剣心 -明治剣客浪漫譚-）
_INLINE_DASH = re.compile(r"-([^-]{1,40})-")
# NFKCすると「Ⅴ」は「V」へ潰れて元がローマ数字だった情報が失われるため、先に落とす。
# 専用のローマ数字文字が使われるのは続編表記のときだけなので、位置は問わない
# 例: "クレバテスⅡ-魔獣の王と偽りの勇者伝承-" → "クレバテス-魔獣の王と偽りの勇者伝承-"
_ROMAN_NUMERAL_CHAR = re.compile(r"\s*[Ⅰ-ⅿ]+")
_WHITESPACE = re.compile(r"[\s　]+")

# 括弧や記号が単語の境界にある場合、前後の文字が連結されないよう一時的に保護する。
# 開きと閉じを区別するのは、括弧の「中身」の長さを後段で判定するため
_OPEN_MARK = ""
_CLOSE_MARK = ""
_SEP_MARK = ""
_MARKS = _OPEN_MARK + _CLOSE_MARK + _SEP_MARK

# 日本語タイトルの末尾に現れる「長い説明文サフィックス」の閾値（文字数）
# この長さ以上の場合、最初のスペース以降を説明文とみなして除去する
_LONG_SUFFIX_THRESHOLD = 20

# キーワードの上限。これを超える長さはEPGの番組名に載りきらないため、
# 語の区切りで切り詰める
_MAX_KEYWORD_LENGTH = 50

# これ未満のキーワード（およびブロック）は情報量が乏しく、別作品を巻き込む
_MIN_KEYWORD_LENGTH = 3


def normalize(title: str) -> str:
    """比較用の正規化（大文字小文字・全半角・空白を統一）"""
    title = unicodedata.normalize("NFKC", title)
    title = _WHITESPACE.sub(" ", title).strip().lower()
    return title


def extract_keyword(title: str) -> str:
    """
    放送タイトルから登録キーワードを抽出する。

    処理順:
      1. 前処理（NFKC正規化、装飾記号・括弧の境界化）
      2. 揮発サフィックスと日本語サフィックスを、安定するまで交互に適用
      3. 残った括弧を境界化
      4. 中身が短い括弧以降の除去
      5. 短いブロックの除去
      6. 長すぎるキーワードの切り詰め
    """
    result = _preprocess(title)

    # サフィックス除去は互いに新しい末尾を作るため、安定するまで繰り返す
    # 例: "地縛少年花子くん2 後編" → (編) → "地縛少年花子くん2" → (1桁) → "地縛少年花子くん"
    prev = None
    while result != prev:
        prev = result
        result = _strip_suffixes(result, _VOLATILE_PATTERNS)
        if _HAS_JAPANESE.search(result):
            result = _strip_suffixes(result, _JAPANESE_SUFFIX_PATTERNS)
            result = _strip_long_description(result)
        # 削った結果、末尾に境界が現れるとパターンの $ が届かなくなるため剥がす
        result = result.strip().strip(_MARKS)

    result = _mark_brackets(result)
    result = _drop_short_bracket_tail(result)
    result = _drop_short_blocks(result)
    return _shorten(_finalize_keyword(result))


def _preprocess(title: str) -> str:
    """NFKC正規化し、装飾記号と装飾括弧を境界へ置き換える。"""
    result = _ROMAN_NUMERAL_CHAR.sub("", title)
    if len(result.strip()) < _MIN_KEYWORD_LENGTH:
        result = title

    result = unicodedata.normalize("NFKC", result)
    result = _DECORATION_SYMBOL.sub(_SEP_MARK, result)
    result = _INLINE_DASH.sub(f"{_SEP_MARK}\\1{_SEP_MARK}", result)
    result = _DECORATIVE_BRACKET_OPEN.sub(_OPEN_MARK, result)
    result = _DECORATIVE_BRACKET_CLOSE.sub(_CLOSE_MARK, result)
    result = _WHITESPACE.sub(" ", result).strip()
    return result.strip(_MARKS)


def _strip_suffixes(keyword: str, patterns: list[str]) -> str:
    """パターンを順に適用し、短くなりすぎない範囲で末尾を削る。"""
    for pattern in patterns:
        candidate = re.sub(pattern, "", keyword).strip()
        if len(candidate) >= _MIN_KEYWORD_LENGTH:
            keyword = candidate
    return keyword


def _strip_long_description(keyword: str) -> str:
    """
    末尾の長い説明文を除去する。

    例: "才女のお世話 高嶺の花だらけな名門校で…" → "才女のお世話"
    """
    if " " not in keyword:
        return keyword
    first_space = keyword.index(" ")
    if len(keyword[first_space + 1 :]) < _LONG_SUFFIX_THRESHOLD:
        return keyword
    candidate = keyword[:first_space].strip()
    return candidate if len(candidate) >= _MIN_KEYWORD_LENGTH else keyword


def _mark_brackets(keyword: str) -> str:
    """末尾の括弧サフィックスを除去した後、残った括弧類を境界として保護する。"""
    marked = []
    for char in keyword:
        category = unicodedata.category(char)
        if category == "Ps":
            marked.append(_OPEN_MARK)
        elif category == "Pe":
            marked.append(_CLOSE_MARK)
        else:
            marked.append(char)
    return "".join(marked).strip().strip(_MARKS)


def _drop_short_bracket_tail(keyword: str) -> str:
    """
    中身が短い括弧を見つけたら、そこから後ろをすべて捨てる。

    「（仮）」のような短い注記はEPG側では括弧付きで載るため、括弧を空白へ
    置き換えた文字列は一致しない。手前で打ち切るほうが確実に当たる。
    例: "最強の職業は勇者でも賢者でもなく鑑定士（仮）らしいですよ？"
        → "最強の職業は勇者でも賢者でもなく鑑定士"
    """
    pattern = f"{_OPEN_MARK}[^{_OPEN_MARK}{_CLOSE_MARK}]{{0,2}}{_CLOSE_MARK}"
    match = re.search(pattern, keyword)
    if match is None:
        return keyword
    candidate = keyword[: match.start()].strip().strip(_MARKS)
    return candidate if len(candidate) >= _MIN_KEYWORD_LENGTH else keyword


def _drop_short_blocks(keyword: str) -> str:
    """
    括弧で区切られたブロックのうち、短すぎるものを捨てる。

    括弧を空白へ置き換えると、元は装飾でしかなかった断片が検索語として残り、
    AND条件を無駄に厳しくしてしまうため。
    例: "女神「異世界転生何になりたいですか」俺「勇者の肋骨で」"
        → "異世界転生何になりたいですか 勇者の肋骨で"

    装飾記号（☆ や &）の境界は対象にしない。"ピノ＆シノビー" の "ピノ" のように、
    短くてもタイトル本体であることが多いため。
    """
    blocks = re.split(f"[{_OPEN_MARK}{_CLOSE_MARK}]", keyword)
    kept = [
        stripped
        for stripped in (block.strip() for block in blocks)
        if len(stripped) >= _MIN_KEYWORD_LENGTH
    ]
    return _SEP_MARK.join(kept) if kept else keyword


def _shorten(keyword: str) -> str:
    """長すぎるキーワードを、語の区切りで上限以内に切り詰める。"""
    if len(keyword) <= _MAX_KEYWORD_LENGTH:
        return keyword
    tokens = keyword.split(" ")
    shortened = tokens[0]
    for token in tokens[1:]:
        if len(shortened) + 1 + len(token) > _MAX_KEYWORD_LENGTH:
            break
        shortened = f"{shortened} {token}"
    return shortened if len(shortened) >= _MIN_KEYWORD_LENGTH else keyword


def _finalize_keyword(keyword: str) -> str:
    """括弧や記号があった位置を単語の境界として空白に変換する。"""
    for mark in _MARKS:
        keyword = keyword.replace(mark, " ")
    return _WHITESPACE.sub(" ", keyword).strip()
