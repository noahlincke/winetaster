"""Launch a Steam game once in an existing Wine setup and observe its windows."""
import json
import os
from pathlib import Path
import platform
import re
import shlex
from statistics import median
import subprocess
import tempfile
import time

from . import classify, observe, shortcuts, wine
from .sources import awacy, pcgw


def preflight(appid, name):
    """Require a matched game page and an available anti-cheat list before launch."""
    try:
        facts = pcgw.lookup(appid, name) or {}
        ac = awacy.by_steam_id().get(appid)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise RuntimeError("could not check anti-cheat for %s. Skipping launch. %s" % (name, exc)) from exc
    status = classify.anticheat_class(facts, ac)
    if status != "none":
        reason = "unknown anti-cheat coverage" if status == "unknown" else "anti-cheat reported (%s)" % status
        raise ValueError("%s has %s. Skipping launch. Check the game's policy." % (name, reason))
    return facts


def judge(alive, samples, error_dialog=None):
    """Name the outcome of one attempt from whether the window survived and its screenshots."""
    if error_dialog:
        return "error-dialog"
    if not alive:
        return "crash-after-start"
    samples = [s for s in samples if "max" in s and "mean" in s]
    if not samples:
        return "renders-unverified"  # no screenshots (permission?)
    if max(s.get("max", 0) for s in samples) < 0.08:
        return "black-screen"
    # Heuristic: the border of an otherwise black frame can push "max" up.
    if not any(s.get("fps") for s in samples) and max(s.get("mean", 0) for s in samples) < 0.05:
        return "black-screen"
    return "renders"


# Steam's console log names each step of launching a game, e.g.
# "GameAction [AppID 2694490, ActionID 1] : LaunchApp changed task to DownloadingDepots with """.
_TASK = re.compile(r"GameAction \[AppID (\d+)[^\]]*\] : LaunchApp changed task to (\w+)")
DOWNLOAD_TASKS = {"DownloadingDepots", "UpdatingApp", "WaitingForUpdate", "SynchronizingCloud_Update"}


def steam_launch_task(text, appid):
    """The last launch step Steam logged for this app, or None."""
    tasks = [t for a, t in _TASK.findall(text) if a == str(appid)]
    return tasks[-1] if tasks else None


def _log_size(path):
    try:
        return path.stat().st_size
    except OSError:
        return 0


def _read_log(path, offset):
    """Read new console output, including after Steam truncates its log."""
    try:
        with path.open("rb") as f:
            if os.fstat(f.fileno()).st_size >= offset:
                f.seek(offset)
            text = f.read().decode("utf-8", "replace")
            return text, f.tell()
    except OSError:
        return "", offset


def find_error_dialog(windows, main_id, outdir, log=print):
    """Read potential error messages from secondary game windows."""
    for w in windows:
        if w["id"] == main_id or w["w"] < 150 or w["h"] < 60:
            continue
        shot = os.path.join(outdir, "dialog-%s.png" % w["id"])
        if not os.path.exists(shot) and observe.screenshot(w["id"], shot):
            text = observe.error_text(observe.read_text(shot))
            if text:
                log("  error window: %s" % text)
                return {"title": w.get("title", ""), "text": text, "shot": os.path.basename(shot)}
    return None


def _machine():
    chip = subprocess.run(["/usr/sbin/sysctl", "-n", "machdep.cpu.brand_string"],
                          capture_output=True, text=True).stdout.strip()
    return {"chip": chip, "macos": platform.mac_ver()[0]}


def _sample(result, installdir, outdir, start, observe_secs, log):
    samples = result["samples"]
    dialog = None
    alive = True
    for i in range(1, 4):
        time.sleep(observe_secs / 3)
        windows = observe.windows(observe.game_pids(installdir))
        win = observe.main_window(windows)
        if not win:
            alive = False
            break
        dialog = dialog or find_error_dialog(windows, win["id"], outdir, log)
        shot = outdir / ("shot%d.png" % i)
        if observe.screenshot(win["id"], shot):
            # A failure can leave just a single dialog, with no game window behind it.
            if not dialog and win["w"] <= 640 and win["h"] <= 320:
                error = observe.error_text(observe.read_text(shot))
                if error:
                    dialog = {"title": win.get("title", ""), "text": error, "shot": shot.name}
                    log("  error window: %s" % error)
                    break
            sample = {"shot": shot.name, "t": round(time.monotonic() - start)}
            sample.update(observe.brightness(shot))
            sample.update(observe.read_hud(shot))
            samples.append(sample)
            log("  shot %d: brightness %.2f, fps %s" % (i, sample.get("mean", 0), sample.get("fps")))
    if dialog:
        result["error_dialog"] = dialog
    fps = [s["fps"] for s in samples if s.get("fps")]
    result["fps_median"] = median(fps) if fps else None
    result["layer_seen"] = next((s["layer"] for s in reversed(samples) if s.get("layer")), None)
    return judge(alive, samples, dialog)


