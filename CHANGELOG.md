# Changelog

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
