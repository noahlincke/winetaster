import json
import os
from pathlib import Path
import plistlib
import subprocess
import tempfile
import unittest
from unittest import mock

from winetaster import observe, runner, shortcuts, wine
from tests.test_shortcuts import fake_wrapper


class JudgeTest(unittest.TestCase):
    def test_outcomes(self):
        self.assertEqual(runner.judge(False, []), "crash-after-start")
        self.assertEqual(runner.judge(True, []), "renders-unverified")
        self.assertEqual(runner.judge(True, [{"mean": 0.01, "max": 0.05}]), "black-screen")

    def test_black_window_with_gray_border_and_no_hud(self):
        # Path of Exile 2 under DXMT: black frame, gray strip at the bottom, no HUD.
        self.assertEqual(runner.judge(True, [{"mean": 0.01, "max": 0.2, "fps": None}] * 3), "black-screen")

    def test_dark_scene_with_hud_renders(self):
        # Deadlock under D3DMetal: mostly black loading dialog, but the HUD shows frames.
        self.assertEqual(runner.judge(True, [{"mean": 0.02, "max": 0.9, "fps": 111.4}]), "renders")


class SteamTaskTest(unittest.TestCase):
    LOG = (
        '[2026-11-08 14:15:30] GameAction [AppID 2694490, ActionID 1] : LaunchApp changed task to CheckShaderDepotManifest with ""\n'
        '[2026-11-08 14:15:31] GameAction [AppID 1422450, ActionID 2] : LaunchApp changed task to Completed with ""\n'
        '[2026-11-08 14:15:32] GameAction [AppID 2694490, ActionID 1] : LaunchApp changed task to DownloadingDepots with ""\n')

    def test_last_task_for_app(self):
        self.assertEqual(runner.steam_launch_task(self.LOG, 2694490), "DownloadingDepots")
        self.assertIn(runner.steam_launch_task(self.LOG, 2694490), runner.DOWNLOAD_TASKS)
        self.assertEqual(runner.steam_launch_task(self.LOG, "1422450"), "Completed")
        self.assertIsNone(runner.steam_launch_task(self.LOG, 1533420))

    def test_read_only_new_log_data_and_handle_truncation(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "console_log.txt"
            self.assertEqual(runner._read_log(path, 0), ("", 0))
            path.write_bytes(b"historical data")
            offset = runner._log_size(path)
            with path.open("ab") as f:
                f.write(b"new")
            self.assertEqual(runner._read_log(path, offset), ("new", offset + 3))
            path.write_bytes(b"rotated")
            self.assertEqual(runner._read_log(path, offset), ("rotated", 7))


class ErrorDialogTest(unittest.TestCase):
    def test_error_text(self):
        self.assertEqual(observe.error_text(["Path of Exile 2", "Exception: GetAdapterInfo:", "OK"]),
                         "Exception: GetAdapterInfo:")
        self.assertIsNone(observe.error_text(["Early Development Build", "OK", "Don't show this again"]))

    def test_dialog_wins(self):
        dialog = {"text": "Exception: GetAdapterInfo:"}
        self.assertEqual(runner.judge(True, [{"mean": 0.5, "max": 0.9, "fps": 60}], dialog), "error-dialog")

    def test_find_error_dialog_skips_main_window(self):
        wins = [{"id": 1, "w": 1600, "h": 900, "title": "Path of Exile 2"},
                {"id": 2, "w": 420, "h": 160, "title": "Path of Exile 2"}]
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(runner.observe, "screenshot", return_value=True) as shot, \
                mock.patch.object(runner.observe, "read_text", return_value=["Exception: GetAdapterInfo:"]):
            found = runner.find_error_dialog(wins, 1, d, log=lambda *a: None)
        self.assertEqual(found["text"], "Exception: GetAdapterInfo:")
        self.assertEqual(shot.call_count, 1)
        self.assertEqual(shot.call_args[0][0], 2)


class HudTests(unittest.TestCase):
    def test_stray_numeric_text_is_not_a_frame_rate(self):
        boxes = [{"text": s} for s in ("Level", "2026", "Continue")]
        self.assertIsNone(observe.parse_hud(boxes)["fps"])
        self.assertEqual(runner.judge(True, [{"error": "cannot read image"}]), "renders-unverified")

    def test_values_must_match_metal_hud_rows(self):
        def box(text, x, y):
            return {"text": text, "x": x, "y": y, "h": .02}
        boxes = [box("Metal: 2.2GB", .6, .9), box("2026", .9, .3),
                 box("FPS", .6, .8), box("58.06", .9, .801), box("GPU", .6, .7),
                 box("17.22ms", .9, .6), box("2.5ms", .9, .698)]
        hud = observe.parse_hud(boxes)
        self.assertEqual(hud["fps"], 58.06)
        self.assertEqual(hud["gpu_ms"], 2.5)
        self.assertIsNone(observe.parse_hud(boxes[:-1])["gpu_ms"])
        self.assertIsNone(observe.parse_hud(boxes + [box("100", .8, .8)])["fps"])


class ProcessTest(unittest.TestCase):
    @mock.patch.object(subprocess, "run")
    def test_matches_install_folder_boundaries_and_both_path_styles(self, ps):
        ps.return_value.stdout = "\n".join([
            r"  42 C:\Program Files (x86)\Steam\steamapps\common\Example Game\play.exe",
            r"  43 C:\Steam\steamapps\common\Example Game\UnityCrashHandler64.exe",
            r"  44 C:\Steam\steamapps\common\Example Game II\play.exe",
            "  45 /prefix/drive_c/Steam/steamapps/common/example game/play.exe",
            "  46 /prefix/drive_c/Steam/steamapps/common/other/play.exe",
        ])
        self.assertEqual(observe.game_pids("Example Game"), [42, 45])

    def test_main_window(self):
        large = {"w": 900, "h": 700}
        self.assertIs(observe.main_window([{"w": 300, "h": 200}, large]), large)
        self.assertIsNone(observe.main_window([{"w": 300, "h": 10}]))


class RunnerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.prefix = self.root / "Wine Prefix"
        self.steam = wine.steam_dir(self.prefix)
        self.setup_library(self.steam)
        self.binary = self.root / "Wine Test"
        self.binary.touch(mode=0o755)
        self.output = self.root / "results"
        self.patch(runner.platform, "system", "Darwin")
        self.patch(runner, "_machine", {"macos": "test", "chip": "test"})
        self.patch(runner.time, "sleep", None)
        self.patch(observe, "prepare_helper", "helper")
        self.patch(observe, "game_pids", [])
        self.patch(observe, "windows", [{"id": 12, "w": 800, "h": 600}])
        self.patch(observe, "screenshot", True)
        self.patch(observe, "brightness", {"mean": 0.5, "max": 0.9})
        self.patch(observe, "read_hud", {"fps": 60, "layer": "DXMT"})
        self.patch(runner.pcgw, "lookup", {"pcgw_page": "Example", "direct3d": "11"})
        self.patch(runner.awacy, "by_steam_id", {})
        self.process = mock.Mock()
        self.process.poll.return_value = None
        self.patch(subprocess, "Popen", self.process)

    def patch(self, obj, attr, value):
        stub = mock.patch.object(obj, attr, return_value=value)
        stub.start()
        self.addCleanup(stub.stop)

    def setup_library(self, steam):
        (steam / "steamapps/common/Game").mkdir(parents=True)
        (steam / "steam.exe").touch()
        (steam / "steamapps/appmanifest_10.acf").write_text(
            '"AppState"\n{\n"appid" "10"\n"name" "Sample"\n"StateFlags" "4"\n"installdir" "Game"\n}\n')

    def run_sample(self, **kwargs):
        if "wrapper" not in kwargs:
            kwargs.setdefault("prefix", self.prefix)
            kwargs.setdefault("wine_bin", self.binary)
        return runner.run("10", results_dir=self.output, log=lambda *a: None, **kwargs)

    def setup_wrapper(self):
        wrapper = Path(fake_wrapper(self.root, []))
        self.setup_library(Path(shortcuts.steam_dir(wrapper)))
        return wrapper

    def test_single_game_loads_only_one_manifest_and_skips_links(self):
        with mock.patch.object(wine, "games", side_effect=AssertionError("whole library scan")):
            self.run_sample(dry_run=True)
        path = self.steam / "steamapps/appmanifest_10.acf"
        moved = path.rename(self.root / "other.acf")
        path.symlink_to(moved)
        self.assertEqual(wine.games(self.prefix), {})
        with self.assertRaisesRegex(ValueError, "not installed"):
            self.run_sample()
        subprocess.Popen.assert_not_called()

    def test_preview_uses_only_local_files(self):
        logs = []
        runner.run("10", prefix=self.prefix, wine_bin=self.binary, dry_run=True,
                   results_dir=self.output, log=logs.append)
        self.assertIn("-applaunch 10", logs[1])
        self.assertFalse(self.output.exists())
        runner.pcgw.lookup.assert_not_called()
        runner.awacy.by_steam_id.assert_not_called()
        observe.prepare_helper.assert_not_called()
        observe.game_pids.assert_not_called()
        subprocess.Popen.assert_not_called()

    def test_wine_launch_and_observations_leave_session_running(self):
        observe.game_pids.side_effect = [[], [42], [42], [42], [42]]
        result = self.run_sample()
        subprocess.Popen.assert_called_once()
        args, kw = subprocess.Popen.call_args
        self.assertEqual(args[0], [str(self.binary), str(self.steam / "steam.exe"),
                                   "-silent", "-applaunch", "10"])
        self.assertEqual(kw["env"]["WINEPREFIX"], str(self.prefix))
        self.assertTrue(kw["start_new_session"])
        self.process.kill.assert_not_called()
        self.process.terminate.assert_not_called()
        self.assertEqual(result["result"], "renders")
        self.assertEqual(result["runtime"], "wine")
        self.assertEqual(result["schema_version"], 2)
        self.assertEqual(result["fps_median"], 60)
        self.assertEqual(result["layer_seen"], "DXMT")
        self.assertEqual(len(result["samples"]), 3)
        path, = self.output.glob("10/*/result.json")
        self.assertEqual(json.loads(path.read_text()), result)
        self.assertNotIn(str(self.root), path.read_text())

    def test_lone_error_window_is_not_a_rendered_game(self):
        observe.game_pids.side_effect = [[], [42], [42]]
        observe.windows.return_value = [{"id": 16, "w": 400, "h": 180, "title": "Example"}]
        with mock.patch.object(observe, "read_text", return_value=["Fatal error", "OK"]):
            result = self.run_sample()
        self.assertEqual(result["result"], "error-dialog")
        self.assertEqual(result["error_dialog"]["text"], "Fatal error")
        self.assertEqual(result["error_dialog"]["shot"], "shot1.png")
        observe.read_hud.assert_not_called()

    def test_existing_wrapper_launch_is_literal_and_preserves_settings(self):
        wrapper = self.setup_wrapper()
        shortcuts.sync(wrapper, self.root / "apps", log=lambda *a: None)
        cexe = wrapper / "Contents/Sample.app/Contents/Info.plist.cexe"
        initial = cexe.read_bytes()
        observe.game_pids.side_effect = [[], [4], []]
        observe.windows.side_effect = [observe.windows.return_value, []]
        with mock.patch.dict(os.environ, {"WINEPREFIX": "/elsewhere"}):
            result = self.run_sample(wrapper=wrapper)
        args, kw = subprocess.Popen.call_args
        self.assertEqual(args[0], [str(wrapper / "Contents/MacOS/wineskinlauncher"), "CustomEXE", "Sample.app"])
        self.assertNotIn("WINEPREFIX", kw["env"])
        self.assertEqual(cexe.read_bytes(), initial)
        self.assertEqual(result["runtime"], "sikarugir")
        self.assertEqual(result["result"], "crash-after-start")

    def test_refuse_missing_foreign_redirected_and_linked_custom_exes(self):
        wrapper = self.setup_wrapper()
        app = wrapper / "Contents/Sample.app"
        with self.assertRaisesRegex(ValueError, "no Custom EXE"):
            self.run_sample(wrapper=wrapper)
        self.assertFalse(app.exists())
        shortcuts.sync(wrapper, self.root / "apps", log=lambda *a: None)
        settings = app / "Contents/Info.plist.cexe"
        initial = plistlib.loads(settings.read_bytes())
        for key, value in [("Program Flags", "-applaunch 11"), ("Program Name and Path", "/other.exe"),
                           ("CFBundleIdentifier", "foreign")]:
            settings.write_bytes(plistlib.dumps({**initial, key: value}))
            with self.assertRaisesRegex(ValueError, "does not match"):
                self.run_sample(wrapper=wrapper)
        other = app.rename(wrapper / "Contents/Other.app")
        app.symlink_to(other, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "unsafe"):
            self.run_sample(wrapper=wrapper)
        runner.pcgw.lookup.assert_not_called()
        subprocess.Popen.assert_not_called()

    def test_no_launch_when_install_or_runtime_is_wrong(self):
        with self.assertRaisesRegex(ValueError, "own Wine build"):
            self.run_sample(wrapper="wrapper", wine_bin=self.binary)
        with self.assertRaisesRegex(ValueError, "executable"):
            self.run_sample(wine_bin=self.root / "missing")
        path = self.steam / "steamapps/appmanifest_10.acf"
        original = path.read_text()
        for text in (original.replace('"Game"', '".."'), original.replace('"Game"', '"Other"'),
                     original.replace('"4"', '"0"'), original.replace('"10"', '"11"')):
            path.write_text(text)
            with self.assertRaises(ValueError):
                self.run_sample()
        runner.pcgw.lookup.assert_not_called()
        subprocess.Popen.assert_not_called()

    def test_no_launch_on_uncertain_or_reported_anti_cheat(self):
        for report in ("VAC", "BattlEye", "Vanguard", "Custom", ""):
            runner.awacy.by_steam_id.return_value = {"10": {"anticheats": [report]}}
            with self.assertRaisesRegex(ValueError, "Skipping launch"):
                self.run_sample()
        runner.awacy.by_steam_id.return_value = {}
        runner.pcgw.lookup.return_value = None
        with self.assertRaisesRegex(ValueError, "unknown"):
            self.run_sample()
        runner.awacy.by_steam_id.side_effect = OSError("offline")
        with self.assertRaisesRegex(RuntimeError, "could not check anti-cheat"):
            self.run_sample()
        subprocess.Popen.assert_not_called()
        self.assertFalse(self.output.exists())

    def test_no_retries_for_downloads_or_license_prompts(self):
        for task, expected in [("ShowEula", "needs-input"), ("DownloadingDepots", "needs-update")]:
            text = "GameAction [AppID 10, ActionID 1] : LaunchApp changed task to " + task
            with mock.patch.object(runner, "_read_log", return_value=(text, len(text))):
                result = self.run_sample()
            self.assertEqual(result["result"], expected)
            self.assertEqual(result["steam_task"], task)
            subprocess.Popen.assert_called_once()
            subprocess.Popen.reset_mock()
        self.assertEqual(len(list(self.output.glob("10/*/result.json"))), 2)

    def test_another_running_game_is_not_observed(self):
        observe.game_pids.return_value = [99]
        with self.assertRaisesRegex(ValueError, "close other instances"):
            self.run_sample()
        runner.pcgw.lookup.assert_not_called()
        subprocess.Popen.assert_not_called()

    def test_missing_helper_prevents_launch(self):
        observe.prepare_helper.side_effect = OSError("missing compiler")
        with self.assertRaisesRegex(OSError, "missing compiler"):
            self.run_sample()
        subprocess.Popen.assert_not_called()

    def test_failed_launcher_records_error(self):
        self.process.poll.return_value = self.process.returncode = 17
        result = self.run_sample()
        self.assertEqual(result["result"], "harness-error")
        self.assertIn("17", result["error"])
        subprocess.Popen.assert_called_once()

    def test_process_timeout(self):
        with mock.patch.object(runner.time, "monotonic", side_effect=[0, 300, 301]):
            self.assertEqual(self.run_sample()["result"], "no-launch")
        subprocess.Popen.assert_called_once()


if __name__ == "__main__":
    unittest.main()
