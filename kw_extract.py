import re
import unicodedata

# 揺れやすいサフィックスのパターン（各パスで順に適用、変化がなくなるまで繰り返す）
_VOLATILE_PATTERNS: list[str] = [
    # シーズン・クール表記
    r"\s*第[0-9０-９一二三四五六七八九十百千万]+期$",
    r"\s*第[0-9０-９一二三四五六七八九十百千万]+クール$",
    r"\s*[一二三四五六七八九十百千万]+[期目]$",          # 十七期 / 二期 など（「第」なし）
    r"\s*[0-9]+(st|nd|rd|th)\s+[Ss]eason\s+.+$",       # 4th season 奪還編 など（後続あり）
    r"\s*[0-9]+(st|nd|rd|th)\s*[Ss]eason$",             # 2nd Season（末尾のみ）
    r"\s+[0-9]+(st|nd|rd|th)$",                          # 末尾の序数 "2nd" 単体（スペース必須）
    r"\s*[Ss](eason|EASON)\s*[IVXivx]*[0-9]*[IVXivx]*$",
    r"\s*第[0-9０-９一二三四五六七八九十百千万]*シーズン$",  # 第2シーズン
    r"\s*シーズン[0-9０-９]*$",                           # シーズン2
    r"\s*[Tt]he\s+\S+\s+[Ss]eason$",
    r"\s*[Pp]art\s*[0-9IVXivx]+$",
    # 囲みサブタイトル（〜…〜 / -…-）
    r"\s*[〜~].+[〜~]$",                                  # ～arc名～ / NFKC後の ~arc名~
    r"\s*-[^-]+-$",                                       # -サブタイトル-（末尾に-が来る形式）
    # その他サフィックス
    r"\s+[：:].+$",   # "タイトル ：サブタイ" （スペース必須 → "Re:ゼロ"等は除外）
    r"\s*（[^）]+）$",  # 末尾の全角括弧
    r"\s*\([^)]+\)$",  # 末尾の半角括弧
]

_HAS_JAPANESE = re.compile(r"[ぁ-んァ-ン一-鿿]")
_DECORATION_SYMBOL = re.compile(r"[★☆♪♡◆◇▶▷■□]")
_DECORATIVE_BRACKET = re.compile(r"[【】『』「」〈〉《》]")
_WHITESPACE = re.compile(r"[\s　]+")

# 括弧が単語の境界にある場合、前後の文字が連結されないよう一時的に保護する
_BRACKET_BOUNDARY = "\ue000"

# 日本語タイトルの末尾に現れる「長い説明文サフィックス」の閾値（文字数）
# この長さ以上の場合、最初のスペース以降を説明文とみなして除去する
_LONG_SUFFIX_THRESHOLD = 20


def normalize(title: str) -> str:
    """比較用の正規化（大文字小文字・全半角・空白を統一）"""
    title = unicodedata.normalize("NFKC", title)
    title = _WHITESPACE.sub(" ", title).strip().lower()
    return title


def extract_keyword(title: str) -> str:
    """
    放送タイトルから登録キーワードを抽出する。

    処理順:
      1. NFKC正規化（Ⅱ→II、〜→~ など）
      2. 装飾記号除去と括弧位置の保護
      3. 揮発サフィックスを繰り返し適用（安定するまで）
      4. 日本語タイトル専用処理:
         a. 末尾の英語サブタイトル除去
         b. 末尾のローマ数字（II, III, IV …）除去
         c. 末尾の数字除去
         d. 長い説明文サフィックス（最初のスペース以降が閾値以上）の除去
    """
    result = unicodedata.normalize("NFKC", title)
    result = _DECORATION_SYMBOL.sub("", result)
    result = _DECORATIVE_BRACKET.sub(_BRACKET_BOUNDARY, result)
    result = _WHITESPACE.sub(" ", result).strip()
    result = result.strip(_BRACKET_BOUNDARY)

    # パターンを安定するまで繰り返し適用
    prev = None
    while result != prev:
        prev = result
        for pattern in _VOLATILE_PATTERNS:
            candidate = re.sub(pattern, "", result).strip()
            if len(candidate) >= 3:
                result = candidate

    # 末尾の括弧サフィックスを除去した後、残った括弧類を単語境界として保護する
    result = "".join(
        _BRACKET_BOUNDARY if unicodedata.category(char) in {"Ps", "Pe"} else char
        for char in result
    ).strip(_BRACKET_BOUNDARY)

    # --- 日本語を含む場合の追加処理 ---
    if not _HAS_JAPANESE.search(result):
        return _finalize_keyword(result)

    # (a) 末尾の英語サブタイトルを除去
    #     例: "進撃の巨人 The Final Season" → "進撃の巨人"
    candidate = re.sub(r"\s+[A-Z][A-Za-z\s\-]+$", "", result).strip()
    if len(candidate) >= 3:
        result = candidate

    # (b) 末尾のローマ数字を除去（II, III, IV, VI ... / スペースあり・なし両方）
    #     例: "幼女戦記II" → "幼女戦記"、"無職転生 III" → "無職転生"
    candidate = re.sub(r"\s*[IVXivx]{2,}$", "", result).strip()
    if len(candidate) >= 3:
        result = candidate

    # (c) 末尾の数字を除去（2, 3 など単独の続編番号）
    #     例: "乙女ゲー世界はモブに厳しい世界です2" → "乙女ゲー世界はモブに厳しい世界です"
    candidate = re.sub(r"\s*[0-9]+$", "", result).strip()
    if len(candidate) >= 3:
        result = candidate

    # (d) 長い説明文サフィックスを除去
    #     例: "才女のお世話 高嶺の花だらけな名門校で…" → "才女のお世話"
    if " " in result:
        first_space = result.index(" ")
        suffix = result[first_space + 1 :]
        if len(suffix) >= _LONG_SUFFIX_THRESHOLD:
            candidate = result[:first_space].strip()
            if len(candidate) >= 3:
                result = candidate

    return _finalize_keyword(result)


def _finalize_keyword(keyword: str) -> str:
    """括弧があった位置を単語の境界として空白に変換する。"""
    keyword = keyword.replace(_BRACKET_BOUNDARY, " ")
    return _WHITESPACE.sub(" ", keyword).strip()
