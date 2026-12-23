"""Gerçek masaüstü testi: bir pencere aç, motor sahte modelin komutlarıyla tıklasın, yazsın, sekme tuşlasın; pencere ne aldığını söylesin.

Fareyi ve klavyeyi gerçekten kullanır. Yalnızca FORKDIVE_REAL=1 iken, boş bir makinede (CI) çalışır.
"""
import asyncio, json, os, subprocess, sys, tempfile, time, unittest
from pathlib import Path

HERE = Path(__file__).resolve()
TEXT = "Merhaba dünya! ğüşıöç ĞÜŞİÖÇ @ 100%"


def target(out):
    from PySide6.QtCore import QPoint, QTimer
    from PySide6.QtWidgets import QApplication, QLineEdit, QPushButton, QVBoxLayout, QWidget
    app = QApplication([])
    w = QWidget(); w.setWindowTitle("Hedef penceresi"); box = QVBoxLayout(w)
    one, two, button, seen = QLineEdit(), QLineEdit(), QPushButton("Bas"), []
    for x in (one, two, button): box.addWidget(x)
    button.clicked.connect(lambda: seen.append("click"))
    w.resize(500, 220); w.move(200, 200); w.show(); w.raise_(); w.activateWindow()
    def at(x): p = x.mapToGlobal(QPoint(x.width() // 2, x.height() // 2)); k = x.devicePixelRatioF() if sys.platform == "win32" else 1; return [p.x() * k, p.y() * k]
    def tell():
        tmp = Path(out + ".tmp")
        tmp.write_text(json.dumps({"one": at(one), "two": at(two), "button": at(button), "a": one.text(), "b": two.text(), "sel": two.selectedText(), "seen": seen}), "utf8")
        os.replace(tmp, out)
    t = QTimer(); t.timeout.connect(tell); t.start(100); QTimer.singleShot(60000, app.quit); app.exec()


@unittest.skipUnless(os.getenv("FORKDIVE_REAL") == "1", "gerçek fare ve klavyeyi kullanır")
class RealTest(unittest.TestCase):
    def setUp(self):
        self.out = os.path.join(tempfile.mkdtemp(), "state.json")
        self.window = subprocess.Popen([sys.executable, str(HERE), self.out])
        self.addCleanup(self.window.kill)
        self.wait(lambda s: True, 30); time.sleep(1.5)

    def state(self):
        try: return json.loads(Path(self.out).read_text("utf8"))
        except (OSError, ValueError): return None

    def wait(self, ok, seconds=8):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            s = self.state()
            if s and ok(s): return s
            time.sleep(0.1)
        self.fail(f"pencere beklenen duruma gelmedi: {self.state()}")

    @unittest.skipUnless(sys.platform == "win32", "Windows")
    def test_reads_the_name_of_a_button(self):
        import hands
        s = self.state()
        self.assertEqual(hands.label(*s["button"]), (50000, "Bas")); self.assertEqual(hands.label(*s["one"])[0], 50004)

    def test_engine_uses_the_desktop(self):
        import eyes, hands
        missing = [p for p in hands.permissions() if not p["ok"]]
        if missing: self.skipTest(f"izin yok: {missing}")
        case, out = self, []
        class Brain:
            name, turn = "sahte", 0
            async def warm(self): pass
            async def close(self): pass
            async def stream(self, prompt, frame):
                self.turn += 1
                rect = hands.displays()[0]
                at = lambda name: "{} {}".format(*hands.Shot(b"", frame.width, frame.height, rect).to_picture(*case.state()[name]))
                if self.turn == 1: yield f"click {at('one')}\ntype {TEXT}\n"
                elif self.turn == 2: yield f"key tab\ntype ikinci\ndouble {at('two')}\ntype üçüncü\nclick {at('button')}\n"
                else: yield "done bitti"
        async def go():
            eyes.emit = lambda k, t="": out.append((k, t))
            engine = eyes.Engine(Brain(), "sahte")
            job = asyncio.ensure_future(engine.serve())
            engine.message({"c": "goal", "text": "dene"})
            end = time.monotonic() + 45
            while time.monotonic() < end and not any(k in ("done", "error", "need") for k, _ in out): await asyncio.sleep(0.1)
            job.cancel()
        asyncio.run(go())
        print(out)
        self.assertIn(("done", "bitti"), out)
        self.assertFalse([x for x in out if x[0] == "paused"], "kendi hareketini kullanıcı sandı")
        s = self.wait(lambda s: s["seen"])
        self.assertEqual((s["a"], s["b"], s["seen"]), (TEXT, "üçüncü", ["click"]))
        if sys.platform != "linux" or hands.windows():
            self.assertTrue(any("Hedef" in hands.title(h) for h in hands.windows()))


if __name__ == "__main__":
    target(sys.argv[1])
else:
    os.environ.setdefault("APPDATA", tempfile.mkdtemp())
    sys.path.insert(0, str(HERE.parent.parent / "desktop"))
