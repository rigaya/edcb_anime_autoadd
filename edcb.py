"""
EDCB EpgTimerSrv HTTP APIクライアント。

/api/ と /EMWUI/ はEDCB本体ではなくEDCB Material WebUIが提供する。
/legacy/ はEDCB本体に含まれる。

確認済み仕様:
  - HTTPサーバポート: 5510
  - サービス一覧: GET /api/EnumService  (XML)
  - 録画プリセット一覧: GET /api/EnumRecPreset (XML)
  - キーワード一覧: GET /api/EnumAutoAdd (XML)
  - キーワード追加: POST /api/SetAutoAdd?id=0 (form-encoded)
  - EPG検索:      POST /api/SearchEvent (form-encoded, SetAutoAddと同じ検索条件)
  - キーワード削除: POST /legacy/autoaddepg.html (form-encoded, del=<ID>)
  - CSRFトークン:  GET /EMWUI/autoaddepginfo.html から取得
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET

import requests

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
        self._ctok: str | None = None

    # ------------------------------------------------------------------ #
    # CSRFトークン
    # ------------------------------------------------------------------ #

    def _get_ctok(self) -> str:
        """EMWUIページからCSRFトークンを取得する（1セッション内でキャッシュ）。"""
        if self._ctok:
            return self._ctok
        resp = requests.get(
            f"{self._base}/EMWUI/autoaddepginfo.html", timeout=10
        )
        resp.raise_for_status()
        m = re.search(r'name="ctok"\s+value="([^"]+)"', resp.text)
        if not m:
            raise RuntimeError("EDCBのCSRFトークンを取得できませんでした")
        self._ctok = m.group(1)
        return self._ctok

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

        resp = requests.get(f"{self._base}/api/EnumService", timeout=10)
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
        resp = requests.get(f"{self._base}/api/EnumAutoAdd", timeout=10)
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

    def get_recording_preset(self, preset_id: int) -> dict:
        """EDCBの録画設定プリセットを取得する。"""
        resp = requests.get(f"{self._base}/api/EnumRecPreset", timeout=10)
        resp.raise_for_status()
        root = _parse_xml(resp.text)
        available: list[str] = []
        for info in root.iter("recpresetinfo"):
            current_id = int(info.findtext("id") or "-1")
            name = info.findtext("name") or f"Preset {current_id}"
            available.append(f"{current_id}:{name}")
            if current_id == preset_id:
                return {
                    "id": current_id,
                    "name": name,
                    "rec_setting": _parse_rec_setting(info),
                }
        choices = ", ".join(available) or "なし"
        raise RuntimeError(
            f"録画プリセットID {preset_id} が見つかりません（利用可能: {choices}）"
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
        data.append(("ctok", self._get_ctok()))
        resp = requests.post(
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
        data.append(("ctok", self._get_ctok()))
        resp = requests.post(
            f"{self._base}/api/SetAutoAdd?id={entry_id}",
            data=data,
            timeout=10,
        )
        resp.raise_for_status()
        root = _parse_xml(resp.text)

        err = root.findtext(".//err")
        if err:
            raise RuntimeError(f"EDCB SetAutoAdd({operation}) エラー: {err}")
