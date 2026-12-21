"""Watch a running game: find its processes and window, take screenshots, read FPS."""
from functools import lru_cache
import hashlib
import json
import os
import re
import subprocess
import tempfile

from .http import CACHE_DIR

HELPER_SRC = os.path.join(os.path.dirname(__file__), "helper", "wt-helper.swift")


@lru_cache(maxsize=1)
def prepare_helper():
    """Path to the compiled Swift helper, building it if the source changed."""
    with open(HELPER_SRC, "rb") as f:
        digest = hashlib.sha1(f.read()).hexdigest()[:12]
    path = os.path.join(CACHE_DIR, "bin", "wt-helper-" + digest)
    if not os.path.exists(path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with tempfile.TemporaryDirectory(dir=os.path.dirname(path)) as tmp:
            binary = os.path.join(tmp, "wt-helper")
            subprocess.run(["/usr/bin/swiftc", "-O", "-o", binary, HELPER_SRC], check=True)
            os.replace(binary, path)
    return path


def _run_helper(*args):
    out = subprocess.run([prepare_helper()] + [str(a) for a in args], capture_output=True, text=True, timeout=60, check=True)
    return json.loads(out.stdout) if out.stdout.strip() else None


def game_pids(installdir):
    """PIDs of processes running from the game's install folder (Wine shows Windows paths)."""
    needle = ("\\steamapps\\common\\%s\\" % installdir).lower()
    out = subprocess.run(["/bin/ps", "-ww", "-axo", "pid=,comm="],
                         capture_output=True, text=True, errors="replace", check=True).stdout
    pids = []
    for line in out.splitlines():
        pid, _, cmd = line.strip().partition(" ")
        low = cmd.replace("/", "\\").lower()
        if needle in low and not any(s in low for s in ("crashhandler", "crashpad_handler")):
            pids.append(int(pid))
    return pids


def windows(pids):
    """All on-screen windows owned by these PIDs."""
    return (_run_helper("windows", *pids) or []) if pids else []


def read_text(path):
    """Text lines in a screenshot, via Apple's text recognition."""
    return _run_helper("ocr", path) or []


ERROR_WORDS = re.compile(r"\b(exception|error|fatal|failed|crash(ed)?|unable to|could not|can't|cannot)\b", re.I)


def error_text(lines):
    """The lines of a small window that look like an error message, joined, or None."""
    hits = [l.strip() for l in lines if ERROR_WORDS.search(l)]
    return " | ".join(hits)[:300] if hits else None


def main_window(windows):
    """The biggest visible game window, or None."""
    wins = [w for w in windows if w["w"] >= 200 and w["h"] >= 150]
    return max(wins, key=lambda w: w["w"] * w["h"]) if wins else None


def screenshot(window_id, path):
    """Capture one window. Needs Screen Recording permission for the app running winetaster."""
    r = subprocess.run(["/usr/sbin/screencapture", "-x", "-o", "-l", str(window_id), str(path)], capture_output=True)
    return r.returncode == 0 and os.path.exists(path)


def brightness(path):
    return _run_helper("stats", path) or {}


def read_hud(path):
    """Read the Metal performance HUD from a screenshot: FPS, GPU ms, and the translation layer."""
    boxes = _run_helper("hud", path)
    return parse_hud(boxes if isinstance(boxes, list) else [])


def parse_hud(boxes):
    """Only trust a number on the same row as the HUD's FPS label."""
    text = " ".join(b["text"] for b in boxes)
    hud = {"fps": None, "gpu_ms": None, "layer": None, "present": None, "rosetta": None}
    if not re.search(r"\bMetal\b|\bDXMT\b|\bDXVK\b|\bMoltenVK\b", text, re.I):
        return hud
    for label in boxes:
        field = label["text"].strip().upper()
        if field not in ("FPS", "GPU"):
            continue
        unit = r"\s*ms" if field == "GPU" else ""
        row = [m for b in boxes if b["x"] > label["x"]
               and abs(b["y"] - label["y"]) < label["h"] * 0.6
               and (m := re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)" + unit, b["text"].strip(), re.I))]
        if len(row) == 1:
            hud["fps" if field == "FPS" else "gpu_ms"] = float(row[0].group(1))
    # DXMT labels itself; D3DMetal shows up as "Game Porting Toolkit x.y".
    m = re.search(r"Game Porting Toolkit\s*([\d.]+)", text)
    if m:
        hud["layer"] = "D3DMetal (GPTK %s)" % m.group(1)
    else:
        m = re.search(r"\b(DXMT|DXVK|MoltenVK)\b", text, re.I)
        hud["layer"] = m.group(1) if m else None
    # "Direct" = drawn straight to the display; "Composited" = through the window server.
    m = re.search(r"\b(Direct|Composited)\b", text)
    hud["present"] = m.group(1) if m else None
    hud["rosetta"] = "Rosetta" in text
    return hud
