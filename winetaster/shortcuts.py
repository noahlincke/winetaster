"""Make Finder shortcuts for installed games in a Sikarugir Windows Steam wrapper.

Each shortcut runs the wrapper's launcher with a per-game Custom EXE. Create that
EXE once so the user can change its settings. Never prune either kind of app.
"""
from collections import Counter
from functools import lru_cache
import glob
import os
from pathlib import Path
import plistlib
import re
import shlex
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import unicodedata
from xml.parsers.expat import ExpatError

from . import wine

WRAPPER = "/Applications/Steam (Windows).app"
DEST = "/Applications"
ID_PREFIX = "org.lincke.winetaster.game."
CEXE_PREFIX = "org.lincke.winetaster.cexe."
AGENT = "org.lincke.winetaster.shortcuts"


def prefix_path(wrapper):
    if not wrapper:
        raise ValueError("expected a Sikarugir app path")
    return Path(wrapper).expanduser().absolute() / "Contents" / "SharedSupport" / "prefix"


def steam_dir(wrapper=WRAPPER):
    return str(wine.steam_dir(prefix_path(wrapper)))


def games(wrapper=WRAPPER):
    """Read the Windows Steam inventory of a Sikarugir wrapper."""
    return wine.games(prefix_path(wrapper))


def _launcher(wrapper):
    launcher = wrapper / "Contents/MacOS/wineskinlauncher"
    if not launcher.is_file() or not os.access(launcher, os.X_OK):
        raise ValueError("missing Sikarugir launcher at %s" % launcher)
    if not (Path(steam_dir(wrapper)) / "steam.exe").is_file():
        raise ValueError("missing steam.exe in %s" % steam_dir(wrapper))
    return launcher


def _paths(wrapper, dest):
    if not os.fspath(wrapper) or not os.fspath(dest):
        raise ValueError("wrapper and destination paths must not be empty")
    wrapper, dest = (Path(os.path.abspath(os.path.expanduser(p))) for p in (wrapper, dest))
    apps = Path(steam_dir(wrapper)) / "steamapps"
    contents = wrapper / "Contents"
    if (wrapper.is_symlink() or contents.is_symlink() or (contents / "Info.plist").is_symlink()
            or not apps.is_dir()):
        raise ValueError("expected a Windows Steam wrapper with a steamapps folder at %s" % wrapper)
    if dest.is_symlink() or (dest.exists() and (not dest.is_dir() or dest.samefile(contents))):
        raise ValueError("invalid shortcuts destination: %s" % dest)
    _launcher(wrapper)
    return wrapper, dest


def app_name(name):
    """A Finder-safe app name: drop trademark signs, no slashes or colons."""
    name = re.sub(r"[®™©]", "", name)
    name = name.replace("/", "-").replace(":", " -")
    return re.sub(r"\s+", " ", name).strip()


# --- icons -------------------------------------------------------------------

def _appinfo_records(data):
    """Yield complete records from Steam's appcache/appinfo.vdf (v28 or v29)."""
    if len(data) < 8:
        return
    magic = struct.unpack_from("<I", data)[0]
    if magic not in (0x07564428, 0x07564429):
        return
    off = 16 if magic == 0x07564429 else 8
    while off + 8 <= len(data):
        appid, size = struct.unpack_from("<II", data, off)
        off += 8
        if not appid or off + size > len(data):
            return
        yield appid, data[off:off + size]
        off += size


def _client_icons(wrapper, appids):
    """Find desktop icons for the requested games in one pass over appinfo.vdf."""
    sd = Path(steam_dir(wrapper))
    try:
        data = (sd / "appcache/appinfo.vdf").read_bytes()
    except OSError:
        return {}
    icons = {}
    for aid, rec in _appinfo_records(data):
        appid = str(aid)
        if appid in appids:
            for h in re.findall(rb"[0-9a-f]{40}", rec):
                ico = sd / "steam/games" / (h.decode() + ".ico")
                if ico.is_file():
                    icons[appid] = ico
                    break
    return icons


