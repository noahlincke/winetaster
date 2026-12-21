import csv
import io
import json
import os
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from winetaster import cli, shortcuts, wine


class CliTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.source = Path(tmp.name) / "games.csv"
        self.out = Path(tmp.name) / "out.csv"
        for module, func, value in (
            (cli.steam, "summary", ("Example", False)),
            (cli.steam, "mac_native", False),
            (cli.pcgw, "lookup", {"pcgw_page": "Example", "engine": "Unity", "direct3d": "11"}),
            (cli.awacy, "by_steam_id", {}),
        ):
            stub = patch.object(module, func, return_value=value)
            stub.start()
            self.addCleanup(stub.stop)
        self.stdout, self.stderr = io.StringIO(), io.StringIO()

    def invoke(self, *args):
        with redirect_stdout(self.stdout), redirect_stderr(self.stderr):
            cli.main(list(map(str, args)))
        return self.stdout.getvalue()

    def test_suggest_never_claims_a_test_or_launches(self):
        with patch("subprocess.Popen") as launch:
            result = json.loads(self.invoke("suggest", 10, "--json"))
        launch.assert_not_called()
        self.assertFalse(result["tested"])
        self.assertEqual(result["graphics_api"], "DX11")
        self.assertEqual(result["suggested_configs"], ["dxmt", "d3dmetal", "dxvk"])

    def test_suggest_prefers_mac_build(self):
        cli.steam.summary.return_value = ("Example", True)
        self.assertIn("native Mac build", self.invoke("suggest", 10))

    def test_wrapper_inventory_is_read_only(self):
        games = {"10": {"name": "Installed", "installed": True},
                 "20": {"name": "Downloading", "installed": False}}
        with patch.object(wine, "games", return_value=games) as scan, patch.object(shortcuts, "sync") as sync:
            listing = self.invoke("games", "--wrapper")
            scan.assert_called_once_with(shortcuts.prefix_path(shortcuts.WRAPPER))
            sync.assert_not_called()
        self.assertIn("10  Installed", listing)
        self.assertNotIn("Downloading", listing)

    def test_prefix_selection(self):
        with patch.dict(os.environ, {"WINEPREFIX": str(self.source.parent)}), \
                patch.object(wine, "games", return_value={}) as scan:
            self.invoke("games")
            scan.assert_called_once_with(self.source.parent)
            self.invoke("games", "--prefix", self.out)
            scan.assert_called_with(self.out)
            self.invoke("games", "--wrapper", self.source)
            scan.assert_called_with(shortcuts.prefix_path(self.source))

    def test_missing_library_explains_choices(self):
        with self.assertRaises(SystemExit):
            self.invoke("games", "--prefix", self.source)
        self.assertIn("--prefix", self.stderr.getvalue())
        self.assertIn("--wrapper", self.stderr.getvalue())
        self.assertFalse(self.source.exists())

    def test_run_preview_forwards_wine_build(self):
        with patch("winetaster.runner.run", return_value=None) as run:
            self.invoke("run", 10, "--wine", self.source, "--prefix", self.out, "--dry-run")
            self.assertEqual(run.call_args.args, ("10",))
            self.assertTrue(run.call_args.kwargs["dry_run"])
            self.assertEqual(run.call_args.kwargs["wine_bin"], str(self.source))
            self.assertEqual(run.call_args.kwargs["prefix"], str(self.out))

    def test_suggest_uses_graphics_options_only_when_known(self):
        for facts, expected in [({}, []), ({"vulkan": "true"}, ["moltenvk"]),
                                ({"direct3d": "12"}, ["d3dmetal"])]:
            self.stdout = io.StringIO()
            cli.pcgw.lookup.return_value = facts
            self.assertEqual(json.loads(self.invoke("suggest", 10, "--json"))["suggested_configs"], expected)

    def test_failed_sources_do_not_become_negative_claims(self):
        cli.steam.summary.side_effect = OSError("offline")
        cli.awacy.by_steam_id.side_effect = OSError("offline")
        data = json.loads(self.invoke("suggest", 10, "--name", "Example", "--json"))
        self.assertEqual(data["mac_native_on_steam"], "unknown")
        self.assertEqual(data["anticheat_class"], "unknown")
        self.assertIn("offline", self.stderr.getvalue())

    def test_classify_continues_with_unknowns_after_failed_lookup(self):
        cli.pcgw.lookup.side_effect = [OSError("invalid HTTP response"), cli.pcgw.lookup.return_value]
        self.source.write_text("game,id\nA,10\nB,20\n")
        self.invoke("classify", self.source, "-o", self.out)
        with self.out.open(encoding="utf-8-sig", newline="") as f:
            first, second = csv.DictReader(f)
        self.assertEqual(first["graphics_api"], "unknown")
        self.assertEqual(first["anticheat_class"], "unknown")
        self.assertEqual(second["graphics_api"], "DX11")
        self.assertIn("PCGamingWiki lookup failed", self.stderr.getvalue())

    def test_case_insensitive_headers_bom_quotes_and_skip_steam(self):
        self.source.write_text('Name,AppID,Note\n"Example, Inc.",10,keep\n', encoding="utf-8-sig")
        self.invoke("classify", self.source, "--out", self.out, "--skip-steam")
        cli.steam.mac_native.assert_not_called()
        with self.out.open(encoding="utf-8-sig", newline="") as f:
            row, = csv.DictReader(f)
        self.assertEqual(row["Name"], "Example, Inc.")
        self.assertEqual(row["Note"], "keep")
        self.assertEqual(row["mac_native_on_steam"], "unknown")
        self.assertEqual(row["cluster"], "DX11 | Unity")

    def test_rejects_invalid_libraries_before_lookup_or_output(self):
        for data in ("game,code\nA,10\n", "game,id\nA,10\nB,invalid\n", "name,id,id\nA,1,2\n",
                     "game,id\n,10\n", "game,id\nA,10,extra\n", "game,id,notes\nA,10\n"):
            self.source.write_text(data)
            with self.assertRaises(SystemExit):
                self.invoke("classify", self.source, "-o", self.out)
        self.assertFalse(self.out.exists())
        cli.awacy.by_steam_id.assert_not_called()
        cli.pcgw.lookup.assert_not_called()

    def test_rejects_ambiguous_and_reserved_headers_before_lookup_or_output(self):
        self.out.write_text("keep")
        for header in (" Name ", "APPID", " Engine ", *cli.NEW_COLUMNS):
            with self.subTest(header=header):
                self.source.write_text("game,id,%s\nA,10,20\n" % header)
                with self.assertRaises(SystemExit):
                    self.invoke("classify", self.source, "-o", self.out)
                self.assertEqual(self.out.read_text(), "keep")
        cli.awacy.by_steam_id.assert_not_called()
        cli.pcgw.lookup.assert_not_called()
        cli.steam.mac_native.assert_not_called()

    def test_never_overwrites_source_library(self):
        data = "game,id\nA,10\n"
        self.source.write_text(data)
        with self.assertRaises(SystemExit):
            self.invoke("classify", self.source, "-o", self.source)
        self.assertEqual(self.source.read_text(), data)
        cli.awacy.by_steam_id.assert_not_called()

    def test_bad_arguments_do_not_launch_or_install_an_agent(self):
        with patch.object(shortcuts, "install_agent") as install, patch("winetaster.runner.run") as run:
            for argv in (("run", "abc"), ("run", "10", "--observe", 0), ("run", "4294967296"),
                         ("run", "10", "--prefix", "dir", "--wrapper"),
                         ("shortcuts", "--dry-run", "--install"), ("shortcuts", "--install", "--uninstall")):
                with self.assertRaises(SystemExit):
                    self.invoke(*argv)
            run.assert_not_called()
            install.assert_not_called()

    def test_preview_forwards_paths(self):
        with patch.object(shortcuts, "sync") as sync:
            self.invoke("shortcuts", "--dry-run", "--wrapper", self.source, "--dest", self.out)
            sync.assert_called_once_with(str(self.source), str(self.out), dry_run=True)


if __name__ == "__main__":
    unittest.main()
