"""Forkdive ayarları: hangi CLI (kullanıcının kendi aboneliği) ve hangi model.

Dosya: userdata.DIR/settings.json. Hem çekirdek hem motor okur; yalnızca standart kütüphane kullanır.
"""
import json, os, re, shutil, subprocess, sys
from pathlib import Path
import i18n, userdata
from i18n import t

FILE = userdata.DIR / "settings.json"

BRAINS = ("auto", "codex", "claude")
EFFORTS = ("low", "medium", "high")
CURSORS = ("fast", "balanced", "deliberate")
DEFAULTS = {"brain": "claude", "codex_model": "gpt-6.1-terra", "claude_model": "claude-haiku-5-5", "effort": "low", "ptt_vk": 0x77, "cursor": "balanced", "language": "auto", "updates": True, "spoken": True,
            "voice_service": "cartesia", "voice_id": "fa7bfcdc-603c-4bf1-a600-a371400d2f8c"}      # Leyla; without a key the computer reads

# Claude Code CLI'da model listeleme komutu yok; güncel görsel destekli modeller.
CLAUDE_MODELS = [
    {"id": "claude-haiku-5-5", "label": "Claude Haiku 5.5", "hint": "model.fastest"},
    {"id": "claude-sonnet-5-6", "label": "Claude Sonnet 5.6", "hint": "model.balanced"},
    {"id": "claude-sonnet-5-5", "label": "Claude Sonnet 5.5"},
    {"id": "claude-opus-5-6", "label": "Claude Opus 5.6", "hint": "model.smarter"},
    {"id": "claude-fable-5-2", "label": "Claude Fable 5.2", "hint": "model.best"},
]


def load():
    try:
        data = json.loads(FILE.read_text("utf8"))
    except (OSError, ValueError):
        data = {}
    return clean({**DEFAULTS, **(data if isinstance(data, dict) else {})})


def clean(s):
    out = dict(DEFAULTS)
    if s.get("brain") in BRAINS: out["brain"] = s["brain"]
    if isinstance(s.get("spoken"), bool): out["spoken"] = s["spoken"]
    if s.get("voice_service") in ("elevenlabs", "cartesia") and re.fullmatch(r"[\w-]{1,80}", str(s.get("voice_id") or ""), re.A):
        out["voice_service"], out["voice_id"] = s["voice_service"], s["voice_id"]
    elif "voice_service" in s: out["voice_service"] = out["voice_id"] = ""      # the computer was chosen
    if s.get("effort") in EFFORTS: out["effort"] = s["effort"]
    if s.get("cursor") in CURSORS: out["cursor"] = s["cursor"]
    if s.get("language") in [c for c, _ in i18n.available()]: out["language"] = s["language"]
    if isinstance(s.get("updates"), bool): out["updates"] = s["updates"]
    v = s.get("ptt_vk")
    if isinstance(v, int) and 3 <= v <= 254: out["ptt_vk"] = v
    for k in ("codex_model", "claude_model"):
        v = str(s.get(k) or "").strip()
        if v and len(v) < 80 and all(ch.isalnum() or ch in "-._" for ch in v):
            out[k] = v
    return out


NAMES = {0x09: "Tab", 0x0D: "Enter", 0x10: "Shift", 0x11: "Ctrl", 0x12: "Alt", 0x13: "Pause", 0x14: "Caps Lock",
         0x21: "Page Up", 0x22: "Page Down", 0x23: "End", 0x24: "Home", 0x2C: "Print Screen", 0x2D: "Insert", 0x2E: "Delete",
         0x90: "Num Lock", 0x91: "Scroll Lock"}
WORDS = {0x08: "key.backspace", 0x20: "key.space", 0x25: "key.left", 0x26: "key.up", 0x27: "key.right", 0x28: "key.down",
         4: "key.mouse_middle", 5: "key.mouse_back", 6: "key.mouse_forward"}
MAC = sys.platform == "darwin"
SIDES = {0x5B: "Command" if MAC else "Super", 0xA0: "Shift", 0xA2: "Ctrl", 0xA4: "Option" if MAC else "Alt"}     # the right one is the next code

