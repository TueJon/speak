# Roadmap

Ideas that are planned but not built yet, with what we found out so far. Order is not a promise.

## 1. Clean up the microphone signal: speakers, noise, levels

**Problem.** Without headphones the microphone also hears music, videos or calls from the speakers. Songs with vocals
can end up in the transcript, and noise lowers accuracy.

**Approach, in order of effort.**
1. **Pause media while recording** (MPRIS, like `playerctl pause`, resumed afterwards). Simplest and most reliable fix
   for music. Can be built in as a switch next to "Mute other apps"; today it already works as a plugin in `hooks.d`.
2. **Echo cancellation with the speaker signal as reference.** PipeWire ships WebRTC echo cancellation
   (`libpipewire-module-echo-cancel` with `libspa-aec-webrtc`, also available as `module-echo-cancel` through
   pipewire-pulse). It subtracts exactly what the speakers play from the microphone, which is the "subtract the
   desktop audio" idea, done by a well-tested library. Speak would load it for the chosen microphone and the default
   output when a recording starts (or keep it loaded while the switch is on) and record from the cancelled source.
   WebRTC's noise suppression and gain control come with the same module.
3. **Noise suppression only** (RNNoise through a PipeWire filter chain) for noisy rooms without speaker playback.
4. **Provider options**: OpenAI live has `noise_reduction` (`near_field` / `far_field`); a setting can pass it.

**Check first.** Measure before building: the same spoken text with music (with and without vocals) from the
speakers, transcribed with nothing, with media paused, and with echo cancellation, compared by word error rate. The
models are already robust to steady noise, so the gain may be small except for songs with lyrics.

**Risks.** Echo cancellation adds a little latency and can dull the voice if the reference is wrong (for example a
Bluetooth headset with its own echo handling); it must be off when headphones are used. Loading modules changes the
audio graph, so Speak must clean up after itself, also after a crash.

**Effort.** Pause media: small. Echo cancellation: medium (module lifecycle, device changes, tests, measurement).

## 2. Faster file path

Measured on 2026-12-21: about 2.2 s from stop to paste for a 15 s clip, of which about 1.4 s is local overhead. Options
that keep full quality, worth about 1–1.3 s together: start the paste helper during the transcription, a warm HTTPS
connection opened when the recording starts, hooks off the critical path, FLAC written by the recorder. Live mode
already brings the wait to about 0.3 s.

## 3. More desktops and packaging

- Paste on KDE Plasma and other Wayland desktops through the RemoteDesktop portal (with a restore token, so the
  permission is asked once), with `wtype` or `ydotool` as fallbacks; shortcuts through the GlobalShortcuts portal.
- A Flatpak for Flathub once paste, shortcuts and the tray work through portals.
