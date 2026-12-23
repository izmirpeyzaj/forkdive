"""Motor testleri: sahte model ve sahte ellerle. Fareye, klavyeye ve ağa dokunmaz.

Çalıştır: python -m unittest discover -s tests
"""
import asyncio, os, subprocess, sys, tempfile, threading, time, unittest
from pathlib import Path
from unittest import mock

os.environ["APPDATA"] = tempfile.mkdtemp()
os.environ["FORKDIVE_LANG"] = "tr"
os.environ["XDG_CONFIG_HOME"] = os.environ["XDG_DATA_HOME"] = os.environ["HOME"] = os.environ["APPDATA"]
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "desktop"))
import eyes, hands, memory, userdata


QUICK, MATCH = eyes.quick, eyes.instant.match


class Brain:
    name = "sahte"
    def __init__(self, *turns): self.turns, self.prompts, self.closed = list(turns), [], 0
    async def warm(self): pass
    async def close(self): self.closed += 1
    async def stream(self, prompt, frame):
        self.prompts.append(prompt)
        turn = self.turns.pop(0) if self.turns else "done bitti"
        if isinstance(turn, Exception): raise turn
        for piece in turn if isinstance(turn, list) else [turn]:
            if isinstance(piece, float): await asyncio.sleep(piece)
            else: yield piece


class EngineTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.out, self.did = [], []
        memory.FILE.unlink(missing_ok=True)
        self.saved = {n: getattr(hands, n) for n in ("grab", "look", "thumb", "displays", "cursor", "front", "windows", "Watcher", "release_all", "permissions", "proc_name", "ready", "awake", "title", "label", "focused")}
        self.emit, self.perform, self.settle = eyes.emit, eyes.perform, eyes.settle
        test = self
        class Watcher:
            def __init__(w, on_user, on_stop): w.on_user, w.on_stop, w.last = on_user, on_stop, -1e9; test.watch = w
            def quiet(w): return time.monotonic() - w.last
            def on(w): return True
            def off(w): return True
            def touch(w): w.last = time.monotonic(); w.on_user()
        hands.Watcher = Watcher
        hands.grab = lambda rect, edge: hands.Shot(b"x", 1000, 500, rect)
        hands.look = lambda rect: None
        hands.thumb = lambda rect: bytes(96 * 54)
        hands.displays = lambda: [(0, 0, 2000, 1000)]
        hands.cursor = lambda: (10, 10)
        hands.front = lambda: None
        hands.windows = lambda: []
        hands.permissions = lambda: []
        hands.ready = lambda: True; self.awake = []; hands.awake = self.awake.append
        hands.proc_name = lambda h: "chrome"
        hands.title = lambda h: "pencere"; hands.label = lambda x, y: (0, ""); hands.focused = lambda: (0, "")
        hands.release_all = lambda: test.did.append("release")
        eyes.emit = lambda k, t="": test.out.append((k, t))
        def perform(verb, arg, shot):
            if verb == "wait": hands.pause(arg[0])
            if verb == "click": shot.to_screen(*arg)
            test.did.append(eyes.describe(verb, arg))
        eyes.perform = perform
        async def settle(*a): pass
        eyes.settle = settle
        p = mock.patch.object(eyes.instant, "match", return_value=None); self.match = p.start(); self.addCleanup(p.stop)
        for n, v in (("load_apps", lambda: None), ("title", lambda h: "")): q = mock.patch.object(hands, n, v); q.start(); self.addCleanup(q.stop)   # the other tests are about the model

    def tearDown(self):
        for n, v in self.saved.items(): setattr(hands, n, v)
        eyes.emit, eyes.perform, eyes.settle = self.emit, self.perform, self.settle
        hands.resume()

    async def go(self, brain, script, until=1, timeout=6):
        """script: (gecikme, işlev) listesi. until kadar bitiş olayı görünene dek bekler."""
        e = eyes.Engine(brain, "claude"); serve = asyncio.ensure_future(e.serve())
        async def drive():
            for delay, fn in script: await asyncio.sleep(delay); fn(e)
        d = asyncio.ensure_future(drive())
        end = time.monotonic() + timeout
        ends = lambda: [o for o in self.out if o[0] in ("done", "ask", "stopped", "error")]
        while (len(ends()) < until or not d.done()) and time.monotonic() < end and not serve.done(): await asyncio.sleep(0.01)
        await asyncio.sleep(0.03); await self.close(e, serve, d)
        self.assertGreaterEqual(len(ends()), until, self.out)
        return e

    async def close(self, e, *jobs):
        """End the engine for certain. Cancelling alone only ends its turn; it would go on with the real mouse once tearDown puts the real functions back."""
        out, did = list(self.out), list(self.did)
        e.halt()
        for j in jobs: j.cancel()
        for _ in range(500):
            if all(j.done() for j in jobs): break
            await asyncio.sleep(0.01); jobs[0].cancel()
        else: os._exit(3)
        self.out[:], self.did[:] = out, did

    goal = staticmethod(lambda text: lambda e: e.message({"c": "goal", "text": text}))

    async def test_lines_run_while_the_model_is_still_writing(self):
        b = Brain(["click 10 20\ncli", 0.3, "ck 30 40\n", "done tamam"])
        t = {}
        orig = eyes.perform
        eyes.perform = lambda *a: (t.setdefault(len(t), time.monotonic()), orig(*a))
        await self.go(b, [(0, self.goal("tıkla"))])
        self.assertEqual(self.did[:2], ["click 10 20", "click 30 40"])
        self.assertGreater(t[1] - t[0], 0.25)
        self.assertIn(("done", "tamam"), self.out)

    def screen(self, live=(), moving=None):
        """A drawn screen of 1000x500: only a click inside a `live` box (x1, y1, x2, y2) or typing after one changes it."""
        from PIL import Image, ImageDraw
        self.now, self.count = Image.new("RGB", (1000, 500), "white"), 0
        def look(rect):
            img = self.now.copy()
            if moving:
                self.count += 1; ImageDraw.Draw(img).rectangle(moving, fill=(self.count * 40 % 200, 0, 0))
            return img
        def grab(rect, edge):
            shot = hands.Shot(b"x", 1000, 500, rect); shot.raw = look(rect); return shot
        hands.look, hands.grab, old = look, grab, eyes.perform
        def perform(verb, arg, shot):
            old(verb, arg, shot)
            if verb == "click" and any(a <= arg[0] <= c and b <= arg[1] <= d for a, b, c, d in live):
                ImageDraw.Draw(self.now).rectangle((arg[0] - 4, arg[1] - 4, arg[0] + 4, arg[1] + 4), fill=(250, 240, 255))
        eyes.perform = perform

    async def test_a_click_without_effect_is_reported(self):
        self.screen()
        b = Brain("click 100 100\n", "done olmadı")
        await self.go(b, [(0, self.goal("tıkla"))])
        self.assertIn("(no visible change: click 100 100)", b.prompts[1])
        self.assertIn("Nothing on the screen reacted to: click 100 100.", b.prompts[1])

    async def test_a_small_pale_change_counts_as_an_effect(self):
        self.screen(live=[(90, 90, 110, 110)])
        b = Brain("click 100 100\n", "done oldu")
        await self.go(b, [(0, self.goal("tıkla"))])
        self.assertNotIn("no visible change", b.prompts[1])

    async def test_only_the_actions_after_the_last_change_are_reported(self):
        self.screen(live=[(90, 90, 110, 110)])
        b = Brain("click 100 100\nclick 300 300\ntype merhaba\n", "done oldu")
        await self.go(b, [(0, self.goal("yaz"))])
        self.assertIn("(no visible change: click 300 300; type merhaba)", b.prompts[1])

    async def test_a_video_elsewhere_does_not_hide_a_dead_click(self):
        self.screen(moving=(600, 200, 900, 400))
        b = Brain("click 100 100\n", "done olmadı")
        await self.go(b, [(0, self.goal("tıkla"))])
        self.assertIn("(no visible change: click 100 100)", b.prompts[1])

    async def test_nothing_is_claimed_about_a_part_that_moves(self):
        self.screen(moving=(600, 200, 900, 400))
        b = Brain("click 700 300\n", "key space\n", "done oldu")
        await self.go(b, [(0, self.goal("videoyu durdur"))])
        self.assertNotIn("no visible change:", b.prompts[1] + b.prompts[2])

    async def test_done_after_a_dead_click_is_held_back_once(self):
        self.screen()
        b = Brain("click 100 100\ndone Bastım", "click 100 100\ndone Yine bastım", "done fazla")
        await self.go(b, [(0, self.goal("tıkla"))])
        self.assertEqual([o for o in self.out if o[0] == "done"], [("done", "Yine bastım")])
        self.assertIn("write done again", b.prompts[1])

    async def test_done_after_a_silent_key_or_a_working_click_is_accepted(self):
        for turn in ("key volumeup\ndone Açtım", "click 100 100\ndone Bastım"):
            self.out.clear(); self.screen(live=[(90, 90, 110, 110)])
            b = Brain(turn); await self.go(b, [(0, self.goal("yap"))])
            self.assertEqual(len(b.prompts), 1, turn)

    async def test_a_failed_check_does_not_stop_the_work(self):
        self.screen()
        def broken(rect): raise OSError("no picture")
        hands.look = broken
        b = Brain("click 100 100\n", "done oldu")
        await self.go(b, [(0, self.goal("tıkla"))])
        self.assertIn("click 100 100", self.did)
        self.assertNotIn("no visible change:", b.prompts[1])

    async def test_tabs_are_listed_by_full_name_and_picked_by_number(self):
        import tabs
        old = tabs.read
        tabs.read = lambda hwnds, timeout=0.4: [tabs.Tab(1, "YouTube premi - Google'da Ara", True, None),
                                                tabs.Tab(1, "Deniz - YouTube - Bellek kullanımı - 19,4 MB", False, None)]
        try:
            b = Brain("tab 2\nclick 1 1\n", "done YouTube açık")
            await self.go(b, [(0, self.goal("YouTube sekmesine dön"))])
        finally: tabs.read = old
        self.assertIn("1* YouTube premi - Google'da Ara", b.prompts[0])
        self.assertIn("2 Deniz - YouTube  [", b.prompts[0])
        self.assertEqual([d for d in self.did if d != "release"], ["tab 2"])       # sonraki satır yeni görüntüyü beklemeli
        self.assertIn("tab Deniz - YouTube", b.prompts[1])

    async def test_show_refuses_a_name_that_is_a_tab(self):
        import tabs
        shot = hands.Shot(b"", 10, 10, (0, 0, 10, 10)); shot.tabs = [tabs.Tab(1, "YouTube premi - Google'da Ara", True, None)]
        with self.assertRaises(ValueError): self.perform("show", "YouTube", shot)

    async def test_new_words_steer_the_running_task(self):
        b = Brain(["wait 5\nclick 1 1\n"], "click 2 2\ndone oldu")
        e = await self.go(b, [(0, self.goal("müzik aç")), (0.2, self.goal("caz olsun"))])
        self.assertNotIn("click 1 1", self.did)
        self.assertIn("click 2 2", self.did)
        self.assertIn("- müzik aç\n- caz olsun", b.prompts[1])
        self.assertEqual([o for o in self.out if o[0] == "done"], [("done", "oldu")])   # tek görev, tek bitiş
        self.assertFalse(e.wake.is_set())

    async def test_words_that_arrive_as_the_turn_ends_are_not_lost(self):
        b = Brain([0.15, "done ilk"], "done ikinci")
        await self.go(b, [(0, self.goal("a")), (0.05, self.goal("b"))])
        self.assertEqual([o for o in self.out if o[0] == "done"], [("done", "ikinci")])

    async def test_user_input_drops_the_rest_and_waits(self):
        b = Brain("wait 4\nclick 9 9\n", "done devam ettim")
        await self.go(b, [(0, self.goal("yap")), (0.2, lambda e: self.watch.touch())])
        self.assertNotIn("click 9 9", self.did)
        kinds = [k for k, _ in self.out]
        self.assertLess(kinds.index("paused"), kinds.index("resumed"))
        self.assertIn("The user used the mouse", b.prompts[1])

    async def test_stop_is_immediate_and_releases(self):
        b = Brain("wait 8\n")
        t0 = time.monotonic()
        await self.go(b, [(0, self.goal("oyna")), (0.2, lambda e: e.stop())])
        self.assertLess(time.monotonic() - t0, 1)
        self.assertEqual([k for k, _ in self.out if k in ("done", "stopped")], ["stopped"])
        self.assertIn("release", self.did)

    async def test_request_right_after_stop_still_runs(self):
        b = Brain("wait 8\n", "done ikinci iş")
        def both(e): e.stop(); self.goal("yeni iş")(e)
        await self.go(b, [(0, self.goal("eski iş")), (0.2, both)], until=2)
        self.assertEqual([k for k, _ in self.out if k in ("done", "stopped")], ["stopped", "done"])
        self.assertIn("Request: yeni iş", b.prompts[1])

    async def test_stop_when_idle_is_answered(self):
        await self.go(Brain(), [(0, lambda e: e.stop())])
        self.assertEqual(self.out, [("stopped", "")])

    async def test_question_keeps_the_task_open(self):
        b = Brain("ask Hangi Ahmet?", "done Yazdım")
        await self.go(b, [(0, self.goal("Ahmet'e yaz")), (0.2, self.goal("Yılmaz olan"))], until=2)
        self.assertIn("- Ahmet'e yaz\n- Yılmaz olan", b.prompts[1])
        self.assertEqual(len(memory.Memory().items), 1)

    async def test_next_request_remembers_the_last(self):
        b = Brain("open Paint\n", "done Paint açık", "done Kapattım")
        await self.go(b, [(0, self.goal("Paint'i aç")), (0.3, self.goal("onu kapat"))], until=2)
        self.assertIn("User: Paint'i aç -> finished: Paint açık", b.prompts[2])
        self.assertIn("Request: onu kapat", b.prompts[2])

    async def test_bad_command_drops_later_lines_and_tells_the_model(self):
        b = Brain("click 5000 10\nclick 1 1\n", "done tamam")
        await self.go(b, [(0, self.goal("x"))])
        self.assertNotIn("click 1 1", self.did)
        self.assertIn("outside the 1000x500 picture", b.prompts[1])

    async def test_one_failed_reply_is_retried(self):
        b = Brain(RuntimeError("koptu"), "done tamam")
        await self.go(b, [(0, self.goal("x"))])
        self.assertEqual(b.closed, 1); self.assertIn(("done", "tamam"), self.out)

    async def test_lasting_failure_is_reported_and_the_engine_survives(self):
        b = Brain(*[RuntimeError("koptu")] * 3, "done iyi")
        await self.go(b, [(0, self.goal("x")), (1.6, self.goal("y"))], until=2)
        self.assertEqual([k for k, _ in self.out if k in ("done", "error")], ["error", "done"])

    async def test_chatter_without_commands_ends(self):
        await self.go(Brain("Merhaba!", "Tabii.", "Olur."), [(0, self.goal("x"))])

    # --- asking before risky actions ---
    def press(self, name, kind=50000): hands.label = lambda x, y: (kind, name)
    acts = property(lambda self: [d for d in self.did if d != "release"])

    async def test_risky_button_waits_for_a_yes_and_is_pressed_once(self):
        self.press("Gönder")
        b = Brain("click 5 5\nclick 6 6\n", "click 5 5\n", "click 5 5\n")
        await self.go(b, [(0, self.goal("Ahmet'e yaz")), (0.2, lambda e: self.assertEqual(self.acts, [])), (0, self.goal("Evet."))], until=2)
        self.assertEqual(self.acts, ["click 5 5"])                                  # the third turn asks again
        self.assertEqual([k for k, _ in self.out if k in ("ask", "done")], ["ask", "ask"])
        self.assertIn("“Gönder”", next(x for k, x in self.out if k == "ask")); self.assertIn("The user said yes", b.prompts[1])

    async def test_no_and_other_words_give_no_permission(self):
        self.press("Sil")
        for words, told in (("Hayır", "The user said no"), ("evet ama önce yedekle", "The user just said something new")):
            self.did.clear(); self.out.clear(); b = Brain("click 5 5\n", "click 5 5\n")
            await self.go(b, [(0, self.goal("temizle")), (0.2, self.goal(words))], until=2)
            self.assertEqual(self.acts, [])
            if told in ("The user said no",): self.assertIn(told, b.prompts[1])
            else: self.assertNotIn("The user said yes", b.prompts[1])

    async def test_a_yes_is_only_for_that_button_and_that_text(self):
        for second, name in (("click 5 5\n", "Hesabı sil"), ("type başka\nclick 5 5\n", "Gönder")):
            self.did.clear(); self.out.clear(); self.press("Gönder")
            def yes(e, name=name): self.press(name); self.goal("evet")(e)
            await self.go(Brain("click 5 5\n", second), [(0, self.goal("x")), (0.2, yes)], until=2)
            self.assertNotIn("click 5 5", self.did); self.assertEqual(self.out[-1][0], "ask")

    async def test_a_yes_does_not_outlive_a_stop(self):
        self.press("Gönder")
        b = Brain("click 5 5\n", "click 5 5\n")
        await self.go(b, [(0, self.goal("x")), (0.2, lambda e: e.stop()), (0.1, self.goal("evet"))], until=3)
        self.assertEqual(self.acts, [])

    async def test_sent_is_not_reported_before_the_result_was_seen(self):
        b = Brain("click 5 5\ndone Gönderildi", "done Şimdi gördüm")
        await self.go(b, [(0, self.goal("Mesajı gönder"))])
        self.assertEqual([o for o in self.out if o[0] == "done"], [("done", "Şimdi gördüm")]); self.assertIn("before seeing what it did", b.prompts[1])
        self.out.clear(); await self.go(Brain("click 5 5\ndone Açtım"), [(0, self.goal("Menüyü aç"))])
        self.assertEqual(self.out[-1], ("done", "Açtım"))

    async def test_yes_to_the_models_own_question_allows_nothing(self):
        self.press("Gönder")
        await self.go(Brain("ask Emin misin?", "click 5 5\n"), [(0, self.goal("x")), (0.2, self.goal("evet"))], until=2)
        self.assertEqual(self.acts, [])

    async def test_enter_sends_only_in_a_chat_and_delete_only_outside_text(self):
        hands.front = lambda: 7
        cases = [("enter", "WhatsApp - Google Chrome", 50004, "Mesaj yaz", True), ("enter", "WhatsApp - Google Chrome", 50004, "Aratın veya ara", False),
                 ("shift+enter", "WhatsApp - Google Chrome", 50004, "Mesaj yaz", False), ("enter", "Haberler - Google Chrome", 50004, "", False),
                 ("ctrl+enter", "Yeni ileti - Gmail - Google Chrome", 50004, "", True), ("delete", "Belgeler", 50007, "rapor.docx", True),
                 ("delete", "Not", 50030, "Metin", False), ("enter", "Uyarı", 50000, "Satın al", True), ("space", "Uyarı", 50000, "İptal", False)]
        for key, title, kind, name, asks in cases:
            hands.title = lambda h, v=title: v; hands.focused = lambda v=(kind, name): v
            self.assertEqual(eyes.risk.check("key", key, None) is not None, asks, (key, title, name))

    def test_names_of_risky_buttons(self):
        yes = ["Gönder", "GÖNDER", "Gönder \u202a(Ctrl-Enter)\u202c", "Mesajı gönder", "Sil", "SİL", "Sil...", "Hesabı sil", "Satın al", "Hemen satın al",
               "Siparişi onayla", "Kaldır", "Geri Dönüşüm Kutusu'nu boşalt", "Kaydetme", "Send", "Send now", "&Delete", "Delete\tDel", "Buy now",
               "Place your order", "Uninstall", "Pay $12.99", "Don't save", "Don’t Save", "Post"]
        no = ["", "Gönderen", "Gönderilenler", "Gönderilmiş öğeler", "Silgi", "Silinenler", "Kaydet", "İptal", "Aç", "Sent", "Sender", "Posts",
              "Order by", "Format", "Payments", "Buyer guide", "Deleted items", "Resend settings", "Odev", "Yanıtla"]
        self.assertEqual([n for n in yes if not eyes.risk.risky_name(n)], []); self.assertEqual([n for n in no if eyes.risk.risky_name(n)], [])

    def test_only_a_clear_yes_is_a_yes(self):
        a = eyes.risk.answer
        for s in ("Evet.", "evet gönder", "Tamam", "OK", "yes please", "Olur, yap", "go ahead"): self.assertIs(a(s), True, s)
        for s in ("Hayır.", "gönderme", "Dur!", "no", "evet yok gönderme", "don't send", "iptal"): self.assertIs(a(s), False, s)
        for s in ("", "evet ama önce yedekle", "Altyazı M.K.", "lütfen", "it", "Paint'i aç"): self.assertIsNone(a(s), s)

    # --- uzun görevler ---
    def patch(self, **kw):
        for k, v in kw.items():
            p = mock.patch.object(eyes, k, v); p.start(); self.addCleanup(p.stop)

    async def test_long_task_keeps_its_first_request_and_its_notes(self):
        b = Brain("note 1-3 bitti: Ada 5, Efe 7\nclick 1 1\n", *["click 2 2\n", "click 3 3\n"] * 10, "done bitti")
        words = [(0.1, self.goal(f"söz {i}")) for i in range(15)]
        b.turns[1:1] = [[0.05, "click 4 4\n"]] * 30
        self.patch(STUCK=999)
        await self.go(b, [(0, self.goal("listeyi doldur"))] + words, timeout=12)
        last = b.prompts[-1]
        self.assertIn("- listeyi doldur\n- ...\n", last); self.assertIn("- söz 14", last); self.assertNotIn("- söz 1\n", last)
        self.assertIn("Your progress notes, oldest first:\n- 1-3 bitti: Ada 5, Efe 7", last)
        self.assertEqual(self.awake, [True, False])

    async def test_thousand_turns_do_not_grow_the_prompt(self):
        b = Brain(*[f"click {i % 900} 1\nnote parça {i}\n" for i in range(1000)], "done bitti")
        self.patch(STUCK=9999)
        e = await self.go(b, [(0, self.goal("uzun iş"))], timeout=180)
        self.assertIn(("done", "bitti"), self.out); self.assertEqual(len(b.prompts), 1001)
        self.assertLess(len(b.prompts[-1]), len(b.prompts[60]) + 400); self.assertLessEqual(len(e.log), 100)

    async def test_connection_loss_in_the_middle_is_waited_out(self):
        self.patch(LATER=(0.01,) * 8)
        b = Brain("click 1 1\n", *[RuntimeError("koptu")] * 7, "done tamam")
        await self.go(b, [(0, self.goal("x"))])
        self.assertEqual([o for o in self.out if o[0] in ("say", "done", "error")], [("say", eyes.t("engine.retrying")), ("done", "tamam")])

    async def test_stop_cuts_the_wait_for_the_connection(self):
        self.patch(LATER=(60,) * 8)
        t0 = time.monotonic()
        await self.go(Brain("click 1 1\n", RuntimeError("koptu")), [(0, self.goal("x")), (0.3, lambda e: e.stop())])
        self.assertLess(time.monotonic() - t0, 2); self.assertEqual(self.out[-1][0], "stopped")

    async def test_signed_out_is_not_retried_for_minutes(self):
        self.patch(LATER=(0.01,) * 8)
        b = Brain("click 1 1\n", *[RuntimeError("the Codex CLI is not signed in")] * 3, "done olmaz")
        await self.go(b, [(0, self.goal("x"))])
        self.assertEqual(self.out[-1][0], "error")

    async def test_quota_switches_to_the_other_model_and_back_only_once(self):
        class Terra(Brain): name = "gpt"
        class Claude(Brain):
            name = "Claude"
            def cut(self): pass
        quota = RuntimeError("You've hit your usage limit")
        first = Terra("click 1 1\n", quota)
        self.patch(Terra=lambda *a: self.fail("ChatGPT kotası az önce doldu"))
        old = eyes.Engine.__init__
        def auto(e, brain, provider): old(e, brain, "auto")
        with mock.patch.object(eyes.Engine, "__init__", auto), mock.patch.object(eyes, "Terra", Terra), \
             mock.patch.object(eyes, "Claude", type("C", (Claude,), {"__init__": lambda s, *a: Claude.__init__(s, "click 2 2\n", quota)})):
            await self.go(first, [(0, self.goal("x"))])
        self.assertIn("click 2 2", self.did); self.assertEqual([k for k, _ in self.out if k in ("say", "error")], ["say", "error"])

    async def test_signed_out_claude_opens_the_sign_in_once_and_says_so(self):
        b = Brain(eyes.SignedOut("giriş yap"), "done olmaz"); opened = []; b.sign_in = lambda: opened.append(1)
        await self.go(b, [(0, self.goal("x"))])
        self.assertEqual(self.out, [("error", "giriş yap")]); self.assertEqual(opened, [1])

    async def test_signed_out_codex_falls_back_to_claude_in_auto(self):
        class Terra(Brain): name = "gpt"
        class Claude(Brain):
            name = "Claude"
            def __init__(s, *a): Brain.__init__(s, "done tamam")
            def cut(s): pass
        old = eyes.Engine.__init__
        with mock.patch.object(eyes.Engine, "__init__", lambda e, brain, provider: old(e, brain, "auto")), \
             mock.patch.object(eyes, "Terra", Terra), mock.patch.object(eyes, "Claude", Claude):
            await self.go(Terra(RuntimeError("the Codex CLI is not signed in")), [(0, self.goal("x"))])
        self.assertEqual(self.out, [("say", eyes.t("engine.switched_signed_out", old="ChatGPT", name="Claude")), ("done", "tamam")])

    async def test_claude_reads_a_signed_out_answer_and_starts_afresh_next_time(self):
        lines = [b'{"type":"result","is_error":true,"result":"Not logged in \xc2\xb7 Please run /login"}\n',
                 b'{"type":"result","is_error":false,"result":"done tamam"}\n']
        starts = []
        async def drain(): pass
        async def read(): return lines.pop(0)
        async def start(c):
            starts.append(1); c.turns = 0
            c.proc = mock.Mock(returncode=None, stdin=mock.Mock(drain=drain), stdout=mock.Mock(readline=read))
        self.patch(tempfile_dir=lambda: "")
        with mock.patch.object(eyes.prefs, "claude_cli", return_value="claude"), mock.patch.object(eyes.Claude, "_start", start):
            c = eyes.Claude(); self.addCleanup(os.unlink, c.sysfile); frame = mock.Mock(b64=lambda: "")
            with self.assertRaises(eyes.SignedOut):
                async for _ in c.stream("p", frame): pass
            await c.warm(); self.assertEqual(len(starts), 1)
            self.assertEqual([x async for x in c.stream("p", frame)], ["done tamam"])
            self.assertEqual(len(starts), 2); self.assertFalse(c.signed_out)

    @unittest.skipUnless(sys.platform == "win32", "Windows")
    def test_claude_is_found_outside_path_newest_first(self):
        root = Path(tempfile.mkdtemp()); env = {"LOCALAPPDATA": str(root / "l"), "APPDATA": str(root / "r")}
        with mock.patch.dict(os.environ, env), mock.patch.object(eyes.prefs, "which", return_value=None), \
             mock.patch.object(Path, "home", return_value=root):
            self.assertIsNone(eyes.prefs.claude_cli())
            for v in ("2.1.99", "2.1.354"):
                exe = root / "l/Claude-Data/x/claude-code" / v / "abc/claude.exe"; exe.parent.mkdir(parents=True); exe.touch()
            self.assertIn("2.1.354", eyes.prefs.claude_cli())
            exe = root / ".local/bin/claude.exe"; exe.parent.mkdir(parents=True); exe.touch()
            self.assertEqual(eyes.prefs.claude_cli(), str(exe))

    async def test_nothing_changing_warns_the_model_then_asks_the_user(self):
        self.patch(STUCK=8)
        b = Brain(*[f"click {i} 1\n" for i in range(50)])
        await self.go(b, [(0, self.goal("x"))])
        self.assertIn("Nothing on the screen has changed during your last 6 turns", b.prompts[6])
        self.assertEqual(self.out[-1], ("ask", eyes.t("engine.stuck"))); self.assertLess(len(b.prompts), 12)

    async def test_waiting_and_a_changing_screen_are_not_stuck(self):
        self.patch(STUCK=4)
        shots = iter(range(10 ** 6)); hands.thumb = lambda rect: bytes([next(shots) % 2 * 200]) * (96 * 54)
        await self.go(Brain(*[f"click {i} 1\n" for i in range(20)], "done bitti"), [(0, self.goal("x"))])
        hands.thumb = lambda rect: bytes(96 * 54); self.out.clear()
        await self.go(Brain(*["wait 0.01\n"] * 20, "done indi"), [(0, self.goal("y"))])
        self.assertEqual(self.out[-1], ("done", "indi"))

    # --- instant commands ---
    def instantly(self, do=None):
        self.match.side_effect = MATCH; self.done = []
        self.patch(do_instant=do or (lambda verb, arg: self.done.append((verb, arg))))
        apps = [(eyes.instant.apps_index.norm(n), n, n) for n in ("Paint", "Google Chrome", "Not Defteri", "Hesap Makinesi", "Word", "WordPad", "Blender", "Uninstall Blender", "Steam", "Steam")]
        apps[-1] = (*apps[-1][:2], "another")
        p = mock.patch.object(eyes.instant.apps_index, "APPS", apps); p.start(); self.addCleanup(p.stop)

    async def test_simple_request_needs_no_model(self):
        self.instantly(); b = Brain("done model")
        await self.go(b, [(0, self.goal("Aşağı kaydır.")), (0.2, self.goal("biraz daha")), (0.2, self.goal("Paint'i aç"))], until=3)
        self.assertEqual(self.done, [("scroll", -6), ("scroll", -6), ("open", "Paint")]); self.assertEqual(b.prompts, [])
        self.assertEqual([o for o in self.out if o[0] == "done"], [("done", ""), ("done", ""), ("done", eyes.t("engine.opening", name="Paint"))])
        self.assertEqual([i["asked"] for i in memory.Memory().items], [["Paint'i aç"]])

    async def test_open_application_and_unknown_words_go_to_the_model(self):
        self.instantly(); hands.windows = lambda: [1]; hands.title = lambda h: "Adsız - Paint"
        b = Brain("done a", "done b", "done c")
        await self.go(b, [(0, self.goal("Paint'i aç")), (0.2, self.goal("faturayı bul")), (0.2, self.goal("bir daha"))], until=3)
        self.assertEqual(self.done, []); self.assertEqual(len(b.prompts), 3)

    async def test_failed_instant_command_goes_to_the_model(self):
        def fail(verb, arg): raise OSError("olmadı")
        self.instantly(fail); b = Brain("done model")
        await self.go(b, [(0, self.goal("aşağı kaydır"))])
        self.assertEqual(self.out[-1], ("done", "model"))

    async def test_answer_to_a_question_is_never_an_instant_command(self):
        self.instantly(); b = Brain("ask Hangisi?", "done oldu")
        await self.go(b, [(0, self.goal("faturayı bul")), (0.2, self.goal("sonraki sekme"))], until=2)
        self.assertEqual(self.done, []); self.assertIn("- sonraki sekme", b.prompts[1])

    async def test_stop_and_new_words_during_an_instant_command(self):
        slow = lambda verb, arg: time.sleep(0.3)
        self.instantly(slow); b = Brain("done model")
        await self.go(b, [(0, self.goal("sesi aç")), (0.1, lambda e: e.stop())])
        self.assertEqual([k for k, _ in self.out if k in ("done", "stopped")], ["stopped"]); self.assertEqual(b.prompts, [])
        self.out.clear(); await self.go(b, [(0, self.goal("aşağı kaydır")), (0.1, self.goal("sonra başlığı oku"))])
        self.assertIn("- aşağı kaydır\n- sonra başlığı oku", b.prompts[0]); self.assertEqual(self.out[-1], ("done", "model"))

    def test_only_plain_commands_are_instant(self):
        self.instantly(); m = eyes.instant.match
        yes = {"Aşağı kaydır.": ("scroll", -6), "sayfayı biraz aşağı kaydır": ("scroll", -3), "Yukarı çık": ("scroll", 6), "scroll down a lot": ("scroll", -15), "Scroll up": ("scroll", 6),
               "Lütfen aşağı kaydır": ("scroll", -6), "Sonraki sekme": ("key", "ctrl+tab"), "önceki sekmeye geç": ("key", "ctrl+shift+tab"), "geri al": ("key", eyes.instant.CMD + "+z"),
               "Paint'i aç": ("open", "Paint"), "Paint aç": ("open", "Paint"), "Chrome'u aç": ("open", "Google Chrome"), "not defterini aç": ("open", "Not Defteri"),
               "open Paint please": ("open", "Paint"), "Word'ü aç": ("open", "Word"), "Blender'ı aç": ("open", "Blender"), "Hesap Makinesi'ni aç": ("open", "Hesap Makinesi")}
        for text, want in yes.items(): self.assertEqual((m(text) or [None])[0], want, text)
        for text in ("", "Hayır.", "Altyazı M.K.", "devam et", "kapat", "sekmeyi kapat", "Paint'i kapat", "Paint'i aç ve daire çiz", "YouTube'u aç", "Wor aç", "Steam'i aç", "geri alma", "geri",
                     "aşağıdaki linki aç", "aşağı kaydırma", "listede aşağı kaydırıp son adı oku", "sesi açma", "kopyala ve Ahmet'e gönder", "yeni sekmede YouTube aç", "bir daha", "Blender'ı kaldır",
                     "open the last file", "scroll down and read it", "don't scroll down"):
            self.assertIsNone(m(text), text)
        self.assertEqual(m("bir daha", [("scroll", 6)]), [("scroll", 6)])

    async def test_locked_screen_waits_and_then_goes_on(self):
        open_ = []; hands.ready = lambda: bool(open_)
        b = Brain("done tamam")
        await self.go(b, [(0, self.goal("x")), (0.3, lambda e: (self.assertEqual(b.prompts, []), open_.append(1)))])
        self.assertEqual(self.out, [("say", eyes.t("engine.locked")), ("done", "tamam")])

    async def test_frozen_screen_capture_does_not_hold_the_task_forever(self):
        free = threading.Event(); self.addCleanup(free.set)
        good, calls = hands.grab, []
        hands.grab = lambda *a: (calls.append(1), free.wait(5) if len(calls) == 1 else None, good(*a))[-1]
        self.patch(quick=lambda fn, *a: QUICK(fn, *a, seconds=0.2))
        await self.go(Brain("done tamam"), [(0, self.goal("x"))], timeout=4)

    async def test_frozen_action_is_reported_to_the_model(self):
        self.patch(SLOW=0.2); eyes.perform = lambda verb, arg, shot: hands.pause(9)
        b = Brain("click 1 1\n", "done tamam"); await self.go(b, [(0, self.goal("x"))])
        self.assertIn("did not finish in 0.2 seconds", b.prompts[1])

    async def test_work_cut_by_a_crash_goes_on_where_it_was(self):
        b = Brain("click 1 1\nnote ilk yarı bitti\n", "wait 9\n", "wait 9\n")
        e = eyes.Engine(b, "claude"); serve = asyncio.ensure_future(e.serve()); self.goal("uzun iş")(e)
        await asyncio.sleep(0.3); self.goal("ve kaydet")(e); await asyncio.sleep(0.3)
        kept = memory.FILE.read_bytes(); serve.cancel(); hands.interrupt("stop"); await asyncio.sleep(0.1); hands.resume()
        memory.FILE.write_bytes(kept); self.out.clear()                    # süreç o anda öldü
        b = Brain("done hepsi bitti")
        await self.go(b, [(0, lambda e: e.message({"c": "resume"}))])
        for text in ("- uzun iş", "- ve kaydet", "- ilk yarı bitti", "click 1 1", "started again"): self.assertIn(text, b.prompts[0])
        self.assertEqual(len(memory.Memory().items), 1); self.assertIsNone(memory.Memory().unfinished())

    async def test_new_words_during_a_restart_join_the_resumed_work(self):
        m = memory.Memory(); m.begin(["rapor yaz"]); m.track(["rapor yaz"], ["click 1 1"], ["bölüm 1 tamam"])
        b = Brain("done oldu")
        def both(e): e.message({"c": "resume"}); self.goal("kısa olsun")(e)
        await self.go(b, [(0, both)])
        self.assertIn("- rapor yaz\n- kısa olsun", b.prompts[0]); self.assertIn("bölüm 1 tamam", b.prompts[0])

    async def test_resume_without_unfinished_work_ends_quietly(self):
        await self.go(Brain(), [(0, lambda e: e.message({"c": "resume"}))])
        self.assertEqual(self.out, [("done", "")])

    async def test_stop_before_the_request_begins(self):
        b = Brain("done olmamalı")
        await self.go(b, [(0, lambda e: (self.goal("x")(e), e.stop()))])
        await asyncio.sleep(0.1); self.assertEqual((b.prompts, self.out), ([], [("stopped", "")]))

    async def test_clear_forgets(self):
        b = Brain("done bir", "done iki")
        await self.go(b, [(0, self.goal("ilk")), (0.2, lambda e: e.message({"c": "clear"})), (0, self.goal("yeni"))], until=2)
        self.assertNotIn("ilk", b.prompts[1])


