"""Forkdive çekirdeği: tuşlar, mikrofon, motor süreci ve ekrandaki işaretler. Arayüz ayrı süreçtir (ui-winui, qtui).

forkdive            arayüzü açar (çekirdeği arayüz başlatır)
forkdive --core     çekirdek
forkdive --engine   motor (eyes.py)
forkdive --check    kurulum denetimi: her parça yükleniyor mu
"""
import json, subprocess, sys, threading, time
from pathlib import Path

R = Path(__file__).resolve().parent
if str(R) not in sys.path: sys.path.insert(0, str(R))
import runtime

if "--engine" in sys.argv:                               # arayüz kütüphanesi yüklenmeden motora geç
    if __name__ == "__main__":
        runtime.prepare()
        import eyes
        eyes.run()

from PySide6.QtCore import QLockFile, QObject, QProcess, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QDesktopServices, QIcon
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon
import apps_index, bubble, halo, i18n, keys, live, models, prefs, updates, voice, voice_window
from i18n import t


class Core(QObject):
    """Tek doğru durum. Arayüz bunu snapshot() ile görür, komutları core_bridge üzerinden gelir."""
    heard = Signal(object)
    said = Signal(object)
    ptt = Signal(bool)
    captured = Signal(object)
    fetched = Signal(object)
    looked = Signal()                 # the answer about a newer version is in
    renewed = Signal()                # self.update changed
    hushed = Signal(object)           # an answer was read to the end; an error, or None
    changed = Signal()
    translated = Signal()             # the interface language changed

    def __init__(self):
        super().__init__()
        self.emit = lambda msg: None      # core_bridge bağlar
        self.busy = False                 # motor bir görevde
        self.paused = False               # kullanıcı bilgisayarı kullanırken bekliyor
        self.question = False             # motor bir cevap bekliyor
        self.stopping = False             # "stop" gönderildi, "stopped" bekleniyor
        self.again = False                # o arada yeni istek verildi
        self.live = None                  # sürekli dinleme oturumu
        self.hold = None                  # basılı tutulan bas-konuş kaydı
        self.decoding = False
        self.capturing = False
        self.text = ""                    # çubuğun üstündeki bilgi satırı (hata, ayar)
        self.engine = None; self.engine_ready = False; self.engine_key = None
        self.queue = []; self.crashes = []; self.closing = False
        self.resuming = False             # motor iş ortasında öldü: yenisi kaldığı yerden sürdürsün
        self.resumes = self.silent = 0    # bu istekte kaç kez sürdürüldü; motor kaç yoklamadır sessiz
        self.pulse = QTimer(self); self.pulse.timeout.connect(self.check_engine); self.pulse.start(15000)
        self.bubble = bubble.Bubble(); self.halo = halo.Halo()
        self.voice = voice.Voice(self.hushed.emit); self.hushed.connect(self.on_hushed)
        self.voice_window = None
        self.voiceless = False            # the missing voice was mentioned already
        self.deaf_timer = QTimer(self); self.deaf_timer.setSingleShot(True); self.deaf_timer.timeout.connect(live.deaf.clear)
        self.heard.connect(self.on_live); self.said.connect(self.on_hold)
        self.note_timer = QTimer(self); self.note_timer.setSingleShot(True); self.note_timer.timeout.connect(lambda: self.note(""))
        self.stop_timer = QTimer(self); self.stop_timer.setSingleShot(True); self.stop_timer.timeout.connect(self.restart_engine)
        self.vk = prefs.load()["ptt_vk"]; self.keys = None; self.keys_told = self.keys_on = False
        self.stale = False                # izin verildi ya da değişti: motor yeniden başlamalı
        self.model = "ok" if models.ready() else "none"      # none, loading, ok
        self.cancel = threading.Event()
        self.update = ""                  # a newer version, such as "1.2.0"
        self.update_timer = QTimer(self); self.update_timer.timeout.connect(self.look_for_update)
        self.tell_timer = QTimer(self); self.tell_timer.setSingleShot(True); self.tell_timer.timeout.connect(self.tell_update)
        self.looked.connect(self.on_looked)
        self.ptt.connect(self.on_ptt); self.captured.connect(self.on_captured); self.fetched.connect(self.on_fetched)

    # --- durum ---
    def snapshot(self):
        listening = self.live is not None or self.hold is not None
        if self.capturing: hint = t("hint.capture")
        elif listening: hint = t("hint.listening")
        elif self.decoding: hint = t("hint.decoding")
        elif self.paused: hint = t("hint.paused")
        elif self.question: hint = t("hint.question")
        elif not self.keys_on: hint = t("hint.no_keys")
        else: hint = t("hint.ready", key=prefs.key_label(self.vk))
        return {"t": "ui", "placeholder": hint, "text": self.text, "mode": "agent" if self.busy else "", "live": listening,
                "busy": self.busy, "note": self.capturing or listening or self.decoding or self.paused, "question": self.question}

    def note(self, text, seconds=6):
        self.text = text
        self.note_timer.stop()
        if text and seconds: self.note_timer.start(int(seconds * 1000))
        self.changed.emit()

    def set(self, **kw):
        for k, v in kw.items(): setattr(self, k, v)
        self.halo.on(self.busy and not self.paused)
        self.changed.emit()

    # --- motor ---
    def key(self):
        s = prefs.load(); return s["brain"], s["claude_model"], s["codex_model"], s["effort"]

    def start_engine(self):
        p = QProcess(self)
        p.setProcessChannelMode(QProcess.SeparateChannels)
        p.setStandardErrorFile(str(prefs.FILE.parent / "engine.log"))
        self.engine, self.engine_ready, self.engine_key = p, False, self.key()
        p.readyReadStandardOutput.connect(lambda: self.read(p))
        p.finished.connect(lambda *_: self.gone(p))
        p.errorOccurred.connect(lambda e: self.gone(p) if e == QProcess.FailedToStart else None)
        exe, *args = runtime.command("--engine")
        self.stale = False
        p.start(exe, args)
        self.silent = 0
        if self.resuming: self.resuming = False; self.tell(c="resume")

    def check_engine(self):
        """Çalışan motor 20 saniyede bir ses verir. İki dakika susarsa donmuştur. Yoklama sayılır, saat değil: bilgisayar uyumuş olabilir."""
        self.silent = self.silent + 1 if self.busy and self.engine and not self.stopping else 0
        if self.silent >= 8: self.silent = 0; self.engine.kill()          # gerisi gone()'da

    def tell(self, **msg):
        if self.engine and self.engine.state() != QProcess.NotRunning:
            self.engine.write((json.dumps(msg) + "\n").encode())

    def read(self, p):
        while p.canReadLine():
            kind, _, rest = bytes(p.readLine()).decode("utf8", "replace").strip().partition(" ")
            if p is self.engine: self.silent = 0; self.on_engine(kind, rest)

    def on_engine(self, kind, rest):
        if self.stopping and kind not in ("ready", "stopped", "error"): return     # durdurulan işten kalanlar
        if kind == "ready":
            self.engine_ready = True
        elif kind == "act":
            if rest.split(" ")[0] in ("click", "double", "right", "middle"): self.halo.pulse()
        elif kind == "say":
            self.speak(rest)
        elif kind == "cut":                                  # önceki açılıştan yarım kalan iş; kendiliğinden başlamaz
            if not self.busy: self.note(t("note.unfinished", task=rest), 20); self.emit({"t": "peek"})
        elif kind == "paused": self.set(paused=True)
        elif kind == "resumed": self.set(paused=False)
        elif kind == "ask":
            self.set(busy=False, paused=False, question=True); self.speak(rest, 20)
        elif kind == "done":
            self.set(busy=False, paused=False)
            if rest: self.speak(rest)
        elif kind == "stopped":
            asked = not self.stopping                    # hayır ise: kullanıcı iki kez Esc'e bastı
            self.stop_timer.stop(); self.stopping = False
            if asked: self.quiet()
            self.set(busy=self.again, paused=False); self.again = False
        elif kind == "error":
            self.set(busy=False, paused=False); self.note(rest or t("note.error"), 12)
        elif kind == "need":                                 # sistem izni eksik; yeni izni ancak yeni süreç görür
            self.stale = True
            self.set(busy=False, paused=False); self.note(rest + " " + t("note.repeat"), 0); self.emit({"t": "peek"})

    def speak(self, text, seconds=None):
        """Cevabı imlecin yanında göster; pencerenin yer seçemediği masaüstlerinde çubukta."""
        if prefs.load()["spoken"]: self.read_aloud(text)
        if self.bubble.available: self.bubble.show(text, seconds)
        else: self.note(text, seconds or min(15, max(5, len(text.split()) * 0.5))); self.emit({"t": "peek"})

    def read_aloud(self, text):
        """The open microphone hears nothing until the voice has faded. While the user holds the talk key it stays silent."""
        if self.hold or self.decoding or self.closing: return
        if self.voice.say(text, i18n.code()): self.deaf_timer.stop(); live.deaf.set()

    def on_hushed(self, error):
        if not self.voice.talking: self.deaf_timer.start(400)      # a newer answer may have begun
        if error and not self.voiceless and not self.closing:
            self.voiceless = True
            if isinstance(error, voice.NoVoice): text = t("note.no_voice")
            elif isinstance(error, voice.Switched): text = t("note.voice_switched", reason=voice_window.reason(error.args[0]))
            else: text = t("note.voice_failed", error=str(error)[:120])
            self.note(text, 15)

    def hush(self):
        self.voice.stop()
        if self.closing: self.deaf_timer.stop(); live.deaf.clear()
        else: self.deaf_timer.start(400)

    def set_spoken(self, on):
        prefs.save({"spoken": bool(on)}); self.voiceless = False
        if on: self.speak(t("note.spoken"))
        else: self.hush()

    def choose_voice(self, saved):
        """Open the window for the voice, or bring the open one to the front."""
        if not self.voice_window or not self.voice_window.isVisible(): self.voice_window = voice_window.VoiceWindow(saved)
        self.voice_window.show(); self.voice_window.raise_(); self.voice_window.activateWindow()

    def gone(self, p):
        if p is not self.engine: return
        self.engine = None
        self.stop_timer.stop(); self.stopping = self.again = False
        was = self.busy
        if self.closing: return
        now = time.monotonic(); self.crashes = [t for t in self.crashes if now - t < 60] + [now]
        if was and len(self.crashes) <= 3 and self.resumes < 5:
            self.resumes += 1; self.resuming = True
            self.set(paused=False, question=False); self.note(t("note.engine_resumed"))
        else: self.set(busy=False, paused=False, question=False)
        if len(self.crashes) > 3:
            if not self.text: self.note(t("note.engine_failed"), 0)
            return                                       # sıradaki istekte yeniden denenir
        if was and not self.resuming and not self.text: self.note(t("note.engine_restarted"))
        QTimer.singleShot(500 * len(self.crashes), lambda: self.engine or self.closing or self.start_engine())

    def restart_engine(self):
        p, self.engine = self.engine, None
        self.stopping = self.again = self.resuming = False
        if p:
            p.closeWriteChannel()
            QTimer.singleShot(3000, lambda: p.kill() if p.state() != QProcess.NotRunning else None)
            p.finished.connect(p.deleteLater)
        self.set(busy=False, paused=False, question=False)
        self.start_engine()

    def settings_changed(self):
        if not self.busy and self.engine_key != self.key():
            self.crashes.clear(); self.note(""); self.restart_engine()

    def speak_language(self, choice):
        """Use another interface language at once. The engine reads it with the next request."""
        if i18n.use(choice): self.note(""); self.translated.emit()

    # --- istekler ---
    def ask(self, text):
        text = text.strip()
        if not text: return
        if not self.busy: self.settings_changed()
        self.resumes = 0; self.hush()
        if self.stale and not self.busy: self.restart_engine()
        if not self.engine: self.start_engine()
        self.note("")
        self.again = self.stopping
        self.set(busy=True, paused=False, question=False)
        self.tell(c="goal", text=text)

    def quiet(self):
        """Dinlemeyi bırak, baloncuğu kapat."""
        if self.live: self.live.stop.set(); self.live = None
        if self.hold: self.hold.cancel(); self.hold = None
        self.decoding = False; live.level = 0.0
        self.hush(); self.bubble.hide()

    def stop(self):
        """Dur: elini çek, dinlemeyi bırak."""
        self.quiet(); self.again = self.resuming = False
        if self.busy or self.question:
            self.stopping = True; self.tell(c="stop"); self.stop_timer.start(2500)    # cevap gelmezse yeniden başlat
        self.note("")
        self.set(busy=False, paused=False, question=False)

    def clear(self):
        self.stop(); self.tell(c="clear"); self.note(t("note.cleared"), 3)

    # --- new versions ---
    def watch_updates(self):
        """Look half a minute after the start, then every hour; updates.due() keeps the requests to one a day."""
        QTimer.singleShot(30000, self.look_for_update); self.update_timer.start(3600 * 1000)

    def look_for_update(self):
        if self.closing or not prefs.load()["updates"]: return
        if not updates.due(): self.on_looked(); return
        def work():
            try: updates.fetch()
            except (OSError, ValueError): return             # no connection or a strange answer: the next hour tries again
            self.looked.emit()
        threading.Thread(target=work, daemon=True).start()

    def on_looked(self):
        if self.closing: return
        found = updates.newer(updates.load().get("latest")) if prefs.load()["updates"] else ""
        if found != self.update: self.update = found; self.renewed.emit()
        self.tell_update()

    def tell_update(self):
        """Say it once per version, and never over something else on the bar."""
        if self.closing or not self.update or updates.load().get("told") == self.update: return
        if self.busy or self.question or self.text or self.live or self.hold or self.decoding or self.capturing:
            self.tell_timer.start(60000); return
        updates.save(told=self.update)
        self.note(t("note.new_version", version=self.update), 15); self.emit({"t": "peek"})

    def set_updates(self, on):
        prefs.save({"updates": bool(on)})
        if on: self.look_for_update()
        else: self.on_looked()

    # --- ses ---
    def toggle_live(self):
        if self.live:
            self.live.stop.set(); self.live = None; live.level = 0.0
        else:
            if not self.voice_ready(): return
            self.live = live.Live(self.heard.emit); self.live.start()
        self.changed.emit()

    def on_live(self, ev):
        session, kind, _, text = ev
        if session is not self.live: return
        if kind == "error": self.toggle_live(); self.note(t("note.mic_failed", error=text[:200]), 12)
        elif kind == "end": self.ask(text)

    def voice_ready(self):
        if self.model == "ok": return True
        if self.model == "none": self.fetch_model()
        else: self.note(t("note.model_wait"))
        return False

    def fetch_model(self):
        """Ses modelini arka planda indir; ilerlemeyi çubukta göster."""
        self.model = "loading"; self.note(t("note.model_preparing"), 0)
        def work():
            try: models.fetch(lambda n: self.fetched.emit(n), self.cancel); self.fetched.emit("ok")
            except OSError as e: self.fetched.emit(e)
        threading.Thread(target=work, daemon=True).start()

    def on_fetched(self, ev):
        if self.closing: return
        if ev == "ok": self.model = "ok"; self.note(t("note.model_ready", hint=self.snapshot()["placeholder"]), 8)
        elif isinstance(ev, int): self.note(t("note.model_progress", percent=ev), 0)
        else: self.model = "none"; self.note(t("note.model_failed", error=str(ev)[:120]), 0)

    def on_ptt(self, down):
        if self.capturing: return
        if down: self.hush()
        if down and not self.hold and not self.live and not self.decoding:
            self.emit({"t": "peek"})                     # çubuk odağı almadan görünsün
            if not self.voice_ready(): return
            self.hold = live.Hold(self.said.emit); self.hold.start(); self.changed.emit()
        elif not down and self.hold:
            self.hold.finish(); self.hold = None; self.decoding = True; self.changed.emit()

    def on_hold(self, ev):
        job, kind, text = ev
        if job.dropped: return
        self.hold = None; self.decoding = False; live.level = 0.0
        if kind == "error": self.note(t("note.mic_failed", error=text[:200]), 12)
        self.changed.emit()
        if kind == "text": self.ask(text)

    def listen_keys(self):
        """Kısayolları dinle. macOS izni ya da Wayland portalı hazır değilse söyle ve ara ara yeniden dene."""
        if self.closing: return
        try: self.keys.start(self.vk); self.keys_on = True; self.changed.emit(); return
        except OSError as e:
            if not self.keys_told:
                self.keys_told = True
                if sys.platform == "darwin":             # izin pencerelerini bir kez aç
                    import hands; hands.request_permissions()
                self.note(t("note.keys_off", error=e), 20)
        QTimer.singleShot(5000, self.listen_keys)

    def capture_ptt(self, done):
        """Bas-konuş tuşunu seç: basılan bir sonraki tuş ya da fare tuşu (sol, sağ tık ve Esc hariç)."""
        if self.capturing: return
        if not self.keys or not self.keys.can_capture:
            self.note(t("note.keys_system"), 10); done(); return
        self.capture_done = done
        self.set(capturing=True); self.keys.capture(self.captured.emit, 10)

    def on_captured(self, vk):
        if vk:
            self.vk = prefs.save({"ptt_vk": vk})["ptt_vk"]; self.keys.set_ptt(self.vk)
        self.set(capturing=False); self.capture_done()

    def shutdown(self):
        self.closing = True; self.cancel.set(); self.stop(); self.stop_timer.stop()
        if self.keys: self.keys.stop()
        p, self.engine = self.engine, None
        if p and p.state() != QProcess.NotRunning:
            p.write(b'{"c":"quit"}\n'); p.closeWriteChannel()
            if not p.waitForFinished(3500): p.kill()


