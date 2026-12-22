# Engines, keys, costs and privacy

[← Speak](../README.md)

Add, test and remove API keys in **Settings → API keys**, or in a terminal:

```bash
speak --configure openai   # or gemini, elevenlabs, soniox, deepgram, local
```

Keys are stored in `~/.config/speak/config.json` (mode 0600). To keep a key in an existing env file, set `<NAME>_FILE` in that config
instead, for `OPENAI_API_KEY`, `GEMINI_API_KEY`, `ELEVEN_API_KEY`, `SONIOX_API_KEY` or
`DEEPGRAM_API_KEY`. Without a choice everything stays local.

Gemini can also run through Vertex AI on a Google Cloud project instead of an API key: set
`GEMINI_VERTEX_PROJECT` (and `GEMINI_VERTEX_LOCATION`, default `us`, where `gemini-transcribe-1` is offered) in that
config. Speak then uses the login of `gcloud auth application-default login` and bills the project.

The chosen engine comes first. If it fails, the others with a key follow in the order
OpenAI, Gemini, ElevenLabs, Soniox, Deepgram, then the local model. A dropped
connection is retried once; two unreachable providers in a row count as offline. If the
graphics card fails the local model, it runs again on the CPU. Without a downloaded local
model, engines with a passing error (overload, rate limit, network) get a second round.
When an engine fails, Speak says why: no credits left, spending limit reached, API key rejected, rate limit reached,
service down or no connection. Settings → Engine shows it next to the engine with a link to the provider's billing, key or
status page, and the history says which engine was replaced and why. For what only you can fix (credits, limits, key,
model) there is also a banner in the window and a notification once a day, even though another engine did the job.
If nothing works, [the recording is kept](usage.md#when-a-transcription-fails).
`last-run.log` says why an engine was skipped, the history shows which one was used.

In file mode, Speak sends the clip and vocabulary to the selected cloud provider and tries
another configured provider only after a failure, or when a clip of 10 seconds or more came back
without any text. Silent clips skip the cloud. Long clips go to the engines that take them:
OpenAI up to 12 minutes, Gemini 7 minutes, ElevenLabs, Soniox and Deepgram 5 hours; the local model has no
limit. With [live transcription](usage.md), audio streams to the selected
live provider as you speak. OpenAI costs $0.0045 per minute
([pricing](https://developers.openai.com/api/docs/pricing#transcription-models)),
Gemini about $0.0032 ([pricing](https://aistudio.google.com/docs/pricing)).

Settings → Models takes another model name per provider; empty means the default.

Dictated text is kept in `~/.local/state/speak/history.jsonl` (last 200
entries, mode 0600; "Clear" in the window deletes it). Audio is deleted as soon
as the text is there; recordings that could not be transcribed stay in `recordings/` next to it (mode 0600) for
30 days. Settings → Recordings changes the time or keeps every recording. The statistics page reads `usage.jsonl` next to it: one line per
transcription with time, engine, length, word and character counts, the wait after the
stop press, and what the provider reported (OpenAI and Deepgram: billed seconds; Gemini:
input and output tokens). It holds no text and is kept until you delete it.

| Environment variable | Default | Meaning |
|---|---|---|
| `SPEAK_BACKEND` | saved choice, else `local` | The first engine, or `local` for no cloud at all |
| `SPEAK_LANG` | German and English | Force one language, e.g. `de` |
| `SPEAK_CLOUD_TIMEOUT` | 12–120 s by clip length, more above 10 minutes | Per engine; then the next one takes over |
| `SPEAK_PASTE_KEY` | `shift+insert` | Paste keystroke |