class MemoryTest(unittest.TestCase):
    def setUp(self): self.file = Path(tempfile.mkdtemp()) / "session.json"

    def test_unfinished_work_is_told_once_and_its_notes_reach_the_next_request(self):
        m = memory.Memory(self.file); m.begin(["rapor"]); m.track(["rapor"], ["click 1 1"], ["bölüm 1 tamam"])
        m = memory.Memory(self.file); cut = m.unfinished()
        self.assertEqual([m.tell(cut), m.tell(cut), memory.Memory(self.file).tell(memory.Memory(self.file).unfinished())], [True, False, False])
        m.begin(["devam et"]); self.assertIn("bölüm 1 tamam", m.text()); self.assertIsNone(m.unfinished())

    def test_old_or_finished_work_is_not_unfinished(self):
        m = memory.Memory(self.file); m.begin(["a"]); m.end("done", "ok"); self.assertIsNone(memory.Memory(self.file).unfinished())
        m.begin(["b"]); m.open["time"] -= memory.STALE + 1; m.save(); self.assertIsNone(memory.Memory(self.file).unfinished())


class TerraTest(unittest.IsolatedAsyncioTestCase):
    async def test_codex_is_renewed_in_long_work(self):
        t = object.__new__(eyes.Terra)
        class Model:
            async def stream(self, msgs, images): yield "done\n"
        t.model, closed = Model(), []
        async def close(): closed.append(t.turns)
        with mock.patch.object(eyes.c, "close_all", close):
            for _ in range(eyes.Terra.RESET * 2 + 1):
                async for _ in t.stream("p", None): pass
        self.assertEqual(len(closed), 2)


