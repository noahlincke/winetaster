"""PCGamingWiki: engine, Direct3D/Vulkan/OpenGL versions, anti-cheat, DRM.

PCGamingWiki blocks arbitrary Cargo queries, so we read each page's wikitext
and confirm the match by checking the page's `steam appid` field.
"""
import re

from ..http import get_json

API = "https://www.pcgamingwiki.com/w/api.php"


def _api(params):
    return get_json(API, dict(params, format="json"), source="pcgw", min_interval=2.5, max_age=30 * 86400)


def _clean(name):
    name = re.sub(r"[™®©]", "", name).replace("’", "'")
    return re.sub(r"\s+", " ", name).strip()


def _field(text, name):
    key = r"[ \t]+".join(map(re.escape, name.split()))
    m = re.search(r"\|[ \t]*%s[ \t]*=\s*([^\n|}]*)" % key, text, re.I)
    return m.group(1).strip() if m else ""


def _anticheat(text):
    # A later entry may name protection, even after a pipe inside a template or link.
    key = re.compile(r"\|\s*anticheat\s*=", re.I)
    tokens = re.compile(r"\{\{|\}\}|\[\[|\]\]|\|")
    reports = []
    end = 0
    while field := key.search(text, end):
        depth = 0
        end = len(text)
        for token in tokens.finditer(text, field.end()):
            if not depth and token[0] in ("|", "}}"):
                end = token.start()
                break
            if token[0] in ("{{", "[["):
                depth += 1
            elif depth and token[0] in ("}}", "]]"):
                depth -= 1
        value = text[field.end():end].strip()
        if value:
            reports.append(value)
    return ", ".join(dict.fromkeys(reports))


def _extract(title, text):
    engines = re.findall(r"Infobox\s+game/row/engine\s*\|([^}|\n]*)", text, re.I)
    return {
        "pcgw_page": title,
        "engine": ", ".join(sorted({e.strip() for e in engines if e.strip()})),
        "direct3d": _field(text, "direct3d versions"),
        "vulkan": _field(text, "vulkan versions"),
        "opengl": _field(text, "opengl versions"),
        "win64": _field(text, "windows 64-bit exe"),
        "anticheat": _anticheat(text),
        "drm": _field(text, "drm"),
    }


def _parse(title, appid):
    page = _api({"action": "parse", "page": title, "prop": "wikitext", "redirects": 1}).get("parse")
    if not page:
        return None
    # Ignore hidden fields, citations and reference numbers.
    text = re.sub(r"<!--.*?-->|<ref\b[^>]*?/>|<ref\b[^>]*>.*?</ref\s*>", "",
                  page["wikitext"]["*"], flags=re.I | re.S)
    ids = re.split(r"\s*[,;]\s*", _field(text, "steam appid"))
    if appid in ids:
        return _extract(page["title"], text)
    return None


def lookup(appid, name):
    """Return a facts dict for the game, or None if no page matches this Steam app id."""
    clean = _clean(name)
    appid = str(appid).strip()
    if not clean or not re.fullmatch(r"[0-9]+", appid):
        return None

    facts = _parse(clean, appid)
    if facts:
        return facts
    search = _api({"action": "opensearch", "search": clean, "limit": 5, "namespace": 0})
    if isinstance(search, list) and len(search) > 1:
        for title in dict.fromkeys(search[1]):
            if title != clean:
                facts = _parse(title, appid)
                if facts:
                    return facts
    return None
