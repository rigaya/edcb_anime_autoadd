"""
しょぼいカレンダー APIクライアント。

APIは常に XML を返す（json=1 は無効）。
Range による日時絞り込みは使えないため、以下の方式を採用:
  - タイトル取得: TID=* で全タイトルを取得し Python 側でシーズン絞り込み
  - 放映時刻取得: ProgLookup&TID=<list> で特定タイトルの放映スケジュールを取得
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from datetime import datetime

import requests

SYOBOCAL_API = "https://cal.syoboi.jp/db.php"

# Cat=10 がアニメ/特撮カテゴリ
CAT_ANIME = "10"

# 各シーズンの開始月
_SEASON_START_MONTH = {
    "winter": 1,
    "spring": 4,
    "summer": 7,
    "autumn": 10,
}


def _xml_items(text: str, container_tag: str, item_tag: str) -> list[dict]:
    root = ET.fromstring(text)
    container = root.find(container_tag)
    if container is None:
        return []
    return [
        {child.tag: (child.text or "").strip() for child in item}
        for item in container.findall(item_tag)
    ]


class SyobocalClient:
    def get_titles_for_season(self, year: int, season: str) -> list[dict]:
        """
        指定シーズンのアニメタイトル一覧をしょぼいカレンダーから取得する。

        TID=* で全タイトルを取得して Python 側でフィルタリングする。
        Cat=10（アニメ/特撮）で FirstYear=year かつ FirstMonth がシーズン開始月の
        ものを返す。

        Returns:
            TitleItemsリスト。各要素は辞書:
              TID, Title, ShortTitle, Cat, FirstYear, FirstMonth, etc.
        """
        resp = requests.get(
            SYOBOCAL_API,
            params={
                "Command": "TitleLookup",
                "TID": "*",
                "Fields": "TID,Title,ShortTitle,Cat,FirstYear,FirstMonth,FirstEndYear,FirstEndMonth",
            },
            timeout=60,
        )
        resp.raise_for_status()
        all_titles = _xml_items(resp.text, "TitleItems", "TitleItem")

        start_month = _SEASON_START_MONTH[season]
        # 同じシーズンに開始した全作品（月が season の範囲）を収集する
        # 例: spring = 4,5,6月開始
        season_months = {start_month, start_month + 1, start_month + 2}

        filtered = []
        for t in all_titles:
            if t.get("Cat") != CAT_ANIME:
                continue
            if t.get("FirstYear") != str(year):
                continue
            try:
                first_month = int(t.get("FirstMonth") or "0")
            except ValueError:
                continue
            if first_month in season_months:
                filtered.append(t)
        return filtered

    def get_programs_for_tids(self, tids: list[str]) -> list[dict]:
        """
        指定 TID リストの放映スケジュールを取得する。
        朝帯フィルタに使用する最早放映時刻を調べるために使う。

        Returns:
            ProgItemsリスト。各要素は辞書:
              TID, ChID, StTime ("YYYY-MM-DD HH:MM:SS"), EdTime, etc.
        """
        if not tids:
            return []
        # 100件ずつ分割してリクエスト
        all_progs: list[dict] = []
        chunk_size = 100
        for i in range(0, len(tids), chunk_size):
            chunk = tids[i : i + chunk_size]
            resp = requests.get(
                SYOBOCAL_API,
                params={
                    "Command": "ProgLookup",
                    "TID": ",".join(chunk),
                    "days": "365",  # 一年分のスケジュールを取得
                },
                timeout=60,
            )
            resp.raise_for_status()
            all_progs.extend(_xml_items(resp.text, "ProgItems", "ProgItem"))
        return all_progs

    def get_titles_by_tids(self, tids: list[str]) -> list[dict]:
        """
        TIDリストに対応するタイトル情報を取得する。
        （後方互換性のために残す。通常は get_titles_for_season を使う）
        """
        if not tids:
            return []
        all_titles: list[dict] = []
        chunk_size = 100
        for i in range(0, len(tids), chunk_size):
            chunk = tids[i : i + chunk_size]
            resp = requests.get(
                SYOBOCAL_API,
                params={"Command": "TitleLookup", "TID": ",".join(chunk)},
                timeout=30,
            )
            resp.raise_for_status()
            all_titles.extend(_xml_items(resp.text, "TitleItems", "TitleItem"))
        return all_titles

    def earliest_program_by_tid(
        self, programs: list[dict]
    ) -> dict[str, dict]:
        """
        プログラムリストからTIDごとの最早放送エントリを返す。

        Returns:
            {TID: prog_dict}
        """
        result: dict[str, dict] = {}
        for prog in programs:
            tid = prog.get("TID", "")
            st = prog.get("StTime", "")
            if not tid or not st:
                continue
            if tid not in result or st < result[tid].get("StTime", ""):
                result[tid] = prog
        return result

    def parse_sttime(self, st_str: str) -> datetime | None:
        """StTime文字列をdatetimeに変換する。"""
        try:
            return datetime.strptime(st_str, "%Y-%m-%d %H:%M:%S")
        except ValueError:
            return None