class ParseTest(unittest.TestCase):
    def test_commands(self):
        for raw, want in {"click 10 20": ("click", [10, 20]), "- click 10, 20": ("click", [10, 20]), "drag 1 2 3 4 5 6": ("drag", [1, 2, 3, 4, 5, 6]),
                          "scroll 5 5 -3": ("scroll", [5, 5, -3]), "type  Merhaba: 3 > 2": ("type", "Merhaba: 3 > 2"), "release": ("release", ""),
                          "done": ("done", ""), "key ctrl+s": ("key", "ctrl+s"), "Tabii, bakıyorum": None, "": None}.items():
            self.assertEqual(eyes.parse(raw), want, raw)
        for bad in ("click 10", "drag 1 2 3", "open"):
            with self.assertRaises(ValueError): eyes.parse(bad)

    def test_quota_message_says_what_to_do(self):
        e = RuntimeError("Codex error: You've hit your usage limit. Try again at Dec 22nd, 2026 12:29 AM.")
        self.assertEqual(eyes.explain(e, "gpt-6.1-terra"), "gpt-6.1-terra kullanım sınırın doldu. Saat 00:29 gibi açılır. Beklemek istemezsen Ayarlar'dan Claude seç.")

    def test_keys(self):
        self.assertEqual(hands.vks("ctrl+shift+t"), [0x11, 0x10, 0x54])
        self.assertEqual(hands.vks("alt+f4"), [0x12, 0x73])
        with self.assertRaises(ValueError): hands.vks("ctrl+olmaz")


