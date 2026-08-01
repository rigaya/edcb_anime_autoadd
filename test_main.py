import io
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import Mock, patch

from urllib.error import HTTPError, URLError
import edcb_anime_autoadd as app
from edcb_anime_autoadd import ConfigError, validate_config


def stub_edcb(edcb: Mock) -> None:
    """EDCBクライアントへ最小構成の応答を設定する。"""
    edcb.get_services.return_value = [
        {
            "service_name": "地上波テレビ",
            "network_type": "terrestrial",
            "key": "30848-1-1",
        }
    ]
    edcb.get_recording_preset.return_value = {
        "id": 0,
        "name": "デフォルト",
        "rec_setting": {},
    }
    edcb.get_existing_auto_adds.return_value = {}


def valid_config() -> dict:
    return {
        "annict_token": "token",
        "edcb": {"host": "localhost", "port": 5510},
        "recording": {"preset_id": 0},
        "services": {"networks": ["terrestrial", "bs"]},
        "keyword_overrides": {},
        "exclude_titles": [],
        "exclude_service_names": [],
    }


class ConfigValidationTest(unittest.TestCase):
    def test_正しい設定を受理する(self) -> None:
        config = valid_config()

        self.assertIs(validate_config(config), config)

    def test_プリセットとネットワークの未指定を受理する(self) -> None:
        config = valid_config()
        del config["recording"]
        del config["services"]

        self.assertIs(validate_config(config), config)

    def test_プリセット名の指定を受理する(self) -> None:
        config = valid_config()
        config["recording"] = {"preset_name": "アニメ"}

        self.assertIs(validate_config(config), config)

    def test_プリセットのIDと名前の同時指定を拒否する(self) -> None:
        config = valid_config()
        config["recording"] = {"preset_id": 3, "preset_name": "アニメ"}

        with self.assertRaisesRegex(ConfigError, "どちらか一方"):
            validate_config(config)

    def test_空のプリセット名を拒否する(self) -> None:
        config = valid_config()
        config["recording"] = {"preset_name": "  "}

        with self.assertRaisesRegex(ConfigError, "recording.preset_name"):
            validate_config(config)

    def test_負のプリセットIDを拒否する(self) -> None:
        config = valid_config()
        config["recording"] = {"preset_id": -1}

        with self.assertRaisesRegex(ConfigError, "recording.preset_id"):
            validate_config(config)

    def test_ネットワーク種別はリストに限定する(self) -> None:
        config = valid_config()
        config["services"]["networks"] = "bs"

        with self.assertRaisesRegex(ConfigError, "services.networks"):
            validate_config(config)

    def test_空の除外文字列を拒否する(self) -> None:
        config = valid_config()
        config["exclude_service_names"] = [""]

        with self.assertRaisesRegex(ConfigError, "exclude_service_names"):
            validate_config(config)

    def test_サンプルのAnnictトークンを拒否する(self) -> None:
        config = valid_config()
        config["annict_token"] = "YOUR_ANNICT_TOKEN"

        with self.assertRaisesRegex(ConfigError, "Annictトークン"):
            validate_config(config)

    def test_未知の簡略化ルールを拒否する(self) -> None:
        config = valid_config()
        config["keyword_rules"] = {"symbols": False, "no_such_rule": True}

        with self.assertRaisesRegex(ConfigError, "no_such_rule"):
            validate_config(config)

    def test_簡略化ルールは真偽値に限定する(self) -> None:
        config = valid_config()
        config["keyword_rules"] = {"symbols": "false"}

        with self.assertRaisesRegex(ConfigError, "keyword_rules.symbols"):
            validate_config(config)

    def test_上限文字数は0以上の整数に限定する(self) -> None:
        config = valid_config()
        config["keyword_rules"] = {"max_length": -1}

        with self.assertRaisesRegex(ConfigError, "max_length"):
            validate_config(config)

    def test_未指定のルールは既定値で補われる(self) -> None:
        config = valid_config()
        config["keyword_rules"] = {"symbols": False}

        rules = app.resolve_keyword_rules(validate_config(config))

        self.assertFalse(rules["symbols"])
        self.assertTrue(rules["brackets"])
        self.assertEqual(rules["max_length"], app.DEFAULT_KEYWORD_RULES["max_length"])

    def test_ルール未指定時はすべて有効になる(self) -> None:
        rules = app.resolve_keyword_rules(validate_config(valid_config()))

        self.assertEqual(rules, app.DEFAULT_KEYWORD_RULES)


