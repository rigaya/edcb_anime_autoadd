from rapidfuzz import fuzz
from kw_extract import normalize


def match_to_syobocal(
    annict_title: str,
    syobo_titles: list[dict],
    threshold: float = 0.80,
) -> tuple[dict | None, float]:
    """
    Annictタイトルにsyobocalタイトルを照合する。

    Returns:
        (マッチしたエントリ, スコア) または (None, 0.0)

    マッチ優先順:
      1. 正規化後の完全一致
      2. 一方が他方を含む（部分一致）
      3. Levenshtein類似度 >= threshold
    """
    norm_annict = normalize(annict_title)

    best_entry: dict | None = None
    best_score: float = 0.0

    for entry in syobo_titles:
        raw = entry.get("Title", "")
        if not raw:
            continue
        norm_syobo = normalize(raw)

        if norm_annict == norm_syobo:
            return entry, 1.0

        if norm_annict in norm_syobo or norm_syobo in norm_annict:
            score = 0.95
        else:
            score = fuzz.ratio(norm_annict, norm_syobo) / 100.0

        if score > best_score:
            best_score = score
            best_entry = entry

    if best_entry is not None and best_score >= threshold:
        return best_entry, best_score
    return None, 0.0
