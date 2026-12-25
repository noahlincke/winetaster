# Winetaster

Find a starting point for a Windows Steam game on a Mac. Look up its graphics options, see what happens when you launch it through Wine, or put it in Finder.

[Download Winetaster](https://github.com/noahlincke/winetaster/releases/latest) · [Leave a tip](https://github.com/sponsors/noahlincke?frequency=one-time)

| I want to… | Command | What it does |
| --- | --- | --- |
| [Check one game](#look-up-a-game) | `suggest` | Looks up a Mac build, graphics API, engine and anti-cheat reports |
| [Check a library](#check-a-library) | `classify` | Adds metadata to a CSV and groups similar games |
| [Find an installed game](#find-an-installed-game) | `games` | Reads Steam manifests in a Wine prefix |
| [Check a launch](#observe-a-launch) | `run` | Starts the game once and saves local observations |
| [Launch from Finder](#launch-from-finder) | `shortcuts` | Creates Mac apps for games in a Sikarugir Wine wrapper |

Winetaster is an independent project. Lookups need Python 3.9 or later and an internet connection. You supply Wine, any graphics libraries, Windows Steam and the games you want to run.

## Look up a game

Download the [source](https://github.com/noahlincke/winetaster/archive/refs/heads/main.zip) and open a terminal in the extracted folder, or use Git.

```sh
git clone https://github.com/noahlincke/winetaster.git
cd winetaster
python3 -m winetaster suggest 2414270
```

Use the number in the [Steam store URL](https://store.steampowered.com/app/2414270/). For example, a lookup for Sunderfolk can return

```text
Sunderfolk (Steam 2414270)
Mac build on Steam: no
PCGamingWiki: Sunderfolk | Unity | DX11
Anti-cheat: none reported
Graphics options for Wine (untested): DXMT / D3DMetal / DXVK
```

If Steam offers a Mac build, try that first. For Windows games, check which options your Wine build supports. D3DMetal is an optional Apple library. DXVK requires Vulkan support such as MoltenVK on macOS. Winetaster leaves your graphics settings alone.

- Use `--json` to read suggestions in a script. `tested: false` identifies a metadata lookup.
- Use `--name "Game title"` if the title is missing or differs on PCGamingWiki. A match requires the Steam AppID.
- To run `winetaster` from any folder, install from the repository root with `uv tool install .` or `pipx install .`. The `python3 -m` examples work from the checkout without installing anything.

## Check a library

```sh
python3 -m winetaster classify examples/library.csv -o classified.csv
```

Use the [example CSV](examples/library.csv) as a template. Include one title column (`game` or `name`) and one Steam AppID column (`appid` or `id`). Winetaster preserves extra columns and rejects headers that conflict with its results. Choose a separate output path. An existing output file is replaced.

Games in the same group share a graphics API and engine family. Use the groups to choose a representative game to test. Individual games can use different renderers or anti-cheat protections.

## Find an installed game

A Wine prefix is the directory that contains the Windows files for a Wine installation. Winetaster reads the default library under `C:\Program Files (x86)\Steam`. Use `--prefix DIR` to pick a prefix or omit it to use `$WINEPREFIX` or `~/.wine`.

```sh
python3 -m winetaster games
python3 -m winetaster run 2414270 --dry-run
```

Both commands only inspect local files. Substitute an AppID from your list. The preview checks the game directory, Steam executable and launch command. Use `--wine PATH` with `run` to select a specific Wine executable. The default is `wine` on your PATH.

**Using a Sikarugir wrapper?** Use `games --wrapper` and `run 2414270 --wrapper --dry-run`. The wrapper supplies Wine. A launch requires the per-game Custom EXE created by [shortcuts](#launch-from-finder).

## Observe a launch

**Without `--dry-run`, this requests a real Steam launch.** Sign in, finish updates and close any other instance of the game. Check the game’s anti-cheat policy. The runner skips games with reported or unknown protection. Reports can be incomplete.

On macOS, install Apple’s command line tools for the Swift helper. Grant Screen Recording access to the app running Winetaster for window captures. For FPS readings, enable the Metal performance HUD in your environment before starting the game.

```sh
python3 -m winetaster run 2414270 --observe 30
```

Winetaster asks Steam to start the game once. Steam activity, local files and cloud saves can change. Winetaster leaves Steam and the game running. To compare settings, change one option between runs.

Open `results/<appid>/<attempt>/` for screenshots and `result.json`. A `renders` result means the sampled window appeared to draw something. Check controls, menus and multiplayer separately. See [how to interpret a report](docs/DESIGN.md).

## Launch from Finder

This optional workflow needs a writable [Sikarugir](https://github.com/Sikarugir-App/Sikarugir) Wine wrapper. The default is `/Applications/Steam (Windows).app`. Pass `--wrapper "/path/to/Steam.app"` to choose another.

```sh
python3 -m winetaster games --wrapper
python3 -m winetaster shortcuts --dest "$HOME/Applications" --dry-run
```

Review the preview. To create the apps, repeat the second command without `--dry-run`. This writes Finder apps to your destination and creates per-game Custom EXEs **inside the wrapper**. Sync preserves per-game settings and leaves existing shortcuts in place. Finder launches go directly through Steam and skip Winetaster’s online checks.

[Shortcut setup, automatic updates and removal](docs/SHORTCUTS.md)

## Set up a controller

If a game opens but the controls need work, [padkit](https://github.com/noahlincke/padkit) maps controllers to keys, pointer actions and gamepad output. Its [Steam Controller guide](https://github.com/noahlincke/padkit#steam-controller-2026) covers Bluetooth, the Puck and duplicate input. The projects work independently. Winetaster does not install a controller driver or change mappings.

## Data and privacy

`suggest` and `classify` send AppIDs to [Steam](https://store.steampowered.com). Use `classify --skip-steam` to omit that lookup. Both commands and real `run` attempts query [PCGamingWiki](https://www.pcgamingwiki.com) by title and download the public [AreWeAntiCheatYet](https://github.com/AreWeAntiCheatYet/AreWeAntiCheatYet) list. Linux support does not establish Mac compatibility.

Requests to PCGamingWiki are spaced at least 2.5 seconds apart per process. Responses are cached under `~/.cache/winetaster` or `WINETASTER_CACHE`. Extra CSV columns, reports and screenshots stay local. Review them for account information, private messages and room codes before sharing.

## Contribute

Run `python3 -m unittest discover -s tests -t .` for the offline suite. See [Contributing](CONTRIBUTING.md) for fixtures, release checks and reporting results. [MIT license](LICENSE)