class KeywordRulesWiringTest(unittest.TestCase):
    """設定ファイルの指定が実際の抽出まで届くことを確認する。"""

    def run_main(self, config: dict, argv: list[str], title: str) -> str:
        with patch(
            "edcb_anime_autoadd.load_config", return_value=config
        ), patch("edcb_anime_autoadd.AnnictClient") as annict_class, patch(
            "edcb_anime_autoadd.EDCBClient"
        ) as edcb_class:
            annict_class.return_value.get_tv_works.return_value = [{"title": title}]
            stub_edcb(edcb_class.return_value)
            output = io.StringIO()
            argv = [
                "edcb_anime_autoadd.py",
                "--year", "2026", "--season", "summer", "--dry-run",
                *argv,
            ]
            with patch("sys.argv", argv):
                with redirect_stdout(output):
                    app.main()
        return output.getvalue()

    def test_無効化したルールが抽出へ反映される(self) -> None:
        config = valid_config()
        config["keyword_rules"] = {"series_number": False}

        displayed = self.run_main(config, [], "地縛少年花子くん2 後編")

        self.assertIn("無効化した簡略化ルール: series_number", displayed)
        self.assertIn('"地縛少年花子くん2"', displayed)

    def test_上書き指定が抽出より優先される(self) -> None:
        config = valid_config()
        config["keyword_overrides"] = {"地縛少年花子くん2 後編": "花子くん"}

        displayed = self.run_main(config, [], "地縛少年花子くん2 後編")

        self.assertIn('"花子くん"', displayed)
        self.assertNotIn('"地縛少年花子くん"', displayed)


class RecordingPresetWiringTest(unittest.TestCase):
    """recording の指定がEDCBへの問い合わせまで届くことを確認する。"""

    def run_main(self, config: dict) -> Mock:
        with patch(
            "edcb_anime_autoadd.load_config", return_value=config
        ), patch("edcb_anime_autoadd.AnnictClient") as annict_class, patch(
            "edcb_anime_autoadd.EDCBClient"
        ) as edcb_class:
            annict_class.return_value.get_tv_works.return_value = [{"title": "作品"}]
            stub_edcb(edcb_class.return_value)
            argv = [
                "edcb_anime_autoadd.py",
                "--year", "2026", "--season", "summer", "--dry-run",
            ]
            with patch("sys.argv", argv):
                with redirect_stdout(io.StringIO()):
                    app.main()
        return edcb_class.return_value.get_recording_preset

    def test_プリセット名がEDCBへ渡る(self) -> None:
        config = valid_config()
        config["recording"] = {"preset_name": "アニメ"}

        get_preset = self.run_main(config)

        get_preset.assert_called_once_with(preset_id=None, preset_name="アニメ")

    def test_プリセットIDがEDCBへ渡る(self) -> None:
        config = valid_config()
        config["recording"] = {"preset_id": 3}

        get_preset = self.run_main(config)

        get_preset.assert_called_once_with(preset_id=3, preset_name=None)

    def test_未指定なら既定プリセットを使う(self) -> None:
        config = valid_config()
        del config["recording"]

        get_preset = self.run_main(config)

        get_preset.assert_called_once_with(preset_id=0, preset_name=None)


class MainSafetyTest(unittest.TestCase):
    @patch("edcb_anime_autoadd.load_config")
    @patch("edcb_anime_autoadd.AnnictClient")
    @patch("edcb_anime_autoadd.EDCBClient")
    def test_サービス詳細を表示し重複予約を更新しない(
        self, edcb_class: Mock, annict_class: Mock, load_config: Mock
    ) -> None:
        load_config.return_value = valid_config()
        annict_class.return_value.get_tv_works.return_value = [
            {"title": "作品名"}
        ]
        edcb = edcb_class.return_value
        edcb.get_services.return_value = [
            {
                "service_name": "地上波テレビ",
                "network_type": "terrestrial",
                "key": "30848-1-1",
            },
            {
                "service_name": "ＷＯＷＯＷプライム",
                "network_type": "bs",
                "key": "4-2-2",
            },
        ]
        load_config.return_value["exclude_service_names"] = ["ＷＯＷＯＷ"]
        edcb.get_recording_preset.return_value = {
            "id": 0,
            "name": "デフォルト",
            "rec_setting": {},
        }
        edcb.get_existing_auto_adds.return_value = {
            "作品名": [{"id": 7}, {"id": 8}]
        }

        output = io.StringIO()
        with patch(
            "sys.argv",
            ["edcb_anime_autoadd.py", "--year", "2026", "--season", "summer", "--dry-run"],
        ):
            with redirect_stdout(output):
                app.main()

        displayed = output.getvalue()
        self.assertIn("[地デジ] 地上波テレビ (30848-1-1)", displayed)
        self.assertIn("[BS] ＷＯＷＯＷプライム (4-2-2)", displayed)
        self.assertIn("予約ID: 7, 8", displayed)
        edcb.update_keyword_services.assert_not_called()


