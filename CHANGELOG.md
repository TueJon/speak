# Changelog

## 1.6.0 (2026-12-27)

- **A bubble at your text cursor** (GNOME 50). It shows what Speak hears where you are writing: the live text word by word, or the
  waveform, then the text on its way into the app and a check mark. Warnings and errors appear there too, with the button
  that helps. It replaces the top-bar icon and the notifications; Settings → Output switches back. It appears after you log
  out and in once.
- **Fix**: a full `/tmp` no longer keeps a finished text off the clipboard ("Clipboard failed").

## 1.5.0 (2026-12-27)

- **Dictate again at once.** Something comes to mind right after you stopped? Press the shortcut again; the last clip is
  transcribed meanwhile. The texts arrive in the order you spoke them. If the last text has not been pasted anywhere yet,
  the new one is added to it as a new paragraph; otherwise it is a clipboard entry of its own.
- Speak says when it could not paste a text because no text field had the focus.

## 1.4.0 (2026-12-27)

- **Voice commands.** Start a dictation with a phrase you chose and Speak runs your script instead of pasting, in a new
  terminal tab or window or in the background; what you say after the phrase is its input. Settings → Voice commands, or
  `speak command` for scripts and coding agents.
- **Says when it hears nothing.** If the microphone is muted or sends no sound, a notification appears while you are
  still recording, and closes by itself once Speak hears you.
- `AGENTS.md` for people and coding agents who work on Speak, with every place a change has to reach.

## 1.3.0 (2026-12-22)

- **Gemini through Vertex AI.** With `GEMINI_VERTEX_PROJECT` in the config, Gemini uses your gcloud login and bills that
  Google Cloud project instead of needing an API key.

## 1.2.0 (2026-12-22)

- **Asks before long recordings.** From 10 minutes on (Settings → Recordings), a dialog shows length, engine, estimated price
  and time before anything is transcribed; live transcription stops streaming there, and reminders say that Speak is still
  recording.
- **Space before the text.** A dictation that lands right behind a word or a sentence gets the missing space.

## 1.1.1

- **Fix**: an app that reopened the microphone while you dictated (for example a WhatsApp voice message in Chrome) stayed
  muted afterwards, in every later recording too. Speak now unmutes streams that an app it muted opened meanwhile.

## 1.1.0

A failed transcription no longer costs you what you said.

- **Recordings survive.** If every engine fails, the recording is kept instead of deleted. The window lists it under
  *Not transcribed yet* with Try again, Play and Delete; the top-bar menu shows the number; `speak retry` does it in a
  terminal. Recordings are written to disk, so one cut off by a crash or a reboot is recovered.
- **Settings → Recordings**: keep only failed ones (default) or all, for 1, 7, 30 (default) or 90 days or until deleted.
  With *All*, the history can play a dictation or transcribe it again.
- **More robust fallback.** Clips over 10 minutes no longer skip the cloud: they go to the engines that take them. An
  unexpected error or an empty answer hands the clip to the next engine. The local model runs on the CPU if the graphics
  card fails, and long clips get enough time. Without a local model, passing errors get a second round instead of a wait
  for a 2.4 GB download.
- **Says what is wrong.** No credits left, spending limit reached, key rejected, rate limit, service down or no
  connection: shown next to the engine in Settings with a link to the right page, in the history, and for problems only
  you can fix as a banner and a notification once a day, even when another engine took over.
- **Fix**: a history that could not be written (full disk) discarded the finished text.
- **Fix**: an empty result from live transcription discarded the recording; the file is now transcribed as usual.

## 1.0.4 (2026-12-21)

- Sounds can be changed in Settings → Output: Classic (the desktop's sounds), Subtle (Speak's own, shorter and
  quieter) or Off, at 25–100 % volume, with a Listen button.

## 1.0.3 (2026-12-21)

- New icon, **Cadence Night**: three voice bars whose final beat is a glowing text cursor. The top bar uses a matching
  symbolic icon.
- An animated hero at the top of the README: shortcut, live waveform, words appearing at the cursor, pasted.

## 1.0.2 (2026-12-21)

- New icon (replaced in 1.0.3).
- The README is a short visual overview with a diagram; the details moved to guides in `docs/`, and a brand guide is in
  `docs/brand/`. Discard and privacy texts now say plainly that live audio reaches the provider while you speak.

## 1.0.1 (2026-12-21)

- The installer's last line points new users to the app's setup assistant and warns only when `~/.local/bin` is
  missing from `PATH`.
- Shortcut registration copes with an empty answer from `gsettings`.

## 1.0.0 (2026-12-21)

First release as an app.

- **Live transcription**: streams to Soniox v6 real-time or OpenAI GPT-Live-Transcribe while you speak; the top bar
  shows the text, and it is ready about 0.3 s after the stop press. The file path stays the fallback.
- **Discard**: Ctrl+Shift+Alt+Space throws a recording away, or stops a running transcription, with its own sound.
- **App**: setup assistant on first start, settings for engine, live engine, models, API keys (add, test, remove),
  microphone with a level meter, output, shortcuts and vocabulary; a statistics page with dictations, minutes, words,
  estimated cost, tokens or billed minutes per model and a chart; icon, desktop actions, AppStream metadata.
- **Local model on demand**: the 2.4 GB model downloads from the app with a progress bar instead of during install.
- **Fix**: a mute that PipeWire remembered for a closed app could silence later recordings; speak's recorder now stays
  out of that memory and resets it for apps it muted.
- Workbench talk was removed; it belongs to the TWB Workbench.

## Before 1.0

Developed as whisper-dictate: cloud engines with fallback, local Cohere Transcribe 2, vocabulary, history, the
Compare page, plugins, and muting other apps while recording.
