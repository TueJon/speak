#!/usr/bin/env python3
"""Live mode: stream the recording to a streaming engine while the user speaks.

`speak` starts `live.py <rec.wav> <live.out>` right after the recorder. It reads the WAV as ffmpeg
writes it, so the recording never depends on the network. While it runs, the text so far
is in live.txt (the top-bar icon shows its end).

SIGUSR1: the recorder has stopped. Send the rest, wait for the final text, write it to
live.out and exit 0. SIGTERM: discard. Any failure exits non-zero without live.out;
speak then transcribes the file as usual, so nothing is lost.
"""
import base64
import json
import os
from pathlib import Path
import signal
import struct
import sys
import threading
import time

import numpy

import transcribe as core

POLL = 0.1            # seconds between reads of the growing file
FINISH_TIMEOUT = 8    # seconds to wait for the final text after the stop press
CONNECT_TIMEOUT = 5
RATE = 16000


class LiveError(Exception):
    pass


def write_atomic(path, text):
    staging = path.with_suffix(".tmp")
    staging.write_text(text, encoding="utf-8")
    staging.replace(path)


class GrowingWav:
    """Reads the PCM data of a WAV file that ffmpeg is still writing."""

    def __init__(self, path):
        self.path = path
        self.file = None
        self.offset = None   # start of the data chunk
        self.position = 0    # bytes of PCM read so far

    def wait(self, seconds):
        """Open the file as soon as the recorder has made it."""
        end = time.monotonic() + seconds
        while not self.file and time.monotonic() < end:
            try:
                self.file = open(self.path, "rb")  # stays open: at the stop press the file gets another name
            except OSError:
                time.sleep(0.01)

    def _find_data(self):
        head = self.file.read(4096)
        self.file.seek(0)
        if len(head) < 12 or head[:4] != b"RIFF" or head[8:12] != b"WAVE":
            return None
        at = 12
        while at + 8 <= len(head):
            chunk, size = head[at:at + 4], struct.unpack("<I", head[at + 4:at + 8])[0]
            if chunk == b"data":
                return at + 8
            at += 8 + size + (size & 1)
        return None

    def read(self, final=False):
        """New PCM bytes (an even count). With final=True, everything up to the end."""
        if self.file is None:
            try:
                self.file = open(self.path, "rb")  # stays open: at the stop press the file gets another name
            except FileNotFoundError:
                return b""
        if self.offset is None:
            self.offset = self._find_data()
            if self.offset is None:
                return b""
        self.file.seek(self.offset + self.position)
        data = self.file.read()
        if final:
            # The finished header knows the length; ignore anything after the data chunk.
            self.file.seek(self.offset - 4)
            size = struct.unpack("<I", self.file.read(4))[0]
            if 0 < size < 0xFFFFFFFF:
                data = data[:max(0, size - self.position)]
        data = data[:len(data) & ~1]
        self.position += len(data)
        return data


class Resampler:
    """16 kHz to 24 kHz (up 3, down 2) with a windowed-sinc low-pass, for streaming chunks."""

    def __init__(self, taps=96, cutoff=0.155):
        n = numpy.arange(taps) - (taps - 1) / 2
        self.h = 2 * cutoff * numpy.sinc(2 * cutoff * n) * numpy.hamming(taps) * 3
        self.tail = numpy.zeros(taps - 1)
        self.index = 0  # global index of the next upsampled output sample

    def __call__(self, pcm):
        x = numpy.frombuffer(pcm, dtype="<i2").astype(numpy.float64)
        up = numpy.zeros(len(x) * 3)
        up[::3] = x
        buffer = numpy.concatenate([self.tail, up])
        y = numpy.convolve(buffer, self.h, mode="valid")
        self.tail = buffer[len(buffer) - len(self.tail):]
        out = y[(-self.index) % 2::2]
        self.index += len(y)
        return numpy.clip(numpy.round(out), -32768, 32767).astype("<i2").tobytes()


