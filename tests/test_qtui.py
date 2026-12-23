"""Offscreen unittest suite for ``desktop/qtui``, ``desktop/bubble.py``, and ``desktop/halo.py``.

Always sets ``QT_QPA_PLATFORM=offscreen`` and uses a random ``FORKDIVE_PIPE``
name so it never touches a running Forkdive instance or opens visible windows.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import time
import unittest
from unittest import mock
import uuid

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["FORKDIVE_LANG"] = "tr"

ROOT = Path(__file__).resolve().parent.parent
DESKTOP = ROOT / "desktop"
if str(DESKTOP) not in sys.path:
    sys.path.insert(0, str(DESKTOP))

try:
    import PySide6  # noqa: F401
except ImportError:
    local_app_data = os.environ.get("LOCALAPPDATA", "")
    qt_fallback = Path(local_app_data) / "FreefallTerra" / "qt" if local_app_data else None
    if qt_fallback and qt_fallback.is_dir():
        sys.path.insert(0, str(qt_fallback))
    import PySide6  # noqa: F401

from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QKeyEvent, QMouseEvent
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication

import bubble
import halo
import i18n
import qtui
from qtui import platform, protocol, theme
from qtui.app import UiApp
from qtui.bar import BarWindow
from qtui.mark import MarkWidget
from qtui.pipe import CorePipe, SingleInstance
from qtui.settings import SettingsWindow


def _app() -> QApplication:
    inst = QApplication.instance()
    if inst is None:
        inst = QApplication(["test_qtui"])
    return inst


def _spin(timeout_ms: int = 1000, predicate=None) -> bool:
    app = _app()
    deadline = time.monotonic() + timeout_ms / 1000.0
    while time.monotonic() < deadline:
        app.processEvents()
        if predicate is not None and predicate():
            return True
        time.sleep(0.005)
    app.processEvents()
    return bool(predicate()) if predicate is not None else True


def _random_pipe() -> str:
    return f"ForkdiveTest_{os.getpid()}_{uuid.uuid4().hex[:10]}"


class FakeCore:
    """Minimal in-process QLocalServer speaking the Forkdive JSON-line protocol."""

    def __init__(self, name: str) -> None:
        assert name != "ForkdiveCore", "Tests must never use the real ForkdiveCore pipe"
        self.name = name
        self.server = QLocalServer()
        self.sock: QLocalSocket | None = None
        self.buf = bytearray()
        self.received: list[dict] = []
        self.server.newConnection.connect(self._accept)

    def start(self) -> None:
        QLocalServer.removeServer(self.name)
        ok = self.server.listen(self.name)
        if not ok:
            raise RuntimeError(f"FakeCore failed to listen on {self.name}: {self.server.errorString()}")

    def _accept(self) -> None:
        while self.server.hasPendingConnections():
            sock = self.server.nextPendingConnection()
            if sock is None:
                continue
            if self.sock is not None:
                self.sock.disconnectFromServer()
            self.sock = sock
            self.buf.clear()
            sock.readyRead.connect(lambda s=sock: self._read(s))
            sock.disconnected.connect(lambda s=sock: self._dropped(s))

    def _read(self, sock: QLocalSocket) -> None:
        chunk = bytes(sock.readAll().data())
        if not chunk:
            return
        self.buf.extend(chunk)
        while b"\n" in self.buf:
            idx = self.buf.index(b"\n")
            line = bytes(self.buf[:idx]).decode("utf-8", errors="replace").rstrip("\r")
            del self.buf[: idx + 1]
            if line:
                self.received.append(json.loads(line))

    def _dropped(self, sock: QLocalSocket) -> None:
        if sock is self.sock:
            self.sock = None
        sock.deleteLater()

    def send_json(self, payload: dict) -> None:
        self.send_raw((json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8"))

    def send_raw(self, data: bytes) -> None:
        assert self.sock is not None, "No client connected to FakeCore"
        self.sock.write(data)
        self.sock.flush()

    def drop_client(self) -> None:
        if self.sock is not None:
            sock = self.sock
            sock.disconnectFromServer()
            _spin(300, lambda: self.sock is None)

    def close(self) -> None:
        if self.sock is not None:
            sock, self.sock = self.sock, None
            sock.abort()
            sock.deleteLater()
        self.server.close()
        QLocalServer.removeServer(self.name)


class LanguageTest(unittest.TestCase):
    """Changing the language in Settings reaches the core, its menu texts and the open windows at once."""

    def setUp(self) -> None:
        _app()
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("FORKDIVE_LANG", None)
        self.addCleanup(setattr, i18n, "_code", i18n._code)
        i18n.use("tr")

    def test_open_windows_change_language(self) -> None:
        ui = UiApp(pipe_name=_random_pipe())
        self.addCleanup(ui.cleanup)
        ui.open_settings()
        self.assertEqual(ui.settings.close_button.text(), "Kapat")
        languages = [{"id": "auto", "label": "Same as the system"}, {"id": "en", "label": "English"}, {"id": "tr", "label": "Türkçe"}]
        line = {"t": "settings", "value": {"language": "en", "lang": "en", "capturing": True, "ptt_label": "Press…"}, "languages": languages}
        ui.handle(protocol.parse_event(json.dumps(line)))
        self.assertEqual(ui.settings.close_button.text(), "Close")
        self.assertEqual(ui.settings.windowTitle(), "Forkdive Settings")
        self.assertEqual(ui.settings.languages.currentData(), "en")
        self.assertFalse(ui.settings.ptt_change.isEnabled())
        self.assertEqual(ui.bar.action_quit.text(), "Quit Forkdive")
        self.assertEqual(ui.bar.mic_button.toolTip(), "Keep listening")
        self.assertEqual(ui.bar.hint.property("fullText"), "Forkdive is starting…")

    def test_choosing_a_language_sends_it(self) -> None:
        sent: list[str] = []
        win = SettingsWindow(lambda line: sent.append(line) or True)
        self.addCleanup(win.close)
        win.apply(protocol.SettingsState(protocol.SettingsValue(language="tr"), None, (protocol.ChoiceOption("en", "English"), protocol.ChoiceOption("tr", "Türkçe"))))
        self.assertEqual((sent, win.languages.currentData()), ([], "tr"))
        win.languages.setCurrentIndex(0)
        self.assertEqual([json.loads(s) for s in sent], [{"c": "settings", "value": {"language": "en"}}])

    def test_core_saves_and_uses_the_choice(self) -> None:
        import tempfile

        sys.modules.setdefault("sounddevice", mock.Mock())  # no microphone needed here
        import core_bridge
        import forkdive
        import prefs

        sent: list[dict] = []
        with (
            mock.patch.object(prefs, "FILE", Path(tempfile.mkdtemp()) / "settings.json"),
            mock.patch.object(forkdive.models, "ready", lambda: Path("model")),
            mock.patch.object(forkdive.Core, "start_engine", lambda self: None),
            mock.patch.object(core_bridge, "NAME", _random_pipe()),
        ):
            core = forkdive.Core()
            bridge = core_bridge.Bridge(_app(), core)
            self.addCleanup(bridge.server.close)
            self.addCleanup(bridge.timer.stop)
            bridge.emit = sent.append
            bridge.options = {"brains": []}
            told = mock.Mock()
            core.translated.connect(told)
            core.keys_on = True
            self.assertEqual(core.snapshot()["placeholder"], "Yaz ya da F8 basılı tut, söyle")
            bridge.command({"c": "settings", "value": {"language": "en"}})
            self.assertEqual(core.snapshot()["placeholder"], "Type, or hold F8 and speak")
            self.assertEqual(prefs.load()["language"], "en")
            self.assertEqual((sent[-1]["value"]["lang"], sent[-1]["options"]["efforts"][0]["label"]), ("en", "Fast"))
            told.assert_called_once()
            bridge.command({"c": "settings", "value": {"effort": "high"}})
            told.assert_called_once()
            core.bubble.hide()


class CoreEngineTest(unittest.TestCase):
    """The real core with a small stand-in for the engine process, which records what it is told."""

    ENGINE = """
