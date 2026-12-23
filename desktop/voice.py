"""Reads answers aloud with the computer's own voices, or with a service the user chose and has a key for (voice_services).

With the voices of the computer nothing leaves it and nothing is downloaded.

Windows: the voices of the system, through Windows PowerShell · macOS: say · Linux: espeak-ng, when it is installed.
"""
import os, re, shutil, subprocess, sys, threading
import prefs, voice_services

LONGEST = 600                                 # characters; a longer answer is read up to the end of a sentence
WINDOWS = r"""
$ErrorActionPreference = 'Stop'
$text = (New-Object IO.StreamReader([Console]::OpenStandardInput(), [Text.Encoding]::UTF8)).ReadToEnd()
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$kind = [Windows.Media.SpeechSynthesis.SpeechSynthesizer, Windows.Media.SpeechSynthesis, ContentType=WindowsRuntime]
$voice = $kind::AllVoices | Where-Object { $_.Language -like ($env:FORKDIVE_VOICE + '-*') } | Select-Object -First 1
if (!$voice) { exit 3 }
$speaker = New-Object $kind; $speaker.Voice = $voice
$task = [WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' } | Select-Object -First 1
$sound = $task.MakeGenericMethod([Windows.Media.SpeechSynthesis.SpeechSynthesisStream]).Invoke($null, @($speaker.SynthesizeTextToStreamAsync($text))).GetAwaiter().GetResult()
$player = New-Object Media.SoundPlayer([IO.WindowsRuntimeStreamExtensions]::AsStreamForRead($sound))
$player.PlaySync()
"""


class NoVoice(OSError):
    """This computer has no voice for the language."""


class Switched(OSError):
    """The chosen service failed, so the computer's own voice read the answer. Holds what went wrong."""


def language(text, usual):
    """Answers follow the language of the request, not of the interface: letters only Turkish has decide."""
    return "tr" if re.search("[ğışĞİŞ]", text) else usual


def spoken(text):
    """The text as it should be heard: addresses by their site only, no signs that would be read out, not too long."""
    text = re.sub(r"https?://(?:www\.)?([^/\s]+)\S*", r"\1", text)
    text = " ".join(re.sub(r"[*_`#|<>]+", " ", text).split())
    if len(text) <= LONGEST: return text
    cut = text[:LONGEST]
    end = max(cut.rfind(x) for x in (". ", "! ", "? "))
    return cut[:end + 1] if end > 0 else cut.rsplit(" ", 1)[0]


def mac_voice(lang, listing):
    """The first name in the output of "say -v ?" for a language."""
    for line in listing.splitlines():
        m = re.match(r"(.+?)\s+([a-z]{2,3})[_-]\w+\s+#", line)
        if m and m[2] == lang: return m[1]
    raise NoVoice(lang)


def command(lang):
    """(command, extra environment) that reads UTF-8 text from its input."""
    if sys.platform == "win32":
        exe = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), r"System32\WindowsPowerShell\v1.0\powershell.exe")
        return [exe, "-NoProfile", "-NonInteractive", "-Command", WINDOWS], {"FORKDIVE_VOICE": lang}
    if sys.platform == "darwin":
        listing = subprocess.run(["/usr/bin/say", "-v", "?"], capture_output=True, encoding="utf8", timeout=20).stdout
        return ["/usr/bin/say", "-v", mac_voice(lang, listing), "-f", "-"], {}
    exe = shutil.which("espeak-ng") or shutil.which("espeak")
    if not exe: raise NoVoice(lang)
    return [exe, "-v", lang, "--stdin"], {}


def speaker():
    """Where the sound of a service goes."""
    import sounddevice
    return sounddevice.RawOutputStream(samplerate=voice_services.RATE, channels=1, dtype="int16")


class Voice:
    """One answer at a time: a new one, or stop(), cuts the one before. ended(error) comes from another thread."""
    def __init__(self, ended=lambda error: None):
        self.ended, self.lock, self.turn, self.proc = ended, threading.Lock(), 0, None
        self.talking = False

    def say(self, text, lang):
        self.stop()
        text = spoken(text)
        if not text: return False
        with self.lock: turn, self.talking = self.turn, True
        threading.Thread(target=self._say, args=(turn, text, language(text, lang)), daemon=True).start()
        return True

    def _serve(self, turn, text, lang):
        """Read with the chosen service. An error if it could not begin; then the computer reads instead."""
        s = prefs.load(); found = voice_services.pick(s["voice_service"], s["voice_id"])
        if not found: return False, None      # the computer was chosen, or no service has a key
        service, value, voice_id = found
        begun = False
        try:
            with voice_services.speech(service, value, voice_id, text, lang) as sound:
                left = b""
                with speaker() as out:
                    while turn == self.turn and (block := sound.read(4096)):
                        block = left + block; even = len(block) & ~1; left = block[even:]
                        if turn != self.turn: break
                        out.write(block[:even]); begun = True
                    if turn != self.turn: out.abort()
            if begun or turn != self.turn: return True, None
            return False, OSError(voice_services.NAMES[service] + ": no sound")
        except Exception as e:                # network, sound card: PortAudio's errors have no common base with the others
            return begun, e

    def _say(self, turn, text, lang):
        served, error = self._serve(turn, text, lang)
        if not served and turn == self.turn: error = self._read(turn, text, lang) or (Switched(error) if error else None)
        with self.lock:
            if turn != self.turn: return      # cut by stop() or a newer answer, which speaks for itself
            self.talking = False
        self.ended(error)

    def _read(self, turn, text, lang):
        """Read with the computer's own voice; an error, or None."""
        error = None
        try:
            args, env = command(lang)
            flags = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}
            with self.lock:
                if turn != self.turn: return None
                p = self.proc = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env={**os.environ, **env}, **flags)
            p.communicate(text.encode("utf8"), timeout=180)
            if p.returncode: error = NoVoice(lang) if p.returncode == 3 and sys.platform == "win32" else OSError(f"exit code {p.returncode}")
        except (OSError, subprocess.SubprocessError) as e:
            error = e
        with self.lock:
            if turn == self.turn:
                if self.proc and self.proc.poll() is None: self.proc.kill()
                self.proc = None
        return error

    def stop(self):
        with self.lock:
            self.turn += 1; self.talking = False; p, self.proc = self.proc, None
        if p and p.poll() is None: p.kill()
