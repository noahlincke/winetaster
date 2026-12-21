"""AreWeAntiCheatYet reports Linux support. Mac compatibility can differ."""
from ..http import get_json

URL = "https://raw.githubusercontent.com/AreWeAntiCheatYet/AreWeAntiCheatYet/HEAD/games.json"


def by_steam_id():
    games = get_json(URL, source="awacy", max_age=86400)
    if not isinstance(games, list):
        raise ValueError("expected a list of anti-cheat reports")
    out = {}
    for g in games:
        if not isinstance(g, dict) or not isinstance(g.get("storeIds") or {}, dict):
            raise ValueError("invalid anti-cheat report")
        sid = (g.get("storeIds") or {}).get("steam")
        if sid:
            names = g.get("anticheats") or []
            if isinstance(names, str):
                names = [names]
            out[str(sid)] = {
                "status": g.get("status", ""),
                "anticheats": [n.strip() for n in names if isinstance(n, str) and n.strip()],
            }
    if not out:
        raise ValueError("no Steam entries in the anti-cheat list")
    return out
