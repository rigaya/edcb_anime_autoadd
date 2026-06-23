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
from matcher import match_to_syobocal
from syobocal import SyobocalClient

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
    syobocal = SyobocalClient()
    edcb = EDCBClient(config["edcb"]["host"], config["edcb"]["port"])

    morning_cutoff: int = config.get("filter", {}).get("morning_cutoff_hour", 11)
    keyword_overrides: dict[str, str] = config.get("keyword_overrides") or {}
    exclude_titles: list[str] = config.get("exclude_titles") or []
    exclude_service_names: list[str] = config.get("exclude_service_names") or []
    bat_file: str = config["recording"]["bat_file"]
    file_name_macro: str = config["recording"]["file_name_macro"]

    # ---------------------------------------------------------------- #
    # 1. Annict からアニメ一覧取得
    # ---------------------------------------------------------------- #
    print("\n[1/5] Annictからアニメ一覧を取得中...")
    works = annict.get_tv_works(year, season)
    print(f"      {len(works)}件取得")

    # ---------------------------------------------------------------- #
    # 2. syobocal からシーズンタイトル一覧取得
    # ---------------------------------------------------------------- #
    print("[2/5] しょぼいカレンダーからシーズンタイトルを取得中...")
    syobo_titles = syobocal.get_titles_for_season(year, season)
    print(f"      {len(syobo_titles)}タイトル取得")

    # ---------------------------------------------------------------- #
    # 3. EDCB サービス一覧取得
    # ---------------------------------------------------------------- #
    print("[3/5] EDCBサービス一覧を取得中...")
    all_services = edcb.get_services()
    if exclude_service_names:
        all_services = [
            s for s in all_services
            if not any(pat in s["service_name"] for pat in exclude_service_names)
        ]
    terrestrial = [s for s in all_services if s["onid"] >= 32000]
    bs = [s for s in all_services if s["onid"] == 4]
    print(f"      地デジ: {len(terrestrial)}サービス / BS: {len(bs)}サービス (計{len(all_services)})")

    # ---------------------------------------------------------------- #
    # 4. 既存キーワード一覧取得（重複チェック用）
    # ---------------------------------------------------------------- #
    print("[4/5] 既存キーワード一覧を取得中...")
    existing_adds = edcb.get_existing_auto_adds()
    print(f"      既存: {len(existing_adds)}件")
    all_service_keys = {s["key"] for s in all_services}

    # ---------------------------------------------------------------- #
    # 5. 各アニメを処理
    # ---------------------------------------------------------------- #
    syobo_available = len(syobo_titles) > 0
    if not syobo_available:
        print("[5/5] しょぼいカレンダーに当クールのデータがないため、Annictタイトルを直接使用します。")
        print("      ※ 朝帯フィルタは適用されません。")
    else:
        print("[5/5] Annict↔しょぼいカレンダーのマッチングを実行中...")

    # 5a. まず全タイトルをマッチングして対象TIDを収集
    matched: list[tuple[str, dict]] = []   # (annict_title, syobo_entry)
    no_match_titles: list[str] = []        # syobocalにマッチしなかったAnnictタイトル
    skip_exclude: list[str] = []

    for work in works:
        annict_title: str = work["title"]

        if any(ex in annict_title for ex in exclude_titles):
            skip_exclude.append(annict_title)
            continue

        if syobo_available:
            syobo_entry, _score = match_to_syobocal(annict_title, syobo_titles)
            if syobo_entry is None:
                no_match_titles.append(annict_title)
                continue
            matched.append((annict_title, syobo_entry))
        else:
            # syobocalデータなし: ダミーエントリでAnnictタイトルをそのまま使う
            matched.append((annict_title, {"Title": annict_title, "TID": ""}))

    # 5b. マッチしたTIDの放映スケジュールをまとめて取得（朝帯フィルタ用）
    matched_tids = [str(e.get("TID", "")) for _, e in matched if e.get("TID")]
    if syobo_available:
        print(f"      マッチ: {len(matched)}件 / 未マッチ: {len(no_match_titles)}件")
        print("      放映スケジュールを取得中...")
    programs = syobocal.get_programs_for_tids(matched_tids) if matched_tids else []
    earliest_by_tid = syobocal.earliest_program_by_tid(programs)

    # 5c. 朝帯フィルタ・重複チェック・キーワード決定
    # (annict_title, syobo_title, keyword, via_syobocal)
    to_register: list[tuple[str, str, str, bool]] = []
    # (annict_title, keyword, entry_id, missing_services)
    to_update: list[tuple[str, str, int, set[str]]] = []
    skip_morning: list[str] = []
    skip_duplicate: list[tuple[str, str]] = []

    def _process_entry(
        annict_title: str, syobo_entry: dict, apply_morning: bool, via_syobocal: bool
    ) -> None:
        tid = str(syobo_entry.get("TID", ""))

        if apply_morning and tid:
            prog = earliest_by_tid.get(tid)
            if prog:
                st = syobocal.parse_sttime(prog.get("StTime", ""))
                if st is not None and 6 <= st.hour < morning_cutoff:
                    skip_morning.append(annict_title)
                    return

        syobo_title: str = syobo_entry.get("Title", annict_title)
        keyword = keyword_overrides.get(annict_title) or extract_keyword(syobo_title)

        if keyword in existing_adds:
            existing = existing_adds[keyword]
            missing = all_service_keys - existing["services"]
            if missing:
                to_update.append((annict_title, keyword, existing["id"], missing))
            else:
                skip_duplicate.append((annict_title, keyword))
            return

        to_register.append((annict_title, syobo_title, keyword, via_syobocal))

    for annict_title, syobo_entry in matched:
        _process_entry(annict_title, syobo_entry, apply_morning=syobo_available, via_syobocal=syobo_available)

    # syobocalデータがある場合: 未マッチは警告のみ（朝帯フィルタ不明のため自動登録しない）
    # syobocalデータが0件の場合: 全Annictタイトルが matched に入っているため no_match_titles は空

    # ---------------------------------------------------------------- #
    # 結果表示
    # ---------------------------------------------------------------- #
    sep = "\n  "
    print("\n" + "━" * 60)

    print(f"【登録予定】 {len(to_register)}件  [全{len(all_services)}サービス]")
    for annict_title, syobo_title, keyword, via_syobocal in to_register:
        suffix = "" if via_syobocal else "  [syobocal未登録]"
        if annict_title != syobo_title:
            # syobocalでタイトルが異なっていた場合
            print(f"  {annict_title}  →  \"{keyword}\"  (syobocal: \"{syobo_title}\"){suffix}")
        elif keyword != annict_title:
            # キーワード抽出で短縮されている場合
            print(f"  {annict_title}  →  \"{keyword}\"{suffix}")
        else:
            # 変換なし
            print(f"  {annict_title}{suffix}")

    if skip_morning:
        print(f"\n【スキップ: 朝帯 (~{morning_cutoff}:00)】 {len(skip_morning)}件")
        print(sep + sep.join(skip_morning))

    if to_update:
        print(f"\n【サービス更新予定】 {len(to_update)}件  (既存キーワードに未対象サービスを追加)")
        for annict_title, kw, _eid, missing in to_update:
            print(f'  {annict_title}  (既存: "{kw}", 追加: {len(missing)}サービス)')

    if skip_duplicate:
        print(f"\n【スキップ: 重複（サービス変更なし）】 {len(skip_duplicate)}件")
        for annict_title, kw in skip_duplicate:
            print(f'  {annict_title}  (既存: "{kw}")')

    if skip_exclude:
        print(f"\n【スキップ: 除外リスト】 {len(skip_exclude)}件")
        print(sep + sep.join(skip_exclude))

    if no_match_titles:
        print(f"\n【警告: syobocalマッチ失敗】 {len(no_match_titles)}件  ※朝帯フィルタ不明のため未登録")
        print(sep + sep.join(no_match_titles))
        print("  → config.yaml の keyword_overrides で手動キーワード指定、または exclude_titles に追加してください。")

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

    total = len(to_register) + len(to_update)
    print(f"\n{len(to_register)}件を新規登録 / {len(to_update)}件を更新します。続行しますか？ [y/N] ", end="", flush=True)
    if input().strip().lower() != "y":
        print("キャンセルしました。")
        return

    ok = 0
    errors = 0
    for annict_title, syobo_title, keyword, _via in to_register:
        try:
            edcb.add_keyword(keyword, all_services, bat_file, file_name_macro)
            print(f'  [新規OK] "{keyword}"')
            ok += 1
        except Exception as exc:
            print(f'  [ERROR]  "{keyword}": {exc}')
            errors += 1

    for annict_title, keyword, entry_id, _missing in to_update:
        try:
            edcb.update_keyword_services(entry_id, keyword, all_services, bat_file, file_name_macro)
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
