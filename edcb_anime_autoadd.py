"""edcb_anime_autoadd: クールごとにEDCBへアニメキーワード自動予約を登録する。

このファイルはPython 3.11以降の標準ライブラリだけで動作する単一ファイル版です。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import tomllib
from datetime import datetime, timedelta
from typing import NoReturn
from urllib.error import HTTPError, URLError


class _HTTPResponse:
    """urllibの応答を、既存コードが使う最小限の応答形式へ合わせる。"""

    def __init__(self, status: int, body: bytes) -> None:
        self.status_code = status
        self.text = body.decode("utf-8")

    def json(self) -> object:
        return json.loads(self.text)

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise HTTPError("", self.status_code, self.text, {}, None)


# urllibの既定User-Agent（Python-urllib/x.y）はAnnict前段のCloudflareに
# error 1010 で拒否されるため、必ず自前の名前を送る
_USER_AGENT = "edcb_anime_autoadd/1.0"


def _http_request(
    url: str,
    *,
    method: str,
    headers: dict[str, str] | None = None,
    data: bytes | None = None,
    timeout: int,
) -> _HTTPResponse:
    request_headers = {"User-Agent": _USER_AGENT, **(headers or {})}
    request = urllib.request.Request(
        url,
        data=data,
        headers=request_headers,
        method=method,
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return _HTTPResponse(response.status, response.read())


def _http_get(
    url: str,
    *,
    headers: dict[str, str] | None = None,
    timeout: int,
) -> _HTTPResponse:
    return _http_request(url, method="GET", headers=headers, timeout=timeout)


def _http_post(
    url: str,
    *,
    headers: dict[str, str] | None = None,
    json_body: object | None = None,
    data: list[tuple[str, str]] | None = None,
    timeout: int,
) -> _HTTPResponse:
    request_headers = dict(headers or {})
    if json_body is not None:
        body = json.dumps(json_body).encode("utf-8")
        request_headers.setdefault("Content-Type", "application/json")
    elif data is not None:
        body = urllib.parse.urlencode(data).encode("utf-8")
        request_headers.setdefault(
            "Content-Type", "application/x-www-form-urlencoded"
        )
    else:
        body = None
    return _http_request(
        url,
        method="POST",
        headers=request_headers,
        data=body,
        timeout=timeout,
    )


ANNICT_GRAPHQL_URL = "https://api.annict.com/graphql"

_QUERY = """
query SearchWorks($seasons: [String!]!, $after: String) {
  searchWorks(
    seasons: $seasons
    orderBy: { field: WATCHERS_COUNT, direction: DESC }
    first: 100
    after: $after
  ) {
    nodes {
      annictId
      title
      media
      seasonYear
      seasonName
    }
    pageInfo {
      hasNextPage
      endCursor
    }
  }
}
"""


class AnnictClient:
    def __init__(self, token: str) -> None:
        self._headers = {"Authorization": f"Bearer {token}"}

    def get_tv_works(self, year: int, season: str) -> list[dict]:
        """
        指定クールのTVアニメ一覧を取得する。

        Args:
            year:   クール年 (例: 2025)
            season: "spring" / "summer" / "autumn" / "winter"

        Returns:
            Annictのwork辞書リスト (media == "TV" のみ)
        """
        season_str = f"{year}-{season}"
        works: list[dict] = []
        cursor: str | None = None

        while True:
            variables: dict = {"seasons": [season_str]}
            if cursor:
                variables["after"] = cursor

            resp = _http_post(
                ANNICT_GRAPHQL_URL,
                headers=self._headers,
                json_body={"query": _QUERY, "variables": variables},
                timeout=30,
            )
            resp.raise_for_status()
            body = resp.json()

            if "errors" in body:
                raise RuntimeError(f"Annict GraphQL error: {body['errors']}")

            page = body["data"]["searchWorks"]
            for w in page["nodes"]:
                if w.get("media") == "TV":
                    works.append(w)

            page_info = page["pageInfo"]
            if not page_info["hasNextPage"]:
                break
            cursor = page_info["endCursor"]

        return works

# アニメ/特撮 (ARIB content_nibble 0x7FF = 2047)
_ANIME_CONTENT = "2047"
SUPPORTED_NETWORK_TYPES = {"terrestrial", "bs", "cs"}


def _network_type(onid: int) -> str | None:
    if 0x7880 <= onid <= 0x7FE8:
        return "terrestrial"
    if onid == 4:
        return "bs"
    if onid in {6, 7, 10}:
        return "cs"
    return None


def _parse_xml(text: str) -> ET.Element:
    return ET.fromstring(text)


def _is_enabled(parent: ET.Element, name: str) -> bool:
    return parent.findtext(name) == "1"


def _normalize_preset_name(name: str) -> str:
    """プリセット名を照合用に正規化する（全角半角・大文字小文字・前後空白の揺れを吸収）。"""
    return unicodedata.normalize("NFKC", name).strip().casefold()


# 既定プリセット（ID 0）の名前は、EpgTimerの画面上は「デフォルト」だが、
# HTTPサーバーが返すのは "Default"。利用者がどちらで書いても通るようにする。
_PRESET_NAME_ALIASES = (("デフォルト", "Default"),)


def _preset_name_candidates(name: str) -> list[set[str]]:
    """
    プリセット名の照合候補を優先順に返す（正規化済み）。

    まず指定どおりの名前で探し、見つからなければ別表記を試す。
    """
    normalized = _normalize_preset_name(name)
    candidates = [{normalized}]
    for group in _PRESET_NAME_ALIASES:
        aliases = {_normalize_preset_name(alias) for alias in group}
        if normalized in aliases:
            candidates.append(aliases - {normalized})
    return candidates


def _parse_rec_setting(parent: ET.Element) -> dict:
    rs = parent.find("recsetting")
    if rs is None:
        raise RuntimeError("EDCBの録画設定を解析できませんでした")

    def parse_folders(container_name: str) -> list[dict]:
        container = rs.find(container_name)
        if container is None:
            return []
        return [
            {
                "recFolder": item.findtext("recFolder") or "",
                "writePlugIn": item.findtext("writePlugIn") or "",
                "recNamePlugIn": item.findtext("recNamePlugIn") or "",
            }
            for item in container.findall("recFolderInfo")
        ]

    return {
        "recEnabled": _is_enabled(rs, "recEnabled"),
        "recMode": int(rs.findtext("recMode") or "1"),
        "priority": int(rs.findtext("priority") or "2"),
        "tuijyuuFlag": _is_enabled(rs, "tuijyuuFlag"),
        "serviceMode": int(rs.findtext("serviceMode") or "0"),
        "pittariFlag": _is_enabled(rs, "pittariFlag"),
        "batFilePath": rs.findtext("batFilePath") or "",
        "recFolderList": parse_folders("recFolderList"),
        "suspendMode": int(rs.findtext("suspendMode") or "0"),
        "rebootFlag": _is_enabled(rs, "rebootFlag"),
        "useMargineFlag": _is_enabled(rs, "useMargineFlag"),
        "startMargine": int(rs.findtext("startMargine") or "0"),
        "endMargine": int(rs.findtext("endMargine") or "0"),
        "continueRecFlag": _is_enabled(rs, "continueRecFlag"),
        "partialRecFlag": int(rs.findtext("partialRecFlag") or "0"),
        "tunerID": int(rs.findtext("tunerID") or "0"),
        "partialRecFolder": parse_folders("partialRecFolder"),
    }


def _parse_search_setting(ss: ET.Element) -> dict:
    services = {
        f"{item.findtext('onid')}-{item.findtext('tsid')}-{item.findtext('sid')}"
        for item in ss.findall("serviceList")
        if item.findtext("onid") and item.findtext("tsid") and item.findtext("sid")
    }
    return {
        "disableFlag": _is_enabled(ss, "disableFlag"),
        "caseFlag": _is_enabled(ss, "caseFlag"),
        "andKey": ss.findtext("andKey") or "",
        "notKey": ss.findtext("notKey") or "",
        "note": ss.findtext("note") or "",
        "regExpFlag": _is_enabled(ss, "regExpFlag"),
        "titleOnlyFlag": _is_enabled(ss, "titleOnlyFlag"),
        "aimaiFlag": _is_enabled(ss, "aimaiFlag"),
        "notContetFlag": _is_enabled(ss, "notContetFlag"),
        "notDateFlag": _is_enabled(ss, "notDateFlag"),
        "freeCAFlag": int(ss.findtext("freeCAFlag") or "0"),
        "chkRecEnd": _is_enabled(ss, "chkRecEnd"),
        "chkRecDay": int(ss.findtext("chkRecDay") or "6"),
        "chkRecNoService": _is_enabled(ss, "chkRecNoService"),
        "chkDurationMin": int(ss.findtext("chkDurationMin") or "0"),
        "chkDurationMax": int(ss.findtext("chkDurationMax") or "0"),
        "contentList": [
            int(item.findtext("content_nibble") or "0")
            for item in ss.findall("contentList")
        ],
        "dateList": [
            {
                name: int(item.findtext(name) or "0")
                for name in (
                    "startDayOfWeek",
                    "startHour",
                    "startMin",
                    "endDayOfWeek",
                    "endHour",
                    "endMin",
                )
            }
            for item in ss.findall("dateList")
        ],
        "services": services,
    }


def _append_flag(data: list[tuple[str, str]], name: str, enabled: bool) -> None:
    if enabled:
        data.append((name, "1"))


def _append_rec_setting(
    data: list[tuple[str, str]], rec_setting: dict
) -> None:
    _append_flag(data, "recEnabled", rec_setting["recEnabled"])
    data.extend(
        [
            ("recMode", str(rec_setting["recMode"])),
            ("priority", str(rec_setting["priority"])),
            ("suspendMode", str(rec_setting["suspendMode"])),
            ("tunerID", str(rec_setting["tunerID"])),
            ("partialRecFlag", str(rec_setting["partialRecFlag"])),
        ]
    )
    for name in (
        "tuijyuuFlag",
        "pittariFlag",
        "rebootFlag",
        "continueRecFlag",
    ):
        _append_flag(data, name, rec_setting[name])

    service_mode = rec_setting["serviceMode"]
    if service_mode == 0:
        data.append(("serviceMode", "1"))
    else:
        _append_flag(data, "serviceMode_1", bool(service_mode & 16))
        _append_flag(data, "serviceMode_2", bool(service_mode & 32))

    if rec_setting["useMargineFlag"]:
        data.extend(
            [
                ("startMargin", str(rec_setting["startMargine"])),
                ("endMargin", str(rec_setting["endMargine"])),
            ]
        )
    else:
        data.append(("useDefMarginFlag", "1"))

    bat_file, separator, bat_tag = rec_setting["batFilePath"].partition("*")
    data.extend(
        [
            ("batFilePath", bat_file),
            ("batFileTag", bat_tag if separator else ""),
        ]
    )

    def append_folders(folders: list[dict], partial: bool = False) -> None:
        prefix = "partial" if partial else ""
        for folder in folders:
            plugin, separator, macro = folder["recNamePlugIn"].partition("?")
            data.extend(
                [
                    (f"{prefix}recFolder", folder["recFolder"]),
                    (f"{prefix}writePlugIn", folder["writePlugIn"]),
                    (f"{prefix}recNamePlugIn", plugin),
                    (f"{prefix}recName", macro if separator else ""),
                ]
            )

    append_folders(rec_setting["recFolderList"])
    append_folders(rec_setting["partialRecFolder"], partial=True)


def _build_auto_add_data(
    keyword: str,
    service_keys: set[str],
    rec_setting: dict,
    search_setting: dict | None = None,
) -> list[tuple[str, str]]:
    if not service_keys:
        raise ValueError("対象サービスが0件の自動予約は登録できません")
    search = search_setting or {
        "disableFlag": False,
        "caseFlag": False,
        "notKey": "",
        "note": "",
        "regExpFlag": False,
        "titleOnlyFlag": True,
        "aimaiFlag": False,
        "notContetFlag": False,
        "notDateFlag": False,
        "freeCAFlag": 0,
        "chkRecEnd": False,
        "chkRecDay": 6,
        "chkRecNoService": False,
        "chkDurationMin": 0,
        "chkDurationMax": 0,
        "contentList": [int(_ANIME_CONTENT)],
        "dateList": [],
    }
    data: list[tuple[str, str]] = [
        ("andKey", keyword),
        ("notKey", search["notKey"]),
        ("note", search["note"]),
        ("freeCAFlag", str(search["freeCAFlag"])),
        ("chkRecDay", str(search["chkRecDay"])),
        ("chkDurationMin", str(search["chkDurationMin"])),
        ("chkDurationMax", str(search["chkDurationMax"])),
    ]
    for name in (
        "disableFlag",
        "caseFlag",
        "regExpFlag",
        "titleOnlyFlag",
        "aimaiFlag",
        "notContetFlag",
        "notDateFlag",
        "chkRecEnd",
        "chkRecNoService",
    ):
        _append_flag(data, name, search[name])
    for content in search["contentList"]:
        data.append(("contentList", str(content)))

    week = "日月火水木金土"
    date_values = []
    for item in search["dateList"]:
        date_values.append(
            f"{week[item['startDayOfWeek']]}-{item['startHour']:02d}:"
            f"{item['startMin']:02d}-{week[item['endDayOfWeek']]}-"
            f"{item['endHour']:02d}:{item['endMin']:02d}"
        )
    data.append(("dateList", ",".join(date_values)))
    for key in sorted(service_keys):
        data.append(("serviceList", key))

    _append_rec_setting(data, rec_setting)
    data.extend([("addchg", "1"), ("presetID", "65535")])
    return data


class EDCBClient:
    def __init__(self, host: str, port: int) -> None:
        self._base = f"http://{host}:{port}"
        self._ctok: dict[str, str] = {}

    # ------------------------------------------------------------------ #
    # CSRFトークン
    # ------------------------------------------------------------------ #

    # トークンの発行元EMWUIページと、その中から目的の宛先用を拾う正規表現。
    # ページは宛先ごとに別々のトークンを埋め込んでいるので、拾う場所を間違えると通らない
    _CTOK_SOURCES = {
        # 自動予約の編集フォームが持つ唯一のトークンがSetAutoAdd宛
        "SetAutoAdd": ("autoaddepginfo.html", r'name="ctok"[^>]*value="([^"]+)"'),
        # 検索ページは複数のトークンを持ち、SearchEvent宛は id="api" のもの
        "SearchEvent": ("search.html", r'id="api"[^>]*value="([^"]+)"'),
    }

    def _get_ctok(self, script: str) -> str:
        """
        指定APIへPOSTするためのCSRFトークンを取得する（1セッション内でキャッシュ）。

        EDCBのCSRFトークンは宛先スクリプト名を材料に生成されるため、宛先ごとに別物。
        違う宛先のトークンを送るとEDCB側がLuaのassertで落ち、
        HTTPレスポンス自体が壊れて BadStatusLine になる。
        """
        cached = self._ctok.get(script)
        if cached:
            return cached
        page, pattern = self._CTOK_SOURCES[script]
        resp = _http_get(f"{self._base}/EMWUI/{page}", timeout=10)
        resp.raise_for_status()
        m = re.search(pattern, resp.text)
        if not m:
            raise RuntimeError(
                f"EDCBのCSRFトークン（{script}用）を{page}から取得できませんでした"
            )
        self._ctok[script] = m.group(1)
        return self._ctok[script]

    # ------------------------------------------------------------------ #
    # サービス一覧
    # ------------------------------------------------------------------ #

    def get_services(
        self, network_types: set[str] | None = None
    ) -> list[dict]:
        """
        録画可能サービス一覧を取得する。

        指定されたネットワーク種別の通常サービス
        （service_type=1, partialReceptionFlag=0）のみ返す。

        Returns:
            [{"onid": int, "tsid": int, "sid": int,
              "service_name": str, "network_name": str, "key": "ONID-TSID-SID"}]
        """
        selected_networks = (
            {"terrestrial", "bs"} if network_types is None else network_types
        )
        unknown = selected_networks - SUPPORTED_NETWORK_TYPES
        if unknown:
            raise ValueError(
                f"未対応のネットワーク種別です: {', '.join(sorted(unknown))}"
            )

        resp = _http_get(f"{self._base}/api/EnumService", timeout=10)
        resp.raise_for_status()
        root = _parse_xml(resp.text)

        services: list[dict] = []
        for si in root.iter("serviceinfo"):
            onid = int(si.findtext("ONID") or "0")
            tsid = int(si.findtext("TSID") or "0")
            sid = int(si.findtext("SID") or "0")
            stype = int(si.findtext("service_type") or "0")
            partial = int(si.findtext("partialReceptionFlag") or "0")

            network_type = _network_type(onid)
            if network_type not in selected_networks:
                continue
            if stype != 1 or partial != 0:
                continue

            services.append(
                {
                    "onid": onid,
                    "tsid": tsid,
                    "sid": sid,
                    "service_name": si.findtext("service_name") or "",
                    "network_name": si.findtext("network_name") or "",
                    "network_type": network_type,
                    "key": f"{onid}-{tsid}-{sid}",
                }
            )
        return services

    # ------------------------------------------------------------------ #
    # 既存キーワード一覧
    # ------------------------------------------------------------------ #

    def get_existing_auto_adds(self) -> dict[str, list[dict]]:
        """
        既存のEPGキーワード自動予約を返す。

        Returns:
            キーワードをキーとした既存自動予約情報のリスト。
            同一キーワードが複数ある場合もすべて保持する。
            録画設定と検索設定を保持し、サービス追加時に再利用する。
        """
        resp = _http_get(f"{self._base}/api/EnumAutoAdd", timeout=10)
        resp.raise_for_status()
        root = _parse_xml(resp.text)
        result: dict[str, list[dict]] = {}
        for info in root.iter("autoaddinfo"):
            entry_id = int(info.findtext("ID") or "0")
            ss = info.find("searchsetting")
            if ss is None:
                continue
            kw = ss.findtext("andKey") or ""
            if not kw:
                continue
            search_setting = _parse_search_setting(ss)
            result.setdefault(kw, []).append(
                {
                    "id": entry_id,
                    "keyword": kw,
                    "services": search_setting["services"],
                    "search_setting": search_setting,
                    "rec_setting": _parse_rec_setting(info),
                }
            )
        return result

    def get_recording_preset(
        self, preset_id: int | None = None, preset_name: str | None = None
    ) -> dict:
        """
        EDCBの録画設定プリセットを取得する。

        preset_name を与えた場合は名前で探す。EDCBのプリセットIDは
        並び順で振り直されるため、名前で指定するほうが安定する。
        """
        resp = _http_get(f"{self._base}/api/EnumRecPreset", timeout=10)
        resp.raise_for_status()
        root = _parse_xml(resp.text)
        presets: list[tuple[int, str, ET.Element]] = []
        for info in root.iter("recpresetinfo"):
            pid = int(info.findtext("id") or "-1")
            presets.append((pid, info.findtext("name") or f"Preset {pid}", info))

        def found(pid: int, name: str, info: ET.Element) -> dict:
            return {"id": pid, "name": name, "rec_setting": _parse_rec_setting(info)}

        if preset_name is not None:
            for wanted in _preset_name_candidates(preset_name):
                for pid, name, info in presets:
                    if _normalize_preset_name(name) in wanted:
                        return found(pid, name, info)
        else:
            target = 0 if preset_id is None else preset_id
            for pid, name, info in presets:
                if pid == target:
                    return found(pid, name, info)

        choices = ", ".join(f"{pid}:{name}" for pid, name, _ in presets) or "なし"
        if preset_name is not None:
            raise RuntimeError(
                f"録画プリセット「{preset_name}」が見つかりません"
                f"（利用可能: {choices}）"
            )
        raise RuntimeError(
            f"録画プリセットID {target} が見つかりません（利用可能: {choices}）"
        )

    # ------------------------------------------------------------------ #
    # EPG照合
    # ------------------------------------------------------------------ #

    def search_events(
        self,
        keyword: str,
        services: list[dict],
        rec_setting: dict,
        search_setting: dict | None = None,
        sample_count: int = 3,
    ) -> tuple[int, list[str]]:
        """
        登録するのと同じ検索条件でEPGを照合する。

        Returns:
            (ヒットした番組の総数, 番組名の例)
        """
        data = _build_auto_add_data(
            keyword, {s["key"] for s in services}, rec_setting, search_setting
        )
        data.append(("ctok", self._get_ctok("SearchEvent")))
        resp = _http_post(
            f"{self._base}/api/SearchEvent?count={sample_count}&basic=1",
            data=data,
            timeout=30,
        )
        resp.raise_for_status()
        root = _parse_xml(resp.text)

        err = root.findtext(".//err")
        if err:
            raise RuntimeError(f"EDCB SearchEvent エラー: {err}")

        total = int(root.findtext("total") or "0")
        names = [
            info.findtext("event_name") or ""
            for info in root.iter("eventinfo")
        ]
        return total, names

    def update_keyword_services(
        self,
        existing: dict,
        services: list[dict],
    ) -> None:
        """既存設定を保持したまま、対象サービスを追加する。"""
        service_keys = existing["services"] | {s["key"] for s in services}
        data = _build_auto_add_data(
            existing["keyword"],
            service_keys,
            existing["rec_setting"],
            existing["search_setting"],
        )
        self._set_auto_add(existing["id"], data, "update")

    # ------------------------------------------------------------------ #
    # キーワード追加
    # ------------------------------------------------------------------ #

    def add_keyword(
        self,
        keyword: str,
        services: list[dict],
        recording_preset: dict,
    ) -> None:
        """
        EPGキーワード自動予約を追加する。

        Args:
            keyword:         登録キーワード（andKey）
            services:        対象サービスリスト（get_services() の返り値）
            recording_preset: get_recording_preset() で取得した録画設定
        """
        service_keys = {s["key"] for s in services}
        data = _build_auto_add_data(
            keyword, service_keys, recording_preset["rec_setting"]
        )
        self._set_auto_add(0, data, "add")

    def _set_auto_add(
        self, entry_id: int, data: list[tuple[str, str]], operation: str
    ) -> None:
        """自動予約を追加または更新する。"""
        data.append(("ctok", self._get_ctok("SetAutoAdd")))
        resp = _http_post(
            f"{self._base}/api/SetAutoAdd?id={entry_id}",
            data=data,
            timeout=10,
        )
        resp.raise_for_status()
        root = _parse_xml(resp.text)

        err = root.findtext(".//err")
        if err:
            raise RuntimeError(f"EDCB SetAutoAdd({operation}) エラー: {err}")

# 揺れやすいサフィックスのパターン（各パスで順に適用、変化がなくなるまで繰り返す）。
# ルールグループごとにまとめてあり、config の [keyword_rules] で個別に無効化できる。
# 辞書とリストの並び順がそのまま適用順になるため、順序を変えると結果が変わる
_SUFFIX_PATTERNS: dict[str, list[str]] = {
    "series_number": [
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
    ],
    "episode_number": [
        # 話数表記（EPGでは各話ごとに別のサブタイトルが付くため、以降はまとめて捨てる）
        r"\s*第[0-9０-９一二三四五六七八九十百千万]+話.*$",
    ],
    "subtitle": [
        # 囲みサブタイトル
        r"\s*[〜~].+[〜~]$",                                  # ～arc名～ / NFKC後の ~arc名~
        r"\s*<[^>]+>$",                                       # ＜再編集版＞（NFKC後の半角<>）
        # その他サフィックス
        r"\s+[：:].+$",   # "タイトル ：サブタイ" （スペース必須 → "Re:ゼロ"等は除外）
        r"\s*（[^）]+）$",  # 末尾の全角括弧
        r"\s*\([^)]+\)$",  # 末尾の半角括弧
    ],
}

# 日本語タイトル末尾の揺れやすい表記（_SUFFIX_PATTERNS同様、安定するまで繰り返し適用される）
_JAPANESE_SUFFIX_PATTERNS: dict[str, list[str]] = {
    "english_subtitle": [
        # 末尾の英語サブタイトル。英数字の途中から削って中途半端な語を残さないよう、
        # 英数字以外（＝日本語や境界）の直後に始まる英単語の並びだけをまとめて削る
        # 例: "進撃の巨人 The Final Season" → "進撃の巨人"
        #     "ざつ旅 -That's Journey-" → "ざつ旅 That's Journey"（Journeyだけ削らない）
        r"(?<![0-9A-Za-z-])(?:\s+[A-Za-z][A-Za-z0-9'.\-]*)+$",
    ],
    "series_number": [
        # 末尾のローマ数字（II, III, IV, VI ... / スペースあり・なし両方）
        # 1文字のI・V・Xは、直前にスペースがある場合のみ続編表記とみなす
        # 例: "幼女戦記II" → "幼女戦記"、"デート・ア・ライブ V" → "デート・ア・ライブ"
        r"(\s*[IVXivx]{2,}|\s+[IVX])$",
        # 末尾の1桁の数字（2, 3 など単独の続編番号）
        # 2桁以上はタイトルの一部とみなして残す。続編が10期以上になる作品は
        # 「第10期」のような表記になり、上のサフィックスパターンで処理される
        # 例: "乙女ゲー世界はモブに厳しい世界です2" → "乙女ゲー世界はモブに厳しい世界です"
        #     "機動戦士ガンダム00" → そのまま（00はタイトルの一部）
        r"\s*(?<![0-9])[0-9]$",
    ],
    "subtitle": [
        # 末尾の「〜編」サブタイトル
        # EPG側の区切り文字（全角/半角スペース）の違いで一致しなくなるため、
        # シリーズで共通する部分だけを残す
        # 例: "東京リベンジャーズ 天竺編" → "東京リベンジャーズ"
        r"\s+\S{1,10}編$",
    ],
}

_HAS_JAPANESE = re.compile(r"[ぁ-んァ-ン一-鿿]")
# NFKCで「…」は「...」へ、「＆」は「&」へ潰れる。どちらも語の区切りとして扱う
_DECORATION_SYMBOL = re.compile(r"[★☆♪♡◆◇▶▷■□&]|\.{2,}|/{2,}|[!?]{2,}")
_DECORATIVE_BRACKET_OPEN = re.compile(r"[【『「〈《]")
_DECORATIVE_BRACKET_CLOSE = re.compile(r"[】』」〉》]")
# "-サブタイトル-" 形式。中身は語の区切りとして残す（るろうに剣心 -明治剣客浪漫譚-）
_INLINE_DASH = re.compile(r"-([^-]{1,40})-")
# "～サブタイトル～" 形式。サブタイトル除去が短くなりすぎて見送られたときの受け皿で、
# 波線だけを区切りへ変える。中身に下限を設けているのは「ぬ〜べ〜」のように
# 名前の一部となる短い波線を壊さないため（NFKC後、～はU+007E、〜はU+301Cのまま）
_INLINE_TILDE = re.compile(r"[~〜]([^~〜]{3,40})[~〜]")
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

# キーワードの上限。番組名のみを対象に空白区切りのAND検索を行うため、
# 番組名に載りきらない長さのキーワードはどのみちヒットしない。
# EPGの番組名には話数やサブタイトル、【新】などの記号も同居することを見込んだ値
_MAX_KEYWORD_LENGTH = 30
# 句読点の前が短いと他作品も拾いやすいため、長文の短縮には下限を設ける
_MIN_CLAUSE_LENGTH = 10

# これ未満のキーワード（およびブロック）は情報量が乏しく、別作品を巻き込む
_MIN_KEYWORD_LENGTH = 3

# 簡略化ルールのグループと説明。config の [keyword_rules] で個別にオンオフする。
# max_length のみ整数（0を指定すると切り詰めない）で、他は真偽値
KEYWORD_RULE_DESCRIPTIONS: dict[str, str] = {
    "series_number": "続編番号（第2期 / 2nd Season / Ⅴ / 末尾の 2 / Part 2 / Act.2 など）",
    "episode_number": "話数以降（第1話「…」など）",
    "subtitle": "サブタイトル（～…～ / ＜再編集版＞ / ：以降 / 末尾の括弧 / 〇〇編）",
    "english_subtitle": "末尾の英語サブタイトル（The Final Season など）",
    "long_description": "末尾の長い説明文（ラノベ風の長いタイトル）",
    "latin_accents": "アクセント付きラテン文字を空白へ置換",
    "symbols": "装飾記号を空白へ置換（☆ ♪ & … // !! ?? -…- など）",
    "brackets": "括弧を空白へ置換（「」『』【】() など）",
    "short_blocks": "短すぎる断片の除去（括弧を空白にした結果2文字以下になるもの）",
    "max_length": "キーワードの上限文字数（0で無制限）",
}

DEFAULT_KEYWORD_RULES: dict[str, bool | int] = {
    "series_number": True,
    "episode_number": True,
    "subtitle": True,
    "english_subtitle": True,
    "long_description": True,
    "latin_accents": True,
    "symbols": True,
    "brackets": True,
    "short_blocks": True,
    "max_length": _MAX_KEYWORD_LENGTH,
}


def normalize(title: str) -> str:
    """比較用の正規化（大文字小文字・全半角・空白を統一）"""
    title = unicodedata.normalize("NFKC", title)
    title = _WHITESPACE.sub(" ", title).strip().lower()
    return title


def extract_keyword(title: str, rules: dict | None = None) -> str:
    """
    放送タイトルから登録キーワードを抽出する。

    処理順:
      1. 前処理（NFKC正規化、装飾記号・括弧の境界化）
      2. 揮発サフィックスと日本語サフィックスを、安定するまで交互に適用
      3. 残った括弧を境界化
      4. 中身が短い括弧以降の除去
      5. 短いブロックの除去
      6. 長すぎるキーワードの切り詰め
      7. アクセント付きラテン文字の境界化

    Args:
        rules: 有効にするルールグループ。省略時は DEFAULT_KEYWORD_RULES。
               詳細は KEYWORD_RULE_DESCRIPTIONS を参照。
    """
    rules = DEFAULT_KEYWORD_RULES if rules is None else rules
    suffix_patterns = _enabled_patterns(_SUFFIX_PATTERNS, rules)
    japanese_patterns = _enabled_patterns(_JAPANESE_SUFFIX_PATTERNS, rules)

    result = _preprocess(title, rules)

    # サフィックス除去は互いに新しい末尾を作るため、安定するまで繰り返す
    # 例: "地縛少年花子くん2 後編" → (編) → "地縛少年花子くん2" → (1桁) → "地縛少年花子くん"
    prev = None
    while result != prev:
        prev = result
        result = _strip_suffixes(result, suffix_patterns)
        if _HAS_JAPANESE.search(result):
            result = _strip_suffixes(result, japanese_patterns)
            if rules.get("long_description", True):
                result = _strip_long_description(result)
        # 削った結果、末尾に境界が現れるとパターンの $ が届かなくなるため剥がす
        result = result.strip().strip(_MARKS)

    if rules.get("brackets", True):
        result = _mark_brackets(result)
    if rules.get("short_blocks", True):
        result = _drop_short_bracket_tail(result)
        result = _drop_short_blocks(result)
    if rules.get("symbols", True):
        # ここまで残った "～…～" は削れなかったサブタイトル。せめて区切りへ変える。
        # short_blocks の後に置いて、本編側が短くても落とされないようにする
        result = _INLINE_TILDE.sub(f"{_SEP_MARK}\\1{_SEP_MARK}", result)
    max_length = rules.get("max_length", _MAX_KEYWORD_LENGTH)
    result = _shorten(_finalize_keyword(result), int(max_length or 0))
    if rules.get("latin_accents", True):
        result = _split_latin_accents(result)
    return result


def _split_latin_accents(keyword: str) -> str:
    """番組表で表記が揺れるアクセント付きラテン文字を区切りにする。"""
    # 切り詰め後に分割し、新しい空白の位置で後半が捨てられるのを防ぐ。
    decomposed = unicodedata.normalize("NFD", keyword)
    split = re.sub(r"[A-Za-z][\u0300-\u036f]+", " ", decomposed)
    if split == decomposed:
        return keyword
    words = unicodedata.normalize("NFC", split).split()
    # AND検索なので短い断片も残す。ただし短い語しか残らない場合は分割を見送る。
    if not any(len(word) >= _MIN_KEYWORD_LENGTH for word in words):
        return keyword
    return " ".join(words)


def _enabled_patterns(groups: dict[str, list[str]], rules: dict) -> list[str]:
    """有効なルールグループのパターンを、定義順のまま平坦化する。"""
    patterns: list[str] = []
    for name, items in groups.items():
        if rules.get(name, True):
            patterns.extend(items)
    return patterns


def _preprocess(title: str, rules: dict) -> str:
    """NFKC正規化し、装飾記号と装飾括弧を境界へ置き換える。"""
    result = title
    if rules.get("series_number", True):
        result = _ROMAN_NUMERAL_CHAR.sub("", result)
        if len(result.strip()) < _MIN_KEYWORD_LENGTH:
            result = title

    result = unicodedata.normalize("NFKC", result)
    if rules.get("symbols", True):
        result = _DECORATION_SYMBOL.sub(_SEP_MARK, result)
        result = _INLINE_DASH.sub(f"{_SEP_MARK}\\1{_SEP_MARK}", result)
    if rules.get("brackets", True):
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
    return _trim_trailing_punctuation(candidate) if len(candidate) >= _MIN_KEYWORD_LENGTH else keyword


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


def _trim_trailing_punctuation(keyword: str) -> str:
    """短縮によって末尾に残った句読点を除く。"""
    trimmed = keyword.rstrip("、。 ")
    return trimmed if len(trimmed) >= _MIN_KEYWORD_LENGTH else keyword


def _shorten(keyword: str, max_length: int) -> str:
    """
    長すぎるキーワードを上限以内に切り詰める。0なら切り詰めない。

    句読点、空白の順に区切りを探し、区切りが無くて収まらない場合は語の途中でも切る。
    """
    if max_length <= 0 or len(keyword) <= max_length:
        return keyword
    for match in re.finditer("[、。]", keyword[:max_length + 1]):
        prefix = keyword[:match.start()].rstrip("、。 ")
        if len(prefix) >= _MIN_CLAUSE_LENGTH:
            return prefix

    tokens = keyword.split(" ")
    shortened = tokens[0]
    for token in tokens[1:]:
        if len(shortened) + 1 + len(token) > max_length:
            break
        shortened = f"{shortened} {token}"
    if len(shortened) > max_length:
        # 先頭の語だけで上限を超える場合。残しても番組名に載らないので強制的に切る
        shortened = shortened[:max_length].strip()
    return _trim_trailing_punctuation(shortened) if len(shortened) >= _MIN_KEYWORD_LENGTH else keyword


def _finalize_keyword(keyword: str) -> str:
    """括弧や記号があった位置を単語の境界として空白に変換する。"""
    for mark in _MARKS:
        keyword = keyword.replace(mark, " ")
    return _WHITESPACE.sub(" ", keyword).strip()

# 外部サービスとの通信、および応答の解析で発生しうる例外
API_ERRORS = (HTTPError, URLError, ET.ParseError, RuntimeError)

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
    with open(path, "rb") as f:
        return tomllib.load(f)


def resolve_keyword_rules(config: dict) -> dict[str, bool | int]:
    """既定のルールへ設定ファイルの指定を重ねる（未指定の項目は既定のまま）。"""
    rules = dict(DEFAULT_KEYWORD_RULES)
    rules.update(config.get("keyword_rules") or {})
    return rules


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
    preset_id = recording.get("preset_id")
    preset_name = recording.get("preset_name")
    if preset_id is not None and preset_name is not None:
        raise ConfigError(
            "recording.preset_id と recording.preset_name は"
            "どちらか一方だけ指定してください"
        )
    if preset_name is not None:
        if not isinstance(preset_name, str) or not preset_name.strip():
            raise ConfigError(
                "recording.preset_name は空でない文字列で指定してください"
            )
    elif preset_id is not None:
        if (
            isinstance(preset_id, bool)
            or not isinstance(preset_id, int)
            or preset_id < 0
        ):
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

    rules = config.get("keyword_rules", {})
    if not isinstance(rules, dict):
        raise ConfigError("keyword_rules はマッピングで指定してください")
    unknown_rules = set(rules) - set(DEFAULT_KEYWORD_RULES)
    if unknown_rules:
        raise ConfigError(
            "keyword_rules に未対応の項目があります: "
            + ", ".join(sorted(unknown_rules))
            + " / 指定できるのは: "
            + ", ".join(DEFAULT_KEYWORD_RULES)
        )
    for name, value in rules.items():
        if name == "max_length":
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ConfigError(
                    "keyword_rules.max_length は0以上の整数で指定してください"
                )
        elif not isinstance(value, bool):
            raise ConfigError(f"keyword_rules.{name} は true / false で指定してください")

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
    # 登録しないモード。通常実行は一覧を出したうえで確認を取ってから登録する
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--dry-run",
        action="store_true",
        help="EDCBへ登録せず、登録内容の一覧だけ表示する",
    )
    mode.add_argument(
        "--verify",
        action="store_true",
        help="EDCBへ登録せず、各キーワードがEPGで何件ヒットするか照合する",
    )
    parser.add_argument(
        "--yes",
        action="store_true",
        help="確認プロンプトを省略してそのまま登録する（無人実行向け）",
    )
    parser.add_argument(
        "--config",
        default="config.toml",
        help="設定ファイルパス (デフォルト: config.toml)",
    )
    args = parser.parse_args()

    if (args.year is None) != (args.season is None):
        parser.error("--year と --season は同時に指定してください")
    if args.year is not None and args.year < 1900:
        parser.error("--year は1900以上で指定してください")
    if args.yes and (args.dry_run or args.verify):
        parser.error(
            "--yes は登録しないモード（--dry-run / --verify）とは同時に指定できません"
        )

    try:
        config = validate_config(load_config(args.config))
    except (OSError, tomllib.TOMLDecodeError, ConfigError) as exc:
        print(f"[ERROR] 設定ファイルを読み込めません: {exc}", file=sys.stderr)
        sys.exit(2)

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

    keyword_overrides: dict[str, str] = dict(config.get("keyword_overrides") or {})

    keyword_rules = resolve_keyword_rules(config)
    disabled_rules = [
        name
        for name, value in keyword_rules.items()
        if name != "max_length" and not value
    ]
    if disabled_rules:
        print(f"[設定] 無効化した簡略化ルール: {', '.join(disabled_rules)}")

    exclude_titles: list[str] = config.get("exclude_titles") or []
    exclude_service_names: list[str] = config.get("exclude_service_names") or []
    network_types = set(
        config.get("services", {}).get("networks", ["terrestrial", "bs"])
    )
    recording_config = config.get("recording", {})
    recording_preset_name = recording_config.get("preset_name")
    recording_preset_id = recording_config.get("preset_id")
    if recording_preset_name is None:
        # 名前指定が無ければID指定。どちらも無ければデフォルト（ID 0）
        recording_preset_id = int(recording_preset_id or 0)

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
        recording_preset = edcb.get_recording_preset(
            preset_id=recording_preset_id, preset_name=recording_preset_name
        )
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
            annict_title, keyword_rules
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
        print("  → 分けたい場合は config.toml の [keyword_overrides] で指定してください。")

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
    # 登録実行
    # ---------------------------------------------------------------- #
    if not to_register and not to_update:
        print("\n登録・更新対象がありません。")
        return

    if args.dry_run:
        print("\n[--dry-run] 一覧を表示しただけで、EDCBへは登録していません。")
        return

    summary = f"{len(to_register)}件を新規登録 / {len(to_update)}件を更新"
    if args.yes:
        print(f"\n{summary}します。（--yes 指定のため確認を省略）")
    else:
        print(f"\n{summary}します。登録するなら y を入力してEnter [y/N] ", end="", flush=True)
        try:
            answer = input()
        except EOFError:
            # 端末が無い環境。無人実行は --yes で明示させたいので登録しない
            answer = ""
        if answer.strip().lower() != "y":
            print("\n登録せずに終了しました。")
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