def key_label(vk):
    """The readable name of a virtual key: F8, Mouse side button (back), Right Ctrl..."""
    if vk in WORDS: return t(WORDS[vk])
    if 0x70 <= vk <= 0x87: return f"F{vk - 0x6F}"
    if vk in SIDES: return t("key.left_of", key=SIDES[vk])
    if vk - 1 in SIDES: return t("key.right_of", key=SIDES[vk - 1])
    if sys.platform != "win32":
        if 0x60 <= vk <= 0x69: return t("key.numpad", n=vk - 0x60)
        return NAMES.get(vk) or (chr(vk) if 0x30 <= vk <= 0x5A else t("key.other", n=vk))
    try:
        import ctypes
        u = ctypes.windll.user32
        sc = u.MapVirtualKeyW(vk, 0)
        ext = vk in (0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E, 0xA3, 0xA5, 0x5B, 0x5C)
        buf = ctypes.create_unicode_buffer(64)
        if sc and u.GetKeyNameTextW((sc << 16) | (ext << 24), buf, 64): return buf.value
    except Exception:
        pass
    return t("key.other", n=vk)


def save(s):
    s = clean({**load(), **s})
    FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(s, indent=2), "utf8")
    os.replace(tmp, FILE)
    return s


def which(name):
    if sys.platform != "win32": return shutil.which(name)
    return shutil.which(name + ".cmd") or shutil.which(name + ".exe") or shutil.which(name)


def claude_cli():
    """Claude Code: on PATH, where its installers put it, or the copy inside the Claude desktop app on Windows. None if absent."""
    found = which("claude")
    if found or sys.platform != "win32": return found
    local, roaming = (Path(os.environ.get(k) or Path.home()) for k in ("LOCALAPPDATA", "APPDATA"))
    for exe in (Path.home() / ".local/bin/claude.exe", roaming / "npm/claude.cmd"):       # installed, but PATH is older than that
        if exe.is_file(): return str(exe)
    def version(exe):
        return max(([int(n) for n in part.split(".")] for part in exe.parts if re.fullmatch(r"\d+\.\d+\.\d+", part)), default=[])
    apps = [*local.glob("Claude-Data/*/claude-code/*/*/claude.exe"), *roaming.glob("Claude/claude-code/*/claude.exe")]
    return str(max(apps, key=version)) if apps else None


def codex_native():
    """Codex CLI'nin doğrudan çalıştırılabilir codex.exe'si (npm kurulumunda .cmd yerine yerel ikili), yoksa None."""
    npm = Path(os.environ.get("APPDATA", "")) / "npm" / "node_modules" / "@openai" / "codex" / "node_modules" / "@openai"
    for arch, triple in (("x64", "x86_64-pc-windows-msvc"), ("arm64", "aarch64-pc-windows-msvc")):
        exe = npm / f"codex-win32-{arch}" / "vendor" / triple / "bin" / "codex.exe"
        if exe.is_file():
            return str(exe)
    found = shutil.which("codex.exe")
    return found


def codex_models(exe):
    """Kullanıcının Codex hesabında listelenen, görüntü kabul eden modeller."""
    try:
        r = subprocess.run([exe, "debug", "models"], capture_output=True, timeout=40,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        models = json.loads(r.stdout)["models"]
    except (OSError, ValueError, KeyError, subprocess.TimeoutExpired):
        return []
    return [{"id": m["slug"], "label": m.get("display_name") or m["slug"]} for m in models
            if m.get("visibility") == "list" and "image" in (m.get("input_modalities") or [])]


def detect():
    """The CLIs on this computer and their models, without words. May take seconds (codex debug models)."""
    codex, claude = which("codex"), claude_cli()
    return {
        "brains": [
            {"id": "auto", "available": bool(codex or claude), "models": []},
            {"id": "codex", "available": bool(codex), "path": codex or "",
             "models": codex_models(codex) if codex else []},
            {"id": "claude", "available": bool(claude), "path": claude or "",
             "models": CLAUDE_MODELS if claude else []},
        ],
    }


def options(found):
    """What detect() found, with everything Settings offers named in the current language."""
    if "error" in found: return found
    names = {"auto": t("brain.auto"), "codex": "ChatGPT · Codex CLI", "claude": "Claude · Claude Code CLI"}
    def model(m): return {"id": m["id"], "label": m["label"] + (" · " + t(m["hint"]) if m.get("hint") else "")}
    return {"brains": [{**b, "label": names[b["id"]], "models": [model(m) for m in b["models"]]} for b in found["brains"]],
            "efforts": [{"id": e, "label": t("effort." + e)} for e in EFFORTS],
            "cursors": [{"id": c, "label": t("cursor." + c)} for c in CURSORS]}


def languages():
    return [{"id": "auto", "label": t("settings.language_auto")}, *({"id": c, "label": n} for c, n in i18n.available())]
