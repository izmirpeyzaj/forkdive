"""Konuşmayı yazıya çeviren yerel süreç (speech.cpp). Ağ dinlemez, ses dosyası yazmaz, sözler arasında bağlam taşımaz."""
import atexit, struct, subprocess, sys, threading
import models, runtime
from i18n import t

HIDDEN = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}


class SpeechError(RuntimeError):
    pass


class Decoder:
    def __init__(self):
        self.lock = threading.Lock()
        self.proc = self.idle = None
        self.cpu = False                      # ekran kartında çöktüyse işlemciyle devam

    def close(self):
        with self.lock:
            if self.idle: self.idle.cancel()
            self._drop()

    def _drop(self):
        p, self.proc = self.proc, None
        if not p: return
        if p.poll() is None: p.kill()
        p.wait(timeout=5)
        for pipe in (p.stdin, p.stdout):
            try: pipe.close()
            except OSError: pass

    def _ensure(self):
        if self.proc is not None and self.proc.poll() is None: return
        self._drop()
        exe, model = runtime.speech_bin(), models.ready()
        if not model: raise SpeechError(t("speech.no_model"))
        if models.kind() == "cpu": self.cpu = True    # ekran kartı yok ya da yoklamada takıldı: sürücüsüne hiç dokunma
        try:
            self.proc = subprocess.Popen([str(exe), str(model), *(["--cpu"] if self.cpu else [])], cwd=exe.parent,
                                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, **HIDDEN)
        except OSError as e:
            raise SpeechError(t("speech.no_worker", error=e))

    def start(self):
        """Kullanıcı konuşurken modeli şimdiden yükle; sorun varsa transcribe söyler."""
        with self.lock:
            try: self._ensure()
            except SpeechError: pass

    def release_later(self):
        with self.lock:
            if self.idle: self.idle.cancel()
            self.idle = threading.Timer(120, self.close); self.idle.daemon = True; self.idle.start()

    def transcribe(self, pcm):
        with self.lock:
            if self.idle: self.idle.cancel()
            for last in (False, True):
                self._ensure()
                p = self.proc
                watchdog = threading.Timer(90 if self.cpu else 30, p.kill); watchdog.daemon = True; watchdog.start()
                try:
                    p.stdin.write(struct.pack("<I", len(pcm)) + pcm); p.stdin.flush()
                    n, = struct.unpack("<I", p.stdout.read(4))
                    if n > 65536: raise ValueError("length")
                    text = p.stdout.read(n)
                    if len(text) != n: raise ValueError("short")
                    return text.decode("utf8", "replace")
                except (OSError, ValueError, struct.error):
                    self._drop()
                    if last: raise SpeechError(t("speech.stopped"))
                    self.cpu = True
                finally:
                    watchdog.cancel()


decoder = Decoder()
atexit.register(decoder.close)