def capsule(appid, wrapper=WRAPPER):
    """The game's portrait library art, used when there is no .ico."""
    base = glob.escape(os.path.join(steam_dir(wrapper), "appcache", "librarycache", str(appid)))
    for pat in ("library_600x900.jpg", "*/library_600x900.jpg", "library_capsule.jpg",
                "*/library_capsule.jpg", "logo.png", "*/logo.png"):
        hits = glob.glob(os.path.join(base, pat))
        if hits:
            return hits[0]
    return None


def _make_icns(src):
    """Convert artwork off to the side. Missing tools or bad art are nonfatal."""
    def run(*args):
        return subprocess.run(["sips", *args], check=True, capture_output=True).stdout

    try:
        with tempfile.TemporaryDirectory() as tmp:
            png, icon = Path(tmp) / "icon.png", Path(tmp) / "icon.icns"
            run("-s", "format", "png", src, "--out", png)
            size = run("-g", "pixelWidth", "-g", "pixelHeight", png)
            w, h = (int(re.search(rb"pixel%s: (\d+)" % key, size).group(1))
                    for key in (b"Width", b"Height"))
            if w != h:  # portrait art: keep the top square
                side = str(min(w, h))
                run("-c", side, side, "--cropOffset", "0", "0", png)
            run("-z", "512", "512", png)
            run("-s", "format", "icns", png, "--out", icon)
            data = icon.read_bytes()
            if data.startswith(b"icns"):
                return data
    except (OSError, subprocess.CalledProcessError, AttributeError, ValueError):
        return None


# --- bundles -----------------------------------------------------------------

def _plist(path):
    try:
        data = plistlib.loads(path.read_bytes())
    except (plistlib.InvalidFileException, ExpatError, ValueError, TypeError, OverflowError) as exc:
        raise ValueError("invalid plist: %s" % path) from exc
    if not isinstance(data, dict):
        raise ValueError("expected a plist dictionary: %s" % path)
    return data


def _safe_bundle(app):
    """Never follow links through the paths we inspect or write in a bundle."""
    if not app.exists():
        return not app.is_symlink()
    contents = app / "Contents"
    for path in (app, contents, contents / "MacOS", contents / "Resources"):
        if path.is_symlink() or (path.exists() and not path.is_dir()):
            return False
    for file in ("Info.plist", "Info.plist.cexe", "MacOS/launch", "Resources/icon.icns"):
        path = contents / file
        if path.is_symlink() or (path.exists() and not path.is_file()):
            return False
    return True


def _write(path, data, mode=0o644, *, dry_run=False):
    """Atomically replace changed files only. Return whether a write is needed."""
    if path.is_file() and path.read_bytes() == data and path.stat().st_mode & 0o777 == mode:
        return False
    if not dry_run:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
            staged = Path(tmp) / path.name
            staged.write_bytes(data)
            staged.chmod(mode)
            staged.replace(path)
    return True


def _steam_settings(appid):
    return {
        "Program Name and Path": "/Program Files (x86)/Steam/steam.exe",
        "Program Flags": "-silent -applaunch %s" % appid,
    }


def _matches_cexe(app, appid):
    settings = _plist(app / "Contents/Info.plist.cexe")
    info = _plist(app / "Contents/Info.plist")
    return (all(p.get("CFBundleIdentifier") == CEXE_PREFIX + appid for p in (info, settings))
            and all(settings.get(k) == v for k, v in _steam_settings(appid).items()))


def launch_command(wrapper, appid, title):
    """Use an existing per-game Custom EXE only if it targets the requested Steam game."""
    contents = Path(wrapper).expanduser().absolute() / "Contents"
    app = contents / (app_name(title) + ".app")
    launcher = _launcher(contents.parent)
    if not app.exists():
        raise ValueError("no Custom EXE for %s. Preview with shortcuts --dry-run and sync this wrapper." % title)
    if contents.parent.is_symlink() or contents.is_symlink() or not _safe_bundle(app):
        raise ValueError("unsafe Custom EXE path at %s" % app)
    if not _matches_cexe(app, appid):
        raise ValueError("Custom EXE does not match the expected Steam launch for %s" % appid)
    return [str(launcher), "CustomEXE", app.name]


