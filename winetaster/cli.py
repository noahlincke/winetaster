"""winetaster command line.

    python3 -m winetaster classify LIBRARY.csv -o OUT.csv

LIBRARY.csv needs a game name column (`game` or `name`) and a Steam app id
column (`id` or `appid`). Extra columns are preserved unless their names
conflict with result columns, in which case the input is rejected.
"""
import argparse
import csv
import json
import os
import subprocess
import sys
from collections import Counter

from . import classify, shortcuts, wine
from .sources import awacy, pcgw, steam

NEW_COLUMNS = [
    "mac_native_on_steam", "graphics_api", "translator", "engine", "engine_family",
    "anticheat", "anticheat_class", "linux_anticheat_status", "cluster", "pcgw_page",
]


def _appid(value):
    if not wine.valid_appid(value):
        raise argparse.ArgumentTypeError("expected a positive Steam AppID, e.g. 2414270")
    return value


def _positive(value):
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("expected a positive number")
    return number


def _lookup(label, func, *args):
    try:
        return func(*args)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        print("warning: %s lookup failed: %s" % (label, exc), file=sys.stderr)
        return None


def _profile(appid, name, native, ac_db):
    facts = _lookup("PCGamingWiki", pcgw.lookup, appid, name) or {}
    ac = ac_db.get(appid) if ac_db is not None else {}
    api = classify.graphics_api(facts)
    return {
        "mac_native_on_steam": {True: "yes", False: "no", None: "unknown"}[native],
        "graphics_api": api,
        "translator": "native" if native else classify.translator(api),
        "engine": facts.get("engine", ""),
        "engine_family": classify.engine_family(facts),
        "anticheat": facts.get("anticheat", "") or ", ".join((ac or {}).get("anticheats", [])),
        "anticheat_class": classify.anticheat_class(facts, ac),
        "linux_anticheat_status": (ac or {}).get("status", ""),
        "cluster": "native" if native else (classify.cluster_key(facts) if facts else "unknown"),
        "pcgw_page": facts.get("pcgw_page", ""),
    }


def cmd_suggest(args):
    name, native = _lookup("Steam", steam.summary, args.appid) or (None, None)
    name = args.name or name
    if not name:
        raise ValueError("Steam returned no title. Try --name 'Game title' with the same AppID.")
    data = _profile(args.appid, name, native, _lookup("AreWeAntiCheatYet", awacy.by_steam_id))
    api = data["graphics_api"]
    configs = [] if native else [option.lower() for option in classify.RENDERERS[api]]
    if args.json:
        print(json.dumps(dict(data, appid=args.appid, game=name, suggested_configs=configs,
                              tested=False), ensure_ascii=False, indent=2))
        return
    print("%s (Steam %s)" % (name, args.appid))
    print("Mac build on Steam: %s" % data["mac_native_on_steam"])
    print("PCGamingWiki: %s | %s | %s" % (data["pcgw_page"] or "no verified page",
                                         data["engine"] or "unknown engine", api))
    print("Anti-cheat: %s" % (data["anticheat"] or
          ("none reported" if data["anticheat_class"] == "none" else "unknown")))
    if native:
        print("Try the native Mac build first.")
    elif configs:
        print("Graphics options for Wine (untested): %s" % data["translator"])
    else:
        print("No graphics API confirmed. Check the game's requirements.")
    if data["anticheat_class"] != "none":
        print("Winetaster will skip automatic launch. Check the game's anti-cheat policy.")