import json, os, sys, threading
log = open(sys.argv[1], "a", encoding="utf8")
print("ready x", flush=True)
for line in sys.stdin:
    log.write(line); log.flush()
    m = json.loads(line)
    if m.get("text") == "crash" or m["c"] == "resume" and os.path.exists(sys.argv[1] + ".again"): os._exit(3)
    if m["c"] == "stop": print("stopped", flush=True)
    if m["c"] == "quit": break
"""

    def setUp(self) -> None:
        import tempfile

        sys.modules.setdefault("sounddevice", mock.Mock())
        import forkdive
        import prefs

        _app()
        folder = Path(tempfile.mkdtemp())
        self.log = folder / "told.txt"
        script = folder / "engine.py"
        script.write_text(self.ENGINE, "utf8")
        for p in (
            mock.patch.object(prefs, "FILE", folder / "settings.json"),
            mock.patch.object(forkdive.models, "ready", lambda: Path("model")),
            mock.patch.object(forkdive.runtime, "command", lambda mode: [sys.executable, str(script), str(self.log)]),
        ):
            p.start()
            self.addCleanup(p.stop)
        self.core = forkdive.Core()
        self.addCleanup(self.core.shutdown)
        self.core.start_engine()
        self.assertTrue(_spin(15000, lambda: self.core.engine_ready))

    def told(self) -> list[str]:
        return [json.loads(x).get("text") or json.loads(x)["c"] for x in self.log.read_text("utf8").splitlines()] if self.log.exists() else []

    def test_crash_in_the_middle_resumes_the_work(self) -> None:
        self.core.ask("crash")
        self.assertTrue(_spin(15000, lambda: self.told() == ["crash", "resume"]), self.told())
        self.assertTrue(self.core.busy)

    def test_words_said_while_the_engine_is_down_come_after_the_resume(self) -> None:
        self.core.ask("crash")
        self.assertTrue(_spin(15000, lambda: self.core.engine is None))
        self.core.ask("make it short")
        self.assertTrue(_spin(15000, lambda: len(self.told()) == 3), self.told())
        self.assertEqual(self.told(), ["crash", "resume", "make it short"])

    def test_work_that_keeps_crashing_the_engine_is_given_up(self) -> None:
        Path(str(self.log) + ".again").touch()
        self.core.ask("crash")
        self.assertTrue(_spin(25000, lambda: not self.core.busy))
        self.assertEqual(self.told(), ["crash"] + ["resume"] * 3)
        self.assertTrue(self.core.text)

    def test_silent_engine_is_restarted(self) -> None:
        self.core.ask("long work")
        self.assertTrue(_spin(5000, lambda: self.told() == ["long work"]))
        for _ in range(8):
            self.core.check_engine()
        self.assertTrue(_spin(15000, lambda: self.told() == ["long work", "resume"]), self.told())

    def test_stop_while_the_engine_is_down_does_not_resume(self) -> None:
        self.core.ask("crash")
        self.assertTrue(_spin(15000, lambda: self.core.engine is None))
        self.core.stop()
        self.assertTrue(_spin(15000, lambda: self.core.engine_ready and self.core.engine is not None))
        _spin(700, lambda: False)
        self.assertNotIn("resume", self.told())
        self.assertFalse(self.core.busy)


class UpdateTest(unittest.TestCase):
    """A newer version is told once, at a quiet moment, and only when the user wants the checks. GitHub is a stand-in here."""

    def setUp(self) -> None:
        import io
        import tempfile

        sys.modules.setdefault("sounddevice", mock.Mock())
        import forkdive
        import prefs
        import updates

        _app()
        self.updates, self.prefs, folder = updates, prefs, Path(tempfile.mkdtemp())
        self.answer = {"tag_name": "v1.10.0", "html_url": "https://example.com/not-this"}
        self.requests: list = []

        def urlopen(req, **_):
            self.requests.append(req)
            if isinstance(self.answer, Exception):
                raise self.answer
            return io.BytesIO(json.dumps(self.answer).encode())

        for p in (
            mock.patch.object(prefs, "FILE", folder / "settings.json"),
            mock.patch.object(updates, "FILE", folder / "updates.json"),
            mock.patch.object(updates.runtime, "VERSION", "1.9.0"),
            mock.patch.object(updates.models, "_context", lambda: None),
            mock.patch.object(updates.urllib.request, "urlopen", urlopen),
            mock.patch.object(forkdive.models, "ready", lambda: Path("model")),
        ):
            p.start()
            self.addCleanup(p.stop)
        self.new_core = forkdive.Core
        self.core = self.start()

    def start(self):
        core = self.new_core()
        self.addCleanup(core.shutdown)
        return core

    def test_versions_are_compared_as_numbers(self) -> None:
        for text, want in (("v1.10.0", "1.10.0"), ("2.0.0", "2.0.0"), ("v1.9.0", ""), ("v1.8.9", ""), ("v2.0.0-beta", ""), ("latest", ""), (None, ""), (7, "")):
            self.assertEqual(self.updates.newer(text), want, text)

    def test_a_newer_version_is_told_once_and_stays_in_the_menu(self) -> None:
        renewed = mock.Mock()
        self.core.renewed.connect(renewed)
        self.core.look_for_update()
        self.assertTrue(_spin(5000, lambda: self.core.update))
        self.assertEqual((self.core.update, "1.10.0" in self.core.text), ("1.10.0", True))
        renewed.assert_called_once()
        again = self.start()
        again.look_for_update()
        self.assertEqual((again.update, again.text, len(self.requests)), ("1.10.0", "", 1))  # one request a day

    def test_it_waits_while_forkdive_is_busy(self) -> None:
        self.core.busy = True
        self.core.look_for_update()
        self.assertTrue(_spin(5000, lambda: self.core.update))
        self.assertEqual(self.core.text, "")
        self.core.busy = False
        self.core.tell_update()
        self.assertIn("1.10.0", self.core.text)

    def test_turned_off_means_no_request(self) -> None:
        self.core.set_updates(False)
        self.core.look_for_update()
        _spin(200, lambda: False)
        self.assertEqual((self.requests, self.core.update), ([], ""))
        self.core.set_updates(True)
        self.assertTrue(_spin(5000, lambda: self.core.update))
        self.core.set_updates(False)
        self.assertEqual(self.core.update, "")
        self.assertIs(self.prefs.load()["updates"], False)

    def test_no_connection_or_a_strange_answer_is_silent_and_tried_again(self) -> None:
        for bad in (OSError("offline"), self.updates.http.client.IncompleteRead(b""), {"message": "limit"}, [], {"tag_name": "nightly"}):
            self.answer = bad
            with self.assertRaises((OSError, ValueError)):
                self.updates.fetch()
            self.assertTrue(self.updates.due())
        self.answer = {"tag_name": "v1.9.0"}
        self.updates.fetch()
        self.assertFalse(self.updates.due())
        self.updates.save(checked=9e12)  # the clock was set back
        self.assertTrue(self.updates.due())

    def test_the_request_says_nothing_about_the_user(self) -> None:
        self.updates.fetch()
        req = self.requests[0]
        self.assertEqual((req.full_url, req.data, dict(req.header_items())), (self.updates.LATEST, None, {"User-agent": "Forkdive", "Accept": "application/vnd.github+json"}))


def setUpModule() -> None:
    """No test speaks unless it asks to, and none finds the keys of the person who runs them."""
    import prefs

    environ = {k: v for k, v in os.environ.items() if not k.endswith("_API_KEY")}
    for p in (mock.patch.dict(prefs.DEFAULTS, spoken=False), mock.patch.dict(os.environ, environ, clear=True)):
        p.start()
        unittest.addModuleCleanup(p.stop)


class _SpokenTestCase(unittest.TestCase):
    """A small program stands in for the voice, so the tests make no sound."""

    SPEAKER = """
