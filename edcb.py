"""
EDCB EpgTimerSrv HTTP APIクライアント。

確認済み仕様:
  - HTTPサーバポート: 5510
  - サービス一覧: GET /api/EnumService  (XML)
  - キーワード一覧: GET /api/EnumAutoAdd (XML)
  - キーワード追加: POST /api/SetAutoAdd?id=0 (form-encoded)
  - キーワード削除: POST /legacy/autoaddepg.html (form-encoded, del=<ID>)
  - CSRFトークン:  GET /EMWUI/autoaddepginfo.html から取得
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET

import requests

# アニメ/特撮 (ARIB content_nibble 0x7FF = 2047)
_ANIME_CONTENT = "2047"
_REC_NAME_PLUGIN = "RecName_Macro.dll"
_WRITE_PLUGIN = "Write_Default.dll"
_REC_FOLDER_DEFAULT = "!Default"


def _parse_xml(text: str) -> ET.Element:
    return ET.fromstring(text)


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

    def get_services(self) -> list[dict]:
        """
        録画可能サービス一覧を取得する。

        地デジ（ONID >= 32000）とBS（ONID == 4）の
        通常サービス（service_type=1, partialReceptionFlag=0）のみ返す。

        Returns:
            [{"onid": int, "tsid": int, "sid": int,
              "service_name": str, "network_name": str, "key": "ONID-TSID-SID"}]
        """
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

            # 地デジ (ONID 32000+) または BS (ONID 4) の通常サービスのみ
            is_terrestrial = onid >= 32000
            is_bs = onid == 4
            if not (is_terrestrial or is_bs):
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
                    "key": f"{onid}-{tsid}-{sid}",
                }
            )
        return services

    # ------------------------------------------------------------------ #
    # 既存キーワード一覧
    # ------------------------------------------------------------------ #

    def get_existing_auto_adds(self) -> dict[str, dict]:
        """
        既存のEPGキーワード自動予約を返す。

        Returns:
            {andKey: {"id": int, "services": set["ONID-TSID-SID"]}}
        """
        resp = requests.get(f"{self._base}/api/EnumAutoAdd", timeout=10)
        resp.raise_for_status()
        root = _parse_xml(resp.text)
        result: dict[str, dict] = {}
        for info in root.iter("autoaddinfo"):
            entry_id = int(info.findtext("ID") or "0")
            ss = info.find("searchsetting")
            if ss is None:
                continue
            kw = ss.findtext("andKey") or ""
            if not kw:
                continue
            services: set[str] = set()
            for sl in ss.findall("serviceList"):
                onid = sl.findtext("onid") or ""
                tsid = sl.findtext("tsid") or ""
                sid = sl.findtext("sid") or ""
                if onid and tsid and sid:
                    services.add(f"{onid}-{tsid}-{sid}")
            result[kw] = {"id": entry_id, "services": services}
        return result

    def update_keyword_services(
        self,
        entry_id: int,
        keyword: str,
        services: list[dict],
        bat_file: str,
        file_name_macro: str,
    ) -> None:
        """既存エントリのサービス一覧を現在の全サービスに更新する。"""
        ctok = self._get_ctok()
        service_keys = [s["key"] for s in services]

        data: list[tuple[str, str]] = [
            ("andKey", keyword),
            ("notKey", ""),
            ("note", ""),
            ("titleOnlyFlag", "1"),
            ("contentList", _ANIME_CONTENT),
            ("dateList", ""),
            ("freeCAFlag", "0"),
            ("chkDurationMin", "0"),
            ("chkDurationMax", "0"),
            ("recEnabled", "1"),
            ("recMode", "1"),
            ("tuijyuuFlag", "1"),
            ("priority", "2"),
            ("useDefMarginFlag", "1"),
            ("serviceMode_1", "1"),
            ("suspendMode", "0"),
            ("tunerID", "0"),
            ("recFolder", _REC_FOLDER_DEFAULT),
            ("writePlugIn", _WRITE_PLUGIN),
            ("recNamePlugIn", _REC_NAME_PLUGIN),
            ("recName", file_name_macro),
            ("batFilePath", bat_file),
            ("batFileTag", ""),
            ("addchg", "1"),
            ("ctok", ctok),
            ("presetID", "65535"),
        ]
        for key in service_keys:
            data.append(("serviceList", key))

        resp = requests.post(
            f"{self._base}/api/SetAutoAdd?id={entry_id}",
            data=data,
            timeout=10,
        )
        resp.raise_for_status()
        root = _parse_xml(resp.text)
        err = root.findtext("err")
        if err:
            raise RuntimeError(f"EDCB SetAutoAdd(update) エラー: {err}")

    # ------------------------------------------------------------------ #
    # キーワード追加
    # ------------------------------------------------------------------ #

    def add_keyword(
        self,
        keyword: str,
        services: list[dict],
        bat_file: str,
        file_name_macro: str,
    ) -> None:
        """
        EPGキーワード自動予約を追加する。

        Args:
            keyword:         登録キーワード（andKey）
            services:        対象サービスリスト（get_services() の返り値）
            bat_file:        録画後実行batファイルパス
            file_name_macro: RecName_Macro.dll に渡すオプション文字列
        """
        ctok = self._get_ctok()
        service_keys = [s["key"] for s in services]

        data: list[tuple[str, str]] = [
            # 検索条件
            ("andKey", keyword),
            ("notKey", ""),
            ("note", ""),
            ("titleOnlyFlag", "1"),    # 番組名のみ検索
            ("contentList", _ANIME_CONTENT),  # アニメ/特撮
            ("dateList", ""),
            ("freeCAFlag", "0"),
            ("chkDurationMin", "0"),
            ("chkDurationMax", "0"),
            # 録画設定
            ("recEnabled", "1"),
            ("recMode", "1"),          # 指定サービス
            ("tuijyuuFlag", "1"),      # イベントリレー追従
            ("priority", "2"),
            ("useDefMarginFlag", "1"), # デフォルトマージン
            ("serviceMode_1", "1"),    # 字幕データを含める（デフォルト設定で使用=OFF → serviceList有効）
            ("suspendMode", "0"),      # 録画後: 何もしない
            ("tunerID", "0"),          # チューナー自動
            # 録画フォルダ・ファイル名
            ("recFolder", _REC_FOLDER_DEFAULT),
            ("writePlugIn", _WRITE_PLUGIN),
            ("recNamePlugIn", _REC_NAME_PLUGIN),
            ("recName", file_name_macro),
            # bat
            ("batFilePath", bat_file),
            ("batFileTag", ""),
            # 共通
            ("addchg", "1"),
            ("ctok", ctok),
            ("presetID", "65535"),
        ]

        # serviceList は複数値なのでリストで追記
        for key in service_keys:
            data.append(("serviceList", key))

        resp = requests.post(
            f"{self._base}/api/SetAutoAdd?id=0",
            data=data,
            timeout=10,
        )
        resp.raise_for_status()
        root = _parse_xml(resp.text)

        err = root.findtext("err")
        if err:
            raise RuntimeError(f"EDCB SetAutoAdd エラー: {err}")
