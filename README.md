<div align="center">

<img src="data/at.jonastuechler.Speak.svg" width="96" alt="Speak icon: three voice bars followed by a glowing text cursor">

# Speak — Dictation for GNOME

**Your voice, at your cursor.**

Press a shortcut to record. Press it again to paste what you said into the app you’re using, including your terminal.

[![Latest release](https://img.shields.io/github/v/release/TueJon/speak?color=285BD4&label=release)](https://github.com/TueJon/speak/releases/latest)
[![Tests](https://github.com/TueJon/speak/actions/workflows/tests.yml/badge.svg)](https://github.com/TueJon/speak/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-172033)](LICENSE)
![GNOME · Wayland and X11](https://img.shields.io/badge/GNOME-Wayland%20%C2%B7%20X11-95BAFF)

<br><br>
<img src="docs/brand/hero.svg" width="880" alt="Animation: Ctrl+Alt+Space is pressed, a live waveform appears, the words “See you at ten.” appear one by one at the cursor, then the text is pasted">

</div>

## Install

```bash
curl -fsSL https://raw.githubusercontent.com/TueJon/speak/main/get.sh | bash
```

Open **Speak**, choose an engine and check your microphone. See the [installation guide](docs/install.md) for Ubuntu, Debian, Fedora, Arch and openSUSE instructions, updates and removal.

## Dictate

| Shortcut | Action |
|---|---|
| <kbd>Ctrl</kbd> + <kbd>Alt</kbd> + <kbd>Space</kbd> | Start recording. Press again to stop and paste. |
| <kbd>Ctrl</kbd> + <kbd>Shift</kbd> + <kbd>Alt</kbd> + <kbd>Space</kbd> | Discard the recording, or cancel the transcription. |

<p align="center"><a href="docs/screenshots/dictate.png"><img src="docs/screenshots/dictate-preview.png" width="560" alt="Dictate tab with a Start dictation button and a copy button beside each recent transcript"></a></p>

<p align="center"><img src="docs/screenshots/bubble.png" width="560" alt="A small dark bubble below the text cursor of an editor with a level meter and three lines of live text"></p>

## At a glance

- **A bubble at your cursor.** On GNOME 50, Speak shows [what it hears](docs/usage.md#the-bubble-at-the-text-cursor) where you write: live words with Soniox or OpenAI, otherwise the waveform.
- **Engine choice.** Dictate offline with Cohere Transcribe 2, or [choose a cloud engine](docs/engines.md) and add your API key. Supply names and technical terms in your vocabulary.
- **Nothing gets lost.** If an engine fails, the next one takes over, down to the local model. If all fail, the recording is kept and you [try again](docs/usage.md#when-a-transcription-fails) with one click.
- **No surprise bills.** Forgot to stop? From 10 minutes on, Speak shows length, price and time and [asks first](docs/usage.md#long-recordings).
- **Notices a dead microphone.** If it is muted or delivers no sound, Speak [says so](docs/usage.md#when-the-microphone-is-muted) while you still talk.
- **During calls.** Speak can mute other apps already using the microphone while you dictate.
- **No waiting.** Something else comes to mind? [Dictate again](docs/usage.md#dictate-again-while-the-last-clip-is-transcribed) while the last clip is still transcribed. Texts arrive in order.
- **After dictation.** Paste at the cursor or keep the text on the clipboard. Copy a past dictation from History and check minutes, words and estimated cost in Statistics.
- **Voice commands.** Start with a phrase you chose, such as "new session", and Speak [runs your script](docs/commands.md) with the rest of what you said.
- **Compare engines.** Transcribe the same recording with several engines and compare their wording.

<p align="center">
  <a href="docs/screenshots/settings.png"><img src="docs/screenshots/settings.png" width="46%" alt="Settings with engines and live transcription"></a>
  &nbsp;
  <a href="docs/screenshots/statistics.png"><img src="docs/screenshots/statistics.png" width="46%" alt="Statistics with dictations, minutes, words, cost and a chart"></a>
</p>

## How it works

```mermaid
flowchart TD
    R["Press shortcut to record"] -->|live mode| L["Stream to Soniox or OpenAI"]
    R -->|file mode · stop| E["Transcribe recording"]
    L -->|stop · text ready| P["Paste or copy text"]
    L -.->|stream fails · use file after stop| E
    E -->|text ready| P
    E -.->|engine fails| F["Try remaining engines"]
    F -->|text ready| P
    F -.->|all fail| K["Keep recording, try again later"]
    classDef action fill:#285BD4,stroke:#95BAFF,color:#FFFFFF,stroke-width:2px
    classDef engine fill:#F7F9FC,stroke:#285BD4,color:#172033,stroke-width:2px
    classDef fallback fill:#172033,stroke:#95BAFF,color:#F7F9FC,stroke-width:2px
    class R,P action
    class L,E engine
    class F,K fallback
```

Speak records a file while you dictate. If live transcription fails, Speak can transcribe that file after you stop. See [engines, costs and privacy](docs/engines.md) for the fallback order and what each provider receives.

## Project

**Guides** · [Install](docs/install.md) · [Desktop support](docs/desktop-support.md) · [Usage](docs/usage.md) · [Voice commands](docs/commands.md) ·
[Engines and privacy](docs/engines.md) · [Benchmarks](docs/benchmarks.md) · [Plugins](docs/plugins.md) ·
[Architecture](docs/architecture.md) · [Troubleshooting](docs/troubleshooting.md)

[Contributing](CONTRIBUTING.md) · [Working on Speak](AGENTS.md) · [Changelog](CHANGELOG.md) · [Roadmap](ROADMAP.md) · MIT licensed ·
made by [Jonas Tüchler](https://jonastuechler.at)
