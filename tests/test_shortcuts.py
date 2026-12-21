import os
from pathlib import Path
import plistlib
import struct
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from winetaster import shortcuts


def manifest(wrapper, appid, name, flags=4):
    path = Path(shortcuts.steam_dir(wrapper)) / "steamapps" / ("appmanifest_%s.acf" % appid)
    name = name.replace('\\', '\\\\').replace('"', '\\"')
    path.write_text('"AppState"\n{\n"appid" "%s"\n"name" "%s"\n"StateFlags" "%s"\n}\n'
                    % (appid, name, flags))
    return path


def fake_wrapper(root, manifests, cexe_template=True):
    """A minimal Sikarugir wrapper with a Steam folder holding the given manifests."""
    wrapper = os.path.join(root, "Steam (Windows).app")
    apps = os.path.join(shortcuts.steam_dir(wrapper), "steamapps")
    os.makedirs(apps)
    (Path(apps).parent / "steam.exe").touch()
    launcher = Path(wrapper) / "Contents/MacOS/wineskinlauncher"
    launcher.parent.mkdir()
    launcher.touch(mode=0o755)
    for game in manifests:
        manifest(wrapper, *game)
    contents = os.path.join(wrapper, "Contents")
    with open(os.path.join(contents, "Info.plist"), "wb") as f:
        plistlib.dump({"D3DMETAL": True, "Program Flags": ""}, f)
    if cexe_template:
        t = os.path.join(contents, "Configure.app", "Contents", "Resources", "CustomEXE.app", "Contents")
        os.makedirs(os.path.join(t, "MacOS"))
        with open(os.path.join(t, "Info.plist"), "wb") as f:
            plistlib.dump({"CFBundleExecutable": "CustomEXE"}, f)
    return wrapper


class NameTest(unittest.TestCase):
    def test_strips_trademarks_and_slashes(self):
        self.assertEqual(shortcuts.app_name("LEGO® Party!"), "LEGO Party!")
        self.assertEqual(shortcuts.app_name("Foo™: Bar/Baz"), "Foo - Bar-Baz")


class AppinfoTest(unittest.TestCase):
    def test_walks_v29_records(self):
        rec1, rec2 = b"x" * 10, b"clienticon\x00" + b"a" * 40 + b"\x00"
        data = struct.pack("<IIQ", 0x07564429, 1, 0)
        for appid, rec in ((10, rec1), (20, rec2)):
            data += struct.pack("<II", appid, len(rec)) + rec
        data += struct.pack("<I", 0)
        self.assertEqual([a for a, _ in shortcuts._appinfo_records(data)], [10, 20])
        self.assertIn(b"a" * 40, dict(shortcuts._appinfo_records(data))[20])

    def test_ignores_bad_or_incomplete_data(self):
        for bad in (b"", b"bad", b"x" * 30, struct.pack("<IIII", 0x07564428, 1, 100, 20)):
            self.assertEqual(list(shortcuts._appinfo_records(bad)), [])


class SyncTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.dest = self.root / "Game Apps"
        self.wrapper = Path(fake_wrapper(self.root, [
            ("100", "Game One", 4),
            ("228980", "Steamworks Common Redistributables", 4),
            ("300", "Still Downloading", 1026),
        ]))
        self.steam = Path(shortcuts.steam_dir(self.wrapper))
        self.app = self.dest / "Game One.app"
        self.info = self.app / "Contents/Info.plist"
        self.launch = self.app / "Contents/MacOS/launch"
        self.cexe = self.wrapper / "Contents/Game One.app"
        self.settings = self.cexe / "Contents/Info.plist.cexe"
        self.log = []

    def sync(self, **kwargs):
        return shortcuts.sync(self.wrapper, self.dest, log=self.log.append, **kwargs)

    def test_makes_only_installed_game_and_silent_cexe(self):
        self.assertEqual(self.sync(), [("Game One", "created")])
        self.assertEqual(list(self.dest.iterdir()), [self.app])
        settings = plistlib.loads(self.settings.read_bytes())
        self.assertEqual(settings["Program Flags"], "-silent -applaunch 100")
        self.assertTrue(settings["D3DMETAL"])
        script = self.launch.read_text()
        self.assertIn('if [ -f "$TRAY" ]', script)
        self.assertIn('"$TRAY" hide && break', script)
        self.assertNotIn("kill", script)
        self.assertNotIn("gameprocess_log", script)
        self.assertTrue(os.access(self.launch, os.X_OK))

    def test_launch_passes_literal_arguments_and_returns_launcher_status(self):
        title = """It's "great" $(touch INJECTED) `touch INJECTED` $HOME & [*]"""
        self.wrapper = self.wrapper.rename(self.root / (title + ".app"))
        manifest(self.wrapper, "100", title)
        launcher = self.wrapper / "Contents/MacOS/wineskinlauncher"
        launcher.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\nexit 17\n')
        launcher.chmod(0o755)
        self.sync()
        result = subprocess.run([self.dest / (title + ".app") / "Contents/MacOS/launch"],
                                cwd=self.root, env={"HOME": str(self.root)},
                                capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, 17, result.stderr)
        self.assertEqual(result.stdout.splitlines(), ["CustomEXE", title + ".app"])
        self.assertFalse((self.root / "INJECTED").exists())

    def test_only_numeric_matching_manifest_ids(self):
        for aid in ("0", "014", "4294967296", "123;echo unsafe", "٤"):
            manifest(self.wrapper, aid, "Bad ID")
        manifest(self.wrapper, "12", "Wrong ID").rename(self.steam / "steamapps/appmanifest_13.acf")
        manifest(self.wrapper, "11", "Invalid flags", "NaN")
        manifest(self.wrapper, "15", "™")
        self.sync()
        self.assertEqual(list(self.dest.iterdir()), [self.app])

    def test_preview_never_writes_or_runs_programs(self):
        with patch.object(subprocess, "run") as run:
            self.assertEqual(self.sync(dry_run=True), [("Game One", "created")])
            run.assert_not_called()
        self.assertIn("would create", self.log[0])
        self.assertFalse(self.dest.exists())
        self.assertFalse(self.cexe.exists())
        self.sync()
        self.launch.write_text("old")
        self.assertEqual(self.sync(dry_run=True), [("Game One", "updated")])
        self.assertEqual(self.launch.read_text(), "old")

    def test_no_rewrites_and_no_pruning(self):
        self.sync()
        settings = plistlib.loads(self.settings.read_bytes())
        settings["Program Flags"] += " -my-preference"
        self.settings.write_bytes(plistlib.dumps(settings))
        files = [self.settings, self.cexe / "Contents/Info.plist", self.info, self.launch]
        before = [(f.read_bytes(), f.stat().st_ino) for f in files]
        self.assertEqual(self.sync(), [])
        path = manifest(self.wrapper, "100", "Game One", flags=2)
        self.assertEqual(self.sync(), [])
        path.unlink()
        self.assertEqual(self.sync(), [])
        self.assertEqual([(f.read_bytes(), f.stat().st_ino) for f in files], before)

    def test_leaves_foreign_app_and_cexe_alone(self):
        self.info.parent.mkdir(parents=True)
        self.info.write_bytes(plistlib.dumps({"CFBundleIdentifier": "com.example.native"}))
        self.sync()
        self.assertFalse(self.launch.exists())
        self.assertFalse(self.cexe.exists())
        self.app.rename(self.dest / "Other.app")
        self.settings.parent.mkdir(parents=True)
        self.settings.write_bytes(b"user settings")
        self.sync()
        self.assertFalse(self.app.exists())
        self.assertEqual(self.settings.read_bytes(), b"user settings")

    def test_skips_other_wrapper_or_appid_even_when_title_matches(self):
        self.sync()
        other = fake_wrapper(self.root / "other", [("100", "Game One", 4)])
        original = self.info.read_bytes()
        self.assertEqual(shortcuts.sync(other, self.dest, self.log.append), [])
        self.assertFalse((Path(other) / "Contents/Game One.app").exists())
        self.cexe.rename(self.wrapper / "Contents/Old.app")
        manifest(self.wrapper, "100", "Game One", flags=2)
        manifest(self.wrapper, "200", "Game One")
        self.assertEqual(self.sync(), [])
        self.assertFalse(self.cexe.exists())
        self.assertEqual(self.info.read_bytes(), original)

    def test_refreshes_only_known_legacy_launchers(self):
        self.sync()
        info = plistlib.loads(self.info.read_bytes())
        del info["WinetasterWrapper"]
        self.info.write_bytes(plistlib.dumps(info))
        legacy = ('#!/bin/sh\n# Made by winetaster: opens Game One through the shared Windows Steam.\n'
                  'W="%s"\n"$W/Contents/MacOS/wineskinlauncher" CustomEXE "Game One.app" &\n')
        self.launch.write_text(legacy % "/other.app")
        self.assertEqual(self.sync(), [])
        self.assertEqual(self.launch.read_text(), legacy % "/other.app")
        self.launch.write_text(legacy % self.wrapper)
        self.assertEqual(self.sync(), [("Game One", "updated")])
        self.assertEqual(plistlib.loads(self.info.read_bytes())["WinetasterWrapper"], str(self.wrapper))

    def test_colliding_normalized_names_are_skipped_in_preview_and_sync(self):
        manifest(self.wrapper, "100", "Café™: One")
        manifest(self.wrapper, "101", "CAFE\u0301 - ONE")
        self.assertEqual(self.sync(dry_run=True), [])
        self.assertEqual(self.sync(), [])
        self.assertFalse(self.dest.exists())
        self.assertIn("duplicate", self.log[0])

    def test_symlinked_apps_and_nested_paths_are_skipped(self):
        self.sync()
        for path in (self.app, self.cexe, self.info, self.settings, self.launch.parent, self.launch):
            with self.subTest(path=path):
                saved = path.rename(self.root / "original")
                path.symlink_to(saved)
                self.assertEqual(self.sync(), [])
                self.assertIn("skipped", self.log[-1])
                self.assertTrue(path.is_symlink())
                path.unlink()
                saved.rename(path)
        (self.app / "Contents/Resources").symlink_to(self.root / "missing")
        self.sync()
        self.assertIn("skipped", self.log[-1])

    def test_bad_icon_conversion_and_single_appinfo_scan(self):
        manifest(self.wrapper, "101", "Second")
        cache = self.steam / "appcache"
        cache.mkdir()
        data = struct.pack("<II", 0x07564428, 1)
        for aid in (100, 101):
            data += struct.pack("<II", aid, 40) + b"a" * 40
        (cache / "appinfo.vdf").write_bytes(data)
        ico = self.steam / "steam/games" / ("a" * 40 + ".ico")
        ico.parent.mkdir(parents=True)
        ico.write_bytes(b"bad")
        with patch.object(shortcuts, "_appinfo_records", wraps=shortcuts._appinfo_records) as scan, \
                patch.object(subprocess, "run", side_effect=OSError("bad icon")) as run:
            self.assertEqual(len(self.sync()), 2)
            self.assertEqual(run.call_count, 2)
            scan.assert_called_once()
        self.assertNotIn("CFBundleIconFile", plistlib.loads(self.info.read_bytes()))

    def test_icon_added_later_is_previewed_once_and_then_cached(self):
        self.sync()
        src = self.steam / "appcache/librarycache/100/logo.png"
        src.parent.mkdir(parents=True)
        src.touch()
        with patch.object(shortcuts, "_make_icns", return_value=b"icns") as convert:
            self.assertEqual(self.sync(dry_run=True), [("Game One", "updated")])
            convert.assert_not_called()
            self.assertEqual(self.sync(), [("Game One", "updated")])
            convert.assert_called_once()
        self.assertEqual((self.app / "Contents/Resources/icon.icns").read_bytes(), b"icns")
        with patch.object(shortcuts, "_client_icons") as scan:
            self.assertEqual(self.sync(), [])
            scan.assert_not_called()

    def test_invalid_paths_raise_even_in_preview(self):
        bad = self.root / "file"
        bad.touch()
        for wrapper, dest in ((self.root, self.dest), (self.wrapper, bad), (self.wrapper, ""),
                              (self.wrapper, self.wrapper / "Contents")):
            with self.assertRaises((ValueError, OSError)):
                shortcuts.sync(wrapper, dest, dry_run=True)

    def test_preview_rejects_missing_template_without_partial_bundles(self):
        self.wrapper = Path(fake_wrapper(self.root / "other", [("100", "Game One", 4)], False))
        with self.assertRaises(OSError):
            self.sync(dry_run=True)
        self.assertFalse(self.dest.exists())

    def test_requires_both_launcher_and_steam(self):
        for path in (self.wrapper / "Contents/MacOS/wineskinlauncher", self.steam / "steam.exe"):
            path.unlink()
            for preview in (True, False):
                with self.assertRaisesRegex(ValueError, "missing"):
                    self.sync(dry_run=preview)
                self.assertFalse(self.app.exists())
                self.assertFalse(self.cexe.exists())
            path.touch(mode=0o755)

    def test_redirected_game_is_not_relinked(self):
        self.sync()
        data = plistlib.loads(self.settings.read_bytes())
        data["Program Flags"] = "-silent -applaunch 123"
        self.settings.write_bytes(plistlib.dumps(data))
        self.app.rename(self.root / "saved.app")
        for preview in (True, False):
            self.assertEqual(self.sync(dry_run=preview), [])
            self.assertIn("mismatched", self.log[-1])
            self.assertFalse(self.app.exists())
            self.assertEqual(plistlib.loads(self.settings.read_bytes()), data)

    def test_uninstall_keeps_plist_on_failure_and_checks_by_label(self):
        path = self.root / "watch.plist"
        path.write_bytes(b"untouched")
        with patch.object(shortcuts, "agent_path", return_value=path), patch.object(subprocess, "run") as run:
            run.side_effect = [subprocess.CompletedProcess([], 1, stderr="denied"),
                               subprocess.CompletedProcess([], 0)]
            with self.assertRaisesRegex(RuntimeError, "denied"):
                shortcuts.uninstall_agent()
            self.assertEqual(path.read_bytes(), b"untouched")
            self.assertEqual(run.call_args_list[0].args[0], ["launchctl", "bootout",
                             "gui/%d/%s" % (os.getuid(), shortcuts.AGENT)])
            run.side_effect = [subprocess.CompletedProcess([], code) for code in (0, 0, 113)]
            with patch.object(shortcuts.time, "sleep"):
                shortcuts.uninstall_agent()
            self.assertFalse(path.exists())

    def test_agent_uses_absolute_paths_for_both_arguments_and_watch(self):
        path = self.root / "launch agent.plist"
        with patch.object(shortcuts, "agent_path", return_value=str(path)), \
                patch.object(subprocess, "run") as run:
            run.side_effect = [subprocess.CompletedProcess([], code) for code in (3, 113, 0)]
            shortcuts.install_agent(os.path.relpath(self.wrapper), os.path.relpath(self.dest))
            self.assertEqual(run.call_count, 3)
        agent = plistlib.loads(path.read_bytes())
        self.assertEqual(agent["ProgramArguments"][-4:],
                         ["--wrapper", str(self.wrapper), "--dest", str(self.dest)])
        self.assertEqual(agent["WatchPaths"], [str(self.steam / "steamapps")])


if __name__ == "__main__":
    unittest.main()