@unittest.skipUnless(sys.platform == "win32", "Windows ham girdisi")
class WatcherTest(unittest.TestCase):
    """Ham girdi kayıtlarını doğrudan besler."""
    def setUp(self):
        self.w = object.__new__(hands.Watcher); self.seen = []
        self.w.on_user = lambda: self.seen.append("user"); self.w.on_stop = lambda: self.seen.append("stop")
        self.w.last = self.w.esc = -1e9; self.w.ignore = {0x77}; self.w.path = []; self.w.esc_down = False; self.w.abs = None
        self.saved = hands.is_own; hands.is_own = lambda h: False
    def tearDown(self): hands.is_own = self.saved
    def mouse(self, dx, now, dev=5, btn=0):
        self.w.feed((0).to_bytes(4, "little") + (48).to_bytes(4, "little") + dev.to_bytes(8, "little") + bytes(8)
                    + bytes(4) + btn.to_bytes(2, "little") + bytes(6) + dx.to_bytes(4, "little", signed=True) + bytes(8), now)
    def key(self, vk, now, dev=5, up=0):
        self.w.feed((1).to_bytes(4, "little") + (40).to_bytes(4, "little") + dev.to_bytes(8, "little") + bytes(8)
                    + bytes(2) + up.to_bytes(2, "little") + bytes(2) + vk.to_bytes(2, "little") + bytes(8), now)

    def test_small_jitter_is_ignored_and_a_real_move_counts(self):
        self.mouse(3, 1); self.mouse(-2, 2); self.assertEqual(self.seen, [])
        self.mouse(-15, 3); self.mouse(-15, 3.1); self.assertEqual(self.seen, ["user"])
    def test_our_own_input_is_ignored(self):
        self.mouse(500, 1, dev=0); self.key(0x41, 1, dev=0); self.assertEqual(self.seen, [])
    def test_double_escape_stops_but_holding_does_not(self):
        self.key(0x1B, 1); self.key(0x1B, 1.05); self.key(0x1B, 1.1); self.assertEqual(self.seen, [])
        self.key(0x1B, 1.15, up=1); self.key(0x1B, 1.25); self.assertEqual(self.seen, ["stop"])
    def test_push_to_talk_and_modifiers_do_not_interrupt(self):
        self.key(0x77, 1); self.key(0x11, 1); self.assertEqual(self.seen, []); self.key(0x41, 1); self.assertEqual(self.seen, ["user"])
    def test_typing_to_forkdive_does_not_interrupt(self):
        hands.is_own = lambda h: True; self.key(0x41, 1); self.assertEqual(self.seen, [])


