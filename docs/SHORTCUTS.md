# Finder shortcuts for Windows Steam

Use a writable Sikarugir wrapper with Windows Steam installed at `C:\Program Files (x86)\Steam`. Launch Steam in that wrapper, sign in, install a game in its default library, and complete any updates. The launcher expects `Contents/MacOS/wineskinlauncher` and the Sikarugir Custom EXE template. Test the wrapper manually first.

## Preview, then sync

```sh
wrapper="/Applications/Steam (Windows).app"
dest="$HOME/Applications"
python3 -m winetaster games --wrapper "$wrapper"
python3 -m winetaster shortcuts --wrapper "$wrapper" --dest "$dest" --dry-run
python3 -m winetaster shortcuts --wrapper "$wrapper" --dest "$dest"
```

Open the generated app from Finder or add it to native Steam as a non-Steam game. It starts Windows Steam with `-silent -applaunch APPID`. A login, license or update can still need attention in the Windows Steam window. Check behind other apps if the game seems to be missing.

Each game's `Contents/<Game>.app/Contents/Info.plist.cexe` inside the wrapper receives a copy of the wrapper settings once. Sync preserves that copy. A change to the main wrapper's renderer therefore does not update existing Custom EXEs. Some settings take effect only after you quit Windows Steam and all other programs in the wrapper.

The generator checks the AppID and wrapper before updating a launcher. It skips incomplete installs, name conflicts, foreign apps and unsafe links. Conflicting games can still be opened from Windows Steam. Missing icon data is harmless. Sync reuses existing artwork.

## Automatic updates and removal

```sh
python3 -m winetaster shortcuts --wrapper "$wrapper" --dest "$dest" --install
python3 -m winetaster shortcuts --uninstall
```

Installation syncs the apps and registers one per-user LaunchAgent watching the selected wrapper's `steamapps` directory. Installing again replaces the watched paths. The watcher runs the same Python interpreter and package, so keep that installation or checkout in place. The log at `~/Library/Logs/winetaster-shortcuts.log` includes game titles.

Uninstall checks that the watcher has stopped before removing its configuration. It keeps all apps. Sync never prunes shortcuts. To remove one, move the generated Finder app to the Trash. If the game is still installed, disable automatic updates first. Removing a matching Custom EXE from the wrapper also removes your per-game settings, so back those up first.

## Troubleshooting

- **Skipped shortcut.** Check the preview for a name collision, link or custom launch target. Winetaster requires a matching AppID and the Steam command it generated. It leaves other launchers alone.
- **Wrong graphics settings.** Check the game’s Custom EXE inside the wrapper. Restart Windows Steam after a renderer change.
- **Steam stays open.** Shortcuts leave Windows Steam and other games running. If Steam hangs, save work in the other games before quitting the wrapper.
- **Duplicate input.** Check for multiple active mappers. The [padkit setup guide](https://github.com/noahlincke/padkit#steam-controller-2026) covers Steam Controller profiles and Steam Input.

## Optional tray helper

For Sikarugir Wine 11, you can hide Windows Steam's tray icon. Compile the helper with MinGW from the repository root.

```sh
tray="$HOME/Library/Application Support/winetaster"
mkdir -p "$tray"
x86_64-w64-mingw32-gcc -O2 -s steam-tray.c -o "$tray/steam-tray.exe" -lshell32
```

Generated launchers look for this file at startup. The helper expects Steam's default Windows path and tray ID. If the icon is unavailable, the game can still launch. Move the helper out of that directory to restore the icon on the next Windows Steam restart. To show it immediately while the wrapper is running, use

```sh
contents="$wrapper/Contents"
SikarugirAppWine11=1 WINEPREFIX="$contents/SharedSupport/prefix" \
  DYLD_FALLBACK_LIBRARY_PATH="$contents/SharedSupport/wine/lib:$contents/Frameworks:/usr/lib" \
  "$contents/SharedSupport/wine/bin/wine" "$tray/steam-tray.exe" show
```
