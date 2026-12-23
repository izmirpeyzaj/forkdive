"""Forkdive'ın elleri: fare, klavye, ekranlar ve kullanıcının kendi hareketlerini fark etme.

Fiziksel giriş ve pencere bilgisi masaüstünün sunduğu izinlere bağlıdır.
"""
import contextlib, io, json, math, sys, threading, time
from functools import wraps

from PIL import Image
from osal import backend as native

displays, cursor = native.displays, native.cursor
proc_name, title, windows = native.proc_name, native.title, native.windows
front, bring, Watcher = native.front, native.bring, native.Watcher
permissions, request_permissions = native.permissions, native.request_permissions
give_focus, clear_way = native.give_focus, native.clear_way
_raw, _jump = native._raw, native._jump
ready = getattr(native, "ready", lambda: True)      # ekran görülebilir ve tıklanabilir mi (kilitli değil)
awake = native.awake                                # uzun işte bilgisayar uyumasın, ekran kararmasın
if sys.platform == "win32":
    is_own = native.is_own


def _reads_labels():
    """(label, focused) where the system tells the names of controls, else (None, None)."""
    if sys.platform != "win32": return None, None
    import tabs                                                  # noqa: F401  (first: wintabs needs it)
    from osal import wintabs
    def label(x, y):
        with clear_way((x, y)): return wintabs.label(x, y)       # what the click will hit, not Forkdive's own bar above it
    return label, wintabs.focused


label, focused = _reads_labels()


class Interrupted(Exception):
    """Hareket yarıda kesildi. reason: "user" (kullanıcı dokundu), "steer" (yeni talimat) veya "stop"."""
    def __init__(self, reason):
        super().__init__(reason); self.reason = reason


# ---------- kesme ----------
_cut = threading.Event()
_reason = "stop"


def interrupt(reason):
    global _reason
    if not _cut.is_set():
        _reason = reason
    _cut.set()


def resume():
    _cut.clear()


def check():
    if _cut.is_set():
        raise Interrupted(_reason)


def pause(seconds):
    if _cut.wait(seconds):
        raise Interrupted(_reason)


# ---------- ekranlar ve pencereler ----------
def current_display(all_=None):
    """İmlecin bulunduğu ekranın sırası."""
    x, y = cursor()
    for i, (dx, dy, w, h) in enumerate(all_ or displays()):
        if dx <= x < dx + w and dy <= y < dy + h:
            return i
    return 0


def guarded(action):
    @wraps(action)
    def run(*args, **kwargs):
        try:
            check()
            return action(*args, **kwargs)
        except BaseException:
            release_all()
            raise
    return run


@guarded
def show(name):
    """Açık bir pencereyi başlığının bir parçasıyla öne getir."""
    want = name.casefold().strip()
    hit = next((h for h in windows() if want in title(h).casefold()), None)
    if not hit: raise ValueError(f"no open window is called {name}")
    bring(hit); pause(0.2)


class Shot:
    def __init__(self, jpeg, width, height, rect):
        self.jpeg, self.width, self.height, self.rect = jpeg, width, height, rect
        self.raw = None           # the same picture at full size, to see later what an action changed
        self.tabs = []            # o anda açık sekmeler (tabs.Tab), modele numarayla gösterilir

    def to_screen(self, px, py):
        """Görüntü pikseli -> gerçek ekran koordinatı."""
        x, y, w, h = self.rect
        if not (0 <= px <= self.width and 0 <= py <= self.height):
            raise ValueError(f"({px:g}, {py:g}) is outside the {self.width}x{self.height} picture")
        return x + (min(px, self.width - 1) + 0.5) * w / self.width, y + (min(py, self.height - 1) + 0.5) * h / self.height

    def to_raw(self, px, py):
        """Picture pixel -> pixel of the full-size picture."""
        return px * self.raw.width / self.width, py * self.raw.height / self.height

    def to_picture(self, sx, sy):
        x, y, w, h = self.rect
        return round((sx - x) * self.width / w), round((sy - y) * self.height / h)


