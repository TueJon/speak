# Why these models

[← Speak](../README.md)

Word error rate, measured 17 December 2026 with this repo's settings:

| Model | Dictation set | FLEURS German |
|---|---|---|
| GPT-Transcribe + vocabulary | **0.5 %** | 3.5 % |
| Gemini Transcribe 1 + vocabulary | 1.1 % | 3.4 % |
| Soniox v6 + vocabulary | 1.9 % | 3.6 % |
| Cohere Transcribe 2 (local, Q8) | 2.2 % | 3.0 % |
| ElevenLabs Scribe v3 + vocabulary | 3.8 % | **2.9 %** |
| Whisper large-v3 (the previous engine) | 4.3 % | 4.9 % |
| Deepgram Nova-3 + vocabulary | 4.3 % | 8.7 % |

The dictation set is 24 short sentences with an Austrian accent and English tech
terms, spoken by OpenAI's text-to-speech, which may favour OpenAI's model. FLEURS
is 100 clips of read German. With samples this small, differences under about two
points are noise. Use the Compare page for your own voice.
