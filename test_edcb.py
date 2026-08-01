import unittest
from unittest.mock import Mock, patch

from edcb_anime_autoadd import EDCBClient, _build_auto_add_data, _parse_rec_setting, _parse_xml


REC_SETTING_XML = """
<root><recsetting>
  <recEnabled>1</recEnabled><recMode>1</recMode><priority>4</priority>
  <tuijyuuFlag>1</tuijyuuFlag><serviceMode>17</serviceMode><pittariFlag>0</pittariFlag>
  <batFilePath>C:\\EDCB\\after.bat*タグ</batFilePath>
  <recFolderList><recFolderInfo>
    <recFolder>D:\\record</recFolder><writePlugIn>Write_Default.dll</writePlugIn>
    <recNamePlugIn>RecName_Macro.dll?$Title$.ts</recNamePlugIn>
  </recFolderInfo></recFolderList>
  <suspendMode>0</suspendMode><rebootFlag>0</rebootFlag>
  <useMargineFlag>1</useMargineFlag><startMargine>5</startMargine><endMargine>-3</endMargine>
  <continueRecFlag>0</continueRecFlag><partialRecFlag>0</partialRecFlag><tunerID>0</tunerID>
  <partialRecFolder />
</recsetting></root>
"""


class EDCBClientTest(unittest.TestCase):
    @patch("edcb_anime_autoadd._http_get")
    def test_指定したネットワーク種別のサービスだけ取得する(
        self, get: Mock
    ) -> None:
        get.return_value.text = """
        <entry><items>
          <serviceinfo><ONID>30848</ONID><TSID>1</TSID><SID>1</SID><service_type>1</service_type><partialReceptionFlag>0</partialReceptionFlag><service_name>地デジ</service_name></serviceinfo>
          <serviceinfo><ONID>4</ONID><TSID>2</TSID><SID>2</SID><service_type>1</service_type><partialReceptionFlag>0</partialReceptionFlag><service_name>BS</service_name></serviceinfo>
          <serviceinfo><ONID>6</ONID><TSID>3</TSID><SID>3</SID><service_type>1</service_type><partialReceptionFlag>0</partialReceptionFlag><service_name>CS</service_name></serviceinfo>
        </items></entry>
        """

        services = EDCBClient("localhost", 5510).get_services(
            {"terrestrial", "cs"}
        )

        self.assertEqual(
            [(item["service_name"], item["network_type"]) for item in services],
            [("地デジ", "terrestrial"), ("CS", "cs")],
        )

        self.assertEqual(
            EDCBClient("localhost", 5510).get_services(set()), []
        )

    def test_対象サービス0件ではPOSTデータを作らない(self) -> None:
        setting = _parse_rec_setting(_parse_xml(REC_SETTING_XML))

        with self.assertRaisesRegex(ValueError, "対象サービスが0件"):
            _build_auto_add_data("作品名", set(), setting)

    def test_録画プリセットをPOST項目へ展開する(self) -> None:
        setting = _parse_rec_setting(_parse_xml(REC_SETTING_XML))

        data = _build_auto_add_data(
            "作品名", {"4-1-2"}, setting
        )

        self.assertIn(("priority", "4"), data)
        self.assertIn(("tuijyuuFlag", "1"), data)
        self.assertIn(("serviceMode_1", "1"), data)
        self.assertNotIn(("pittariFlag", "0"), data)
        self.assertIn(("batFilePath", "C:\\EDCB\\after.bat"), data)
        self.assertIn(("batFileTag", "タグ"), data)
        self.assertIn(("recNamePlugIn", "RecName_Macro.dll"), data)
        self.assertIn(("recName", "$Title$.ts"), data)
        self.assertIn(("startMargin", "5"), data)
        self.assertIn(("endMargin", "-3"), data)

    @patch("edcb_anime_autoadd._http_get")
    def test_EDCBから指定録画プリセットを取得する(self, get: Mock) -> None:
        get.return_value.text = REC_SETTING_XML.replace(
            "<root>", '<entry><items><recpresetinfo><id>3</id><name>アニメ</name>'
        ).replace(
            "</root>", "</recpresetinfo></items></entry>"
        )

        preset = EDCBClient("localhost", 5510).get_recording_preset(3)

        self.assertEqual(preset["id"], 3)
        self.assertEqual(preset["name"], "アニメ")
        self.assertEqual(preset["rec_setting"]["priority"], 4)

    @patch("edcb_anime_autoadd._http_get")
    def test_プリセットを名前で取得する(self, get: Mock) -> None:
        get.return_value.text = REC_SETTING_XML.replace(
            "<root>", '<entry><items><recpresetinfo><id>3</id><name>アニメ</name>'
        ).replace(
            "</root>", "</recpresetinfo></items></entry>"
        )

        # 全角半角と大文字小文字の揺れは吸収する
        preset = EDCBClient("localhost", 5510).get_recording_preset(
            preset_name=" ｱﾆﾒ "
        )

        self.assertEqual(preset["id"], 3)
        self.assertEqual(preset["name"], "アニメ")

    @patch("edcb_anime_autoadd._http_get")
    def test_デフォルトとDefaultを相互に読み替える(self, get: Mock) -> None:
        # HTTPサーバーはID 0の名前を "Default" で返すが、EpgTimerの画面上は「デフォルト」
        get.return_value.text = REC_SETTING_XML.replace(
            "<root>", '<entry><items><recpresetinfo><id>0</id><name>Default</name>'
        ).replace(
            "</root>", "</recpresetinfo></items></entry>"
        )

        preset = EDCBClient("localhost", 5510).get_recording_preset(
            preset_name="デフォルト"
        )

        self.assertEqual(preset["id"], 0)
        self.assertEqual(preset["name"], "Default")

    @patch("edcb_anime_autoadd._http_get")
    def test_同名のプリセットがあれば読み替えより優先する(self, get: Mock) -> None:
        setting = REC_SETTING_XML.strip().removeprefix("<root>").removesuffix("</root>")
        get.return_value.text = (
            "<entry><items>"
            f"<recpresetinfo><id>0</id><name>Default</name>{setting}</recpresetinfo>"
            f"<recpresetinfo><id>1</id><name>デフォルト</name>{setting}</recpresetinfo>"
            "</items></entry>"
        )

        preset = EDCBClient("localhost", 5510).get_recording_preset(
            preset_name="デフォルト"
        )

        self.assertEqual(preset["id"], 1)

    @patch("edcb_anime_autoadd._http_get")
    def test_プリセット名が見つからない場合は候補を示す(self, get: Mock) -> None:
        get.return_value.text = REC_SETTING_XML.replace(
            "<root>", '<entry><items><recpresetinfo><id>3</id><name>アニメ</name>'
        ).replace(
            "</root>", "</recpresetinfo></items></entry>"
        )

        with self.assertRaises(RuntimeError) as ctx:
            EDCBClient("localhost", 5510).get_recording_preset(preset_name="映画")

        self.assertIn("映画", str(ctx.exception))
        self.assertIn("3:アニメ", str(ctx.exception))

    @patch("edcb_anime_autoadd._http_post")
    @patch("edcb_anime_autoadd._http_get")
    def test_既存設定を保持してサービスだけ追加する(
        self, get: Mock, post: Mock
    ) -> None:
        recsetting = REC_SETTING_XML.strip().removeprefix("<root>").removesuffix(
            "</root>"
        )
        get.return_value.text = f"""
        <entry><items><autoaddinfo>
          <ID>7</ID><searchsetting>
            <andKey>作品名</andKey><notKey>除外語</notKey><note>手動メモ</note>
            <regExpFlag>0</regExpFlag><titleOnlyFlag>1</titleOnlyFlag><aimaiFlag>0</aimaiFlag>
            <notContetFlag>0</notContetFlag><notDateFlag>0</notDateFlag><freeCAFlag>0</freeCAFlag>
            <chkRecEnd>0</chkRecEnd><chkRecDay>6</chkRecDay><chkRecNoService>0</chkRecNoService>
            <chkDurationMin>0</chkDurationMin><chkDurationMax>0</chkDurationMax>
            <contentList><content_nibble>2047</content_nibble></contentList>
            <serviceList><onid>4</onid><tsid>1</tsid><sid>1</sid></serviceList>
          </searchsetting>{recsetting}
        </autoaddinfo></items></entry>
        """
        post.return_value.text = "<entry><success>更新しました</success></entry>"
        client = EDCBClient("localhost", 5510)
        client._ctok = {"SetAutoAdd": "token"}
        existing = client.get_existing_auto_adds()["作品名"][0]

        client.update_keyword_services(
            existing,
            [{"key": "4-1-2"}],
        )

        data = post.call_args.kwargs["data"]
        self.assertIn(("serviceList", "4-1-1"), data)
        self.assertIn(("serviceList", "4-1-2"), data)
        self.assertIn(("notKey", "除外語"), data)
        self.assertIn(("note", "手動メモ"), data)
        self.assertIn(("priority", "4"), data)

    @patch("edcb_anime_autoadd._http_post")
    def test_EPG照合は登録と同じ条件で問い合わせる(self, post: Mock) -> None:
        setting = _parse_rec_setting(_parse_xml(REC_SETTING_XML))
        post.return_value.text = """
        <entry><total>12</total><index>0</index><count>2</count><items>
          <eventinfo><ONID>4</ONID><event_name>薬屋のひとりごと 第25話</event_name></eventinfo>
          <eventinfo><ONID>4</ONID><event_name>薬屋のひとりごと 第26話</event_name></eventinfo>
        </items></entry>
        """
        client = EDCBClient("localhost", 5510)
        client._ctok = {"SearchEvent": "token"}

        total, names = client.search_events(
            "薬屋のひとりごと", [{"key": "4-1-1"}], setting
        )

        self.assertEqual(total, 12)
        self.assertEqual(names, ["薬屋のひとりごと 第25話", "薬屋のひとりごと 第26話"])
        self.assertIn("/api/SearchEvent", post.call_args.args[0])
        data = post.call_args.kwargs["data"]
        self.assertIn(("andKey", "薬屋のひとりごと"), data)
        self.assertIn(("serviceList", "4-1-1"), data)
        self.assertIn(("contentList", "2047"), data)
        self.assertIn(("ctok", "token"), data)

    @patch("edcb_anime_autoadd._http_get")
    def test_同一キーワードの既存予約をすべて保持する(self, get: Mock) -> None:
        recsetting = REC_SETTING_XML.strip().removeprefix("<root>").removesuffix(
            "</root>"
        )
        get.return_value.text = f"""
        <entry><items>
          <autoaddinfo><ID>7</ID><searchsetting><andKey>作品名</andKey></searchsetting>{recsetting}</autoaddinfo>
          <autoaddinfo><ID>8</ID><searchsetting><andKey>作品名</andKey></searchsetting>{recsetting}</autoaddinfo>
        </items></entry>
        """

        entries = EDCBClient("localhost", 5510).get_existing_auto_adds()["作品名"]

        self.assertEqual([entry["id"] for entry in entries], [7, 8])