@unittest.skipUnless(sys.platform == "win32", "eski ad yalnızca Windows'ta kullanıldı")
class UserDataTest(unittest.TestCase):
    """Eski adla tutulan ayarlar ve geçmiş yeni klasöre geçer. Her süreç kendi geçici APPDATA'sını görür."""
    def setUp(self):
        self.base = Path(tempfile.mkdtemp()); self.old, self.new = self.base / "Freedive", self.base / "Forkdive"
    def start(self, code="import prefs, memory; print(prefs.load()['ptt_vk'], len(memory.Memory().items))"):
        code = f"import sys; sys.path.insert(0, {str(Path(eyes.__file__).parent)!r}); " + code
        return subprocess.Popen([sys.executable, "-I", "-B", "-c", code], env={**os.environ, "APPDATA": str(self.base)},
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    def result(self, p):
        out, err = p.communicate(timeout=30); self.assertEqual((p.returncode, err), (0, "")); return out.strip()
    def fill(self):
        self.old.mkdir()
        (self.old / "settings.json").write_text('{"ptt_vk": 120}', "utf8")
        (self.old / "session.json").write_text('[{"asked": ["a"], "state": "done"}]', "utf8")
        (self.old / "apps.json").write_text("[]" + " " * 2_000_000, "utf8")
    def files(self, d): return {f.name: f.read_bytes() for f in d.iterdir()}

    def test_processes_starting_together_all_see_the_old_data(self):
        self.fill(); before = self.files(self.old)
        for p in [self.start() for _ in range(6)]: self.assertEqual(self.result(p), "120 1")
        self.assertEqual(self.files(self.new), before); self.assertEqual(self.files(self.old), before)
        self.assertEqual({d.name for d in self.base.iterdir()}, {"Freedive", "Forkdive"})      # yarım kopya kalmadı
    def test_existing_new_folder_is_left_alone(self):
        self.fill(); self.new.mkdir(); (self.new / "settings.json").write_text('{"ptt_vk": 121}', "utf8")
        self.assertEqual(self.result(self.start()), "121 0")
        self.assertEqual([f.name for f in self.new.iterdir()], ["settings.json"])
    def test_first_install_starts_empty(self):
        self.assertEqual(self.result(self.start()), "119 0"); self.assertEqual(list(self.base.iterdir()), [])
    def test_failed_copy_is_not_left_behind(self):
        self.fill()
        def half(src, dst, **k): os.mkdir(dst); Path(dst, "apps.json").write_text("[]"); raise PermissionError("kilitli")
        with mock.patch.dict(os.environ, APPDATA=str(self.base)), mock.patch.object(userdata.shutil, "copytree", half):
            self.assertEqual(userdata.folder(), self.new)
        self.assertEqual([d.name for d in self.base.iterdir()], ["Freedive"])


if __name__ == "__main__":
    unittest.main()
