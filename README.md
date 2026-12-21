# Speak

Press a shortcut, speak, press it again: the text lands at your cursor, in any app,
terminals included. A dictation app for **GNOME** on Wayland or X11, on Ubuntu, Fedora,
Debian, Arch, openSUSE and others.

<p align="center">
  <img src="docs/screenshots/dictate.png" width="32%" alt="Dictate page with history">
  <img src="docs/screenshots/statistics.png" width="32%" alt="Statistics page with a chart">
  <img src="docs/screenshots/settings.png" width="32%" alt="Settings with engines and live transcription">
</p>

- **Accurate** in German, English and mixed technical talk, with OpenAI GPT-Transcribe
  and your own vocabulary. Gemini, ElevenLabs, Soniox and Deepgram step in if it fails.
- **Live transcription**: the text appears in the top bar while you speak and is ready
  about 0.3 s after you stop.
- **Private if you want**: Cohere Transcribe 2 runs on your own computer (GPU or CPU),
  offline, as the last fallback or for everything.
- **Discard** a recording with one shortcut; nothing is sent.
- **A proper app**: setup assistant, engines and models, API keys, microphone choice,
  vocabulary, history, a comparison of the engines on your voice, and statistics with
  minutes, words, estimated cost and tokens.
- **Plays well with calls**: other apps' microphones are muted while you dictate.

## Install

```bash
curl -fsSL https://raw.githubusercontent.com/TueJon/speak/main/get.sh | bash
```

Works on Ubuntu, Debian, Fedora, Arch and openSUSE (apt, dnf, pacman, zypper). It asks
for sudo once, only to install missing system packages, then installs Speak for your
user in `~/.local`. Ubuntu has no curl by default: `sudo apt install curl` first. On
Arch, run `sudo pacman -Syu` first. Fedora without RPM Fusion gets `ffmpeg-free`.

```bash
speak update      # the latest release; prints the old and the new version
speak version
```

The 2.4 GB local model downloads when you choose it in the app, with a progress bar. To
fetch it during the install: `curl -fsSL …/get.sh | bash -s -- --with-model`. `--cpu`
keeps the local model off the GPU, `--gpu` undoes that.

From a git checkout: `./install.sh` (same options), and `git pull --ff-only` plus
`./install.sh --update` (or `speak update`) to update. Needs Python 3.10+. Until December
2026 this app was called whisper-dictate; the installer moves such an install over.

The first start opens a short setup: pick an engine and paste its API key (or choose
the private local model), check the microphone, done.

### Desktops

| Desktop | Dictate | Paste at the cursor | Shortcuts set up by the installer | Top-bar icon |
|---|---|---|---|---|
| GNOME (Wayland, X11) | yes | yes | yes | yes, with the AppIndicator extension (preinstalled on Ubuntu) |
| KDE Plasma, Sway, Hyprland and others | yes | X11: yes; Wayland: the text goes to the clipboard | no, the installer prints what to bind | where the desktop shows tray icons |

On other desktops, bind `~/.local/bin/speak` (start/stop) and `~/.local/bin/speak cancel`
(discard) yourself. KDE: System Settings → Keyboard → Shortcuts → Add New → Application →
Speak, then give its actions a key. Sway: `bindsym Ctrl+Alt+space exec ~/.local/bin/speak`.
Hyprland: `bind = CTRL ALT, space, exec, ~/.local/bin/speak`.

## Use

| Shortcut | Command | |
|---|---|---|
| **Ctrl+Alt+Space** | `speak` | Start; press again to stop and paste |
| **Ctrl+Shift+Alt+Space** | `speak cancel` | Throw the recording away, or stop a running transcription |
| | `speak app` | Open the window |

Change the shortcuts with `SHORTCUT='<Super>r' CANCEL_SHORTCUT='<Shift><Super>r' ./install.sh`
or in Settings → Keyboard; the top-bar menu and the window show the current ones. Ctrl+Alt+D is taken by GNOME's "show desktop".

**Discard** plays two falling notes and leaves nothing behind. While recording, nothing
is sent anywhere. During the transcription it stops the request and pastes nothing; a
cloud engine that already got the clip may still bill it. The top-bar menu and the window
show Discard while either is running.

A keyboard's own dictation key can follow both shortcuts: let it send Ctrl+Alt+Space
(Solaar on a Logitech keyboard: `KeyPress` action); with Shift held, GNOME then sees
Ctrl+Shift+Alt+Space and discards. Solaar cannot read Shift itself on Wayland.

"Paste automatically" in the top-bar menu or in Settings turns the paste off; the
text then only goes to the clipboard.

**Live transcription** (top-bar menu and Settings, off by default) streams the
recording to Soniox v6 real-time ($0.12 per hour) or OpenAI GPT-Live-Transcribe ($0.017
per minute) while you speak. The panel shows the end of the text so far, and the final
text is ready about 0.3 s after the stop press instead of 1–5 s. The recording still goes
to a file first, so a failed stream costs nothing but time: the file is then transcribed
the usual way. Live engines do not see the whole clip at once and may punctuate a little
differently; the Compare page and the history show which engine wrote what.

