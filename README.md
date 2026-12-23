<p align="center"><img src="public/icon.svg" width="96" alt=""></p>
<h1 align="center">Forkdive</h1>
<p align="center">Hold a key, say what you want, and it does it on your computer.<br>Free and open source, for Windows, macOS and Linux.</p>
<p align="center">
  <a href="https://github.com/delphierohikmet/forkdive/releases/latest"><img alt="Latest release" src="https://img.shields.io/github/v/release/delphierohikmet/forkdive"></a>
  <a href="https://github.com/delphierohikmet/forkdive/actions/workflows/build.yml"><img alt="Build" src="https://github.com/delphierohikmet/forkdive/actions/workflows/build.yml/badge.svg?branch=main"></a>
  <a href="LICENSE"><img alt="MIT licence" src="https://img.shields.io/github/license/delphierohikmet/forkdive"></a>
</p>

Say "open Paint" or "go back to the YouTube tab". Forkdive looks at the screen, then moves the real mouse, types and opens apps until the job is done. It runs on the ChatGPT or Claude plan you already have, through the Codex CLI or Claude Code.

> **Language:** the interface is in English and Turkish. Speech is understood in Turkish only for now; other languages are first on the [roadmap](ROADMAP.md), and a good place to help.

## Install

| System | Download | Needs |
|---|---|---|
| Windows | [Installer](https://github.com/delphierohikmet/forkdive/releases/latest/download/Forkdive-windows-x64.exe) | Windows 10 (2004) or 11, x64 |
| macOS | [Disk image](https://github.com/delphierohikmet/forkdive/releases/latest/download/Forkdive-macos-arm64.dmg) | macOS 14 or newer, Apple silicon |
| Ubuntu, Debian | [.deb](https://github.com/delphierohikmet/forkdive/releases/latest/download/Forkdive-linux-x86_64.deb) | x64, glibc 2.39 (Ubuntu 24.04) or newer |
| Other Linux | [AppImage](https://github.com/delphierohikmet/forkdive/releases/latest/download/Forkdive-linux-x86_64.AppImage) | the same |

1. Install the [Codex CLI](https://github.com/openai/codex) or [Claude Code](https://code.claude.com) and sign in. Forkdive uses that sign-in and stores no keys.
2. Install Forkdive and start it. The first start downloads a speech model once: 190 MB, or 574 MB on a computer with a supported graphics card.
3. Hold **F8**, talk, and let go. You can also type in the bar. Simple requests such as "scroll down", "next tab" or "open Paint" run at once, without the model. Change the key, the model and the speed in Settings.

The installers are not signed yet, so your system warns you:

- **Windows:** choose *More info*, then *Run anyway*.
- **macOS:** open *System Settings > Privacy & Security* and choose *Open Anyway*. Then allow Accessibility, Screen Recording, Input Monitoring and Microphone.

## Stay in control

- Press **Esc** twice, or the Stop button, to stop.
- Touch the mouse or keyboard and Forkdive waits for you, then goes on from a fresh look at the screen.
- Speak again while it works to change its course.
- Forkdive reads its answers aloud and does not listen while it talks. Turn it off with *Read answers aloud* in the menu of the tray icon. **Esc** twice or the talk key cuts it.
- The voice comes from Cartesia or ElevenLabs when you have a key: enter it under *Voice for answers…* in the same menu, or set `CARTESIA_API_KEY` or `ELEVENLABS_API_KEY`. With both, Cartesia reads. Without a key the voices of your computer read.

On Wayland the desktop does not let apps see your mouse and keyboard, so only the Stop button works there.

On Windows, Forkdive reads the name of a button before it presses it. If it sends, posts, buys, deletes or uninstalls, it asks you, and goes on only after your yes. It cannot read every button, such as those in games or icons without a name. There, and on macOS and Linux, it relies on what it tells the model: do not spend money, delete data, message people or change account settings. That is an instruction, not a lock. Watch it while it works.

## Privacy

| Stays on your computer | Goes to OpenAI or Anthropic, through your own account |
|---|---|
| The recording of your voice | Your request, as text |
| Your settings and recent requests | Pictures of your screen while a request runs |
| Your sign-in | The names of open windows and tabs, and a summary of your last requests |

With a Cartesia or ElevenLabs key, unless you choose the voice of the computer, the text of the answers that are read goes to that service, through your own key. A key you enter stays on your computer; Windows encrypts it, on macOS and Linux it is in a file only you can read.

There is no Forkdive account, server or telemetry. Screenshots are not saved.

Once a day Forkdive asks GitHub for the number of the latest version, and tells you when there is a newer one. Nothing about you is sent, and nothing is installed by itself. Turn it off with *Look for new versions* in the menu of the tray icon.

## How it works

```
 interface  <-- local socket -->  core  <-- stdin/stdout -->  engine  -->  Codex CLI or Claude Code
                                   |
                                speech (whisper.cpp)
```

| Part | Source | Job |
|---|---|---|
| Interface | [`ui-winui/`](ui-winui) (WinUI 3) on Windows, [`desktop/qtui/`](desktop/qtui) (Qt) elsewhere | The bar and Settings |
| Core | [`desktop/forkdive.py`](desktop/forkdive.py) | Shortcuts, microphone, the marks beside the pointer |
| Engine | [`desktop/eyes.py`](desktop/eyes.py), [`desktop/hands.py`](desktop/hands.py) | Looks at the screen, asks the model, uses the mouse and keyboard |
| Systems | [`desktop/osal/`](desktop/osal) | The code for Windows, macOS, X11 and Wayland |
| Speech | [`desktop/speech.cpp`](desktop/speech.cpp) | Turns speech into text in its own process |

The messages between the parts are in [`desktop/PROTOCOL.md`](desktop/PROTOCOL.md). The model answers with one short command per line, such as `click 512 300` or `type hello`. Each line runs as soon as it is complete, while the model is still writing.

## Take part

Bug reports, translations, testing on your desktop and code are all welcome. Read [CONTRIBUTING.md](CONTRIBUTING.md) to build it, and [ROADMAP.md](ROADMAP.md) for what comes next. Ask anything in [Discussions](https://github.com/delphierohikmet/forkdive/discussions).

## Credits

Built with [whisper.cpp](https://github.com/ggml-org/whisper.cpp) (MIT), [Qt for Python](https://doc.qt.io/qtforpython-6/) (LGPL) and [WinUI 3](https://github.com/microsoft/microsoft-ui-xaml). `desktop/freefall/` comes from [Freefall](https://github.com/walidboulanouar/freefall) ([MIT](desktop/FREEFALL-LICENSE)).

Forkdive is [MIT licensed](LICENSE). It is not affiliated with OpenAI, Anthropic, Microsoft or Apple.