class Engine:
    """Shared state: final text, provisional text, done/failed."""

    def __init__(self, key, lang, vocabulary, model):
        self.key, self.lang, self.vocabulary, self.model = key, lang, vocabulary, model
        self.final = ""
        self.partial = ""
        self.done = threading.Event()
        self.usage = {}  # provider-reported, e.g. input/output tokens
        self.error = None
        self.changed = threading.Event()

    def fail(self, message, status=0, code=""):
        if self.error is None:
            kind = core.problem_kind(status, {code.lower()})
            self.error = core.CloudError(f"{core.PROBLEMS[kind]} ({message})" if kind else message, kind)
        self.done.set()
        self.changed.set()

    def closed(self, exc):
        """The connection ended; the close reason can hold the provider's error code."""
        reason = getattr(getattr(exc, "rcvd", None), "reason", "") or ""
        self.fail(f"{type(exc).__name__}: {exc}", code=reason if " " not in reason else "")

    @property
    def text(self):
        return (self.final + self.partial).strip()

    def languages(self):
        return [self.lang] if self.lang else list(core.LANGUAGES)


class Soniox(Engine):
    URL = "wss://stt-rt.soniox.com/transcribe-websocket"

    def open(self, connect):
        self.ws = connect(self.URL, additional_headers={"Authorization": f"Bearer {self.key}"},
                          open_timeout=CONNECT_TIMEOUT, max_size=2**22)
        config = {"model": self.model, "audio_format": "pcm_s16le", "sample_rate": RATE, "num_channels": 1,
                  "language_hints": self.languages()}
        if self.vocabulary:
            config["context"] = {"terms": list(self.vocabulary)}
        self.ws.send(json.dumps(config))
        threading.Thread(target=self.receive, daemon=True).start()

    def receive(self):
        try:
            for message in self.ws:
                reply = json.loads(message)
                if reply.get("error_code"):
                    code, name = reply["error_code"], str(reply.get("error_type", ""))
                    return self.fail(f"{code} {name}".strip(), code if isinstance(code, int) else 0, name)
                partial = []
                finalized = False
                for token in reply.get("tokens", []):
                    text = token.get("text", "")
                    if text == "<fin>":
                        finalized = True  # everything sent before the finalize is final now
                        continue
                    if text == "<end>":
                        continue
                    if token.get("is_final"):
                        self.final += text
                    else:
                        partial.append(text)
                self.partial = "".join(partial)
                self.changed.set()
                if isinstance(reply.get("total_audio_proc_ms"), (int, float)):
                    self.usage["billed_seconds"] = round(reply["total_audio_proc_ms"] / 1000, 1)
                if (finalized and self.finishing) or reply.get("finished"):
                    self.partial = ""
                    self.done.set()
                    return
            self.fail("connection closed before the end")
        except Exception as exc:  # noqa: BLE001  (the thread must report, not die silently)
            self.closed(exc)

    def send(self, pcm):
        self.ws.send(pcm)

    finishing = False

    def finish(self):
        # Faster than ending the stream: the reply ends with a <fin> token once all is final.
        self.finishing = True
        self.ws.send(json.dumps({"type": "finalize"}))

    def close(self):
        try:
            self.ws.send("")  # an empty text frame ends the stream, so billing stops
        except Exception:  # noqa: BLE001
            pass