**Mute other apps while recording** (on by default, same places): while you dictate,
every other app that has the microphone open, such as
Discord, a browser call or a recorder, hears silence, and you still hear them. speak
mutes those apps' own audio streams, like the per-app mute in the sound settings, and
unmutes exactly those afterwards; the microphone itself is not touched, so speak still
hears you. Apps show no mute icon, a mute you set yourself is kept, and an app that
opens the microphone during the recording is not muted. PipeWire remembers a mute per
app; if a muted app closes its stream during the recording, speak resets that memory, so
the app's next stream is not muted. speak's own recorder ("Speak") stays out of it.

## Plugins

Every executable in `~/.config/speak/hooks.d/` runs as `<plugin> start dictate` right
before the microphone opens and `<plugin> stop dictate` right after it closes, for
example to pause music. Plugins run in name order after the
built-in mute, get 3 seconds each, and a failing one is only logged to
`$XDG_RUNTIME_DIR/speak/hooks.log`.

```bash
mkdir -p ~/.config/speak/hooks.d
printf '#!/bin/sh\n[ "$1" != start ] || playerctl pause\n' > ~/.config/speak/hooks.d/pause-music
chmod +x ~/.config/speak/hooks.d/pause-music
```

## Cloud engines

Add, test and remove API keys in **Settings → API keys**, or in a terminal:

```bash
speak --configure openai   # or gemini, elevenlabs, soniox, deepgram, local
```

Keys are stored in `~/.config/speak/config.json` (mode 0600). To keep a key in an existing env file, set `<NAME>_FILE` in that config
instead, for `OPENAI_API_KEY`, `GEMINI_API_KEY`, `ELEVEN_API_KEY`, `SONIOX_API_KEY` or
`DEEPGRAM_API_KEY`. Without a choice everything stays local.

The chosen engine comes first. If it fails, the others with a key follow in the order
OpenAI, Gemini, ElevenLabs, Soniox, Deepgram, then the local model. A dropped
connection is retried once; two unreachable providers in a row count as offline.
`last-run.log` says why an engine was skipped, the history shows which one was used.

