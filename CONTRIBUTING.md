# Contributing to Winetaster

Small, reproducible reports are useful even without a code change. See [how to read and share a result](docs/DESIGN.md). A report that distinguishes a Steam update from a renderer failure can save someone several test runs.

## Local development

Use Python 3.9 or later from a checkout. The CLI and tests need only the standard library. macOS window observation uses a Swift helper built on first use with Apple's command line tools.

```sh
python3 -m unittest discover -s tests -t .
python3 -m winetaster --help
```

Use small, synthetic responses, Wine prefixes and Sikarugir wrappers. Keep tests offline and independent of installed apps. Mock launches and watcher installation. Add a regression test for the specific incorrect observation or side effect you are fixing.

- For a source change, verify the Steam AppID and cover missing metadata. Keep the per-source request limits.
- For a launch change, cover both runtimes, failed startup and skipped launches. Check that reported or unknown anti-cheat prevents launch. Verify at most one launch, unchanged settings and no attempts to stop Steam or games.
- For a shortcut change, test `--dry-run`, a second sync, existing settings and an unrelated app with the same name.
- For a result change, document what was measured and how a reader can interpret missing fields.

## Where to make a change

| Task | Code | Useful tests |
| --- | --- | --- |
| Parse game metadata and group titles | [Source adapters](winetaster/sources), [classifier](winetaster/classify.py) | [Sources](tests/test_sources.py), [classification](tests/test_classify.py) |
| Find a Steam installation and prepare a launch | [Wine](winetaster/wine.py), [shortcuts](winetaster/shortcuts.py) | [Shortcuts](tests/test_shortcuts.py), [CLI](tests/test_cli.py) |
| Interpret a launch | [Runner](winetaster/runner.py), [observer](winetaster/observe.py), [Swift helper](winetaster/helper/wt-helper.swift) | [Runner](tests/test_runner.py) |

Describe behavior in the present tense. Keep version numbers that affect setup or compatibility. Put change history in release notes. See [Google’s timeless documentation guide](https://developers.google.com/style/timeless-documentation).

## Before a release

1. Run the suite from a fresh checkout. Install the local package in a clean environment and verify `winetaster --help` from another directory.
2. Run the example library once with an empty temporary `WINETASTER_CACHE` and once with the same cache. Review the output for unexpected unknowns.
3. On a Mac, check `games` against a test Wine prefix and preview shortcuts against a test wrapper. For a [real launch](docs/DESIGN.md#observe-one-launch), use an installed game you can safely start. Inspect the local result and confirm the observer leaves Steam and the game alone when it finishes.
4. Review the staged file list and the branch's history for private data. Exclude personal libraries, login state, raw logs, screenshots and Wine prefixes. Keep attribution and license notices.
5. Build a wheel and source archive with `uv build`. Verify both from a clean directory. A matching `vX.Y.Z` Git tag runs the tests and prepares a GitHub draft with both packages and their checksums. Review the draft and its assets before publication.

Please keep pull requests focused. Describe the observed behavior, the change, the checks you ran and any test hardware or software that was unavailable.
