"""Read the default Windows Steam library in an existing Wine prefix."""
import os
from pathlib import Path
import re
import shutil

SKIP_APPIDS = {"228980"}  # Steamworks Common Redistributables
SKIP_WORDS = ("redistributable", "proton", "steamworks", "steam linux runtime")
INSTALLED = 4  # StateFlags bit: fully installed


def valid_appid(value):
    return bool(re.fullmatch(r"[1-9][0-9]{0,9}", value)) and int(value) <= 0xffffffff


def prefix_path(prefix=None):
    if prefix is None:
        prefix = os.environ.get("WINEPREFIX", "~/.wine")
    if not prefix:
        raise ValueError("expected a Wine prefix directory")
    return Path(prefix).expanduser().absolute()


def steam_dir(prefix):
    return Path(prefix) / "drive_c" / "Program Files (x86)" / "Steam"


def _acf(text, key):
    m = re.search(r'"%s"\s+"((?:[^"\\]|\\.)*)"' % key, text)
    return re.sub(r'\\(["\\])', r'\1', m.group(1)) if m else ""


def _steamapps(prefix):
    apps = steam_dir(prefix) / "steamapps"
    if not apps.is_dir():
        raise ValueError("no Steam library at %s. Choose --prefix DIR or --wrapper [PATH]." % apps)
    return apps


def _read_manifest(path, appid):
    if appid in SKIP_APPIDS:
        return None
    try:
        text = path.read_text(encoding="utf-8")
    except (FileNotFoundError, UnicodeDecodeError):
        return None  # Steam may be replacing a manifest
    name, flags = _acf(text, "name"), _acf(text, "StateFlags")
    if (_acf(text, "appid") != appid or not re.fullmatch("[0-9]{1,10}", flags)
            or not name or any(w in name.lower() for w in SKIP_WORDS)):
        return None
    return {"name": name, "installed": bool(int(flags) & INSTALLED),
            "installdir": _acf(text, "installdir")}


def games(prefix):
    """Return games with a valid AppID matching their manifest filename."""
    out = {}
    with os.scandir(_steamapps(prefix)) as entries:
        for entry in entries:
            match = re.fullmatch(r"appmanifest_([0-9]+)\.acf", entry.name)
            if not match or not valid_appid(match.group(1)) or not entry.is_file(follow_symlinks=False):
                continue
            appid = match.group(1)
            game = _read_manifest(Path(entry.path), appid)
            if game:
                out[appid] = game
    return out


def installed_game(prefix, appid):
    """Check just the requested manifest, install directory and Steam executable."""
    if not valid_appid(appid):
        raise ValueError("expected a positive Steam AppID")
    apps = _steamapps(prefix)
    path = apps / ("appmanifest_%s.acf" % appid)
    game = _read_manifest(path, appid) if not path.is_symlink() and path.is_file() else None
    if not game or not game["installed"]:
        raise ValueError("Steam app %s is not installed here. Check winetaster games." % appid)
    directory = game["installdir"]
    if (directory in ("", ".", "..") or re.search(r'[/\\:\x00-\x1f]', directory)
            or not (apps / "common" / directory).is_dir()):
        raise ValueError("missing or invalid install directory for Steam app %s" % appid)
    if not (apps.parent / "steam.exe").is_file():
        raise ValueError("missing steam.exe in %s" % apps.parent)
    return game


def launch_command(prefix, appid, wine_bin=None):
    """Use the given Wine build and let Steam dispatch the game."""
    binary = shutil.which(os.path.expanduser(wine_bin) if wine_bin is not None else "wine")
    if not binary:
        raise ValueError("Wine executable not found. Pass --wine PATH to select the build for this prefix.")
    return [binary, str(steam_dir(prefix) / "steam.exe"), "-silent", "-applaunch", appid]
