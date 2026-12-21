"""Small cached, polite HTTP helper (stdlib only)."""
import hashlib
import http.client
import json
import os
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

USER_AGENT = "winetaster/0.1 (+https://github.com/noahlincke/winetaster)"
CACHE_DIR = os.path.expanduser(os.environ.get("WINETASTER_CACHE", "~/.cache/winetaster"))

_last_call = {}


def get_json(url, params=None, source="misc", min_interval=1.0, max_age=7 * 86400, retries=6):
    """GET a JSON document, caching it on disk and spacing out calls per source.

    Backs off on HTTP 429 (rate limit). Returns the parsed JSON.
    """
    if params:
        url = url + "?" + urllib.parse.urlencode(params)
    key = hashlib.sha1(url.encode()).hexdigest()
    path = os.path.join(CACHE_DIR, source, key + ".json")
    try:
        if time.time() - os.path.getmtime(path) < max_age:
            with open(path, encoding="utf-8") as f:
                return json.load(f)
    except (FileNotFoundError, UnicodeDecodeError, json.JSONDecodeError):
        pass

    for attempt in range(retries):
        wait = min_interval - (time.time() - _last_call.get(source, 0))
        if wait > 0:
            time.sleep(wait)
        _last_call[source] = time.time()
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = json.load(resp)
            break
        except urllib.error.HTTPError as e:
            if e.code != 429 or attempt == retries - 1:
                raise
            time.sleep(60 * (attempt + 1))
        except http.client.HTTPException as e:
            raise OSError("invalid HTTP response: %s" % e) from e

    directory = os.path.dirname(path)
    os.makedirs(directory, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=directory) as tmp:
        pending = os.path.join(tmp, "response.json")
        with open(pending, "w", encoding="utf-8") as f:
            json.dump(data, f)
        os.replace(pending, path)
    return data
