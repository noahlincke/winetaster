"""Group games by reported graphics APIs, engine family and anti-cheat."""
import re

# Anti-cheat that is designed to stop Wine and has no Mac path.
HARD_BLOCK = ("ricochet", "javelin", "vanguard", "hyperion", "faceit", "xigncode", "nprotect", "gameguard")
# Anti-cheat that *can* allow Wine, but only if the developer opts in (and only Linux so far).
OPT_IN = ("easy anti-cheat", "battleye", "anti-cheat expert")
# Heuristic category only. Even these games can be risky to launch.
BENIGN = ("vac", "punkbuster")


def _plain(value):
    # Ignore numbers in citations, template arguments, links and neighboring fields.
    return re.split(r"[<{\[|}\n]", value or "", maxsplit=1)[0].strip().lower()


def _supported(value):
    return bool(re.match(r"(?:true|yes|[1-9](?:\.\d+)*)\b", _plain(value)))


def graphics_api(facts):
    versions = _plain(facts.get("direct3d"))
    d3d = set(re.findall(r"(?<![\w.])(?:dx|d3d|direct3d)?\s*(8|9|10|11|12)(?:\.\d+)?[abc]?\b", versions))
    if "12" in d3d:
        return "DX12+DX11" if "11" in d3d else "DX12"
    if d3d & {"10", "11"}:
        return "DX11"
    if d3d & {"8", "9"}:
        return "DX9"
    if _supported(facts.get("vulkan")):
        return "Vulkan"
    if _supported(facts.get("opengl")):
        return "OpenGL"
    return "unknown"


# Optional paths through Wine on macOS. Availability depends on the user's build.
RENDERERS = {
    "DX12": ("D3DMetal",),
    "DX12+DX11": ("D3DMetal", "DXMT", "DXVK"),
    "DX11": ("DXMT", "D3DMetal", "DXVK"),
    "DX9": ("WineD3D", "DXVK"),
    "Vulkan": ("MoltenVK",),
    "OpenGL": ("OpenGL",),
    "unknown": (),
}


def translator(api):
    if api == "DX12+DX11":
        return "D3DMetal (DX12) or DXMT / DXVK (DX11 mode)"
    return " / ".join(RENDERERS[api])


ENGINES = [
    "Unreal Engine 5", "Unreal Engine 4", "Unreal Engine 3", "Unity", "Source 2", "Source",
    "id Tech", "REDengine", "RE Engine", "Frostbite", "Anvil", "Dunia", "Decima",
    "Creation Engine", "Gamebryo", "Glacier", "Snowdrop", "Northlight", "Foundation",
]


def engine_family(facts):
    raw = facts.get("engine", "")
    for name in ENGINES:
        if name.lower() in raw.lower():
            return name
    return raw.split(",")[0].strip() if raw else "unknown"


def anticheat_class(facts, awacy=None):
    """'none' requires a verified page, no anti-cheat flags and no AWACY entry."""
    facts = facts or {}
    reported = (awacy or {}).get("anticheats") or []
    identified = [n for n in reported if isinstance(n, str) and n.strip()]
    if awacy is not None and not identified:
        return "unknown"
    names = [facts.get("anticheat") or "", *identified]
    raw = ",".join(names).lower().strip()
    if not raw:
        return "none" if facts.get("pcgw_page") else "unknown"
    if any(k in raw for k in HARD_BLOCK):
        return "hard-block"
    if any(k in raw for k in OPT_IN):
        return "opt-in"
    parts = [n.strip() for n in re.split(r"[,;/+]", raw) if n.strip()]
    if parts and all(name in BENIGN for name in parts):
        return "benign"
    return "other"


def cluster_key(facts):
    """Games sharing a key are likely to need the same Mac settings."""
    return "%s | %s" % (graphics_api(facts), engine_family(facts))
