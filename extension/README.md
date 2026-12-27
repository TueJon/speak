# The bubble at the text cursor

A GNOME Shell extension that replaces the top-bar icon and the notifications with one bubble where the text will land.

| Moment | What it shows |
|---|---|
| Recording, live | a level meter and up to three lines of text; words stay where they are, full lines roll up, words that may still change are dimmer |
| Recording, file mode | the last three seconds as a waveform, and the time |
| Muted, or no sound | the bubble turns yellow, with *Unmute* or *Sound settings* |
| Transcribing | moving bars, the live text dimmed |
| Pasting | the words leave, a lit cursor flies from the bubble into the text cursor of the app |
| Pasted | it closes to a circle, draws a check mark and is gone after 0.6 s |
| Anything wrong | the message in words, with *Open Speak* |

Point at it for *Discard* and *Stop and paste*. It never takes the keyboard.

`install.sh` copies it for the GNOME versions in `metadata.json`. To try a change on your own desktop, run `./install.sh --update` and
log out and in: GNOME on Wayland loads the code of an extension only at login.

## How it works

- Apps report the text cursor to the Shell through the input method, the way the popup of an Asian keyboard finds its
  place. An app that does not report it gets the bubble at the bottom centre. It goes above the cursor if there is no room.
- The extension only watches files: `state`, `live.txt`, `silent` and `message` in the runtime folder, and the growing
  recording for its loudness. Dictation works the same without it.
- While it runs, its Shell's PID is in the file `overlay`. `speak`, `listen.py` and `speak-indicator` then stay quiet. After
  a crash the PID is gone and the notifications are back.

## How it moves

- **One shape.** Everything happens in the same bubble: it grows out of the text cursor, makes room for words, opens for a
  warning, closes to a check mark. Nothing is replaced by something else in another place.
- **Springs, not timed transitions** (`motion.js`). A spring keeps its speed when its goal changes on the way, which happens with
  every word. Large shapes gather speed softly, small steps are quick. A late picture shows where things are by then.
- **Words are pieces of their own** (`caption.js`). They come in one after the other, never move while they are read, and leave with
  their line. The shape opens before a word shows, so nothing is cut off at the edge.
- **One sign** (`wave.js`): the meter, the waveform, the working bars and the check mark are one drawing that turns into the next.
- **The text goes where it belongs.** Right before the paste, `speak` writes the file `pasting`. Only the lit cursor leaves the bubble, no
  words over the text of the app: their font and place there are unknown, and a near miss would look broken.
- "Reduce animation" in GNOME's settings is respected: everything is simply in its place.

## Tests

`tests/overlay_rig.sh python3 tests/overlay_check.py live|muted|places|long` drives it in a private headless Shell with a
real text field and real clicks. It records place, size and opacity in every picture and fails if anything jumps. `film` as a
second word writes the frames; with `RIG_SLOW=8` everything runs eight times slower, enough for a film with 60 pictures per
second without a graphics card. Run at most two at a time: each needs about ten of the 128 inotify instances a user has.

## Open

- Checked in a private Shell with a GTK text field, and in a terminal on a real desktop. Not checked: XWayland apps, fractional scaling.
- The question before a long recording is still a window.
