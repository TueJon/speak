# Engines, keys, costs and privacy

[← Speak](../README.md)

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

In file mode, Speak sends the clip and vocabulary to the selected cloud provider and tries
another configured provider only after a failure. Silent clips and clips over 10 minutes skip
cloud file transcription. With [live transcription](usage.md), audio streams to the selected
live provider as you speak. OpenAI costs $0.0045 per minute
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
