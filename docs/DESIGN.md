# What Winetaster measures

A useful report lets another person repeat the attempt. Keep three kinds of evidence separate.

1. **Metadata** describes what a publisher or wiki lists. `suggest` and `classify` look for a Steam Mac build, a PCGamingWiki page with a matching Steam AppID and anti-cheat reports. A game can support several APIs. The one used at runtime may depend on its settings.
2. **An automated observation** describes one Wine launch on a particular Mac. Winetaster samples the game window, looks for a Metal performance HUD and records the last Steam launch step it saw.
3. **A play report** describes what a person verified, such as starting a campaign, connecting a controller or joining a multiplayer session. Add these details separately when sharing a result.

For example, a game can list DirectX 12 in its store requirements, include a Direct3D 11 renderer and display a D3DMetal label in the Metal HUD. Each source answers a different question. A successful login alone cannot confirm that a co-op session works.

## Observe one launch

Supply Wine and any optional translation libraries. Install the game through Windows Steam. Observation requires macOS and Apple's command line tools. Screenshots and HUD readings need Screen Recording access for the app running Winetaster.

Use `games` to find the AppID, then check the same installation with `run APPID --dry-run`. The preview checks the local launch command and skips online lookups, helper compilation and process startup.

- **Wine prefix** — Both commands accept `--prefix PATH` and default to `$WINEPREFIX` or `~/.wine`. `run` uses `wine` on `PATH` unless you supply `--wine PATH`.
- **Sikarugir** — Both commands accept `--wrapper [PATH]` for an existing wrapper. `run` requires the game's existing [Winetaster Custom EXE](SHORTCUTS.md#preview-then-sync) and uses its settings.

`run` skips games when anti-cheat is reported or coverage is unknown. This includes games labeled `benign` in the CSV. There is no override. A `none` result means the [sources](../winetaster/sources) found no reports on a matched lookup. Check the game's policy before launching.

After these checks, `run` requests one real launch using your settings. Steam activity, saves and local files can change. Winetaster leaves the prefix settings alone and keeps the session open. It never retries a launch.

The runner waits up to `--launch-timeout` seconds for a matching process (default 240), then up to 120 seconds for a visible window. It takes three samples over `--observe` seconds (default 30). Capturing and reading the images takes additional time. The process match uses the Steam install folder, so avoid running another copy of the game in a different prefix.

## Read a result

Each attempt stays local in `results/<appid>/<attempt>/` by default. Its `result.json` uses `schema_version` 2.

| Fields | Meaning |
| --- | --- |
| `appid`, `game`, `machine`, `started` | Steam AppID and title, chip and macOS version, local start time |
| `runtime` | Launch method, either `wine` or `sikarugir` |
| `graphics_api`, `engine` | Game metadata when available |
| `steam_task`, `process_after_s`, `window_after_s`, `duration_s` | Last observed Steam step and elapsed times when reached |
| `samples`, `fps_median`, `layer_seen` | Screenshot observations, median of detected positive FPS values and last detected layer, when available |
| `result`, `error`, `error_dialog` | Verdict and any diagnostic details |

Some fields can be absent after a failed launch. HUD recognition looks for a labeled value in the upper right. A missing reading can mean the HUD was off or unreadable. FPS samples can come from loading screens and menus.

| Result | Interpretation and next check |
| --- | --- |
| `needs-input` | Steam asked for a license review. Check the Steam window for a prompt. |
| `needs-update` | Steam reported a download or update. Check its progress in Steam. |
| `no-launch` | No matching process appeared. Check Steam sign-in and the last launch step. |
| `no-window` | A process stayed up without a matching visible window. Check other Spaces and launcher dialogs. |
| `crash`, `crash-after-start` | The process disappeared before a window appeared, or the window disappeared during observation. Check the game's logs for an actual crash. |
| `error-dialog` | Text recognition found an apparent error in a secondary window or a dialog-sized main window. Review the image. |
| `black-screen` | Sampled images were dark. Check for fades and loading screens. |
| `renders-unverified` | A window survived but no usable brightness samples were available. Check screen recording permissions. |
| `renders` | Samples passed the brightness heuristic. Review them to identify the scene. |
| `interrupted` | You stopped observation. Steam and the game may still be running. |
| `harness-error` | The test tooling failed. Check `error` before drawing conclusions about the game. |

## Share a minimal report

Start with the AppID, game build, chip, macOS version, Wine or wrapper version, graphics settings, result and the furthest step you verified. Include one repeatable symptom and a comparison if available. Note whether the FPS came from a menu or gameplay.

Winetaster keeps results local. Review screenshots, filenames, error text and logs before sharing. Omit account names, tokens, room codes, personal paths, private chat and unrelated library data. Keep game files and Wine prefixes private.
