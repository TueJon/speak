# Experiment: the bubble at the text cursor

[← Speak](../README.md)

A GNOME Shell extension that replaces the top-bar icon and the notifications with one bubble where the text will land.

| Moment | What it shows |
|---|---|
| Recording, live | a level meter and up to three lines of text; words stay where they are, full lines roll up, words that may still change are dimmer |
| Recording, file mode | the last three seconds as a waveform |
| Muted, or no sound | the bubble turns yellow, with *Unmute* or *Sound settings* |
| Transcribing | moving bars, the live text dimmed |
| Pasted | a check mark for 0.65 s |
| Anything wrong | the message in words, with *Open Speak* |

Point at it for *Discard* and *Stop and paste*. It never takes the keyboard.

**Try it:** `extension/try.sh on`, then log out and in. Back with `extension/try.sh off`.
`"overlay_place": "bottom"` in `~/.config/speak/config.json` puts it at the bottom of the screen.

## How it works

- Apps report the text cursor to the Shell through the input method, the way the popup of an Asian keyboard finds its
  place. An app that does not report it gets the bubble at the bottom centre. It goes above the cursor if there is no room.
- The extension only watches files: `state`, `live.txt`, `silent` and `message` in the runtime folder, and the growing
  recording for its loudness. Dictation works the same without it.
- While it runs, its Shell's PID is in the file `overlay`. `speak`, `listen.py` and `speak-indicator` then stay quiet. After
  a crash the PID is gone and the notifications are back.

## Tests

`tests/overlay_rig.sh python3 tests/overlay_check.py live|muted|places|long` drives it in a private headless Shell with a
real text field and real clicks; `film` as a second word writes the frames. Run at most two at a time: each needs about ten
of the 128 inotify instances a user has.

## Open

- Not tried on a real desktop yet: Chrome, Electron, XWayland apps, terminals, two monitors, fractional scaling.
- The question before a long recording is still a window. Settings have no switch for the overlay yet.
