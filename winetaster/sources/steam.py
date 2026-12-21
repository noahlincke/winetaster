"""Steam store data: does the Steam copy include a native Mac version?"""
from ..http import get_json

API = "https://store.steampowered.com/api/appdetails"


def _details(appid, filters):
    data = get_json(API, {"appids": appid, "filters": filters}, source="steam", min_interval=1.5)
    entry = data.get(str(appid)) or {}
    return (entry.get("data") or {}) if entry.get("success") else {}


def _native(data):
    mac = (data.get("platforms") or {}).get("mac")
    return mac if isinstance(mac, bool) else None


def mac_native(appid):
    """Return True/False if Steam lists a Mac build, or None if unknown."""
    return _native(_details(appid, "platforms"))


def summary(appid):
    """Get title and platforms in one request for a single-game lookup."""
    data = _details(appid, "basic,platforms")
    return data.get("name"), _native(data)
