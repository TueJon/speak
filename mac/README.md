# Speak for macOS

[← Speak](../README.md)

A menu bar app (macOS 14.4 or later) around the same `transcribe.py`, config, vocabulary and history as on Linux.

| Shortcut | Action |
|---|---|
| **⌃⌥D** | Start; press again to stop and paste |
| **⌃⌥⇧D** | Discard the recording, or cancel the transcription |

Not Ctrl+Alt+Space: macOS uses that to switch the keyboard layout. Set `"mac_shortcut": "ctrl+alt+space"` in
`~/.config/speak/config.json` for another one, then restart Speak.

## Install

```bash
brew install whisper-cpp                 # the local engine
brew install --cask blackhole-2ch        # the call microphone; restart the Mac afterwards
mac/build.sh --install                   # needs Xcode or its command line tools
```

The first dictation downloads the speech model (1.6 GB, once), unless another whisper.cpp tool already has it.

Allow the microphone, notifications and Accessibility (for the paste) when macOS asks. Then choose **BlackHole 2ch**
as the microphone in Discord, Zoom, Teams, Meet … and run **Test call muting** in Speak's menu.

The build is signed ad hoc, so macOS forgets the permissions after a rebuild. `SPEAK_SIGN_IDENTITY="…"` signs with your
own certificate. macOS calls an app signed with a revoked certificate malware; check yours first.

## How calls are muted

On Linux, Speak mutes the microphone streams of other apps. macOS has no such per-app mute. So calls listen to a virtual
microphone, [BlackHole](https://github.com/ExistentialAudio/BlackHole), and Speak passes your voice on to it. While you
dictate, Speak sends silence there and records the real microphone itself. You still hear the call.

- **Speak has to run during calls**, otherwise BlackHole is silent and nobody hears you. Turn on *Open at login*.
- An app that uses the real microphone cannot be muted. Speak lists it in the menu and warns when you start dictating.
- The real microphone is only open while a call listens or you dictate.

## Not ported

Live transcription, the settings and statistics windows, engine comparison, plugins (`hooks.d`) and `speak update`.
Settings without a menu entry work in `config.json`.
