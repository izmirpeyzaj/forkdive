# Messages between the parts

## Interface and core

A local socket named `ForkdiveCore` (`\\.\pipe\ForkdiveCore` on Windows), one JSON object per line, UTF-8. Several clients may connect. When the last one leaves and none returns within 5 seconds, the core stops the running request. Set `FORKDIVE_PIPE` to use another name in tests.

**Core to interface**

| Message | Meaning |
|---|---|
| `{"t":"ui", ...}` | The whole state, sent after every change: `placeholder`, `text`, `mode` (`""` or `"agent"`), `live` (microphone open), `busy`, `note` (show `placeholder` even while busy), `question` (waiting for an answer) |
| `{"t":"level","v":0.42}` | Microphone level from 0 to 1 while listening |
| `{"t":"settings","value":{...},"options":{...}}` | Current settings, and the CLIs and models found. `options` is missing until the search ends. `languages` lists the interface languages. In `value`, `lang` is the language in use (`language` may be `auto`), and `capturing` is true while the core waits for a new talk key |
| `{"t":"show"}`, `hide`, `toggle` | Show or hide the bar |
| `{"t":"peek"}` | Show the bar without taking the focus |
| `{"t":"quit"}` | The core is closing |

**Interface to core**

| Message | Meaning |
|---|---|
| `{"c":"send","text":"open Paint"}` | A request. While one is running, it changes its course |
| `{"c":"voice"}` | Open or close the microphone |
| `{"c":"abort"}` | Stop |
| `{"c":"clear"}` | Forget the conversation |
| `{"c":"settings","value":{"effort":"low"}}` | Save these settings: `brain`, `codex_model`, `claude_model`, `effort`, `cursor`, `language`, `updates` |
| `{"c":"ptt_capture"}` | Use the next key or mouse button as the talk key |
| `{"c":"refresh"}` | Search for CLIs and models again |
| `{"c":"quit"}` | Close Forkdive |

## Core and engine

The engine is a child process (`forkdive --engine`).

- **stdin:** one JSON object per line: `goal` with `text`, `stop`, `clear`, `resume`, `quit`, in the field `c`. `resume` carries on the request that was running when the last engine died; without one it answers `done`.
- **stdout:** one event per line, the kind first: `ready`, `say`, `ask`, `act`, `think`, `paused`, `resumed`, `done`, `stopped`, `error`, `need` (a missing permission), `cut` (a request left unfinished last time, told once), `alive` (every 20 seconds).

If a working engine dies, or says nothing for two minutes, the core starts a new one and sends `resume`. After four crashes in a minute, or five resumes of one request, it gives up.