def grab(rect, edge=1024):
    raw = img = _raw(rect)
    s = edge / max(img.size)
    if s < 1:
        img = img.resize((round(img.width * s), round(img.height * s)), Image.LANCZOS, reducing_gap=2.0)
    buf = io.BytesIO(); img.save(buf, "JPEG", quality=74)
    shot = Shot(buf.getvalue(), img.width, img.height, rect); shot.raw = raw
    return shot


def look(rect):
    """The screen at full size and unchanged, so that even a ticked box can be noticed."""
    return _raw(rect)


def thumb(rect):
    """Ekranın küçük gri özeti: bir hareketin etkisi oldu mu, hızlıca görmek için."""
    return _raw(rect).resize((96, 54), Image.NEAREST).convert("L").tobytes()


def differs(a, b):
    return sum(1 for x, y in zip(a, b) if abs(x - y) > 24) > 12


_buttons, _keys = [], []      # şu an bizim basılı tuttuklarımız
SPEEDS = ("fast", "balanced", "deliberate")
speed = "balanced"


def _moved():
    if sys.platform == "win32":
        native.moved()


@guarded
def move(x, y):
    """İmleci hedefe kaydır. Süre uzaklıkla yavaş artar; "fast" anında gider."""
    x0, y0 = cursor()
    d = math.hypot(x - x0, y - y0)
    if speed != "fast" and d > 6:
        total = (0.05 + 0.028 * math.log2(1 + d / 40)) * (2.2 if speed == "deliberate" else 1)
        t0 = time.perf_counter()
        while (t := (time.perf_counter() - t0) / total) < 1:
            e = 1 - (1 - t) ** 3
            _jump(x0 + (x - x0) * e, y0 + (y - y0) * e)
            pause(0.007)
    check()
    _jump(x, y)
    _moved()      # küçük göreli olay: oyunlar imleci fark etsin


def press(button="left"):
    if button not in ("left", "middle", "right"):
        raise ValueError(f"unknown button {button}")
    if button not in _buttons:
        native.button(button, True); _buttons.append(button)


def lift(button="left"):
    native.button(button, False)
    if button in _buttons:
        _buttons.remove(button)


@guarded
def click(x, y, button="left", times=1):
    with clear_way((x, y)):
        move(x, y); pause(0.03)
        for k in range(times):
            press(button)
            try:
                pause(0.045)
            finally:
                lift(button)
            if k + 1 < times:
                pause(0.06)
        time.sleep(0.02)


@guarded
def drag(points):
    """İlk noktada bas, noktalardan geçerek çiz, sonuncuda bırak."""
    with clear_way(*points):
        move(*points[0]); pause(0.04)
        press()
        try:
            pause(0.06)
            for (x1, y1), (x2, y2) in zip(points, points[1:]):
                n = max(4, min(24, int(math.hypot(x2 - x1, y2 - y1) / 22)))
                for k in range(1, n + 1):
                    _jump(x1 + (x2 - x1) * k / n, y1 + (y2 - y1) * k / n); _moved(); pause(0.009)
            pause(0.05)
        finally:
            lift()


@guarded
def scroll(x, y, notches, sideways=0):
    with clear_way((x, y)):
        move(x, y); pause(0.03)
        for flag, amount in ((0x0800, notches), (0x1000, sideways)):
            for _ in range(min(40, abs(int(amount)))):
                native.wheel(flag == 0x1000, 1 if amount > 0 else -1); pause(0.012)


VK = {"space": 0x20, "esc": 0x1B, "escape": 0x1B, "enter": 0x0D, "return": 0x0D, "tab": 0x09, "backspace": 0x08,
      "delete": 0x2E, "del": 0x2E, "insert": 0x2D, "home": 0x24, "end": 0x23, "pageup": 0x21, "pagedown": 0x22,
      "ctrl": 0x11, "control": 0x11, "alt": 0x12, "shift": 0x10, "win": 0x5B, "windows": 0x5B,
      "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27, "printscreen": 0x2C, "capslock": 0x14,
      "volumeup": 0xAF, "volumedown": 0xAE, "mute": 0xAD, "playpause": 0xB3, "nexttrack": 0xB0, "prevtrack": 0xB1,
      **{f"f{n}": 0x6F + n for n in range(1, 25)}}