import sys, time
text = sys.stdin.buffer.read().decode("utf8")
open(sys.argv[1], "a", encoding="utf8").write(text + chr(10))
if "long" in text: time.sleep(30)
sys.exit(3 if "mute" in text else 0)
"""

    def setUp(self) -> None:
        import tempfile

        sys.modules.setdefault("sounddevice", mock.Mock())
        import forkdive
        import prefs
        import voice

        _app()
        self.voice, self.live, folder = voice, forkdive.live, Path(tempfile.mkdtemp())
        self.heard, script = folder / "heard.txt", folder / "speaker.py"
        script.write_text(self.SPEAKER, "utf8")
        self.languages: list[str] = []

        def command(lang):
            self.languages.append(lang)
            return [sys.executable, str(script), str(self.heard)], {}

        for p in (
            mock.patch.object(prefs, "FILE", folder / "settings.json"),
            mock.patch.object(voice, "command", command),
            mock.patch.object(forkdive.models, "ready", lambda: Path("model")),
            mock.patch.object(forkdive.Core, "start_engine", lambda self: None),
        ):
            p.start()
            self.addCleanup(p.stop)
        self.core = forkdive.Core()
        self.addCleanup(self.live.deaf.clear)
        self.addCleanup(self.core.shutdown)

    def lines(self) -> list[str]:
        return self.heard.read_text("utf8").splitlines() if self.heard.exists() else []

    def turn_on(self) -> None:
        import prefs

        prefs.save({"spoken": True})


class SpokenAnswersTest(_SpokenTestCase):
    """Answers read aloud with the voice of the computer."""

    def test_silent_unless_chosen(self) -> None:
        self.core.on_engine("done", "Paint is open")
        _spin(300, lambda: False)
        self.assertEqual((self.languages, self.live.deaf.is_set()), ([], False))

    def test_choosing_it_is_answered_aloud(self) -> None:
        self.core.set_spoken(True)
        self.assertTrue(_spin(10000, lambda: len(self.lines()) == 1))

    def test_the_microphone_is_deaf_until_the_voice_has_faded(self) -> None:
        self.turn_on()
        self.core.on_engine("done", "Paint is open")
        self.assertTrue(self.live.deaf.is_set())
        self.assertTrue(_spin(10000, lambda: not self.live.deaf.is_set()))
        self.assertEqual(self.lines(), ["Paint is open"])

    def test_a_new_answer_cuts_the_old_one_and_stays_protected(self) -> None:
        self.turn_on()
        self.core.on_engine("say", "a long story")
        self.assertTrue(_spin(10000, lambda: self.lines()))
        first = self.core.voice.proc
        self.core.on_engine("done", "another long story")
        self.assertTrue(_spin(10000, lambda: len(self.lines()) == 2))
        self.assertIsNotNone(first.wait(5))
        self.core.on_hushed(None)  # the word that the first one ended comes late
        _spin(600, lambda: False)
        self.assertTrue(self.live.deaf.is_set())

    def test_stop_a_new_request_and_the_talk_key_silence_it(self) -> None:
        self.turn_on()
        with mock.patch.object(self.core, "voice_ready", lambda: False):
            for n, cut in enumerate((self.core.stop, lambda: self.core.ask("next"), lambda: self.core.on_ptt(True)), 1):
                self.core.speak("a long story")
                self.assertTrue(_spin(10000, lambda: len(self.lines()) == n))
                proc = self.core.voice.proc
                cut()
                self.assertIsNotNone(proc.wait(5))
                self.assertTrue(_spin(5000, lambda: not self.live.deaf.is_set()))

    def test_a_missing_voice_is_mentioned_once(self) -> None:
        self.turn_on()
        with mock.patch.object(self.voice, "command", mock.Mock(side_effect=self.voice.NoVoice("tr"))):
            self.core.speak("hello")
            self.assertTrue(_spin(5000, lambda: self.core.text))
            self.core.note("")
            self.core.speak("hello again")
            _spin(500, lambda: False)
        self.assertEqual((self.core.text, self.live.deaf.is_set()), ("", False))

    def test_text_is_made_fit_for_the_ear(self) -> None:
        self.assertEqual(self.voice.spoken("**Bitti:** https://www.example.com/a/b?c=1 `açık`"), "Bitti: example.com açık")
        self.assertEqual(self.voice.spoken("Bir cümle. " * 100)[-10:], "Bir cümle.")
        self.assertLessEqual(len(self.voice.spoken("söz " * 400)), self.voice.LONGEST)
        self.assertEqual([self.voice.language(x, "en") for x in ("Paint açıldı", "Paint is open")], ["tr", "en"])

    def test_mac_voice_is_found_by_language(self) -> None:
        listing = "Alex                en_US    # Hello\nBad News            en_US    # Hello\nEddy (German)       de_DE    # Hallo\nYelda               tr_TR    # Merhaba"
        self.assertEqual([self.voice.mac_voice(x, listing) for x in ("en", "de", "tr")], ["Alex", "Eddy (German)", "Yelda"])
        with self.assertRaises(self.voice.NoVoice):
            self.voice.mac_voice("fr", listing)


class VoiceServicesTest(_SpokenTestCase):
    """ElevenLabs and Cartesia. Nothing goes out: a local server or a fake answer stands in for them."""

    def setUp(self) -> None:
        super().setUp()
        import prefs
        import voice_services

        self.prefs, self.services, self.played = prefs, voice_services, []
        p = mock.patch.object(voice_services, "FILE", prefs.FILE.parent / "voice-keys.json")
        p.start()
        self.addCleanup(p.stop)
        played = self.played

        class Speaker:
            def __enter__(self):
                return self

            def __exit__(self, *_):
                pass

            def write(self, data):
                played.append(bytes(data))
                time.sleep(0.01)

            def abort(self):
                played.append("cut")

        p = mock.patch.object(self.voice, "speaker", Speaker)
        p.start()
        self.addCleanup(p.stop)

    def choose(self, service="elevenlabs") -> None:
        self.services.keep(service, "sk_mine")
        self.prefs.save({"spoken": True, "voice_service": service, "voice_id": "abc"})

    def serve(self, code, body=b"", headers=()):
        """The address of a server that answers everything the same way, and the requests it got."""
        import http.server
        import threading

        got = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                got.append({k.lower(): v for k, v in self.headers.items()})
                self.send_response(code)
                for k, v in headers:
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_):
                pass

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return f"http://127.0.0.1:{server.server_port}/", got

    def test_the_chosen_service_reads_with_the_users_key(self) -> None:
        import io

        self.choose()
        sound = bytes(range(251)) * 41  # an odd number of bytes: samples must not be split
        with mock.patch.object(self.services, "speech", return_value=io.BytesIO(sound)) as speech:
            self.core.speak("Paint açıldı")
            self.assertTrue(self.live.deaf.is_set())
            self.assertTrue(_spin(5000, lambda: not self.live.deaf.is_set()))
        self.assertEqual(speech.call_args.args, ("elevenlabs", "sk_mine", "abc", "Paint açıldı", "tr"))
        self.assertEqual(b"".join(self.played), sound[:-1])
        self.assertTrue(all(len(x) % 2 == 0 for x in self.played))
        self.assertEqual((self.lines(), self.core.text), ([], ""))

    def test_stop_cuts_the_service(self) -> None:
        self.choose()
        endless = mock.MagicMock()
        endless.__enter__.return_value.read = lambda n: bytes(n)
        with mock.patch.object(self.services, "speech", return_value=endless):
            self.core.speak("hello")
            self.assertTrue(_spin(5000, lambda: len(self.played) > 3))
            self.core.stop()
            self.assertTrue(_spin(5000, lambda: self.played[-1] == "cut"))
            n = len(self.played)
            _spin(200, lambda: False)
        self.assertEqual((len(self.played), self.lines()), (n, []))

    def test_the_computer_reads_when_the_service_fails(self) -> None:
        self.choose()
        with mock.patch.object(self.services, "speech", side_effect=self.services.NoCredit("ElevenLabs")):
            self.core.speak("hello")
            self.assertTrue(_spin(10000, lambda: self.lines() and self.core.text))
        self.assertEqual(self.lines(), ["hello"])
        self.assertIn("ElevenLabs", self.core.text)

    def test_the_key_is_kept_out_of_the_settings(self) -> None:
        self.choose("cartesia")
        self.assertEqual(self.services.key("cartesia"), "sk_mine")
        self.assertNotIn("sk_mine", self.prefs.FILE.read_text("utf8") + json.dumps(self.prefs.load()))
        stored = self.services.FILE.read_text("utf8")
        self.assertNotIn("sk_mine", stored)
        if sys.platform == "win32":
            import base64

            self.assertNotIn(b"sk_mine", base64.b64decode(json.loads(stored)["cartesia"]))
        else:
            self.assertEqual(self.services.FILE.stat().st_mode & 0o777, 0o600)
        self.services.keep("cartesia", "")
        self.assertEqual((self.services.key("cartesia"), self.services.FILE.read_text("utf8")), ("", "{}"))
        self.services.FILE.write_text('{"cartesia": "broken"}', "utf8")
        if sys.platform == "win32":
            self.assertEqual(self.services.key("cartesia"), "")

    def test_a_key_in_the_environment_is_used_until_one_is_saved(self) -> None:
        with mock.patch.dict(os.environ, CARTESIA_API_KEY="sk_env"):
            self.assertEqual((self.services.key("cartesia"), self.services.key("elevenlabs")), ("sk_env", ""))
            self.services.keep("cartesia", "sk_mine")
            self.assertEqual(self.services.key("cartesia"), "sk_mine")

    def test_the_service_that_has_a_key_reads(self) -> None:
        s = self.prefs.load()
        chosen = s["voice_service"], s["voice_id"]
        with mock.patch.dict(os.environ, ELEVENLABS_API_KEY="sk_el"):
            self.assertEqual(self.services.pick(*chosen), ("elevenlabs", "sk_el", self.services.VOICES["elevenlabs"]))
            self.assertIsNone(self.services.pick("", ""))  # the computer was chosen
            with mock.patch.dict(os.environ, CARTESIA_API_KEY="sk_ca"):
                self.assertEqual(self.services.pick(*chosen), ("cartesia", "sk_ca", chosen[1]))

    def test_without_a_key_the_computer_reads_and_nothing_goes_out(self) -> None:
        self.turn_on()
        with mock.patch.object(self.services, "speech") as speech:
            self.core.speak("hello")
            self.assertTrue(_spin(10000, lambda: self.lines()))
        speech.assert_not_called()
        self.assertEqual((self.lines(), self.core.text), (["hello"], ""))

    def test_the_key_never_follows_a_redirect(self) -> None:
        other, stolen = self.serve(200)
        url, got = self.serve(302, headers=[("Location", other)])
        with self.assertRaises(OSError):
            self.services._open("elevenlabs", "sk_mine", url)
        self.assertEqual(([x["xi-api-key"] for x in got], stolen), (["sk_mine"], []))

    def test_answers_of_the_service_are_understood(self) -> None:
        s = self.services
        for code, body, kind in ((401, b"{}", s.BadKey), (401, b'{"detail":{"status":"quota_exceeded"}}', s.NoCredit), (429, b"", s.NoCredit), (500, b"", OSError)):
            url, _ = self.serve(code, body)
            with self.assertRaises(OSError) as e:
                s._open("cartesia", "sk_mine", url)
            self.assertIs(type(e.exception), kind)
            self.assertNotIn("sk_mine", str(e.exception))
        for bad in ("", "a b", "a\nX: y", "anahtarım"):
            with self.assertRaises(s.BadKey):
                s._open("cartesia", bad, "http://127.0.0.1:1/")

    def test_the_window_checks_the_key_and_saves_the_choice(self) -> None:
        import voice_window

        saved = mock.Mock()
        w = voice_window.VoiceWindow(saved)
        self.addCleanup(w.deleteLater)
        save = w.buttons.button(voice_window.QDialogButtonBox.Save)
        w.service.setCurrentIndex(w.service.findData("cartesia"))
        w.key.setText("sk_wrong")
        with mock.patch.object(self.services, "voices", side_effect=self.services.BadKey("Cartesia")):
            w.ask()
            self.assertTrue(_spin(5000, lambda: w.check.isEnabled()))
        self.assertIn("Cartesia", w.state.text())
        self.assertFalse(save.isEnabled())
        w.key.setText("sk_mine")
        with mock.patch.object(self.services, "voices", return_value=[("v1", "Ada"), ("v2", "Can")]):
            w.ask()
            self.assertTrue(_spin(5000, lambda: w.voice.count() == 2))
        w.voice.setCurrentIndex(1)
        self.assertTrue(save.isEnabled())
        w.save()
        got = self.prefs.load()
        self.assertEqual((got["voice_service"], got["voice_id"], self.services.key("cartesia")), ("cartesia", "v2", "sk_mine"))
        saved.assert_called_once()
        w.key.setText("")
        w.edited()
        w.save()  # an emptied box forgets the key and goes back to the computer
        self.assertEqual((self.prefs.load()["voice_service"], self.services.key("cartesia")), ("", ""))


class DeafMicrophoneTest(unittest.TestCase):
    def test_open_microphone_hears_silence_while_an_answer_is_read(self) -> None:
        sys.modules.setdefault("sounddevice", mock.Mock())
        import live

        got: list[bytes] = []
        session = live.Live(lambda ev: None)

        class Mic:
            def __enter__(self):
                return self

            def __exit__(self, *_):
                pass

            def read(self, n):
                if len(got) == 1:
                    live.deaf.set()
                if len(got) == 2:
                    live.deaf.clear()
                if len(got) == 3:
                    session.stop.set()
                return b"\x01\x20" * n, False

        self.addCleanup(live.deaf.clear)
        vad = mock.Mock(_active=False)
        vad.feed.side_effect = lambda data, **_: got.append(data) or []
        with mock.patch.object(live.sd, "RawInputStream", lambda **_: Mic()), mock.patch.object(live, "EnergyVAD", lambda **_: vad):
            session.listen()
        self.assertEqual([any(x) for x in got], [True, False, True, True])


class _PipeTestCase(unittest.TestCase):
    def setUp(self) -> None:
        _app()
        self._old_pipe = os.environ.get("FORKDIVE_PIPE")
        self._old_no_spawn = os.environ.get("FORKDIVE_NO_SPAWN")
        self.pipe_name = _random_pipe()
        os.environ["FORKDIVE_PIPE"] = self.pipe_name
        os.environ["FORKDIVE_NO_SPAWN"] = "1"
        self.addCleanup(self._restore_env)

    def _restore_env(self) -> None:
        if self._old_pipe is None:
            os.environ.pop("FORKDIVE_PIPE", None)
        else:
            os.environ["FORKDIVE_PIPE"] = self._old_pipe
        if self._old_no_spawn is None:
            os.environ.pop("FORKDIVE_NO_SPAWN", None)
        else:
            os.environ["FORKDIVE_NO_SPAWN"] = self._old_no_spawn


class TestProtocol(unittest.TestCase):
    def test_parses_full_ui_snapshot(self) -> None:
        ev = protocol.parse_event(
            '{"t":"ui","placeholder":"Dinliyorum…","text":"bir\\nikinci satır",'
            '"mode":"agent","live":true,"busy":true,"note":true,"question":true}'
        )
        self.assertIsInstance(ev, protocol.UiEvent)
        self.assertEqual(
            ev.state,
            protocol.UiState(
                placeholder="Dinliyorum…",
                text="bir\nikinci satır",
                mode="agent",
                live=True,
                busy=True,
                note=True,
                question=True,
            ),
        )

    def test_partial_ui_derives_busy(self) -> None:
        ev = protocol.parse_event('{"t":"ui","mode":"voice"}')
        self.assertIsInstance(ev, protocol.UiEvent)
        self.assertEqual(ev.state.placeholder, "")
        self.assertTrue(ev.state.busy)
        self.assertFalse(ev.state.note)

    def test_level_is_clamped(self) -> None:
        cases = [
            ('{"t":"level","v":0.42}', 0.42),
            ('{"t":"level","v":3}', 1.0),
            ('{"t":"level","v":-1}', 0.0),
            ('{"t":"level"}', 0.0),
            ('{"t":"level","v":true}', 0.0),
        ]
        for line, expected in cases:
            ev = protocol.parse_event(line)
            self.assertIsInstance(ev, protocol.LevelEvent)
            self.assertAlmostEqual(ev.value, expected, places=3)

    def test_visibility_events(self) -> None:
        mapping = {
            '{"t":"show"}': protocol.ShowEvent,
            '{"t":"hide"}': protocol.HideEvent,
            '{"t":"toggle"}': protocol.ToggleEvent,
            '{"t":"peek"}': protocol.PeekEvent,
            '{"t":"quit"}': protocol.QuitEvent,
        }
        for line, cls in mapping.items():
            self.assertIsInstance(protocol.parse_event(line), cls)

    def test_ignores_malformed_or_unknown(self) -> None:
        for line in ["", "   ", "not json", "[1,2]", '{"t":"unknown"}', '{"t":"settings"}']:
            self.assertIsNone(protocol.parse_event(line))

    def test_settings_with_and_without_options(self) -> None:
        line = json.dumps(
            {
                "t": "settings",
                "value": {
                    "brain": "claude",
                    "codex_model": "gpt-6.1-terra",
                    "claude_model": "claude-haiku-5-5",
                    "effort": "low",
                    "ptt_vk": 5,
                    "cursor": "fast",
                    "ptt_label": "Fare yan tuşu (geri)",
                },
                "options": {
                    "brains": [
                        {
                            "id": "codex",
                            "label": "ChatGPT · Codex CLI",
                            "available": False,
                            "models": [{"id": "gpt-6.1-terra", "label": "GPT-6.1 Terra"}],
                        }
                    ],
                    "efforts": [{"id": "low", "label": "Hızlı"}],
                    "cursors": [{"id": "fast", "label": "Anında"}],
                },
            },
            ensure_ascii=False,
        )
        ev = protocol.parse_event(line)
        self.assertIsInstance(ev, protocol.SettingsEvent)
        self.assertEqual(ev.state.value.brain, "claude")
        self.assertEqual(ev.state.value.ptt_label, "Fare yan tuşu (geri)")
        self.assertIsNotNone(ev.state.options)
        self.assertFalse(ev.state.options.brains[0].available)
        self.assertEqual(ev.state.options.brains[0].models[0].label, "GPT-6.1 Terra")

        minimal = protocol.parse_event('{"t":"settings","value":{"brain":"auto"}}')
        self.assertIsInstance(minimal, protocol.SettingsEvent)
        self.assertIsNone(minimal.state.options)

    def test_serializes_commands_and_turkish_roundtrip(self) -> None:
        self.assertEqual(protocol.cmd_send("Paint'i aç"), '{"c":"send","text":"Paint\'i aç"}\n')
        self.assertEqual(protocol.cmd_simple("abort"), '{"c":"abort"}\n')
        self.assertEqual(protocol.cmd_simple("ptt_capture"), '{"c":"ptt_capture"}\n')
        self.assertEqual(
            protocol.cmd_setting("effort", "high"),
            '{"c":"settings","value":{"effort":"high"}}\n',
        )
        text = 'Şu ğüıöç İĞÜŞÖÇ "tırnak" ve\nyeni satır'
        raw = protocol.cmd_send(text)
        self.assertNotIn("\\u", raw)
        self.assertTrue(raw.endswith("\n"))
        self.assertEqual(json.loads(raw)["text"], text)


class TestBarAndCoreMessages(_PipeTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.core = FakeCore(self.pipe_name)
        self.core.start()
        self.ui = UiApp(pipe_name=self.pipe_name, retry_ms=50, reconnect_ms=80)
        self.addCleanup(self._cleanup)

    def _cleanup(self) -> None:
        self.ui.cleanup()
        self.core.close()
        _spin(50)

    def _connect(self) -> None:
        self.ui.start()
        self.assertTrue(
            _spin(1000, lambda: self.ui.pipe.is_connected and self.core.sock is not None),
            "UI did not connect to FakeCore",
        )

    def test_disconnected_then_connected_and_states(self) -> None:
        # Before connecting: disconnected wording and assembling mark.
        self.ui.bar.show_bar()
        self.assertFalse(self.ui.bar.is_connected)
        self.assertEqual(self.ui.bar.hint.property("fullText"), "Forkdive açılıyor…")
        self.assertTrue(self.ui.bar.logo.assembling)

        self._connect()
        self.assertTrue(self.ui.bar.is_connected)

        # Idle
        self.core.send_json(
            {
                "t": "ui",
                "placeholder": "Yaz ya da F8 basılı tut, söyle",
                "text": "",
                "mode": "",
                "live": False,
                "busy": False,
                "note": False,
                "question": False,
            }
        )
        self.assertTrue(_spin(500, lambda: self.ui.bar.hint.property("fullText") == "Yaz ya da F8 basılı tut, söyle"))
        self.assertFalse(self.ui.bar.logo.assembling)
        self.assertFalse(self.ui.bar.stop_button.isVisible())
        self.assertTrue(self.ui.bar.send_button.isVisible())

        # Listening + level meter
        self.core.send_json(
            {
                "t": "ui",
                "placeholder": "Dinliyorum…",
                "text": "",
                "mode": "",
                "live": True,
                "busy": False,
                "note": True,
                "question": False,
            }
        )
        self.assertTrue(_spin(500, lambda: self.ui.bar.state.live))
        self.core.send_json({"t": "level", "v": 0.85})
        self.assertTrue(_spin(500, lambda: self.ui.bar.level >= 0.8))
        # Let waveform animation advance a few frames.
        _spin(120)
        self.assertTrue(any(v > 0.25 for v in self.ui.bar.mic_button._bars))

        # Busy (stop hint shown, mark assembling, stop disc visible)
        self.core.send_json(
            {
                "t": "ui",
                "placeholder": "Yaz ya da F8 basılı tut, söyle",
                "text": "Hesaplanıyor…",
                "mode": "agent",
                "live": False,
                "busy": True,
                "note": False,
                "question": False,
            }
        )
        self.assertTrue(_spin(500, lambda: self.ui.bar.state.busy))
        self.assertTrue(self.ui.bar.stop_hint.isVisible())
        self.assertFalse(self.ui.bar.hint.isVisible())
        self.assertTrue(self.ui.bar.stop_button.isVisible())
        self.assertFalse(self.ui.bar.send_button.isVisible())
        self.assertTrue(self.ui.bar.logo.assembling)
        self.assertEqual(self.ui.bar.bubble_text, "Hesaplanıyor…")

        # Note while busy: placeholder shown instead of "Esc durdurmak için", mark rests
        self.core.send_json(
            {
                "t": "ui",
                "placeholder": "Sen kullanırken bekliyorum",
                "text": "",
                "mode": "agent",
                "live": False,
                "busy": True,
                "note": True,
                "question": False,
            }
        )
        self.assertTrue(_spin(500, lambda: self.ui.bar.state.note))
        self.assertTrue(self.ui.bar.hint.isVisible())
        self.assertFalse(self.ui.bar.stop_hint.isVisible())
        self.assertEqual(self.ui.bar.hint.property("fullText"), "Sen kullanırken bekliyorum")
        self.assertFalse(self.ui.bar.logo.assembling)

        # Question state
        self.core.send_json(
            {
                "t": "ui",
                "placeholder": "Cevabını söyle ya da yaz",
                "text": "Emin misin?",
                "mode": "",
                "live": False,
                "busy": False,
                "note": False,
                "question": True,
            }
        )
        self.assertTrue(_spin(500, lambda: self.ui.bar.state.question))
        self.assertEqual(self.ui.bar.hint.property("fullText"), "Cevabını söyle ya da yaz")
        self.assertEqual(self.ui.bar.bubble_text, "Emin misin?")

    def test_controls_and_keyboard_send_commands(self) -> None:
        self._connect()
        bar = self.ui.bar

        # Enter submits text
        bar.input.setPlainText("Not Defteri'ni aç")
        self.assertTrue(bar.send_button.isEnabled())
        enter = QKeyEvent(QEvent.KeyPress, Qt.Key_Return, Qt.NoModifier, "\r")
        QApplication.sendEvent(bar.input, enter)
        self.assertTrue(_spin(500, lambda: {"c": "send", "text": "Not Defteri'ni aç"} in self.core.received))
        self.assertEqual(bar.input.toPlainText(), "")

        # Send button submits text
        bar.input.setPlainText("Chrome aç")
        bar.send_button.click()
        self.assertTrue(_spin(500, lambda: {"c": "send", "text": "Chrome aç"} in self.core.received))

        # Mic button sends voice
        bar.mic_button.click()
        self.assertTrue(_spin(500, lambda: {"c": "voice"} in self.core.received))

        # Clear button sends clear
        bar.clear_button.click()
        self.assertTrue(_spin(500, lambda: {"c": "clear"} in self.core.received))

        # Context menu actions
        bar.action_clear.trigger()
        self.assertTrue(_spin(500, lambda: self.core.received.count({"c": "clear"}) >= 2))
        bar.action_settings.trigger()
        self.assertIsNotNone(self.ui.settings)
        self.ui.settings.close()
        _spin(50)
        self.assertIsNone(self.ui.settings)

        # Settings button opens settings
        bar.settings_button.click()
        self.assertIsNotNone(self.ui.settings)
        self.ui.settings.close()
        _spin(50)

        # Stop button sends abort
        self.core.send_json({"t": "ui", "busy": True, "mode": "agent"})
        self.assertTrue(_spin(500, lambda: bar.state.busy))
        bar.stop_button.click()
        self.assertTrue(_spin(500, lambda: {"c": "abort"} in self.core.received))

        # Esc clears text first
        bar.input.setPlainText("taslak")
        bar.handle_escape()
        self.assertEqual(bar.input.toPlainText(), "")
        self.assertTrue(bar.is_shown)

        # Esc while busy aborts instead of hiding
        bar.handle_escape()
        self.assertTrue(_spin(500, lambda: self.core.received.count({"c": "abort"}) >= 2))
        self.assertTrue(bar.is_shown)

        # Esc while idle hides bar
        self.core.send_json({"t": "ui", "busy": False, "live": False, "mode": ""})
        self.assertTrue(_spin(500, lambda: not bar.state.busy))
        bar.handle_escape()
        self.assertFalse(bar.is_shown)

    def test_visibility_peek_quit_and_malformed_lines(self) -> None:
        self._connect()
        bar = self.ui.bar

        # Hide, toggle, show
        self.core.send_json({"t": "hide"})
        self.assertTrue(_spin(500, lambda: not bar.is_shown))
        self.core.send_json({"t": "toggle"})
        self.assertTrue(_spin(500, lambda: bar.is_shown))
        self.core.send_json({"t": "toggle"})
        self.assertTrue(_spin(500, lambda: not bar.is_shown))

        # Peek never takes focus and shows bar
        bar.input.clearFocus()
        self.core.send_json({"t": "peek"})
        self.assertTrue(_spin(500, lambda: bar.is_shown))
        self.assertTrue(bar.is_peeking)
        self.assertFalse(bar.input.hasFocus())
        self.assertTrue(bar.testAttribute(Qt.WA_ShowWithoutActivating))

        # Malformed lines (bad UTF-8, broken JSON, array, unknown) do not break stream
        self.core.send_raw(b"\xff\xfe\n{not json\n[1,2,3]\n{\"t\":\"nope\"}\n")
        self.core.send_json({"t": "ui", "placeholder": "Hayatta", "mode": ""})
        self.assertTrue(_spin(500, lambda: bar.hint.property("fullText") == "Hayatta"))

        # Drag moves the bar
        start = bar.pos()
        bar.drag_to(start + QPoint(40, -30))
        self.assertEqual(bar.pos(), start + QPoint(40, -30))

        # Quit event closes cleanly without echoing quit back
        quit_emitted = []
        self.ui.quit_requested.connect(lambda: quit_emitted.append(True))
        self.core.send_json({"t": "quit"})
        self.assertTrue(_spin(500, lambda: bool(quit_emitted)))
        self.assertNotIn({"c": "quit"}, self.core.received)

    def test_wayland_bar_uses_inline_bubble(self) -> None:
        with mock.patch("qtui.platform.is_wayland", return_value=True):
            sent: list[str] = []
            bar = BarWindow(lambda s: sent.append(s) or True, lambda: None, lambda: None)
            try:
                self.assertIsNone(bar.bubble)
                bar.show_bar()
                bar.apply(protocol.UiState(text="Wayland içi mesaj"))
                self.assertEqual(bar.bubble_text, "Wayland içi mesaj")
                self.assertIsNotNone(bar._inline_bubble)
                self.assertTrue(bar._inline_bubble.isVisible())
                bar.apply(protocol.UiState(text=""))
                self.assertFalse(bar._inline_bubble.isVisible())
            finally:
                bar.close_all()


class TestSettingsWindow(unittest.TestCase):
    def setUp(self) -> None:
        _app()
        self.sent: list[dict] = []
        self.win = SettingsWindow(lambda line: self.sent.append(json.loads(line)) or True)
        self.addCleanup(self.win.close)

    def _sample_state(self, *, error: str | None = None) -> protocol.SettingsState:
        return protocol.SettingsState(
            value=protocol.SettingsValue(
                brain="codex",
                codex_model="gpt-6.1-terra",
                claude_model="claude-haiku-5-5",
                effort="low",
                ptt_label="F8",
                cursor="balanced",
            ),
            options=protocol.SettingsOptions(
                brains=(
                    protocol.BrainOption("auto", "Otomatik", True, None, ()),
                    protocol.BrainOption(
                        "codex",
                        "ChatGPT · Codex CLI",
                        True,
                        "/usr/bin/codex",
                        (
                            protocol.ModelOption("gpt-6.1-terra", "GPT-6.1 Terra"),
                            protocol.ModelOption("gpt-6.1-mini", "GPT-6.1 Mini"),
                        ),
                    ),
                    protocol.BrainOption(
                        "claude",
                        "Claude · Claude Code CLI",
                        False,
                        None,
                        (protocol.ModelOption("claude-haiku-5-5", "Claude Haiku 5.5"),),
                    ),
                ),
                efforts=(
                    protocol.ChoiceOption("low", "Hızlı"),
                    protocol.ChoiceOption("medium", "Dengeli"),
                    protocol.ChoiceOption("high", "Derin"),
                ),
                cursors=(
                    protocol.ChoiceOption("fast", "Anında"),
                    protocol.ChoiceOption("balanced", "Dengeli"),
                    protocol.ChoiceOption("deliberate", "Yavaş"),
                ),
                error=error,
            ),
        )

    def test_scanning_then_populated_and_live_commands(self) -> None:
        self.win.show()
        self.assertTrue(self.win.scanning_label.isVisible())
        self.assertFalse(self.win.brain_section.isVisible())

        self.win.apply(self._sample_state(error="Tarama uyarısı"))
        self.assertFalse(self.win.scanning_label.isVisible())
        self.assertTrue(self.win.error_label.isVisible())
        self.assertEqual(self.win.error_label.text(), "Tarama uyarısı")
        self.assertTrue(self.win.brain_section.isVisible())
        self.assertTrue(self.win.codex_section.isVisible())
        self.assertFalse(self.win.claude_section.isVisible())
        self.assertEqual(self.sent, [])

        # Unavailable brain is disabled and labelled
        brains = dict(self.win.brain_buttons())
        self.assertFalse(brains["claude"].isEnabled())
        self.assertIn("kurulu değil", brains["claude"].text())

        # Brain change sends live setting command
        brains["auto"].click()
        self.assertIn({"c": "settings", "value": {"brain": "auto"}}, self.sent)

        # Codex model change
        self.win.codex_models.setCurrentIndex(1)
        self.assertIn({"c": "settings", "value": {"codex_model": "gpt-6.1-mini"}}, self.sent)

        # Effort change
        dict(self.win.efforts.buttons())["high"].click()
        self.assertIn({"c": "settings", "value": {"effort": "high"}}, self.sent)

        # Cursor speed change
        dict(self.win.cursors.buttons())["fast"].click()
        self.assertIn({"c": "settings", "value": {"cursor": "fast"}}, self.sent)

        # Claude model change when Claude is available
        st = self._sample_state()
        claude_avail = protocol.SettingsState(
            value=st.value,
            options=protocol.SettingsOptions(
                brains=(
                    st.options.brains[0],
                    st.options.brains[1],
                    protocol.BrainOption(
                        "claude",
                        "Claude · Claude Code CLI",
                        True,
                        "/usr/bin/claude",
                        (
                            protocol.ModelOption("claude-haiku-5-5", "Claude Haiku 5.5"),
                            protocol.ModelOption("claude-sonnet-5-6", "Claude Sonnet 5.6"),
                        ),
                    ),
                ),
                efforts=st.options.efforts,
                cursors=st.options.cursors,
                error=None,
            ),
        )
        self.win.apply(claude_avail)
        self.assertTrue(self.win.claude_section.isVisible())
        self.win.claude_models.setCurrentIndex(1)
        self.assertIn({"c": "settings", "value": {"claude_model": "claude-sonnet-5-6"}}, self.sent)

        # PTT capture
        self.win.ptt_change.click()
        self.assertEqual(self.win.ptt_label.text(), "Bir tuşa veya fare tuşuna bas…")
        self.assertFalse(self.win.ptt_change.isEnabled())
        self.assertIn({"c": "ptt_capture"}, self.sent)

        # Refresh
        self.win.refresh_button.click()
        self.assertTrue(self.win.scanning_label.isVisible())
        self.assertIn({"c": "refresh"}, self.sent)


class TestReconnectAndSpawn(_PipeTestCase):
    def test_spawns_once_retries_and_connects(self) -> None:
        os.environ["FORKDIVE_NO_SPAWN"] = "0"
        spawns: list[int] = []
        core = FakeCore(self.pipe_name)

        def spawn_core() -> None:
            spawns.append(1)
            # Start FakeCore slightly later so the 100ms retry picks it up.
            core.start()

        pipe = CorePipe(pipe_name=self.pipe_name, spawn_core=spawn_core, retry_ms=100, max_retries=50)
        states: list[bool] = []
        pipe.connection_changed.connect(states.append)
        self.addCleanup(lambda: (pipe.stop(), core.close()))

        pipe.start()
        self.assertTrue(_spin(2000, lambda: pipe.is_connected))
        self.assertEqual(len(spawns), 1)
        self.assertEqual(states, [True])

    def test_drops_and_reconnects(self) -> None:
        core = FakeCore(self.pipe_name)
        core.start()
        pipe = CorePipe(pipe_name=self.pipe_name, retry_ms=50, reconnect_ms=80)
        states: list[bool] = []
        pipe.connection_changed.connect(states.append)
        self.addCleanup(lambda: (pipe.stop(), core.close()))

        pipe.start()
        self.assertTrue(_spin(1000, lambda: pipe.is_connected and core.sock is not None))

        # Drop and verify reconnect
        core.drop_client()
        self.assertTrue(_spin(1000, lambda: False in states))
        self.assertTrue(_spin(1500, lambda: pipe.is_connected and states.count(True) >= 2))


class TestSingleInstance(_PipeTestCase):
    def test_second_instance_wakes_first_and_exits(self) -> None:
        first = SingleInstance(self.pipe_name)
        self.assertTrue(first.acquire())
        self.addCleanup(first.release)
        wakes: list[int] = []
        first.wake_requested.connect(lambda: wakes.append(1))

        second = SingleInstance(self.pipe_name)
        self.assertFalse(second.acquire())
        self.assertTrue(_spin(500, lambda: len(wakes) == 1))

        # Calling qtui.main() while locked returns 0 immediately and wakes first.
        rc = qtui.main()
        self.assertEqual(rc, 0)
        self.assertTrue(_spin(500, lambda: len(wakes) == 2))


class TestBubbleAndHalo(unittest.TestCase):
    def setUp(self) -> None:
        _app()

    def test_non_wayland_bubble_and_halo_available(self) -> None:
        with mock.patch("bubble._is_wayland", return_value=False), mock.patch(
            "halo._is_wayland", return_value=False
        ):
            b = bubble.Bubble()
            h = halo.Halo()
            try:
                self.assertTrue(b.available)
                self.assertIsNotNone(b.view)
                b.show("Merhaba dünya", seconds=5)
                self.assertTrue(b.view.isVisible())
                b.hide()

                self.assertTrue(h.available)
                h.on(True)
                h.pulse()
                self.assertTrue(h.timer.isActive())
                self.assertTrue(h.isVisible())
                h.on(False)
                _spin(50)
            finally:
                if b.view is not None:
                    b.view.close()
                h.timer.stop()
                h.close()

    def test_wayland_disables_bubble_and_halo(self) -> None:
        with mock.patch("bubble._is_wayland", return_value=True), mock.patch(
            "halo._is_wayland", return_value=True
        ):
            b = bubble.Bubble()
            h = halo.Halo()
            try:
                self.assertFalse(b.available)
                self.assertIsNone(b.view)
                b.show("Görünmemeli")
                b.hide()

                self.assertFalse(h.available)
                h.on(True)
                h.pulse()
                self.assertFalse(h.timer.isActive())
                self.assertFalse(h.isVisible())
            finally:
                h.close()


class TestMarkAndTheme(unittest.TestCase):
    def setUp(self) -> None:
        _app()
        self._old_rm = os.environ.get("FORKDIVE_REDUCED_MOTION")
        self.addCleanup(self._restore_rm)

    def _restore_rm(self) -> None:
        if self._old_rm is None:
            os.environ.pop("FORKDIVE_REDUCED_MOTION", None)
        else:
            os.environ["FORKDIVE_REDUCED_MOTION"] = self._old_rm

    def test_mark_respects_reduced_motion(self) -> None:
        os.environ["FORKDIVE_REDUCED_MOTION"] = "0"
        self.assertTrue(platform.motion_allowed())
        mark = MarkWidget(24)
        mark.assembling = True
        self.assertTrue(mark.is_animating)
        _spin(60)
        mark.assembling = False
        self.assertTrue(_spin(500, lambda: not mark.is_animating))

        os.environ["FORKDIVE_REDUCED_MOTION"] = "1"
        self.assertFalse(platform.motion_allowed())
        mark.assembling = True
        self.assertFalse(mark.is_animating)

    def test_dark_and_light_themes_apply(self) -> None:
        bar = BarWindow(lambda _: True, lambda: None, lambda: None)
        win = SettingsWindow(lambda _: True)
        try:
            for pal in (theme.DARK_PALETTE, theme.LIGHT_PALETTE):
                bar.apply_theme(pal)
                win.apply_theme(pal)
            self.assertNotEqual(theme.DARK_PALETTE.surface, theme.LIGHT_PALETTE.surface)
        finally:
            bar.close_all()
            win.close()

    def test_mark_icon_loads_from_bundled_svg(self) -> None:
        icon = platform.load_mark_icon()
        self.assertFalse(icon.isNull())
        self.assertTrue(platform.MARK_SVG.is_file())


if __name__ == "__main__":
    unittest.main()