def _create_cexe(app, appid, name, dry_run):
    contents = app.parent
    configure = contents / "Configure.app"
    template = configure / "Contents/Resources/CustomEXE.app"
    if not _safe_bundle(configure) or not _safe_bundle(template):
        raise ValueError("unsafe Custom EXE template: %s" % template)
    info = _plist(template / "Contents/Info.plist")
    settings = _plist(contents / "Info.plist")
    if dry_run:
        return
    info.update({"CFBundleName": name, "CFBundleIdentifier": CEXE_PREFIX + appid})
    settings.update({
        **_steam_settings(appid),
        "CFBundleName": name,
        "CFBundleIdentifier": CEXE_PREFIX + appid,
    })
    with tempfile.TemporaryDirectory(dir=contents) as tmp:
        staged = Path(tmp) / app.name
        shutil.copytree(template, staged, symlinks=True)
        _write(staged / "Contents/Info.plist.cexe", plistlib.dumps(settings))
        _write(staged / "Contents/Info.plist", plistlib.dumps(info))
        staged.rename(app)


LAUNCH = r"""#!/bin/sh
# Made by winetaster. Leave Steam and other games in this wrapper running.
W={wrapper}
"$W/Contents/MacOS/wineskinlauncher" CustomEXE {cexe} &
launcher=$!
TRAY="$HOME/Library/Application Support/winetaster/steam-tray.exe"
if [ -f "$TRAY" ]; then
    (
        export WINEPREFIX="$W/Contents/SharedSupport/prefix" SikarugirAppWine11=1
        export DYLD_FALLBACK_LIBRARY_PATH="$W/Contents/SharedSupport/wine/lib:$W/Contents/Frameworks:/usr/lib"
        NTDLL="$W/Contents/SharedSupport/wine/lib/wine/x86_64-unix/ntdll.so"
        for delay in 1 1 2 3 5 8 13; do
            sleep "$delay"
            steam_pids=$(pgrep -f '^C:.Program Files .x86..Steam.steam\.exe') || continue
            lsof -t "$NTDLL" 2>/dev/null | grep -Fxq "$steam_pids" || continue
            "$W/Contents/SharedSupport/wine/bin/wine" "$TRAY" hide && break
        done
    ) </dev/null >/dev/null 2>&1 &
fi
wait "$launcher"
"""


def _owns_shortcut(info, appid, wrapper, app):
    if info.get("CFBundleIdentifier") != ID_PREFIX + appid or info.get("CFBundleExecutable") != "launch":
        return False
    if "WinetasterWrapper" in info:
        return info["WinetasterWrapper"] == str(wrapper)
    # Older shortcuts recorded the wrapper only in the generated shell script.
    header = ('#!/bin/sh\n# Made by winetaster: opens %s through the shared Windows Steam.\n'
              'W="%s"\n' % (app.stem, wrapper))
    script = (app / "Contents/MacOS/launch").read_bytes()
    return script.startswith(header.encode()) and ('CustomEXE "%s" &' % app.name).encode() in script


def _sync_game(appid, name, wrapper, dest, icons, dry_run):
    app = dest / (name + ".app")
    cexe = wrapper / "Contents" / app.name
    contents = app / "Contents"
    if not _safe_bundle(app) or not _safe_bundle(cexe):
        return "skipped (unsafe bundle path)"
    created = not app.exists()
    needs_cexe = not cexe.exists()
    try:
        info = {} if created else _plist(contents / "Info.plist")
        if not created and not _owns_shortcut(info, appid, wrapper, app):
            return "skipped (another app has this name)"
        if not needs_cexe and not _matches_cexe(cexe, appid):
            return "skipped (custom or mismatched Steam launch)"
    except (OSError, ValueError):
        return "skipped (unrecognized bundle)"

    if needs_cexe:
        _create_cexe(cexe, appid, name, dry_run)
    changed = needs_cexe
    info.update({
        "CFBundleExecutable": "launch",
        "CFBundleIdentifier": ID_PREFIX + appid,
        "CFBundleName": name,
        "CFBundlePackageType": "APPL",
        "CFBundleVersion": "1",
        "LSUIElement": True,
        "WinetasterWrapper": str(wrapper),
    })
    icon = contents / "Resources/icon.icns"
    if not icon.exists() and not (created and dry_run):
        src = icons().get(appid) or capsule(appid, wrapper)
        if src and dry_run:
            changed = True  # Conversion is best effort and runs only on a real sync.
        elif src:
            data = _make_icns(src)
            if data:
                changed |= _write(icon, data)
    if icon.exists():
        info["CFBundleIconFile"] = "icon.icns"
    changed |= _write(contents / "Info.plist", plistlib.dumps(info), dry_run=dry_run)
    script = LAUNCH.format(wrapper=shlex.quote(str(wrapper)), cexe=shlex.quote(app.name))
    changed |= _write(contents / "MacOS/launch", script.encode(), 0o755, dry_run=dry_run)
    if created:
        return "created"
    return "updated" if changed else "unchanged"