Each clip and the vocabulary go to the chosen provider, and to the next one only after
a failure. Clips over 10 minutes and silent clips are never sent. OpenAI costs $0.0045 per minute
([pricing](https://developers.openai.com/api/docs/pricing#transcription-models)),
Gemini about $0.0032 ([pricing](https://aistudio.google.com/docs/pricing)).

Settings → Models takes another model name per provider; empty means the default.

Dictated text is kept in `~/.local/state/speak/history.jsonl` (last 200
entries, mode 0600; "Clear" in the window deletes it). Audio is deleted right
after transcription. The statistics page reads `usage.jsonl` next to it: one line per
transcription with time, engine, length, word and character counts, the wait after the
stop press, and what the provider reported (OpenAI and Deepgram: billed seconds; Gemini:
input and output tokens). It holds no text and is kept until you delete it.

| Environment variable | Default | Meaning |
|---|---|---|
| `SPEAK_BACKEND` | saved choice, else `local` | The first engine, or `local` for no cloud at all |
| `SPEAK_LANG` | German and English | Force one language, e.g. `de` |
| `SPEAK_CLOUD_TIMEOUT` | 12–120 s by clip size | Per engine; then the next one takes over |
| `SPEAK_PASTE_KEY` | `shift+insert` | Paste keystroke |

## Why these models

Word error rate, measured 17 December 2026 with this repo's settings:

| Model | Dictation set | FLEURS German |
|---|---|---|
| GPT-Transcribe + vocabulary | **0.5 %** | 3.5 % |
| Gemini Transcribe 1 + vocabulary | 1.1 % | 3.4 % |
| Soniox v6 + vocabulary | 1.9 % | 3.6 % |
| Cohere Transcribe 2 (local, Q8) | 2.2 % | 3.0 % |
| ElevenLabs Scribe v3 + vocabulary | 3.8 % | **2.9 %** |
| Whisper large-v3 (the previous engine) | 4.3 % | 4.9 % |
| Deepgram Nova-3 + vocabulary | 4.3 % | 8.7 % |

The dictation set is 24 short sentences with an Austrian accent and English tech
terms, spoken by OpenAI's text-to-speech, which may favour OpenAI's model. FLEURS
is 100 clips of read German. With samples this small, differences under about two
points are noise. Use the Compare page for your own voice.

## How it works

```
speak            toggle: mute_mics.py + plugins -> ffmpeg records -> transcribe.py -> clipboard -> Shift+Insert
                 (live mode: live.py streams the growing file meanwhile and hands over the text)
speak-indicator  top-bar icon, polls the state file
speak-app        window, runs the same commands and reads the same files
transcribe.py    cloud engines, local model server, history, usage, comparison
live.py          streaming engines (Soniox, OpenAI Realtime) for live mode
```

State and the recording live in `$XDG_RUNTIME_DIR/speak/` (tmpfs).

### Design notes (non-obvious decisions)

- **Paste = Shift+Insert, on clipboard *and* primary.** GNOME 49 Wayland
  has no usable focused-window API (`Introspect` is `AccessDenied`, xdotool
  can't see Wayland-native terminals), so per-app key selection isn't
  possible. Shift+Insert is the one paste key that works both in VTE
  terminals (which paste the *primary* selection) and in GTK/Qt/LibreOffice/
  JetBrains apps (which paste the *clipboard*) — so the text is put on both.
- **Clipboard paste, not key-typing.** Typing key codes would mangle the Austrian QWERTZ layout; `wtype` needs the virtual
  keyboard protocol that GNOME/Mutter does not implement. Clipboard paste
  is the only layout-safe route.
- **`press_keys.py` sends the paste keys to mutter over D-Bus** (its private
  RemoteDesktop interface, so a GNOME upgrade can break it). ydotool 1.x needs a
  daemon, and a short-lived uinput keyboard was gone before mutter had opened it.
  GNOME shows its screen-sharing icon for a moment. X11 uses `xdotool`.
- **Lock fd is closed (`9>&-`) on every backgrounded child.** bash fds
  from `exec N>` are inherited and are *not* close-on-exec, so `ffmpeg`/
  `wl-copy`/`paplay` would otherwise keep the `flock` held and wedge
  every later press as “busy”.
- **No `setsid` for the recorder.** Under job control `setsid` may fork,
  making `$!` the wrong PID so the recorder can never be stopped. A
  GNOME-spawned script has no controlling tty, so a plain `&` already
  lets `ffmpeg` outlive the script; STOP escalates SIGINT→TERM→KILL and
  sweeps strays so a recorder can never run away.
- **The local model runs in its own server process.** Loading takes 5–12 s, so
  `transcribe.py --serve` keeps it warm and exits after 10 idle minutes to free
  the GPU memory. It starts with the recording when the clip will need it.
- **Live mode reads the WAV while ffmpeg writes it** (`-flush_packets 1`) instead of
  sharing a pipe, so a network failure can never break the recording; the file path is
  the fallback. After the stop press live.py finalizes the stream, writes the text and
  exits without waiting for a polite WebSocket close, which alone took 1.5 s.
- **A discard press during the transcription does not wait for the lock.** The stop
  press holds it until the paste, so the discard press marks the run as cancelled and
  sends SIGTERM to `transcribe.py`; the stop press checks that mark before the upload and
  before the paste.
- **Indicator is a separate polling daemon, not driven by the wrapper.**
  A persistent panel item needs a long-lived process with a GLib loop;
  the short-lived toggle script can't host one. Coupling them (signals/
  socket) would risk wedging the hot paste path, so the wrapper only
  writes a one-word state file and the daemon polls it (250 ms). GNOME
  Wayland has no client window positioning and Mutter implements no
  layer-shell, so an overlay window is out — an AppIndicator/SNI tray
  item (via the GNOME extension) is the only robust top-bar option, and
  it needs no logout once the extension is active.

## Troubleshooting

- **Nothing pastes:** see `~/.local/share/speak/last-run.log`. The text is on the clipboard either way.
- **Local model fails:** see `~/.local/share/speak/local.log`;
  `./install.sh --cpu` avoids the GPU.
- **"Nothing heard":** the default microphone delivered silence.
- **No top-bar icon:** enable the AppIndicator extension:
  `gnome-extensions enable ubuntu-appindicators@ubuntu.com`.

Tests: `python3 -m unittest discover -s tests`

## Uninstall

```bash
pkill -f speak-indicator
rm -f ~/.local/bin/speak{,-indicator,-app}
rm -f ~/.config/autostart/speak-indicator.desktop
rm -f ~/.local/share/applications/at.jonastuechler.Speak.desktop
rm -rf ~/.local/share/speak ~/.config/speak ~/.local/state/speak
rm -f ~/.local/share/icons/hicolor/{scalable/apps/at.jonastuechler.Speak.svg,symbolic/apps/at.jonastuechler.Speak.statistics-symbolic.svg} ~/.local/share/metainfo/at.jonastuechler.Speak.metainfo.xml
# then remove the Speak entries in Settings → Keyboard → Keyboard Shortcuts
```

## Contributing and license

Bug reports and tested pull requests are welcome, see [CONTRIBUTING.md](CONTRIBUTING.md) and the
[changelog](CHANGELOG.md); planned work is in the [roadmap](ROADMAP.md). MIT licensed. Made by [Jonas Tüchler](https://jonastuechler.at)
(mail@jonastuechler.at).
