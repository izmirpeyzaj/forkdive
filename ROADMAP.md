# Roadmap

What is planned, in order of importance. It has no dates. Want to take something? Open an issue or say so in an existing one, so that two people do not do the same work.

**Good first task** marks work that needs little knowledge of the rest of the code.

## Now: more people can use it

- [x] **Interface in English and Turkish**, one file per language in `desktop/lang/`, chosen in Settings.
- [ ] **Interface in more languages.** Copy `desktop/lang/en.json` and translate it, no code needed. *Good first task, one language each.*
- [ ] **Speech in other languages.** Whisper supports them, but `desktop/live.py` and `desktop/speech.cpp` ask for Turkish. Add a language choice to Settings and answer in the same language.
- [ ] **Signed installers** for Windows and macOS, so the warnings go away. This needs paid certificates.
- [ ] **Reports from real desktops.** GNOME, KDE, Sway, Hyprland, several monitors, fractional scaling. *Good first task: try it and open an issue with what you saw.*
- [x] **A note when a new version exists**, with a link in the tray menu.
- [ ] **Updates from inside the app.** Safer once the installers are signed.

## Next: safer and more reliable

- [x] **Ask before risky actions, on Windows.** Forkdive reads the button's name and waits for a yes before sending, buying or deleting.
- [ ] **The same on macOS and Linux**, where it still depends on the model's own judgement. `desktop/risk.py` needs `label` and `focused` for them.
- [x] **Check each action.** The screen is compared before and after, and the model is told when a click did nothing.
- [x] **Continue interrupted work.** After a crash the request goes on by itself; after a restart, say "continue".
- [x] **Long jobs.** Progress notes, no 400-turn limit, waiting out a lost connection or a locked screen, and keeping the computer awake.
- [ ] **Stop key on Wayland**, through the GlobalShortcuts portal.
- [ ] **Browser tabs on Linux** through AT-SPI. Windows and macOS already read their names.
- [ ] **A test set of everyday requests** with a score, so that a change can be judged by more than one person's impression.

## Later

- [ ] More models, including ones that run on your own computer.
- [ ] Packages: winget, Homebrew, Flathub, AUR. *Good first task, one package each.*
- [ ] Intel Macs, and ARM on Windows and Linux.
- [x] Spoken answers, with the voices of the computer, ElevenLabs or Cartesia.
- [ ] Drawing on the screen to show where something is, for people who want to learn instead of having it done.

## Not planned

- A Forkdive account, a server in the middle or telemetry.
- Storing API keys.
- Getting around CAPTCHAs, anti-cheat systems or other protection.