def _library(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        columns = {}
        for key in reader.fieldnames or ():
            normalized = key.strip().lower()
            if not normalized or normalized in columns:
                raise ValueError("duplicate or empty CSV header: %r" % key)
            if normalized in NEW_COLUMNS:
                raise ValueError("CSV header %r is reserved for classification results" % key)
            columns[normalized] = key
        for first, second in (("game", "name"), ("id", "appid")):
            if first in columns and second in columns:
                raise ValueError("use only one of the CSV headers %r and %r" % (first, second))
        title = columns.get("game") or columns.get("name")
        steam_id = columns.get("id") or columns.get("appid")
        if not title or not steam_id:
            raise ValueError("expected game or name, plus id or appid (e.g. game,appid)")
        for row in reader:
            name = (row[title] or "").strip()
            appid = (row[steam_id] or "").strip()
            if None in row or None in row.values() or not name or not wine.valid_appid(appid):
                raise ValueError("check title, Steam AppID and column count on CSV line %d" % reader.line_num)
            yield row, appid, name


def cmd_classify(args):
    rows = list(_library(args.library))
    if not rows:
        raise ValueError("library is empty")
    if os.path.exists(args.out) and os.path.samefile(args.library, args.out):
        raise ValueError("choose a different output file to keep the original library")
    fields = list(rows[0][0]) + NEW_COLUMNS
    ac_db = _lookup("AreWeAntiCheatYet", awacy.by_steam_id)
    clusters = Counter()

    for n, (row, appid, name) in enumerate(rows, 1):
        print("[%d/%d] %s" % (n, len(rows), name), file=sys.stderr)
        native = None if args.skip_steam else _lookup("Steam", steam.mac_native, appid)
        data = _profile(appid, name, native, ac_db)
        row.update(data)
        clusters[row["cluster"]] += 1

    with open(args.out, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(row for row, _, _ in rows)

    print("\nwrote %s\n\nlargest groups (games likely to share settings):" % args.out)
    for key, count in clusters.most_common(args.top):
        print("  %4d  %s" % (count, key))


def _add_library_options(parser):
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--prefix", metavar="DIR", help="Wine prefix (default: $WINEPREFIX or ~/.wine)")
    source.add_argument("--wrapper", nargs="?", const=shortcuts.WRAPPER, metavar="PATH",
                        help="use a Sikarugir Wine wrapper (default: %(const)s)")


def cmd_games(args):
    prefix = (shortcuts.prefix_path(args.wrapper) if args.wrapper is not None
              else wine.prefix_path(args.prefix))
    games = {a: g for a, g in wine.games(prefix).items() if g["installed"]}
    if not games:
        print("no installed Steam games found in %s" % prefix)
    for appid, game in sorted(games.items(), key=lambda kv: kv[1]["name"].casefold()):
        print("%10s  %s" % (appid, game["name"]))


def cmd_run(args):
    from . import runner
    result = runner.run(args.appid, prefix=args.prefix, wrapper=args.wrapper, wine_bin=args.wine,
                        results_dir=args.results, dry_run=args.dry_run,
                        observe_secs=args.observe, launch_timeout=args.launch_timeout)
    if result is None:
        return
    if result["result"] == "harness-error":
        raise RuntimeError(result["error"])
    fps = result.get("fps_median")
    print("%s%s" % (result["result"], " (%s fps)" % fps if fps else ""))


def cmd_shortcuts(args):
    if args.uninstall:
        shortcuts.uninstall_agent()
        print("automatic shortcuts turned off (existing shortcuts kept)")
        return
    shortcuts.sync(args.wrapper, args.dest, dry_run=args.dry_run)
    if args.install:
        print("\nautomatic: %s" % shortcuts.install_agent(args.wrapper, args.dest))


def main(argv=None):
    p = argparse.ArgumentParser(prog="winetaster", description="Look up Steam games and test Wine settings on macOS.")
    sub = p.add_subparsers(dest="cmd", required=True)
    q = sub.add_parser("suggest", help="look up one Steam game without installing or launching it")
    q.add_argument("appid", type=_appid, help="Steam AppID, e.g. 2414270")
    q.add_argument("--name", help="title to look up if Steam has no name or uses a different one")
    q.add_argument("--json", action="store_true", help="write machine-readable suggestions to stdout")
    q.set_defaults(func=cmd_suggest)

    c = sub.add_parser("classify", help="group a Steam library by graphics API, engine and anti-cheat")
    c.add_argument("library", help="CSV with game name + Steam app id columns")
    c.add_argument("-o", "--out", default="library-classified.csv")
    c.add_argument("--top", type=_positive, default=15, help="how many groups to print")
    c.add_argument("--skip-steam", action="store_true", help="don't query Steam for native Mac builds")
    c.set_defaults(func=cmd_classify)

    g = sub.add_parser("games", help="list Steam games and their AppIDs without launching them")
    _add_library_options(g)
    g.set_defaults(func=cmd_games)

    r = sub.add_parser("run", help="launch one installed game through Wine and observe it on macOS",
                       description="Start a real Steam session with your current Wine settings. "
                                   "Leaves the game and Steam running after observation.")
    r.add_argument("appid", type=_appid, help="Steam AppID (see winetaster games)")
    _add_library_options(r)
    r.add_argument("--wine", metavar="PATH", help="Wine executable for a plain prefix (default: wine on PATH)")
    r.add_argument("--dry-run", action="store_true",
                   help="check local paths and preview the command without network access, writes or launch")
    r.add_argument("--observe", type=_positive, default=30, help="seconds to sample the window (default: 30)")
    r.add_argument("--launch-timeout", type=_positive, default=240, help="seconds to wait for a game process (default: 240)")
    r.add_argument("--results", default="results", help="directory for local screenshots and result.json")
    r.set_defaults(func=cmd_run)

    s = sub.add_parser("shortcuts", help="make Mac apps for installed games in a Sikarugir wrapper")
    s.add_argument("--wrapper", default=shortcuts.WRAPPER, help="Sikarugir app (default: %(default)s)")
    s.add_argument("--dest", default=shortcuts.DEST, help="where to put game shortcuts (default: %(default)s)")
    mode = s.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="preview without writing any files")
    mode.add_argument("--install", action="store_true", help="also sync automatically on Steam library changes")
    mode.add_argument("--uninstall", action="store_true", help="stop the watcher and keep existing shortcuts")
    s.set_defaults(func=cmd_shortcuts)
    args = p.parse_args(argv)
    # Show progress immediately even when output goes to a file or pipe.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(line_buffering=True)
    try:
        args.func(args)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError, csv.Error) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    main()
