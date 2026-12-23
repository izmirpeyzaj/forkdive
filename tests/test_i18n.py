"""The language files: complete, used, and switched while the app runs. No screen, network or microphone."""
import ast, os, re, string, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
os.environ.setdefault("APPDATA", tempfile.mkdtemp())
sys.path.insert(0, str(ROOT / "desktop"))
import i18n, prefs


def fields(text): return sorted(f for _, f, _, _ in string.Formatter().parse(text) if f is not None)


class LanguageFiles(unittest.TestCase):
    def setUp(self): self.en = i18n.read("en")

    def test_every_language_has_the_same_keys_and_blanks(self):
        for code, _ in i18n.available():
            words = i18n.read(code)
            self.assertEqual(set(words), set(self.en), code)
            for key, text in words.items():
                self.assertTrue(text.strip(), (code, key)); self.assertEqual(fields(text), fields(self.en[key]), (code, key))

    def test_keys_in_the_code_and_in_the_files_match(self):
        code = "\n".join(p.read_text("utf8") for p in [*(ROOT / "desktop").rglob("*.py"), *(ROOT / "ui-winui").glob("*.cs")] if "freefall" not in p.parts)
        groups = {k.split(".")[0] for k in self.en if "." in k}
        used = set(re.findall(r'["\']((?:%s)\.[a-z_0-9]+)["\']' % "|".join(sorted(groups)), code))
        used |= {"effort." + e for e in prefs.EFFORTS} | {"cursor." + c for c in prefs.CURSORS}
        self.assertEqual(used - set(self.en) - {"settings.json", "settings.ini", "engine.log", "speech.cpp"}, set(), "missing in the files")
        self.assertEqual(set(self.en) - used - {"name"}, set(), "never used")

    def test_no_local_name_hides_the_translator(self):
        """A local variable called t would turn t("key") into a crash, on systems the other tests may not reach."""
        for p in (ROOT / "desktop").rglob("*.py"):
            for f in ast.walk(ast.parse(p.read_text("utf-8-sig"))):
                if not isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef)): continue
                inner = {id(n) for c in ast.walk(f) if isinstance(c, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)) for n in ast.walk(c)}
                nodes = [n for n in ast.walk(f) if id(n) not in inner]
                hidden = any(isinstance(n, ast.Name) and n.id == "t" and isinstance(n.ctx, ast.Store) or isinstance(n, ast.arg) and n.arg == "t" for n in nodes)
                called = any(isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "t" for n in nodes)
                self.assertFalse(hidden and called, f"{p.name}: {f.name}")


class Choice(unittest.TestCase):
    def setUp(self):
        p = mock.patch.dict(os.environ); p.start(); self.addCleanup(p.stop); os.environ.pop("FORKDIVE_LANG", None)
        before = i18n._code; self.addCleanup(setattr, i18n, "_code", before)

    def test_system_language_then_english(self):
        for system, want in (("tr", "tr"), ("en", "en"), ("xx", "en"), ("", "en")):
            with mock.patch.object(i18n, "system", lambda: system):
                self.assertEqual(i18n.resolve("auto"), want); self.assertEqual(i18n.resolve("tr"), "tr"); self.assertEqual(i18n.resolve("en"), "en")

    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux environment")
    def test_linux_locale(self):
        for name in ("LC_ALL", "LC_MESSAGES"): os.environ.pop(name, None)
        for value, want in (("tr_TR.UTF-8", "tr"), ("C.UTF-8", "c"), ("en", "en")):
            os.environ["LANG"] = value; self.assertEqual(i18n.system(), want)

    def test_missing_word_is_shown_in_english(self):
        i18n.use("tr")
        with mock.patch.dict(i18n._cache, tr={"name": "Türkçe"}): self.assertEqual(i18n.t("bar.stop"), "Stop")

    def test_setting_is_kept_only_if_the_language_exists(self):
        self.assertEqual(prefs.clean({"language": "tr"})["language"], "tr")
        self.assertEqual([prefs.clean({})[k] for k in ("brain", "voice_service")], ["claude", "cartesia"])
        self.assertEqual(prefs.clean({"voice_service": ""})["voice_id"], "")      # the computer stays chosen
        for bad in ("xx", "../en", None, ["tr"]): self.assertEqual(prefs.clean({"language": bad})["language"], "auto")

    def test_labels_follow_the_language(self):
        found = {"brains": [{"id": "claude", "available": True, "path": "", "models": prefs.CLAUDE_MODELS}]}
        i18n.use("en"); en = prefs.options(found); self.assertEqual((en["efforts"][0]["label"], prefs.key_label(5), prefs.key_label(0xA3)), ("Fast", "Mouse side button (back)", "Right Ctrl"))
        i18n.use("tr"); tr = prefs.options(found); self.assertEqual((tr["efforts"][0]["label"], prefs.key_label(5), prefs.key_label(0xA3)), ("Hızlı", "Fare yan tuşu (geri)", "Sağ Ctrl"))
        self.assertEqual(en["brains"][0]["models"][0]["label"], "Claude Haiku 5.5 · fastest"); self.assertEqual(i18n.shortcut("Ctrl+Alt+Space"), "Ctrl+Alt+Boşluk")
        self.assertEqual(prefs.options({"error": "x"}), {"error": "x"})


if __name__ == "__main__":
    unittest.main()