class CsrfTokenTest(unittest.TestCase):
    """CSRFトークンを宛先ごとに正しい発行元から取ることを確認する。"""

    # 実機のEMWUIが埋め込んでいる形。検索ページは宛先別に複数のトークンを持つ
    SEARCH_HTML = (
        '<input type="hidden" name="ctok" value="reserve-token">\n'
        '<input type="hidden" name="ctok" class="ctok" value="page-token">\n'
        '<input type="hidden" name="ctok" class="ctok" id="custom"'
        ' value="custom-token" disabled>\n'
        '<input type="hidden" name="ctok" class="ctok" id="api"'
        ' value="searchevent-token" disabled>\n'
    )
    AUTOADD_HTML = (
        '<li data-ctok="menu-token">録画後動作</li>\n'
        '<input type="hidden" name="ctok" value="setautoadd-token">\n'
    )

    @patch("edcb_anime_autoadd._http_get")
    def test_宛先ごとに別のページから取得する(self, get: Mock) -> None:
        pages = {
            "search.html": self.SEARCH_HTML,
            "autoaddepginfo.html": self.AUTOADD_HTML,
        }
        get.side_effect = lambda url, **kw: Mock(
            text=next(html for name, html in pages.items() if url.endswith(name))
        )
        client = EDCBClient("localhost", 5510)

        # SearchEvent宛は検索ページの id="api"。先に並ぶ他のトークンを拾ってはいけない
        self.assertEqual(client._get_ctok("SearchEvent"), "searchevent-token")
        self.assertEqual(client._get_ctok("SetAutoAdd"), "setautoadd-token")

    @patch("edcb_anime_autoadd._http_get")
    def test_取得済みのトークンは再取得しない(self, get: Mock) -> None:
        get.return_value = Mock(text=self.SEARCH_HTML)
        client = EDCBClient("localhost", 5510)

        client._get_ctok("SearchEvent")
        client._get_ctok("SearchEvent")

        self.assertEqual(get.call_count, 1)

    @patch("edcb_anime_autoadd._http_get")
    def test_トークンが見つからなければエラーにする(self, get: Mock) -> None:
        get.return_value = Mock(text="<html>トークンなし</html>")
        client = EDCBClient("localhost", 5510)

        with self.assertRaises(RuntimeError) as cm:
            client._get_ctok("SearchEvent")

        self.assertIn("search.html", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