class OpenAI(Engine):
    URL = "wss://api.openai.com/v1/realtime?intent=transcription"
    COMMIT_AFTER = 3.0      # seconds of audio before a pause may end a segment
    PAUSE = 0.4             # seconds of quiet that count as a pause
    QUIET = 300             # RMS of 16-bit samples below which audio counts as quiet

    def open(self, connect):
        self.ws = connect(self.URL, additional_headers={"Authorization": f"Bearer {self.key}"},
                          open_timeout=CONNECT_TIMEOUT, max_size=2**22)
        self.resample = Resampler()
        self.items = []         # item ids in commit order
        self.texts = {}         # item id -> text (deltas, then the completed transcript)
        self.pending = set()    # committed items without a final transcript
        self.uncommitted = 0.0  # seconds of audio since the last commit
        self.quiet = 0.0
        self.commits = 0        # commits sent but not yet acknowledged
        self.lock = threading.Lock()
        self.ready = threading.Event()
        threading.Thread(target=self.receive, daemon=True).start()
        transcription = {"model": self.model, "languages": self.languages()}
        keywords = [t for t in self.vocabulary if not set(t) & set("<>\r\n")]
        if keywords:
            transcription["keywords"] = keywords
        self.ws.send(json.dumps({"type": "session.update", "session": {
            "type": "transcription",
            "audio": {"input": {"format": {"type": "audio/pcm", "rate": 24000},
                                "transcription": transcription, "turn_detection": None}}}}))
        if not self.ready.wait(CONNECT_TIMEOUT) or self.error:
            raise self.error or LiveError("no session.updated")

    def receive(self):
        try:
            for message in self.ws:
                event = json.loads(message)
                kind = event.get("type", "")
                if kind == "session.updated":
                    self.ready.set()
                elif kind == "error":
                    error = event.get("error") or {}
                    code = str(error.get("code") or error.get("type") or "unknown")
                    return self.fail(f"error {code}", code=code)
                elif kind == "input_audio_buffer.committed":
                    with self.lock:
                        self.items.append(event["item_id"])
                        self.pending.add(event["item_id"])
                        self.commits -= 1
                elif kind == "conversation.item.input_audio_transcription.delta":
                    with self.lock:
                        item = event.get("item_id")
                        self.texts[item] = self.texts.get(item, "") + event.get("delta", "")
                elif kind == "conversation.item.input_audio_transcription.completed":
                    usage = event.get("usage") if isinstance(event.get("usage"), dict) else {}
                    for field in ("input_tokens", "output_tokens"):
                        if isinstance(usage.get(field), int):
                            self.usage[field] = self.usage.get(field, 0) + usage[field]
                    if usage.get("type") == "duration" and isinstance(usage.get("seconds"), (int, float)):
                        self.usage["billed_seconds"] = self.usage.get("billed_seconds", 0) + usage["seconds"]
                    with self.lock:
                        self.texts[event.get("item_id")] = event.get("transcript", "")
                        self.pending.discard(event.get("item_id"))
                elif kind == "conversation.item.input_audio_transcription.failed":
                    return self.fail("a segment failed")
                else:
                    continue
                self.update()
            self.fail("connection closed before the end")
        except Exception as exc:  # noqa: BLE001
            self.closed(exc)

    def update(self):
        with self.lock:
            ordered = self.items + [i for i in self.texts if i not in self.items]
            self.final = " ".join(self.texts.get(i, "").strip() for i in ordered if self.texts.get(i, "").strip())
            if self.finishing and not self.pending and self.commits <= 0:
                self.done.set()
        self.changed.set()

    finishing = False

    def commit(self):
        with self.lock:
            self.commits += 1
        self.ws.send(json.dumps({"type": "input_audio_buffer.commit"}))
        self.uncommitted = self.quiet = 0.0

    def send(self, pcm):
        self.ws.send(json.dumps({"type": "input_audio_buffer.append",
                                 "audio": base64.b64encode(self.resample(pcm)).decode("ascii")}))
        seconds = len(pcm) / (2 * RATE)
        self.uncommitted += seconds
        samples = numpy.frombuffer(pcm, dtype="<i2").astype(numpy.float64)
        loud = len(samples) and numpy.sqrt(numpy.mean(samples ** 2)) >= self.QUIET
        self.quiet = 0.0 if loud else self.quiet + seconds
        # End a segment at a pause, so most of the text is done before the stop press.
        if self.uncommitted >= self.COMMIT_AFTER and self.quiet >= self.PAUSE:
            self.commit()

    def finish(self):
        self.finishing = True
        if self.uncommitted >= 0.1:
            self.commit()
        self.update()

    def close(self):
        pass


ENGINES = {"soniox": Soniox, "openai": OpenAI}