VK.update(cmd=0x5B, command=0x5B, super=0x5B, meta=0x5B, option=0x12)
OEM = dict(zip(";-=/.,\x60[\\]'", (186,189,187,191,190,188,192,219,220,221,222)))
SHIFTED = dict(zip(':+_?<>~{|}"!@#$%^&*()', ';=-/,.~[\\]\x271234567890'.replace("~", "\x60")))


def vks(combo):
    """'ctrl+shift+t' -> sanal tuş kodları. Türkçe Q'daki ç, ğ, ., + gibi karakterler de çözülür."""
    out = []
    for name in (["+"] if combo == "+" else combo.replace("++", "+plus").split("+")):
        name = "+" if name == "plus" else name.strip()
        if not name:
            continue
        vk = VK.get(name.lower())
        if vk is None and len(name) == 1:
            if name.isascii() and name.isalnum():
                vk = ord(name.upper())
            elif sys.platform != "win32":
                if name in SHIFTED:
                    out.append(0x10)
                    name = SHIFTED[name]
                vk = OEM.get(name, ord(name) if name.isascii() and name.isdigit() else None)
            else:
                code = native.user.VkKeyScanW(ord(name))
                if code != -1:
                    vk = code & 0xFF
                    out += [m for bit, m in ((1, 0x10), (2, 0x11), (4, 0x12)) if (code >> 8) & bit]
        if vk is None:
            raise ValueError(f"unknown key {name}")
        out.append(vk)
    if not out:
        raise ValueError("no key named")
    return out


def _key(vk, up):
    native.key(vk, up)
    if up:
        if vk in _keys: _keys.remove(vk)
    elif vk not in _keys:
        _keys.append(vk)


@guarded
def tap(combo):
    give_focus()
    keys = [v for v in dict.fromkeys(vks(combo)) if v not in _keys]     # zaten basılı tutulanlara dokunma
    try:
        for v in keys:
            _key(v, False); pause(0.015)
        pause(0.025)
    finally:
        for v in reversed(keys):
            if v in _keys: _key(v, True)


@guarded
def hold(combo):
    give_focus()
    for v in vks(combo):
        check()
        if v not in _keys: _key(v, False)


def release_all():
    for v in list(reversed(_keys)):
        with contextlib.suppress(OSError, ValueError): _key(v, True)
    for b in list(_buttons):
        with contextlib.suppress(OSError, ValueError): lift(b)
    _keys.clear(); _buttons.clear()


@guarded
def write(text):
    """Metni harf harf yaz. Odak başka pencereye kayarsa dur: yazı yanlış yere gitmesin."""
    give_focus()
    if _keys:
        raise ValueError("release held keys before typing")
    native.write(text[:4000])


def load_apps():
    """The list of installed applications, from its file when this process has not read it yet."""
    import apps_index
    if not apps_index.APPS:
        with contextlib.suppress(OSError, ValueError):
            apps_index._set(json.loads(apps_index.CACHE.read_text(encoding="utf8")))
    if not apps_index.APPS and sys.platform != "win32": apps_index.refresh()


@guarded
def open_app(name):
    """Yüklü uygulamayı adıyla aç (Başlat menüsü dizini); bulunamazsa Başlat aramasına yaz."""
    import apps_index
    load_apps()
    hit = apps_index.find(name)
    if hit:
        apps_index.launch(hit[1]); return hit[0]
    if sys.platform != "win32": raise ValueError(f"Application not found: {name}")
    tap("win"); pause(0.55); write(name); pause(0.9); tap("enter")
    return name
