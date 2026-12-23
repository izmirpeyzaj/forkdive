"""Is there a newer version? Asks GitHub at most once a day and only tells the user; nothing is downloaded or installed.

The request carries no data about the user or the computer. It can be turned off in the tray menu.
"""
import http.client, json, os, re, time, urllib.request
import models, runtime, userdata

LATEST = "https://api.github.com/repos/delphierohikmet/forkdive/releases/latest"
PAGE = "https://github.com/delphierohikmet/forkdive/releases/latest"      # fixed here, never taken from the answer
FILE = userdata.DIR / "updates.json"
DAY = 24 * 3600


def number(text):
    """"v1.10.0" -> (1, 10, 0); None for anything else, such as a test version."""
    m = re.fullmatch(r"v?(\d{1,6})\.(\d{1,6})\.(\d{1,6})", text) if isinstance(text, str) else None
    return tuple(int(n) for n in m.groups()) if m else None


def newer(text):
    """The version as "1.10.0" if it is newer than this one, else ""."""
    n = number(text)
    return ".".join(map(str, n)) if n and n > number(runtime.VERSION) else ""


def load():
    try: data = json.loads(FILE.read_text("utf8"))
    except (OSError, ValueError): data = {}
    return data if isinstance(data, dict) else {}


def save(**values):
    try:
        FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps({**load(), **values}), "utf8"); os.replace(tmp, FILE)
    except OSError:
        pass


def due():
    last = load().get("checked")
    return not isinstance(last, (int, float)) or not 0 <= time.time() - last < DAY      # a clock set back must not stop the checks


def fetch():
    """Ask for the latest version and remember it. OSError or ValueError when that fails."""
    req = urllib.request.Request(LATEST, headers={"User-Agent": "Forkdive", "Accept": "application/vnd.github+json"})
    try:
        with urllib.request.urlopen(req, timeout=20, context=models._context()) as r: data = json.loads(r.read(1 << 20))
    except http.client.HTTPException as e: raise OSError(str(e)) from e
    tag = data.get("tag_name") if isinstance(data, dict) else None
    if not number(tag): raise ValueError("no version in the answer")
    save(checked=time.time(), latest=tag)