def _watch(result, process, installdir, outdir, console, offset, start, launch_timeout, observe_secs, log):
    deadline = start + launch_timeout
    while True:
        text, offset = _read_log(console, offset)
        task = steam_launch_task(text, result["appid"])
        if task:
            result["steam_task"] = task
        pids = observe.game_pids(installdir)
        now = time.monotonic()
        if pids:
            if "process_after_s" not in result:
                result["process_after_s"] = round(now - start)
                deadline = now + 120
                log("  game process started after %ss" % result["process_after_s"])
            if observe.main_window(observe.windows(pids)):
                result["window_after_s"] = round(now - start)
                log("  window appeared after %ss" % result["window_after_s"])
                return _sample(result, installdir, outdir, start, observe_secs, log)
            if now >= deadline:
                return "no-window"
        elif "process_after_s" in result:
            return "crash"
        elif task == "ShowEula":
            log("  Steam needs license review. Check its window.")
            return "needs-input"
        elif task in DOWNLOAD_TASKS:
            log("  Steam is updating. Check its Downloads page.")
            return "needs-update"
        elif process.poll():
            raise RuntimeError("launcher exited with status %s" % process.returncode)
        elif now >= deadline:
            return "no-launch"
        time.sleep(min(2, deadline - now))


def run(appid, *, prefix=None, wrapper=None, wine_bin=None, results_dir="results",
        dry_run=False, launch_timeout=240, observe_secs=30, log=print):
    """Prepare exactly one launch. A dry run only inspects local paths and arguments."""
    appid = str(appid)
    if wrapper is not None and (prefix is not None or wine_bin is not None):
        raise ValueError("--wrapper supplies its own Wine build and prefix. Omit --prefix and --wine.")
    prefix = shortcuts.prefix_path(wrapper) if wrapper is not None else wine.prefix_path(prefix)
    steam = wine.steam_dir(prefix)
    game = wine.installed_game(prefix, appid)
    directory = game["installdir"]
    if wrapper is not None:
        command = shortcuts.launch_command(wrapper, appid, game["name"])
    else:
        command = wine.launch_command(prefix, appid, wine_bin)
    if dry_run:
        log("%s (Steam %s) in %s" % (game["name"], appid, prefix))
        log("Would run %s" % shlex.join(command))
        log("Preview only. Skipped online anti-cheat checks and launch.")
        return None

    if platform.system() != "Darwin":
        raise RuntimeError("window observation requires macOS")
    if observe.game_pids(directory):
        raise ValueError("close other instances of %s before testing" % game["name"])
    facts = preflight(appid, game["name"])
    observe.prepare_helper()
    result = {
        "schema_version": 2, "appid": appid, "game": game["name"], "machine": _machine(),
        "runtime": "sikarugir" if wrapper is not None else "wine",
        "graphics_api": classify.graphics_api(facts), "engine": facts.get("engine", ""),
        "started": time.strftime("%Y-%m-%dT%H:%M:%S"), "samples": [],
    }

    root = Path(results_dir).expanduser() / appid
    root.mkdir(parents=True, exist_ok=True)
    outdir = Path(tempfile.mkdtemp(prefix=time.strftime("%Y%m%d-%H%M%S-"), dir=root))
    log("Observing %s. Saving results in %s" % (game["name"], outdir))
    console = steam / "logs/console_log.txt"
    offset = _log_size(console)
    env = os.environ.copy()
    if wrapper is None:
        env["WINEPREFIX"] = str(prefix)
    else:
        env.pop("WINEPREFIX", None)  # let the wrapper select its own prefix
    start = time.monotonic()
    try:
        # Steam and the game may outlive the observer. Never stop or wait on them.
        process = subprocess.Popen(command, env=env, start_new_session=True, stdin=subprocess.DEVNULL,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        result["result"] = _watch(result, process, directory, outdir, console, offset, start,
                                  launch_timeout, observe_secs, log)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        result.update(result="harness-error", error=str(exc))
    except KeyboardInterrupt:
        result["result"] = "interrupted"
        raise
    finally:
        result["duration_s"] = round(time.monotonic() - start)
        (outdir / "result.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return result
