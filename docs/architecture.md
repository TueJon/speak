# How Speak works

[← Speak](../README.md)

```
speak            toggle: mute_mics.py + plugins -> ffmpeg records -> transcribe.py -> clipboard -> Shift+Insert
                 (live mode: live.py streams the growing file meanwhile and hands over the text)
speak-indicator  top-bar icon, polls the state file
speak-app        window, runs the same commands and reads the same files
transcribe.py    cloud engines, local model server, history, usage, comparison
listen.py        the warning while a recording hears nothing
confirm.py       the question before a long recording is transcribed
commands.py      voice commands: finds the phrase, runs the script; also `speak command`
overlay.py       switches the bubble on and off, and tells whether it runs
extension/       the bubble at the text cursor, a GNOME Shell extension ([how it works](../extension/README.md))
pasted.py        notices whether the text on the clipboard has been pasted
spacing.py       the space between the text at the cursor and the dictation
live.py          streaming engines (Soniox, OpenAI Realtime) for live mode
```

State lives in `$XDG_RUNTIME_DIR/speak/` (tmpfs), recordings in `~/.local/state/speak/recordings/`.

## Design notes (non-obvious decisions)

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
  every later press as “busy”. The same goes for a job's own lock on fd 8.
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
- **The recording outlives every failure.** ffmpeg writes `recordings/current.wav` on disk. `bin/speak` deletes it only
  after a text or a discard; otherwise it renames it to `<start time>.wav` with the reason in a `.txt` next to it. The
  rename is plain shell, so it works even if Python or the venv is broken. A `current.wav` without a running recorder, or a
  `current-<job>.wav` without its job, comes from a crash and is kept the same way (`speak recover`, run by the icon, the
  window and the next recording).
- **The text is handed over before the history is written**, so a full disk cannot turn a finished text into a failure.
- **`spacing.py` starts at the stop press and runs next to the transcription.** Loading AT-SPI and finding the focused text
  takes a few hundred milliseconds; the last look before the paste then takes under 0.1 s. AT-SPI calls stay in its main
  thread, a second thread hands the text over unchanged if an app hangs. gnome-shell is skipped: it answers slowly.
- **A voice command counts as started when its script's own process has taken the job file**, not when a terminal command
  returned. The text travels in that private file and reaches the script as `$SPEAK_TEXT`, never as code. A crash in
  `commands.py` before that point pastes the text as usual.
- **GNOME Terminal gets its tab over D-Bus**, because `gnome-terminal --tab` opens a window when called from outside. The
  focused window's number comes from the order of its windows in AT-SPI; if the counts differ, a window opens instead.
- **Each stop press is a job of its own.** `state.lock` (fd 9) covers only starting and stopping the recorder. The clip then
  moves to `current-<job>.wav`, and its job holds the lock in `jobs/<job>/` (fd 8) until its text is pasted; the kernel frees it
  if the job dies. Before the paste a job waits for the locks of all earlier ones. If its text is ready by then, the folder
  `ready` says so and the earlier job leaves its text there instead of pasting it. Closing that folder is a rename, so a text
  is either handed over or pasted, never both. A voice command never takes part: it runs in its turn.
- **`pasted.py` tells whether a text was pasted.** Wayland has no such event, but wl-copy reads its buffer file for every
  paste, which changes the file's access time. GNOME and clipboard histories read once, within 0.1 s after the copy; the
  watch starts after that. If it cannot watch, the text counts as pasted: a paragraph less is better than a text twice.
- **A long recording is confirmed while the stop press runs**, so the text still lands at the cursor: the dialog
  closes, the focus returns, then the paste follows. Later clips do not wait for the answer. A dialog that dies counts as "keep for later".
- **A discard press during the transcription** marks the newest job as cancelled and
  sends SIGTERM to `transcribe.py`; the stop press checks that mark before the upload and
  before the paste.
- **Indicator is a separate polling daemon, not driven by the wrapper.**
  A persistent panel item needs a long-lived process with a GLib loop;
  the short-lived toggle script can't host one. Coupling them (signals/
  socket) would risk wedging the hot paste path, so the wrapper only
  writes a one-word state file and the daemon polls it (250 ms). GNOME
  Wayland has no client window positioning and Mutter implements no
  layer-shell, so an app cannot place a window at the text cursor; an AppIndicator/SNI tray
  item is the robust option that works on every desktop.
- **The bubble is a Shell extension for the same reason**, and only an addition: it watches the files that Speak writes anyway. While it
  runs, the file `overlay` holds its Shell's PID, and `speak`, `listen.py` and the icon stay quiet. If it crashes, is switched off or does
  not fit a new GNOME version, that PID is gone and the icon and the notifications are back.
- **If `/tmp` is full, wl-copy gets the text as an argument.** It keeps what it reads from stdin in a file there. An argument needs
  no file, but other users of the PC can see it in the process list, so it is only the way out.
