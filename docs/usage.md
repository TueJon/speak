# Using Speak

[← Speak](../README.md)

| Shortcut | Command | Action |
|---|---|---|
| **Ctrl+Alt+Space** | `speak` | Start; press again to stop and paste |
| **Ctrl+Shift+Alt+Space** | `speak cancel` | Throw the recording away, or stop a running transcription |
| | `speak retry` | Transcribe the recordings that failed again |
| | `speak command` | [Voice commands](commands.md): list, add, test |
| | `speak app` | Open the window |
| | `speak update` | Install the latest release |
| | `speak version` | Print the installed version |

Change the shortcuts with `SHORTCUT='<Super>r' CANCEL_SHORTCUT='<Shift><Super>r' ./install.sh`
or in Settings → Keyboard; the top-bar menu and the window show the current ones. Ctrl+Alt+D is taken by GNOME's "show desktop".

**Discard** plays two falling notes and prevents pasting. In file mode, discarding before
you stop prevents upload. In live mode, audio already streamed has reached the provider.
Cancelling during transcription stops the request, but the provider may still bill it.
The top-bar menu and the window show Discard while either is running.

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

### The bubble at the text cursor

On GNOME 50, a small bubble right below the text cursor replaces the top-bar icon and the notifications:

- **While you speak** it shows the microphone level and, in live mode, the last three lines of text; words that may still change
  are dimmer. Without live mode it shows the last seconds as a waveform, and the time.
- **Point at it** for *Discard* and *Stop and paste*. It never takes the keyboard away from your app.
- **When you stop**, the words leave for your text, a check mark appears and the bubble is gone.
- **If something is wrong**, it says so in words, with a button such as *Unmute* or *Open Speak*.

The first install switches it on; GNOME loads it when you log out and in. **Settings → Output → Bubble at the text cursor** brings
the top-bar icon and the notifications back. If an app does not tell where its text cursor is, the bubble is at the bottom of the
screen; `"overlay_place": "bottom"` in `~/.config/speak/config.json` always puts it there. GNOME's "Reduce animation" is respected.

### Dictate again while the last clip is transcribed

Press the shortcut again right after you stopped: the next recording starts while the last clip is still transcribed, as
often as you like. The texts arrive in the order you spoke them.

- **The last text has not been pasted yet** (it is still on its way, no text field had the focus, or "Paste automatically"
  is off): the new one is added to it as a new paragraph, and one paste brings both.
- **It has been pasted**, by Speak or by you: the new one is pasted on its own and is a clipboard entry of its own.

An unpasted text waits for one minute after your last dictation; copying something else ends that, too. Speak sees a paste
on Wayland with wl-clipboard; on X11 a text on the clipboard counts as pasted. *Discard* drops the running recording first,
then the newest clip on its way.

### When a transcription fails

Speak tries the chosen engine, then every other cloud engine with a key, then the local model
([order and limits](engines.md)). If all of them fail, a notification says so and the recording is kept. It appears
under **Not transcribed yet** in the window, and the top-bar menu shows the number. *Try again* transcribes it and puts
the text into the history and on the clipboard; you can also play or delete it, or run `speak retry`.

The recording is written to disk while you speak (`~/.local/state/speak/recordings/`), so one that a crash or a reboot
cut off is recovered the next time Speak starts. *Discard* deletes it at once.

**Settings → Recordings** chooses what is kept (*Only failed ones* or *All*) and for how long (1, 7, 30 or 90 days, or
until you delete it). With *All*, the history can play each dictation or transcribe it again. An hour of speech takes
about 115 MB.

### When the microphone is muted

If Speak records but hears nothing, a notification says so while you still talk: after 2 seconds without any signal (a
muted microphone), after 5 seconds without speech, and after 8 seconds if the signal disappears later. Click it away, or
unmute: it closes by itself as soon as Speak hears you or the recording ends.

### Long recordings

From 10 minutes on, Speak asks before it transcribes, so a forgotten stop press costs nothing: the dialog shows the
length, the engine, an estimated price and how long it will take. You can transcribe, use the local model for free, keep
the recording for later or discard it. Without an answer within 5 minutes it is kept, not transcribed. While you still
record, a reminder shows up at that length and each time it has doubled, and live transcription stops streaming there; the
whole recording is then transcribed after your OK. *Try all again* and `speak retry` leave long recordings out; start them
one by one. **Settings → Recordings → Ask before transcribing** changes the length or switches the question off.

### Space before the text

Dictate a second sentence right behind the first and Speak puts the missing space in between; behind a space, a line break
or an opening bracket it adds none. It reads the character at the cursor through the desktop's accessibility interface and
neither stores nor sends it. Many browsers and Electron apps do not tell; there, Speak adds the space if your last
dictation went into the same window within 3 minutes. **Settings → Output → Space before the text** switches it off.

For a safety net without internet, download the local model in Settings → Engine.

**Sounds** (Settings → Output): *Classic* plays the desktop's own sounds when you start, stop, finish and
discard; *Subtle* plays Speak's own shorter, quieter set; *Off* is silent, and the notifications still show. The
volume goes from 25 to 100 %; *Listen* plays the set once.

**Mute other apps while recording** (on by default, same places): while you dictate,
every other app that has the microphone open, such as
Discord, a browser call or a recorder, hears silence, and you still hear them. speak
mutes those apps' own audio streams, like the per-app mute in the sound settings, and
unmutes exactly those afterwards; the microphone itself is not touched, so speak still
hears you. Apps show no mute icon, a mute you set yourself is kept, and an app that
opens the microphone during the recording is not muted. PipeWire remembers a mute per
app; if a muted app closes its stream during the recording, speak resets that memory, so
the app's next stream is not muted. speak's own recorder ("Speak") stays out of it.
