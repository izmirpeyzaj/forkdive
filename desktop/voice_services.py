"""Voices of ElevenLabs and Cartesia, for people who enter their own key. Used only after they choose one.

The text of an answer goes to the chosen service, and to nobody else. The key stays on this computer: encrypted for the
Windows user (DPAPI), or in a file only the user can read. It is never in settings.json, which the interface receives.
"""
import base64, http.client, json, os, sys, urllib.error, urllib.parse, urllib.request
import models, userdata

FILE = userdata.DIR / "voice-keys.json"
RATE = 24000                                  # 16-bit mono; higher rates need a paid plan at ElevenLabs
NAMES = {"elevenlabs": "ElevenLabs", "cartesia": "Cartesia"}
VOICES = {"cartesia": "fa7bfcdc-603c-4bf1-a600-a371400d2f8c", "elevenlabs": "EXAVITQu4vr4xnSDxMaL"}      # Leyla, Sarah: open to every account
PAGES = {"elevenlabs": "https://elevenlabs.io/app/settings/api-keys", "cartesia": "https://play.cartesia.ai/keys"}


class BadKey(OSError):
    """The service does not accept the key."""


class NoCredit(OSError):
    """The account has used up its credit, or asks too often."""


# --- the key ---
def _dpapi(data, seal):
    import ctypes
    from ctypes import wintypes
    class Blob(ctypes.Structure): _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_char))]
    source, out = Blob(len(data), ctypes.create_string_buffer(data, len(data))), Blob()
    call = getattr(ctypes.WinDLL("crypt32", use_last_error=True), "CryptProtectData" if seal else "CryptUnprotectData")
    if not call(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(out)): raise ctypes.WinError(ctypes.get_last_error())
    try: return ctypes.string_at(out.data, out.size)
    finally:
        free = ctypes.WinDLL("kernel32").LocalFree; free.argtypes = [ctypes.c_void_p]; free(out.data)


def _load():
    try: data = json.loads(FILE.read_text("utf8"))
    except (OSError, ValueError): data = {}
    return data if isinstance(data, dict) else {}


def key(service):
    """The saved key, else the one in the environment (CARTESIA_API_KEY, ELEVENLABS_API_KEY), or "". A saved one that was sealed by another Windows user cannot be opened and counts as missing."""
    try:
        data = base64.b64decode(_load().get(service) or "")
        saved = (_dpapi(data, False) if data and sys.platform == "win32" else data).decode("utf8")
    except (OSError, ValueError, TypeError): saved = ""
    return saved or os.environ.get(service.upper() + "_API_KEY", "").strip()


def pick(service, voice):
    """(service, key, voice) that reads: the chosen service, or the other one when only that has a key. None: the computer."""
    if not service: return None
    if value := key(service): return service, value, voice
    return next(((s, value, VOICES[s]) for s in NAMES if s != service and (value := key(s))), None)


def keep(service, value):
    """Save a key; "" forgets it."""
    data = _load(); data.pop(service, None)
    if value:
        raw = value.encode("utf8")
        data[service] = base64.b64encode(_dpapi(raw, True) if sys.platform == "win32" else raw).decode()
    FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = FILE.with_suffix(".tmp"); tmp.unlink(missing_ok=True)
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf8") as f: json.dump(data, f)
    os.replace(tmp, FILE)


# --- the service ---
class _Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_): return None      # a redirect would carry the key to another address


def _open(service, value, url, body=None):
    if not value or not value.isascii() or not value.isprintable() or " " in value: raise BadKey(NAMES[service])
    head = {"User-Agent": "Forkdive", "Content-Type": "application/json"}
    if service == "elevenlabs": head["xi-api-key"] = value
    else: head |= {"Authorization": "Bearer " + value, "Cartesia-Version": "2026-08-14"}
    req = urllib.request.Request(url, headers=head, data=None if body is None else json.dumps(body).encode("utf8"))
    opener = urllib.request.build_opener(_Stay, urllib.request.HTTPSHandler(context=models._context()))
    try: return opener.open(req, timeout=20)
    except urllib.error.HTTPError as e:
        with e: said = e.read(4096)
        if e.code in (402, 429) or b"quota_exceeded" in said: raise NoCredit(NAMES[service]) from None
        if e.code in (401, 403): raise BadKey(NAMES[service]) from None
        raise OSError(f"{NAMES[service]}: HTTP {e.code}") from None
    except http.client.HTTPException as e: raise OSError(f"{NAMES[service]}: {type(e).__name__}") from None


def voices(service, value, lang):
    """[(id, name)] the key can use. ValueError or OSError when the list cannot be read."""
    if service == "elevenlabs": url = "https://api.elevenlabs.io/v2/voices?page_size=100"
    else: url = "https://api.cartesia.ai/voices?" + urllib.parse.urlencode({"limit": 100, "language": lang})
    with _open(service, value, url) as r: data = json.loads(r.read(1 << 23))
    found = data.get("voices" if service == "elevenlabs" else "data") if isinstance(data, dict) else None
    if not isinstance(found, list): raise ValueError(NAMES[service])
    return [(str(v.get("voice_id") or v.get("id")), str(v.get("name") or "?")) for v in found if isinstance(v, dict) and (v.get("voice_id") or v.get("id"))]


def speech(service, value, voice, text, lang):
    """The open answer of the service: raw sound, which can be played while it still comes in."""
    if service == "elevenlabs":
        url = f"https://api.elevenlabs.io/v1/text-to-speech/{urllib.parse.quote(voice, safe='')}/stream?output_format=pcm_{RATE}"
        return _open(service, value, url, {"text": text, "model_id": "eleven_flash_v2_5", "language_code": lang})
    return _open(service, value, "https://api.cartesia.ai/tts/bytes", {
        "model_id": "sonic-3.6", "transcript": text, "voice": {"id": voice}, "language": lang,
        "output_format": {"container": "raw", "encoding": "pcm_s16le", "sample_rate": RATE}})