def sync(wrapper=WRAPPER, dest=DEST, log=print, *, dry_run=False):
    """Create or refresh shortcuts, returning (name, status) pairs for changes."""
    wrapper, dest = _paths(wrapper, dest)
    installed = {aid: app_name(game["name"]) for aid, game in games(wrapper).items()
                 if game["installed"]}

    @lru_cache(maxsize=1)
    def icons():
        return _client_icons(wrapper, installed)

    # Finder normally treats case and canonically equivalent Unicode as identical.
    def key(name):
        return unicodedata.normalize("NFD", name).casefold()

    counts = Counter(key(name) for name in installed.values())
    changes = []
    for appid, name in sorted(installed.items(), key=lambda pair: (key(pair[1]), pair[0])):
        if not name or name.startswith(".") or not name.isprintable() or len(name.encode()) > 251:
            status = "skipped (invalid app name)"
            name = repr(name)
        elif counts[key(name)] > 1:
            status = "skipped (duplicate app name)"
        else:
            status = _sync_game(appid, name, wrapper, dest, icons, dry_run)
        if status in ("created", "updated"):
            changes.append((name, status))
            if dry_run:
                status = "would create" if status == "created" else "would update"
        log("%-10s %-28s %s" % (appid, name, status))
    return changes


# --- automatic mode ----------------------------------------------------------

def agent_path():
    return os.path.expanduser("~/Library/LaunchAgents/%s.plist" % AGENT)


def _unload_agent():
    """Confirm the service is gone before removing or replacing its plist."""
    service = "gui/%d/%s" % (os.getuid(), AGENT)
    stop = subprocess.run(["launchctl", "bootout", service], capture_output=True, text=True)
    for _ in range(20):
        state = subprocess.run(["launchctl", "print", service], capture_output=True, text=True)
        if state.returncode == 113:  # launchd reports no such service
            return
        if state.returncode or stop.returncode:
            break
        time.sleep(0.1)
    reason = stop.stderr.strip() or state.stderr.strip() or "service is still loaded"
    raise RuntimeError("could not stop the shortcut watcher. Kept its plist. %s" % reason)


def install_agent(wrapper=WRAPPER, dest=DEST):
    """Run shortcuts with the selected paths whenever the manifests change."""
    wrapper, dest = _paths(wrapper, dest)
    repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    logs = os.path.expanduser("~/Library/Logs/winetaster-shortcuts.log")
    plist = {
        "Label": AGENT,
        "ProgramArguments": [sys.executable, "-m", "winetaster", "shortcuts",
                             "--wrapper", str(wrapper), "--dest", str(dest)],
        "WorkingDirectory": repo,
        "WatchPaths": [os.path.join(steam_dir(wrapper), "steamapps")],
        "RunAtLoad": True,
        "ThrottleInterval": 30,
        "StandardOutPath": logs,
        "StandardErrorPath": logs,
    }
    path = agent_path()
    _unload_agent()
    _write(Path(path), plistlib.dumps(plist))
    subprocess.run(["launchctl", "bootstrap", "gui/%d" % os.getuid(), path], check=True)
    return path


def uninstall_agent():
    path = agent_path()
    _unload_agent()
    Path(path).unlink(missing_ok=True)
