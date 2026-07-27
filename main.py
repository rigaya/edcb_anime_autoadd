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
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from typing import NoReturn

import requests
import yaml

from annict import AnnictClient
from edcb import EDCBClient
from kw_extract import extract_keyword

# 外部サービスとの通信、および応答の解析で発生しうる例外
API_ERRORS = (requests.RequestException, ET.ParseError, RuntimeError)

# ------------------------------------------------------------------ #
# クール定義
# ------------------------------------------------------------------ #

SEASON_JP: dict[str, str] = {
    "winter": "冬",
    "spring": "春",
    "summer": "夏",
    "autumn": "秋",
}

NETWORK_LABELS: dict[str, str] = {
    "terrestrial": "地デジ",
    "bs": "BS",
    "cs": "CS",
}


class ConfigError(ValueError):
    """設定ファイルの内容が不正な場合のエラー。"""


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

def load_config(path: str) -> object:
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def validate_config(value: object) -> dict:
    """設定値を検証し、利用可能な辞書として返す。"""
    if not isinstance(value, dict):
        raise ConfigError("設定ファイルのルートはマッピングにしてください")
    config = value

    def require_mapping(name: str) -> dict:
        item = config.get(name)
        if not isinstance(item, dict):
            raise ConfigError(f"{name} はマッピングで指定してください")
        return item

    def require_string(container: dict, name: str, path: str) -> str:
        item = container.get(name)
        if not isinstance(item, str) or not item.strip():
            raise ConfigError(f"{path} は空でない文字列で指定してください")
        return item

    token = require_string(config, "annict_token", "annict_token")
    if token == "YOUR_ANNICT_TOKEN":
        raise ConfigError("annict_token を実際のAnnictトークンへ変更してください")

    edcb = require_mapping("edcb")
    require_string(edcb, "host", "edcb.host")
    port = edcb.get("port")
    if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
        raise ConfigError("edcb.port は1～65535の整数で指定してください")

    recording = config.get("recording", {})
    if not isinstance(recording, dict):
        raise ConfigError("recording はマッピングで指定してください")
    preset_id = recording.get("preset_id", 0)
    if isinstance(preset_id, bool) or not isinstance(preset_id, int) or preset_id < 0:
        raise ConfigError("recording.preset_id は0以上の整数で指定してください")

    services = config.get("services", {})
    if not isinstance(services, dict):
        raise ConfigError("services はマッピングで指定してください")
    networks = services.get("networks", ["terrestrial", "bs"])
    if not isinstance(networks, list) or not networks:
        raise ConfigError("services.networks は1件以上のリストで指定してください")
    if any(not isinstance(item, str) for item in networks):
        raise ConfigError("services.networks の各要素は文字列で指定してください")
    unknown_networks = set(networks) - set(NETWORK_LABELS)
    if unknown_networks:
        raise ConfigError(
            "services.networks に未対応の値があります: "
            + ", ".join(sorted(unknown_networks))
        )

    overrides = config.get("keyword_overrides", {})
    if not isinstance(overrides, dict) or any(
        not isinstance(key, str)
        or not key.strip()
        or not isinstance(keyword, str)
        or not keyword.strip()
        for key, keyword in overrides.items()
    ):
        raise ConfigError(
            "keyword_overrides は空でないタイトルとキーワードのマッピングで指定してください"
        )

    for name in ("exclude_titles", "exclude_service_names"):
        items = config.get(name, [])
        if not isinstance(items, list) or any(
            not isinstance(item, str) or not item.strip() for item in items
        ):
            raise ConfigError(f"{name} は空でない文字列のリストで指定してください")

    return config


def _abort(message: str, exc: Exception) -> NoReturn:
    """外部サービスとの通信に失敗した場合、原因を示して中断する。"""
    print(f"\n[ERROR] {message}", file=sys.stderr)
    print(f"        {type(exc).__name__}: {exc}", file=sys.stderr)
    sys.exit(2)


def _verify_keywords(
    edcb: EDCBClient,
    services: list[dict],
    targets: list[tuple[str, dict, dict | None]],
) -> None:
    """
    各キーワードが実際にEDCBのEPGへヒットするか照合して表示する。

    Args:
        targets: (キーワード, 録画設定, 検索設定) のリスト。
                 検索設定がNoneの場合は新規登録時と同じ既定条件で照合する。
    """
    print(f"\n[検証] 登録キーワードをEPGと照合中... (計{len(targets)}件)")
    no_hit: list[str] = []
    failed = 0
    for keyword, rec_setting, search_setting in targets:
        try:
            total, names = edcb.search_events(
                keyword, services, rec_setting, search_setting
            )
        except API_ERRORS as exc:
            print(f'  [ERROR]  "{keyword}": {type(exc).__name__}: {exc}')
            failed += 1
            continue
        sample = f"  ({names[0]})" if names else ""
        print(f'  {total:4d}件  "{keyword}"{sample}')
        if total == 0:
            no_hit.append(keyword)

    print("━" * 60)
    if no_hit:
        print(f"【警告: EPGにヒットしないキーワード】 {len(no_hit)}件")
        for keyword in no_hit:
            print(f'  "{keyword}"')
        print("  → キーワードが実際の番組名と一致していない可能性があります。")
        print("  → keyword_overrides で調整してください。")
        print(
            "  → EDCBのEPGは通常8日程度先までしか保持しないため、"
            "クール開始前は新番組が0件になります。"
        )
    elif not failed:
        print("すべてのキーワードがEPGにヒットしました。")