def spawn_core():
    flags = {} if sys.platform == "win32" else {"start_new_session": True}
    subprocess.Popen(runtime.command("--core"), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **flags)


def check():
    """Paketin her parçası bu bilgisayarda yükleniyor mu? Ekrana, fareye ve ağa dokunmaz."""
    import eyes, hands, tabs                             # noqa: F401
    import certifi, sounddevice
    assert Path(certifi.where()).is_file()
    assert i18n.available(), "language files missing"
    print("forkdive", runtime.VERSION, sys.platform, "speech:", models.kind(), "audio:", sounddevice.get_portaudio_version()[1])
    if runtime.FROZEN and not runtime.speech_bin().is_file(): print("speech worker missing"); return 1
    if sys.platform != "win32":
        import qtui                                      # noqa: F401
    if sys.platform.startswith("linux"):                 # Wayland screen capture
        Gst = runtime.gstreamer()
        lost = [n for n in ("pipewiresrc", "videoconvert", "appsink") if not Gst.ElementFactory.find(n)]
        if lost: print("GStreamer elements missing:", *lost); return 1
    return 0


def core_main():
    prefs.FILE.parent.mkdir(parents=True, exist_ok=True)
    import core_bridge
    lock = QLockFile(str(prefs.FILE.parent / f"{core_bridge.NAME}.lock")); lock.setStaleLockTime(0)
    if not lock.tryLock(0): return 0                     # çekirdek zaten çalışıyor
    app = QApplication([]); app.setApplicationName("Forkdive"); app.setDesktopFileName("dev.zers.forkdive")
    app.setQuitOnLastWindowClosed(False)
    i18n.use(prefs.load()["language"])
    icon = R / "assets" / ("Forkdive.ico" if sys.platform == "win32" else "forkdive.png")
    app.setWindowIcon(QIcon(str(icon)))
    core = Core()
    bridge = core_bridge.Bridge(app, core)
    tray = QSystemTrayIcon(app.windowIcon())
    menu = QMenu()
    actions = [(menu.addAction("", lambda: bridge.emit({"t": "show"})), "bar.show"), (menu.addAction("", core.clear), "bar.new")]
    menu.addSeparator()
    fresh = menu.addAction("", lambda: QDesktopServices.openUrl(QUrl(updates.PAGE)))
    checks = menu.addAction(""); checks.setCheckable(True); checks.setChecked(prefs.load()["updates"]); checks.toggled.connect(core.set_updates)
    actions.append((checks, "bar.updates"))
    menu.addSeparator(); actions.append((menu.addAction("", lambda: bridge.quit()), "bar.quit"))
    def words():
        for action, key in actions: action.setText(t(key))
        fresh.setVisible(bool(core.update)); fresh.setText(t("bar.new_version", version=core.update))
        name = core.keys.name if core.keys else ""
        tray.setToolTip("Forkdive" + (" · " + i18n.shortcut(name) if name else ""))
    words(); core.translated.connect(words); core.renewed.connect(words)
    aloud = QAction(menu); aloud.setCheckable(True); aloud.setChecked(prefs.load()["spoken"]); aloud.toggled.connect(core.set_spoken)
    menu.insertAction(actions[1][0], aloud); actions.append((aloud, "bar.spoken"))
    def chosen():                                        # a chosen voice is meant to be heard
        if aloud.isChecked(): core.set_spoken(True)
        else: aloud.setChecked(True)
    pick = QAction(menu); pick.triggered.connect(lambda: core.choose_voice(chosen))
    menu.insertAction(actions[1][0], pick); actions.append((pick, "bar.voice")); words()
    tray.setContextMenu(menu)
    tray.activated.connect(lambda r: bridge.emit({"t": "toggle"}) if r == QSystemTrayIcon.Trigger else None)
    tray.show()
    bridge.toggled.connect(lambda: bridge.emit({"t": "toggle"}))
    core.keys = keys.Global(bridge.toggled.emit, core.ptt.emit); core.listen_keys()
    words()
    if sys.platform == "win32" and core.keys.name != "Ctrl+Alt+Space":
        core.note(t("note.shortcut_taken" if core.keys.name else "note.shortcut_none", taken=i18n.shortcut("Ctrl+Alt+Space"), name=i18n.shortcut(core.keys.name)))
    apps_index.load(); core.start_engine()
    if core.model == "none": core.fetch_model()
    if runtime.FROZEN: core.watch_updates()              # a copy run from source is updated with git
    app.aboutToQuit.connect(core.shutdown)
    return app.exec()


def main():
    runtime.prepare()
    if "--version" in sys.argv: print(runtime.VERSION); return 0
    if "--check" in sys.argv: return check()
    if "--core" in sys.argv: return core_main()
    if sys.platform != "win32":
        import qtui
        return qtui.main(spawn_core)
    exe = (Path(sys.executable).parent.parent if runtime.FROZEN else R) / "ui" / "forkdive-ui.exe"
    if not exe.is_file(): return 1
    subprocess.Popen([str(exe)], cwd=exe.parent); return 0


if __name__ == "__main__":
    sys.exit(main())
