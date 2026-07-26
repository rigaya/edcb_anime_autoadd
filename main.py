"""
edcb_anime_regist: クールごとにEDCBへアニメキーワード自動予約を登録する。

使用例:
  # 次のクールを自動判定してドライラン
  python main.py

  # クールを明示してドライラン
  python main.py --year 2025 --season summer

  # 実際に登録
  python main.py --year 2025 --season summer --execute
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timedelta

import yaml

from annict import AnnictClient
from edcb import EDCBClient
from kw_extract import extract_keyword

# ------------------------------------------------------------------ #
# クール定義
# ------------------------------------------------------------------ #

SEASON_JP: dict[str, str] = {
    "winter": "冬",
    "spring": "春",
    "summer": "夏",
    "autumn": "秋",
}


def _month_to_season(month: int) -> str:
    if month <= 3:
        return "winter"
    if month <= 6:
        return "spring"
    if month <= 9:
        return "summer"
    return "autumn"


def detect_target_cour() -> tuple[int, str]:
    """
    実行日の約2週間後の日付からクールを推定する。
    クール境界（1・4・7・10月）の2週間前から次クール扱いにする。
    """
    target = datetime.now() + timedelta(weeks=2)
    return target.year, _month_to_season(target.month)


# ------------------------------------------------------------------ #
# ユーティリティ
# ------------------------------------------------------------------ #

def load_config(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


# ------------------------------------------------------------------ #
# メイン処理
# ------------------------------------------------------------------ #

def main() -> None:
    parser = argparse.ArgumentParser(
        description="EDCBへクールアニメのキーワード自動予約を登録する"
    )
    parser.add_argument("--year", type=int, help="クール年 (例: 2025)")
    parser.add_argument(
        "--season",
        choices=["spring", "summer", "autumn", "winter"],
        help="クール",
    )
    parser.add_argument(
        "--execute",
        action="store_true",
        help="実際にEDCBへ登録する（省略時はドライラン）",
    )
    parser.add_argument(
        "--config",
        default="config.yaml",
        help="設定ファイルパス (デフォルト: config.yaml)",
    )
    args = parser.parse_args()

    config = load_config(args.config)
    dry_run = not args.execute

    # --- クール確定 ---
    if args.year and args.season:
        year, season = args.year, args.season
    else:
        year, season = detect_target_cour()
        print(f"[自動判定] 対象クール: {year}年{SEASON_JP[season]}クール")

    label = f"{year}年{SEASON_JP[season]}クール ({year}-{season})"
    print(f"\n対象: {label}")
    print("=" * 60)

    # --- クライアント初期化 ---
    annict = AnnictClient(config["annict_token"])
    edcb = EDCBClient(config["edcb"]["host"], config["edcb"]["port"])

    keyword_overrides: dict[str, str] = config.get("keyword_overrides") or {}
    exclude_titles: list[str] = config.get("exclude_titles") or []
    exclude_service_names: list[str] = config.get("exclude_service_names") or []
    network_types = set(
        config.get("services", {}).get("networks", ["terrestrial", "bs"])
    )
    recording_preset_id = int(config.get("recording", {}).get("preset_id", 0))

    # ---------------------------------------------------------------- #
    # 1. Annict からアニメ一覧取得
    # ---------------------------------------------------------------- #
    print("\n[1/4] Annictからアニメ一覧を取得中...")
    works = annict.get_tv_works(year, season)
    print(f"      {len(works)}件取得")

    # ---------------------------------------------------------------- #
    # 2. EDCB サービス一覧取得
    # ---------------------------------------------------------------- #
    print("[2/4] EDCBサービス一覧を取得中...")
    all_services = edcb.get_services(network_types)
    if exclude_service_names:
        all_services = [
            s for s in all_services
            if not any(pat in s["service_name"] for pat in exclude_service_names)
        ]
    if not all_services:
        print(
            "\n[ERROR] 対象サービスが0件です。EDCBのサービス一覧と除外設定を確認してください。",
            file=sys.stderr,
        )
        sys.exit(2)
    network_labels = {"terrestrial": "地デジ", "bs": "BS", "cs": "CS"}
    counts = [
        f"{network_labels[kind]}: "
        f"{sum(s['network_type'] == kind for s in all_services)}サービス"
        for kind in ("terrestrial", "bs", "cs")
        if kind in network_types
    ]
    print(f"      {' / '.join(counts)} (計{len(all_services)})")

    recording_preset = edcb.get_recording_preset(recording_preset_id)
    print(
        f"      録画プリセット: {recording_preset['name']} "
        f"(ID: {recording_preset['id']})"
    )

    # ---------------------------------------------------------------- #
    # 3. 既存キーワード一覧取得（重複チェック用）
    # ---------------------------------------------------------------- #
    print("[3/4] 既存キーワード一覧を取得中...")
    existing_adds = edcb.get_existing_auto_adds()
    print(f"      既存: {len(existing_adds)}件")
    all_service_keys = {s["key"] for s in all_services}

    # ---------------------------------------------------------------- #
    # 4. 各アニメを処理
    # ---------------------------------------------------------------- #
    print("[4/4] Annictタイトルから登録キーワードを決定中...")

    # (annict_title, keyword)
    to_register: list[tuple[str, str]] = []
    # (annict_title, keyword, existing_entry, missing_services)
    to_update: list[tuple[str, str, dict, set[str]]] = []
    skip_exclude: list[str] = []
    skip_duplicate: list[tuple[str, str]] = []

    for work in works:
        annict_title: str = work["title"]

        if any(ex in annict_title for ex in exclude_titles):
            skip_exclude.append(annict_title)
            continue

        keyword = keyword_overrides.get(annict_title) or extract_keyword(
            annict_title
        )

        if keyword in existing_adds:
            existing = existing_adds[keyword]
            missing = all_service_keys - existing["services"]
            if missing:
                to_update.append((annict_title, keyword, existing, missing))
            else:
                skip_duplicate.append((annict_title, keyword))
            continue

        to_register.append((annict_title, keyword))

    # ---------------------------------------------------------------- #
    # 結果表示
    # ---------------------------------------------------------------- #
    sep = "\n  "
    print("\n" + "━" * 60)

    print(f"【登録予定】 {len(to_register)}件  [全{len(all_services)}サービス]")
    for annict_title, keyword in to_register:
        if keyword != annict_title:
            # キーワード抽出で短縮されている場合
            print(f"  {annict_title}  →  \"{keyword}\"")
        else:
            # 変換なし
            print(f"  {annict_title}")

    if to_update:
        print(f"\n【サービス更新予定】 {len(to_update)}件  (既存キーワードに未対象サービスを追加)")
        for annict_title, kw, _existing, missing in to_update:
            print(f'  {annict_title}  (既存: "{kw}", 追加: {len(missing)}サービス)')

    if skip_duplicate:
        print(f"\n【スキップ: 重複（サービス変更なし）】 {len(skip_duplicate)}件")
        for annict_title, kw in skip_duplicate:
            print(f'  {annict_title}  (既存: "{kw}")')

    if skip_exclude:
        print(f"\n【スキップ: 除外リスト】 {len(skip_exclude)}件")
        print(sep + sep.join(skip_exclude))

    print("━" * 60)

    # ---------------------------------------------------------------- #
    # 登録実行 or ドライラン終了
    # ---------------------------------------------------------------- #
    if not to_register and not to_update:
        print("\n登録・更新対象がありません。")
        return

    if dry_run:
        print(f"\n[ドライラン] 実際に登録するには --execute を付けて実行してください。")
        return

    print(f"\n{len(to_register)}件を新規登録 / {len(to_update)}件を更新します。続行しますか？ [y/N] ", end="", flush=True)
    if input().strip().lower() != "y":
        print("キャンセルしました。")
        return

    ok = 0
    errors = 0
    for annict_title, keyword in to_register:
        try:
            edcb.add_keyword(keyword, all_services, recording_preset)
            print(f'  [新規OK] "{keyword}"')
            ok += 1
        except Exception as exc:
            print(f'  [ERROR]  "{keyword}": {exc}')
            errors += 1

    for annict_title, keyword, existing, _missing in to_update:
        try:
            edcb.update_keyword_services(existing, all_services)
            print(f'  [更新OK] "{keyword}"')
            ok += 1
        except Exception as exc:
            print(f'  [ERROR]  "{keyword}": {exc}')
            errors += 1

    print(f"\n完了: {ok}件処理 / {errors}件エラー")
    if errors:
        sys.exit(1)


if __name__ == "__main__":
    main()