def _service_label(service: dict) -> str:
    name = service["service_name"] or "名称なし"
    return f"[{NETWORK_LABELS[service['network_type']]}] {name} ({service['key']})"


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
        "--verify",
        action="store_true",
        help="登録せず、各キーワードがEPGで何件ヒットするか照合する",
    )
    parser.add_argument(
        "--yes",
        action="store_true",
        help="確認プロンプトを省略する（--execute と併用、無人実行向け）",
    )
    parser.add_argument(
        "--config",
        default="config.yaml",
        help="設定ファイルパス (デフォルト: config.yaml)",
    )
    args = parser.parse_args()

    if (args.year is None) != (args.season is None):
        parser.error("--year と --season は同時に指定してください")
    if args.year is not None and args.year < 1900:
        parser.error("--year は1900以上で指定してください")
    if args.yes and not args.execute:
        parser.error("--yes は --execute と同時に指定してください")
    if args.verify and args.execute:
        parser.error("--verify と --execute は同時に指定できません")

    try:
        config = validate_config(load_config(args.config))
    except (OSError, yaml.YAMLError, ConfigError) as exc:
        print(f"[ERROR] 設定ファイルを読み込めません: {exc}", file=sys.stderr)
        sys.exit(2)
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
    edcb_label = f"{config['edcb']['host']}:{config['edcb']['port']}"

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
    try:
        works = annict.get_tv_works(year, season)
    except API_ERRORS as exc:
        _abort(
            "Annictからアニメ一覧を取得できません。"
            "annict_token とネットワーク接続を確認してください。",
            exc,
        )
    print(f"      {len(works)}件取得")

    # ---------------------------------------------------------------- #
    # 2. EDCB サービス一覧取得
    # ---------------------------------------------------------------- #
    print("[2/4] EDCBサービス一覧を取得中...")
    try:
        candidate_services = edcb.get_services(network_types)
    except API_ERRORS as exc:
        _abort(
            f"EDCB ({edcb_label}) へ接続できません。EpgTimerSrv.ini の "
            "EnableHttpSrv / HttpPort / HttpAccessControlList を確認してください。",
            exc,
        )
    if exclude_service_names:
        excluded_services = [
            service
            for service in candidate_services
            if any(
                pattern in service["service_name"]
                for pattern in exclude_service_names
            )
        ]
    else:
        excluded_services = []
    excluded_keys = {service["key"] for service in excluded_services}
    all_services = [
        service
        for service in candidate_services
        if service["key"] not in excluded_keys
    ]
    if not all_services:
        print(
            "\n[ERROR] 対象サービスが0件です。EDCBのサービス一覧と除外設定を確認してください。",
            file=sys.stderr,
        )
        sys.exit(2)
    counts = [
        f"{NETWORK_LABELS[kind]}: "
        f"{sum(s['network_type'] == kind for s in all_services)}サービス"
        for kind in ("terrestrial", "bs", "cs")
        if kind in network_types
    ]
    print(f"      {' / '.join(counts)} (計{len(all_services)})")
    print("      対象サービス:")
    for service in all_services:
        print(f"        - {_service_label(service)}")
    if excluded_services:
        print(f"      除外サービス ({len(excluded_services)}件):")
        for service in excluded_services:
            print(f"        - {_service_label(service)}")

    try:
        recording_preset = edcb.get_recording_preset(recording_preset_id)
    except API_ERRORS as exc:
        _abort(
            f"EDCB ({edcb_label}) から録画プリセットを取得できません。",
            exc,
        )
    print(
        f"      録画プリセット: {recording_preset['name']} "
        f"(ID: {recording_preset['id']})"
    )

    # ---------------------------------------------------------------- #
    # 3. 既存キーワード一覧取得（重複チェック用）
    # ---------------------------------------------------------------- #
    print("[3/4] 既存キーワード一覧を取得中...")
    try:
        existing_adds = edcb.get_existing_auto_adds()
    except API_ERRORS as exc:
        _abort(
            f"EDCB ({edcb_label}) から既存キーワード一覧を取得できません。",
            exc,
        )
    existing_count = sum(len(entries) for entries in existing_adds.values())
    print(f"      既存: {existing_count}件 ({len(existing_adds)}キーワード)")
    all_service_keys = {s["key"] for s in all_services}
    service_names_by_key = {
        service["key"]: _service_label(service) for service in all_services
    }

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
    skip_ambiguous: list[tuple[str, str, list[dict]]] = []
    # (annict_title, keyword, 先にそのキーワードを確定したタイトル)
    skip_collision: list[tuple[str, str, str]] = []
    invalid_keywords: list[str] = []
    # キーワード -> 先にそのキーワードを確定したAnnictタイトル
    keyword_owner: dict[str, str] = {}
    # --verify 用: (キーワード, 録画設定, 検索設定)
    verify_targets: list[tuple[str, dict, dict | None]] = []

    for work in works:
        annict_title: str = work["title"]

        if any(ex in annict_title for ex in exclude_titles):
            skip_exclude.append(annict_title)
            continue

        keyword = keyword_overrides.get(annict_title) or extract_keyword(
            annict_title
        )
        if not keyword.strip():
            invalid_keywords.append(annict_title)
            continue

        # 同一クール内で別作品と同じキーワードになった場合は、先行作品の1件へまとめる。
        # 同じandKeyの自動予約を増やしても録画対象は変わらず、
        # 次回実行時に更新先を一意に決められなくなるため。
        owner = keyword_owner.get(keyword)
        if owner is not None:
            skip_collision.append((annict_title, keyword, owner))
            continue
        keyword_owner[keyword] = annict_title

        if keyword in existing_adds:
            entries = existing_adds[keyword]
            if len(entries) > 1:
                skip_ambiguous.append((annict_title, keyword, entries))
                continue
            existing = entries[0]
            # 既存予約は実際に登録されている条件でEPGを照合する
            verify_targets.append(
                (keyword, existing["rec_setting"], existing["search_setting"])
            )
            missing = all_service_keys - existing["services"]
            if missing:
                to_update.append((annict_title, keyword, existing, missing))
            else:
                skip_duplicate.append((annict_title, keyword))
            continue

        to_register.append((annict_title, keyword))
        verify_targets.append((keyword, recording_preset["rec_setting"], None))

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
            print(f'  {annict_title}  (既存: "{kw}")')
            for key in sorted(missing):
                print(f"    + {service_names_by_key[key]}")

    if skip_ambiguous:
        print(f"\n【警告: 同一キーワードの既存予約が複数】 {len(skip_ambiguous)}件")
        for annict_title, kw, entries in skip_ambiguous:
            ids = ", ".join(str(entry["id"]) for entry in entries)
            print(f'  {annict_title}  (キーワード: "{kw}", 予約ID: {ids})')
        print("  → 更新先を一意に決められないため、自動更新しません。")

    if skip_collision:
        print(f"\n【警告: 別作品と同じキーワード】 {len(skip_collision)}件")
        for annict_title, kw, owner in skip_collision:
            print(f'  {annict_title}  →  "{kw}"  (先行: {owner})')
        print("  → 重複登録を避けるため、先行作品の1件にまとめます。")
        print("  → 分けたい場合は keyword_overrides でキーワードを指定してください。")

    if skip_duplicate:
        print(f"\n【スキップ: 重複（サービス変更なし）】 {len(skip_duplicate)}件")
        for annict_title, kw in skip_duplicate:
            print(f'  {annict_title}  (既存: "{kw}")')

    if skip_exclude:
        print(f"\n【スキップ: 除外リスト】 {len(skip_exclude)}件")
        print(sep + sep.join(skip_exclude))

    if invalid_keywords:
        print(f"\n【エラー: キーワードが空】 {len(invalid_keywords)}件")
        print(sep + sep.join(invalid_keywords))

    print("━" * 60)

    if invalid_keywords:
        print("\n[ERROR] 空のキーワードがあるため処理を中断します。", file=sys.stderr)
        sys.exit(2)

    if args.verify:
        _verify_keywords(edcb, all_services, verify_targets)
        return

    # ---------------------------------------------------------------- #
    # 登録実行 or ドライラン終了
    # ---------------------------------------------------------------- #
    if not to_register and not to_update:
        print("\n登録・更新対象がありません。")
        return

    if dry_run:
        print(f"\n[ドライラン] 実際に登録するには --execute を付けて実行してください。")
        return

    summary = f"{len(to_register)}件を新規登録 / {len(to_update)}件を更新"
    if args.yes:
        print(f"\n{summary}します。（--yes 指定のため確認を省略）")
    else:
        print(f"\n{summary}します。続行しますか？ [y/N] ", end="", flush=True)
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