class KeywordCollisionTest(unittest.TestCase):
    @patch("edcb_anime_autoadd.load_config")
    @patch("edcb_anime_autoadd.AnnictClient")
    @patch("edcb_anime_autoadd.EDCBClient")
    def test_同じキーワードになる作品は先行1件へまとめる(
        self, edcb_class: Mock, annict_class: Mock, load_config: Mock
    ) -> None:
        load_config.return_value = valid_config()
        # どちらも "薬屋のひとりごと" に短縮される
        annict_class.return_value.get_tv_works.return_value = [
            {"title": "薬屋のひとりごと 第2期"},
            {"title": "薬屋のひとりごと 2"},
        ]
        stub_edcb(edcb_class.return_value)

        output = io.StringIO()
        with patch(
            "sys.argv",
            ["edcb_anime_autoadd.py", "--year", "2026", "--season", "summer", "--dry-run"],
        ):
            with redirect_stdout(output):
                app.main()

        displayed = output.getvalue()
        self.assertIn("【登録予定】 1件", displayed)
        self.assertIn("別作品と同じキーワード】 1件", displayed)
        self.assertIn("(先行: 薬屋のひとりごと 第2期)", displayed)


class ConfirmationPromptTest(unittest.TestCase):
    """通常実行は一覧を出したあと、確認に y と答えたときだけ登録する。"""

    def run_main(self, answer: str | type[BaseException], argv: list[str]) -> Mock:
        with patch(
            "edcb_anime_autoadd.load_config", return_value=valid_config()
        ), patch("edcb_anime_autoadd.AnnictClient") as annict_class, patch(
            "edcb_anime_autoadd.EDCBClient"
        ) as edcb_class, patch("builtins.input") as prompt:
            annict_class.return_value.get_tv_works.return_value = [{"title": "作品名"}]
            stub_edcb(edcb_class.return_value)
            if isinstance(answer, str):
                prompt.return_value = answer
            else:
                prompt.side_effect = answer
            full = [
                "edcb_anime_autoadd.py",
                "--year", "2026", "--season", "summer",
                *argv,
            ]
            with patch("sys.argv", full):
                with redirect_stdout(io.StringIO()):
                    app.main()
        return edcb_class.return_value

    def test_yと答えると登録する(self) -> None:
        for answer in ("y", "Y", " y "):
            with self.subTest(answer=answer):
                self.run_main(answer, []).add_keyword.assert_called_once()

    def test_y以外なら登録しない(self) -> None:
        for answer in ("", "n", "yes", "はい"):
            with self.subTest(answer=answer):
                self.run_main(answer, []).add_keyword.assert_not_called()

    def test_端末が無ければ登録しない(self) -> None:
        # cronなどstdinが閉じた環境。無人実行は --yes で明示させる
        self.run_main(EOFError, []).add_keyword.assert_not_called()

    def test_dry_runなら確認せず登録もしない(self) -> None:
        edcb = self.run_main("y", ["--dry-run"])

        edcb.add_keyword.assert_not_called()
        edcb.update_keyword_services.assert_not_called()


