"""Konuşma süreci testleri: sahte süreçle. Mikrofona, ekran kartına ve ağa dokunmaz.

Çalıştır: python -m unittest discover -s tests
"""
import os, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

os.environ["APPDATA"] = tempfile.mkdtemp()
os.environ["FORKDIVE_LANG"] = "tr"
os.environ["XDG_CONFIG_HOME"] = os.environ["XDG_DATA_HOME"] = os.environ["HOME"] = os.environ["APPDATA"]
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "desktop"))
import models, runtime, speech


class FakeProc:
    def poll(self): return None


class DecoderStart(unittest.TestCase):
    def started_with(self, kind):
        d = speech.Decoder()
        with mock.patch.object(models, "ready", return_value=Path("model.bin")), \
             mock.patch.object(models, "kind", return_value=kind), \
             mock.patch.object(runtime, "speech_bin", return_value=Path("speech", "forkdive-speech")), \
             mock.patch.object(speech.subprocess, "Popen", return_value=FakeProc()) as popen:
            d._ensure()
        return popen.call_args[0][0], d

    def test_cpu_probe_never_tries_the_gpu(self):
        """Yoklama takıldıysa ya da kart yoksa ilk süreç de --cpu ile açılır; eski sürücüde Vulkan hiç dönmeyebilir."""
        args, d = self.started_with("cpu")
        self.assertEqual(args[-1], "--cpu")
        self.assertTrue(d.cpu)

    def test_gpu_probe_tries_the_gpu_first(self):
        args, d = self.started_with("gpu")
        self.assertNotIn("--cpu", args)
        self.assertFalse(d.cpu)


if __name__ == "__main__":
    unittest.main()