def main():
    from contextlib import ExitStack
    from websockets.sync.client import connect as ws_connect

    stack = ExitStack()  # closed by the exit; a context manager keeps websockets quiet

    def connect(*args, **kwargs):
        return stack.enter_context(ws_connect(*args, **kwargs))

    wav = Path(sys.argv[1])
    run = core.runtime_dir()
    preview, out = run / "live.txt", Path(sys.argv[2]) if len(sys.argv) > 2 else run / "live.out"
    out.unlink(missing_ok=True)
    stop = threading.Event()
    signal.signal(signal.SIGUSR1, lambda *_: stop.set())
    signal.signal(signal.SIGTERM, lambda *_: os._exit(143))

    config = core.read_config()
    provider = core.live_backend(config)
    key = core.api_key(config, provider)
    if not key:
        raise LiveError(f"{core.KEY_NAMES[provider]} is missing")
    model = config.get(f"live_{provider}_model", "").strip() or core.LIVE_MODELS[provider]
    lang = os.environ.get("SPEAK_LANG", "").strip() or None
    source = GrowingWav(wav)
    source.wait(1)  # before the connection, which can take longer than a short dictation
    engine = ENGINES[provider](key, lang, core.read_vocabulary(), model)
    try:
        engine.open(connect)
    except core.CloudError:
        raise
    except Exception as exc:
        # The handshake was refused (an HTTP status), the connection closed at once, or there is none. In the
        # second case the receiving thread may be about to read why.
        engine.done.wait(1 if hasattr(engine, "ws") else 0)
        if engine.error and engine.error.kind:
            raise engine.error from None
        response = getattr(exc, "response", None)
        if status := getattr(response, "status_code", 0):
            raise core.http_problem(status, getattr(response, "body", None) or b"") from None
        raise core.CloudError(f"no live connection ({type(exc).__name__})", "network") from None

    sent = 0
    shown = None
    limit = core.confirm_seconds(config) * core.BYTES_PER_SECOND
    while not stop.is_set() and not engine.done.is_set():
        if pcm := source.read():
            engine.send(pcm)
            sent += len(pcm)
        if limit and sent >= limit:
            engine.close()
            raise LiveError("long recording: stopped streaming, speak asks after the stop press")
        if engine.changed.is_set():
            engine.changed.clear()
            if engine.text != shown:
                shown = engine.text
                write_atomic(preview, shown)
        stop.wait(POLL)
    if engine.error:
        raise engine.error

    began = time.monotonic()
    if not source.file:  # by now the next recording may have this name
        raise LiveError("the recording ended before it could be read")
    if pcm := source.read(final=True):
        for at in range(0, len(pcm), 64000):
            engine.send(pcm[at:at + 64000])
        sent += len(pcm)
    engine.finish()
    if not engine.done.wait(FINISH_TIMEOUT):
        raise LiveError("no final text in time")
    if engine.error:
        raise engine.error
    text = engine.text
    write_atomic(out, text)
    if os.environ.get("SPEAK_LIVE_DEBUG"):
        print(f"[speak live] final text {time.monotonic() - began:.2f} s after the stop", file=sys.stderr)
    seconds = sent / (2 * RATE)
    name = core.LIVE_MODELS[provider] if model == core.LIVE_MODELS[provider] else model
    if seconds:
        core.add_usage(name, seconds, "live", text=text, wait=time.monotonic() - began, reported=engine.usage)
    if text:
        core.add_history(text, name, time.monotonic() - began, seconds, core.current_clip())
    core.clear_problem(provider)
    engine.close()
    # The text is out; speak waits for this process, not for a polite WebSocket close (~1.5 s).
    sys.stderr.flush()
    os._exit(0)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # noqa: BLE001  (any failure: speak falls back to the file)
        print(f"[speak live] {type(exc).__name__}: {exc}", file=sys.stderr)
        if isinstance(exc, core.CloudError):
            core.note_problem(core.live_backend(), exc, desktop=True)
        sys.exit(1)