class UnattendedExecutionTest(unittest.TestCase):
    @patch("builtins.input")
    @patch("edcb_anime_autoadd.load_config")
    @patch("edcb_anime_autoadd.AnnictClient")
    @patch("edcb_anime_autoadd.EDCBClient")
    def test_yesを付けると確認を省略して登録する(
        self,
        edcb_class: Mock,
        annict_class: Mock,
        load_config: Mock,
        prompt: Mock,
    ) -> None:
        load_config.return_value = valid_config()
        annict_class.return_value.get_tv_works.return_value = [{"title": "作品名"}]
        edcb = edcb_class.return_value
        stub_edcb(edcb)

        argv = [
            "edcb_anime_autoadd.py", "--year", "2026", "--season", "summer", "--yes",
        ]
        with patch("sys.argv", argv):
            with redirect_stdout(io.StringIO()):
                app.main()

        prompt.assert_not_called()
        edcb.add_keyword.assert_called_once()
        self.assertEqual(edcb.add_keyword.call_args.args[0], "作品名")

    def test_登録しないモードとのyes併用を拒否する(self) -> None:
        for mode in ("--dry-run", "--verify"):
            with self.subTest(mode=mode):
                with patch("sys.argv", ["edcb_anime_autoadd.py", "--yes", mode]):
                    with redirect_stderr(io.StringIO()) as err:
                        with self.assertRaises(SystemExit):
                            app.main()

                self.assertIn("--yes", err.getvalue())


class VerifyTest(unittest.TestCase):
    @patch("edcb_anime_autoadd.load_config")
    @patch("edcb_anime_autoadd.AnnictClient")
    @patch("edcb_anime_autoadd.EDCBClient")
    def test_verifyは登録せずEPGのヒット数を表示する(
        self, edcb_class: Mock, annict_class: Mock, load_config: Mock
    ) -> None:
        load_config.return_value = valid_config()
        annict_class.return_value.get_tv_works.return_value = [
            {"title": "薬屋のひとりごと 2"},
            {"title": "デート・ア・ライブ V"},
        ]
        edcb = edcb_class.return_value
        stub_edcb(edcb)
        edcb.search_events.side_effect = [
            (12, ["薬屋のひとりごと 第25話"]),
            (0, []),
        ]

        output = io.StringIO()
        argv = ["edcb_anime_autoadd.py", "--year", "2026", "--season", "summer", "--verify"]
        with patch("sys.argv", argv):
            with redirect_stdout(output):
                app.main()

        displayed = output.getvalue()
        self.assertIn('12件  "薬屋のひとりごと"  (薬屋のひとりごと 第25話)', displayed)
        self.assertIn("EPGにヒットしないキーワード】 1件", displayed)
        self.assertIn('"デート・ア・ライブ"', displayed)
        edcb.add_keyword.assert_not_called()
        edcb.update_keyword_services.assert_not_called()

    def test_verifyとdry_runの併用を拒否する(self) -> None:
        with patch("sys.argv", ["edcb_anime_autoadd.py", "--verify", "--dry-run"]):
            with redirect_stderr(io.StringIO()) as err:
                with self.assertRaises(SystemExit):
                    app.main()

        self.assertIn("--verify", err.getvalue())


class ApiErrorTest(unittest.TestCase):
    def _run_and_capture_stderr(self) -> str:
        err = io.StringIO()
        with patch(
            "sys.argv",
            ["edcb_anime_autoadd.py", "--year", "2026", "--season", "summer", "--dry-run"],
        ):
            with redirect_stdout(io.StringIO()), redirect_stderr(err):
                with self.assertRaises(SystemExit) as raised:
                    app.main()

        self.assertEqual(raised.exception.code, 2)
        return err.getvalue()

    @patch("edcb_anime_autoadd.load_config")
    @patch("edcb_anime_autoadd.AnnictClient")
    @patch("edcb_anime_autoadd.EDCBClient")
    def test_EDCBへ接続できない場合は確認先を示して中断する(
        self, edcb_class: Mock, annict_class: Mock, load_config: Mock
    ) -> None:
        load_config.return_value = valid_config()
        annict_class.return_value.get_tv_works.return_value = [{"title": "作品名"}]
        edcb_class.return_value.get_services.side_effect = URLError(
            "connection refused"
        )

        message = self._run_and_capture_stderr()

        self.assertIn("localhost:5510", message)
        self.assertIn("HttpAccessControlList", message)
        self.assertIn("URLError", message)

    @patch("edcb_anime_autoadd.load_config")
    @patch("edcb_anime_autoadd.AnnictClient")
    @patch("edcb_anime_autoadd.EDCBClient")
    def test_Annict取得失敗時はトークン確認を促す(
        self, edcb_class: Mock, annict_class: Mock, load_config: Mock
    ) -> None:
        load_config.return_value = valid_config()
        annict_class.return_value.get_tv_works.side_effect = HTTPError("", 401, "401 Unauthorized", {}, None)

        message = self._run_and_capture_stderr()

        self.assertIn("annict_token", message)
        self.assertIn("HTTPError", message)


if __name__ == "__main__":
    unittest.main()
