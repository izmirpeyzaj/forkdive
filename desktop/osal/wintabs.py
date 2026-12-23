import ctypes as ct, queue, re, threading, time, uuid
from ctypes import wintypes as wt

TAB, TAB_ITEM, DOCUMENT, EDIT = 50018, 50019, 50030, 50004
P_TYPE, P_NAME, P_RECT, P_SELECTED, P_VALUE = 30003, 30005, 30001, 30079, 30045
SELECTION_ITEM = 10010
PRESSED = {50000, 50005, 50011, 50031}                     # button, link, menu item, split button
CHILDREN, DESCENDANTS = 2, 4
ole, aut = ct.OleDLL("ole32"), ct.WinDLL("oleaut32")


class VARIANT(ct.Structure):
    class _U(ct.Union):
        _fields_ = [("i", ct.c_long), ("b", ct.c_short), ("s", ct.c_void_p), ("pad", ct.c_byte * 16)]
    _fields_ = [("vt", ct.c_ushort), ("r", ct.c_ushort * 3), ("u", _U)]


def guid(s):
    return (ct.c_byte * 16).from_buffer_copy(uuid.UUID(s).bytes_le)


class Com:
    """Bir COM işaretçisi; yöntemler sanal tablodaki sırasıyla çağrılır."""
    def __init__(self, p): self.p = p
    def call(self, n, *args, types=()):
        table = ct.cast(self.p, ct.POINTER(ct.POINTER(ct.c_void_p)))[0]
        return ct.WINFUNCTYPE(ct.HRESULT, ct.c_void_p, *types)(table[n])(self.p, *args)
    def get(self, n, *args, types=()):
        out = ct.c_void_p()
        self.call(n, *args, ct.byref(out), types=(*types, ct.c_void_p))
        return Com(out.value) if out.value else None
    def __del__(self):
        if self.p:
            table = ct.cast(self.p, ct.POINTER(ct.POINTER(ct.c_void_p)))[0]
            ct.WINFUNCTYPE(ct.c_ulong, ct.c_void_p)(table[2])(self.p)
            self.p = None


from tabs import Tab


class Reader:
    """UI Automation tek bir iş parçacığında çalışır; donmuş bir pencere motoru bekletemez."""
    def __init__(self):
        self.jobs = queue.Queue()
        threading.Thread(target=self._loop, daemon=True, name="tabs").start()

    def ask(self, fn, timeout):
        box = queue.Queue(1); self.jobs.put((fn, box, time.monotonic() + timeout))
        try:
            ok, value = box.get(timeout=timeout)
        except queue.Empty:
            raise TimeoutError("the window did not answer")
        if not ok: raise value
        return value

    def _loop(self):
        ole.CoInitializeEx(None, 0)
        p = ct.c_void_p()
        ole.CoCreateInstance(guid("ff48dba4-60ef-4201-aa87-54103eef594e"), None, 1, guid("30cbe57d-d9d0-452a-ab13-7ac5ac4825ee"), ct.byref(p))
        self.uia = Com(p.value)
        self.any = self.uia.get(21)
        self.cache = self.uia.get(20)
        for prop in (P_TYPE, P_NAME, P_SELECTED): self.cache.call(3, prop, types=(ct.c_int,))
        while True:
            fn, box, until = self.jobs.get()
            if time.monotonic() > until: continue          # soran artık beklemiyor
            try: box.put((True, fn()))
            except Exception as e: box.put((False, e))

    # --- yalnızca iş parçacığında ---
    def prop(self, el, prop, now=False):
        v = VARIANT(); el.call(10 if now else 12, prop, ct.byref(v), types=(ct.c_int, ct.c_void_p))
        try:
            if v.vt == 8: return ct.wstring_at(v.u.s) if v.u.s else ""
            return bool(v.u.b) if v.vt == 11 else v.u.i if v.vt == 3 else None
        finally:
            aut.VariantClear(ct.byref(v))

    def children(self, el, scope=CHILDREN):
        arr = el.get(8, scope, self.any.p, self.cache.p, types=(ct.c_int, ct.c_void_p, ct.c_void_p))
        if not arr: return []
        n = ct.c_int(); arr.call(3, ct.byref(n), types=(ct.c_void_p,))
        return [arr.get(4, i, types=(ct.c_int,)) for i in range(n.value)]

    def window(self, hwnd, until):
        """Pencerenin sekme çubuğunu bul: genişlik öncelikli, sayfa içeriğine (Document) girmeden."""
        level = [self.uia.get(6, hwnd, types=(wt.HWND,))]
        for _ in range(14):
            below = []
            for el in level:
                if time.monotonic() > until: return []
                for kid in self.children(el):
                    kind = self.prop(kid, P_TYPE)
                    if kind == TAB:
                        items = [k for k in self.children(kid, DESCENDANTS) if self.prop(k, P_TYPE) == TAB_ITEM]
                        if items: return [Tab(hwnd, self.prop(k, P_NAME) or "", self.prop(k, P_SELECTED), k) for k in items]
                    elif kind != DOCUMENT:
                        below.append(kid)
            level = below[:60]
            if not level: break
        return []

    def named(self, el):
        """(control type, name) of an element, or of the button, link or menu item it is a part of."""
        kind, name = self.prop(el, P_TYPE, now=True), self.prop(el, P_NAME, now=True) or ""
        walker, up = self.uia.get(14), el
        for _ in range(4):
            if self.prop(up, P_TYPE, now=True) in PRESSED: return self.prop(up, P_TYPE, now=True), self.prop(up, P_NAME, now=True) or name
            up = walker.get(3, up.p, types=(ct.c_void_p,))
            if not up: break
        return kind, name

    def pick(self, tab):
        pattern = tab.el.get(16, SELECTION_ITEM, types=(ct.c_int,))
        if not pattern: raise ValueError("this tab cannot be selected directly; click it")
        pattern.call(3)
        end = time.monotonic() + 0.8
        while time.monotonic() < end:
            if self.prop(tab.el, P_SELECTED, now=True): return True
            time.sleep(0.03)
        return False


_reader = None


def _get():
    global _reader
    if _reader is None: _reader = Reader()
    return _reader


def read(hwnds, timeout=0.4):
    """Verilen pencerelerin sekmeleri, sırayla. Süre dolarsa okunabilenler döner."""
    r, until, out = _get(), time.monotonic() + timeout, []
    def job():
        for h in hwnds:
            if time.monotonic() > until - 0.02: break
            try: out.extend(r.window(h, until - 0.02))
            except OSError: pass                            # pencere bu arada kapandı
    try: r.ask(job, timeout)
    except (TimeoutError, OSError): pass
    return list(out)


def select(tab, timeout=1.5):
    r = _get()
    try: ok = r.ask(lambda: r.pick(tab), timeout)
    except OSError: raise ValueError("that tab is gone; look at the list again")
    if not ok: raise ValueError("the tab did not change; click it instead")


def _named(find, timeout):
    r = _get()
    def job():
        el = find(r.uia)
        return r.named(el) if el else (0, "")
    try: return r.ask(job, timeout)
    except (TimeoutError, OSError): return 0, ""


def label(x, y, timeout=0.6):
    """(control type, name) of what is at a point of the screen; (0, "") when the window does not tell."""
    return _named(lambda uia: uia.get(7, wt.POINT(int(x), int(y)), types=(wt.POINT,)), timeout)


def focused(timeout=0.6):
    """The same for the control that gets the keys."""
    return _named(lambda uia: uia.get(8), timeout)
