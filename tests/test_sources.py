import io
import tempfile
import unittest
from http.client import IncompleteRead
from pathlib import Path
from unittest.mock import patch

from winetaster import classify, http, runner
from winetaster.sources import awacy, pcgw, steam


def page(title, text):
    return {"parse": {"title": title, "wikitext": {"*": text}}}


@patch.object(pcgw, "_api")
class PCGamingWiki(unittest.TestCase):
    def test_exact_match_skips_search(self, api):
        api.return_value = page("Game (2000)", """
            {{Infobox game
            | Steam  appid = 123, 456 <!-- old 789 -->
            | engine = {{ Infobox game/row/engine | Source 2 | note }}
            | anticheat =
              VAC | drm = Steam
            }}
            {{API | Direct3D versions = 11<ref>12 in 2024</ref> | vulkan versions = false }}
        """)
        facts = pcgw.lookup(456, " Game™   ")
        api.assert_called_once_with({"action": "parse", "page": "Game", "prop": "wikitext", "redirects": 1})
        self.assertEqual(facts["pcgw_page"], "Game (2000)")
        self.assertEqual(facts["engine"], "Source 2")
        self.assertEqual(facts["anticheat"], "VAC")
        self.assertEqual(facts["drm"], "Steam")
        self.assertEqual(facts["direct3d"], "11")
        self.assertEqual(facts["vulkan"], "false")
        self.assertEqual(classify.graphics_api(facts), "DX11")

    def test_all_anticheat_fields_count_including_markup(self, api):
        for report in ("Vanguard", "{{AC|Vanguard}}", "[[Riot|Vanguard]]",
                       "{{AC|{{label|Riot}}|Vanguard}}"):
            with self.subTest(report=report):
                api.return_value = page("Game", """
                    {{Game |steam appid=123 |anticheat= |drm=Steam}}
                    {{Game |ANTICHEAT=VAC |anticheat=
                      %s |notes=BattlEye}}
                """ % report)
                facts = pcgw.lookup(123, "Game")
                self.assertEqual(facts["anticheat"], "VAC, " + report)
                self.assertEqual(classify.anticheat_class(facts), "hard-block")

    def test_only_empty_or_missing_fields_count_as_no_report(self, api):
        for fields in ("", "|anticheat= |anticheat= <!-- VAC --> |notes=Vanguard"):
            api.return_value = page("Game", "{{Game |steam appid=123 " + fields + "}}")
            self.assertEqual(classify.anticheat_class(pcgw.lookup(123, "Game")), "none")
        api.return_value = page("Game", "|steam appid=123 |anticheat= |anticheat={{unknown}}")
        self.assertNotEqual(classify.anticheat_class(pcgw.lookup(123, "Game")), "none")

    def test_fallback_verifies_each_candidate_once(self, api):
        api.side_effect = [
            page("Game", "|steam appid = 1234 |gog id = 123"),
            ["Game", ["Game", "Demo", "Demo", "Full"]],
            page("Demo", "|steam appid demo = 123\n<!-- |steam appid = 123 -->"),
            page("Full", "|steam appid = 123"),
        ]
        self.assertEqual(pcgw.lookup("123", "Game")["pcgw_page"], "Full")
        self.assertEqual([c.args[0].get("page", c.args[0]["action"]) for c in api.call_args_list],
                         ["Game", "opensearch", "Demo", "Full"])

    def test_missing_page_and_no_verified_search_result(self, api):
        api.side_effect = [{"error": {"code": "missingtitle"}}, ["Game", ["New"]],
                           page("New", "|steam appid = 987 <!-- 123 -->")]
        self.assertIsNone(pcgw.lookup("123", "Game"))

    def test_invalid_ids_do_not_query(self, api):
        for appid in ("", None, "123x"):
            self.assertIsNone(pcgw.lookup(appid, "Game"))
        api.assert_not_called()


class StoreData(unittest.TestCase):
    @patch.object(steam, "get_json")
    def test_missing_mac_is_unknown(self, get):
        for data in (None, {}, {"platforms": None}, {"platforms": {"windows": True}},
                     {"platforms": {"mac": "false"}}):
            get.return_value = {"123": {"success": True, "data": data}}
            self.assertIsNone(steam.mac_native(123))
        for mac in (False, True):
            get.return_value = {"123": {"success": True, "data": {"platforms": {"mac": mac}}}}
            self.assertIs(steam.mac_native(123), mac)

    @patch.object(awacy, "get_json")
    def test_incomplete_report_list_is_unavailable(self, get):
        for data in ([], {}, ["invalid"], [{"storeIds": {"other": 123}}]):
            get.return_value = data
            with self.assertRaises(ValueError):
                awacy.by_steam_id()

    @patch.object(awacy, "get_json")
    def test_preserve_unnamed_report(self, get):
        get.return_value = [{"storeIds": {"steam": 123}, "anticheats": None}]
        record = awacy.by_steam_id()["123"]
        self.assertEqual(record["anticheats"], [])
        self.assertEqual(classify.anticheat_class({"pcgw_page": "Game"}, record), "unknown")


@patch.object(http.urllib.request, "urlopen")
class Cache(unittest.TestCase):
    url = "https://example.invalid/fixture"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name) / "misc"
        for name, value in (("CACHE_DIR", tmp.name), ("_last_call", {})):
            p = patch.object(http, name, value)
            p.start()
            self.addCleanup(p.stop)

    def test_corrupt_cache_is_replaced_then_reused(self, fetch):
        fetch.side_effect = [io.BytesIO(b'{"v": 1}'), io.BytesIO(b'{"v": 2}')]
        http.get_json(self.url)
        path, = self.directory.glob("*.json")
        path.write_bytes(b'{"v":')
        with patch.object(http.time, "sleep") as sleep:
            self.assertEqual(http.get_json(self.url, min_interval=2.5), {"v": 2})
            sleep.assert_called_once()
        self.assertEqual(http.get_json(self.url), {"v": 2})
        self.assertEqual(fetch.call_count, 2)

    def test_incomplete_response_stops_preflight_without_caching(self, fetch):
        fetch.return_value.__enter__.return_value.read.side_effect = IncompleteRead(b'{"parse":')
        with self.assertRaisesRegex(RuntimeError, "Skipping launch"):
            runner.preflight("123", "Game")
        self.assertFalse(list(self.directory.parent.rglob("*.json")))

    def test_failed_refresh_leaves_old_response_intact(self, fetch):
        fetch.side_effect = [io.BytesIO(b'{"v": 1}'), io.BytesIO(b'{"v": 2}')]
        http.get_json(self.url)
        with patch.object(http.os, "replace", side_effect=OSError("interrupted")):
            with self.assertRaises(OSError):
                http.get_json(self.url, min_interval=0, max_age=0)
        self.assertEqual(http.get_json(self.url), {"v": 1})
        self.assertEqual(len(list(self.directory.iterdir())), 1)


if __name__ == "__main__":
    unittest.main()
