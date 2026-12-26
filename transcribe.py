#!/usr/bin/env python3
"""Transcribe a dictation recording and write only the transcript to stdout."""

import argparse
from array import array
import base64
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import fcntl
from getpass import getpass
from http.client import HTTPException
import io
import json
import os
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import sys
from tempfile import NamedTemporaryFile
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import uuid4
import wave


# In the order they are tried after the chosen one. Settings can name another model per provider.
DEFAULT_MODELS = {"openai": "gpt-transcribe", "gemini": "gemini-transcribe-1", "elevenlabs": "scribe_v3",
                  "soniox": "stt-async-v6", "deepgram": "nova-3"}
MODELS = dict(DEFAULT_MODELS)  # filled from the config by read_config()
# Streaming engines for live mode (live.py): the text grows while you speak.
LIVE_MODELS = {"soniox": "stt-rt-v6", "openai": "gpt-live-transcribe"}
# US$ per audio minute, list prices of December 2026, for the usage page. Unknown models count as 0.
PRICES = {"gpt-transcribe": 0.0045, "gemini-transcribe-1": 0.0032, "scribe_v3": 0.20 / 60,
          "stt-async-v6": 0.10 / 60, "nova-3": 0.0052, "gpt-live-transcribe": 0.017,
          "stt-rt-v6": 0.12 / 60, "local": 0.0}
HOSTS = {"openai": "api.openai.com", "gemini": "generativelanguage.googleapis.com",
         "elevenlabs": "api.elevenlabs.io", "soniox": "api.soniox.com", "deepgram": "api.deepgram.com"}
# Gemini through Vertex AI: GEMINI_VERTEX_PROJECT (and GEMINI_VERTEX_LOCATION) in the config, gcloud's login as the key.
VERTEX = {"project": "", "location": "us"}
KEY_NAMES = {"openai": "OPENAI_API_KEY", "gemini": "GEMINI_API_KEY", "elevenlabs": "ELEVEN_API_KEY",
             "soniox": "SONIOX_API_KEY", "deepgram": "DEEPGRAM_API_KEY"}
PROVIDERS = ("local", *MODELS)
LANGUAGES = ("de", "en")  # hints for mixed German and English dictation
LOCAL_MODEL = "cohere-transcribe-2.0-Q8_0.gguf"
LOCAL_MODEL_URL = ("https://huggingface.co/handy-computer/cohere-transcribe-2.0-gguf/resolve/main/"
                   + LOCAL_MODEL)
LOCAL_MODEL_BYTES = 2_352_361_856
# On a Mac the local engine is whisper.cpp (Homebrew: whisper-cpp), see mac/README.md.
MACOS = sys.platform == "darwin"
WHISPER_MODEL = "ggml-large-v3-turbo.bin"
WHISPER_MODEL_BYTES = 1_624_555_275
WHISPER_MODEL_URL = "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/" + WHISPER_MODEL
LOCAL_IDLE_SECONDS = 600  # the model server then exits and frees the GPU memory
BYTES_PER_SECOND = 32_000  # what the recorder writes
# The longest clip each provider takes: OpenAI 25 MB per file, Gemini 20 MB per request (base64 adds a third),
# Soniox 5 hours. The others allow gigabytes; the same 5 hours are plenty.
MAX_SECONDS = {"openai": 12 * 60, "gemini": 7 * 60, "elevenlabs": 5 * 3600, "soniox": 5 * 3600, "deepgram": 5 * 3600}
RETRY_AFTER = 2           # seconds before the second round, if there is no local model to turn to
KEEP_EMPTY_SECONDS = 10   # a longer clip without any recognized text is kept, a shorter one is a false start
CONNECT_SECONDS = 3
OFFLINE_AFTER = 2         # unreachable providers in a row; then this PC is offline
SILENT_PEAK = 100         # of 32768; below this the microphone delivered nothing
MAX_VOCABULARY = 100
HISTORY_ENTRIES = 200


# What the provider reported for the last request: billed_seconds or input/output tokens.
LAST_USAGE = {}


class CloudError(Exception):
    """What went wrong, in words for the user. `kind` is one of PROBLEMS, or "" for anything else."""

    def __init__(self, message, kind=""):
        super().__init__(message)
        self.kind = kind

    @property
    def passing(self):
        """May work again in a moment."""
        return self.kind in ("rate", "down", "network")


class Unreachable(CloudError):
    def __init__(self, message):
        super().__init__(message, "network")


PROVIDER_NAMES = {"openai": "OpenAI", "gemini": "Gemini", "elevenlabs": "ElevenLabs", "soniox": "Soniox",
                  "deepgram": "Deepgram"}
PROBLEMS = {"credits": "no credits left", "limit": "spending limit reached", "key": "the API key was rejected",
            "model": "the model is not available", "rate": "rate limit reached",
            "down": "the service is down or overloaded", "network": "no connection"}
NEEDS_USER = ("credits", "limit", "key", "model")  # these do not go away by waiting


def error_codes(body):
    """The machine-readable codes in a provider's error reply, lower case. Never its message: that can
    contain parts of the request."""
    try:
        reply = json.loads(body)
    except (ValueError, UnicodeError):
        return set()
    found = set()

    def collect(value):
        if isinstance(value, dict):
            for name, item in value.items():
                if name in ("code", "type", "status", "reason", "err_code", "error_type") and isinstance(item, str):
                    if len(item) <= 60 and item.replace("_", "").isalnum():
                        found.add(item.lower())
                elif name in ("error", "detail", "details"):
                    collect(item)
        elif isinstance(value, list):
            for item in value:
                collect(item)

    collect(reply)
    return found


def problem_kind(status, codes=()):
    """Sort an error by its code first: OpenAI reports an empty balance as 429 like a rate limit, ElevenLabs
    and Gemini a wrong key as 400."""
    def has(*parts):
        return any(part in code for code in codes for part in parts)

    if has("budget_exhausted", "spend_limit", "usage_limit"):
        return "limit"
    if status == 402 or has("balance_exhausted", "insufficient_quota", "insufficient_credits", "quota_exceeded",
                            "payment_required"):
        return "credits"
    if has("api_key", "authentication", "unauthenticated", "invalid_auth") or status in (401, 403):
        return "key"
    if status == 404 or has("model_not_found"):
        return "model"
    if status == 429:
        return "rate"
    if status == 408 or status >= 500:
        return "down"
    return ""


def http_problem(status, body=b"", provider=""):
    kind = problem_kind(status, error_codes(body))
    if not kind:
        return CloudError(f"HTTP {status}")
    words = PROBLEMS[kind]
    if kind == "rate" and provider == "gemini":
        words = "rate or spending limit reached"  # Google reports both the same way
    return CloudError(f"{words} (HTTP {status})", kind)


class NotTranscribed(ValueError):
    """Every engine failed. The recording is still there: bin/speak keeps it, --retry tries again."""


class NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def config_path():
    root = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(root) / "speak" / "config.json"


def shortcut_label(accelerator):
    """'<Control><Alt>space' -> 'Ctrl+Alt+Space'"""
    *modifiers, key = accelerator.replace("<", "").split(">")
    names = {"Control": "Ctrl", "Primary": "Ctrl"}
    return "+".join([names.get(m, m) for m in modifiers] + [key[:1].upper() + key[1:]]) if key else ""


def shortcuts():
    """The GNOME shortcuts of speak, as {"dictate": ..., "cancel": ...}."""
    from gi.repository import Gio  # system Python only

    base = "org.gnome.settings-daemon.plugins.media-keys"
    source = Gio.SettingsSchemaSource.get_default()
    if not source or not source.lookup(base, True):
        return {}
    found = {}
    for path in Gio.Settings.new(base).get_strv("custom-keybindings"):
        entry = Gio.Settings.new_with_path(f"{base}.custom-keybinding", path)
        program, _, action = entry.get_string("command").strip().partition(" ")
        if program.endswith("/speak") and action in ("", "cancel"):
            found[action or "dictate"] = shortcut_label(entry.get_string("binding"))
    return found


# Where to look when a provider has a problem.
BILLING_PAGES = {"openai": "https://platform.openai.com/settings/organization/billing/overview",
                 "gemini": "https://aistudio.google.com/usage", "elevenlabs": "https://elevenlabs.io/app/subscription",
                 "soniox": "https://console.soniox.com", "deepgram": "https://console.deepgram.com"}
STATUS_PAGES = {"openai": "https://status.openai.com", "gemini": "https://aistudio.google.com/status",
                "elevenlabs": "https://status.elevenlabs.io", "soniox": "https://status.soniox.com",
                "deepgram": "https://status.deepgram.com"}
# Where to get a key, for the setup assistant and Settings.
KEY_PAGES = {"openai": "https://platform.openai.com/api-keys", "gemini": "https://aistudio.google.com/apikey",
             "elevenlabs": "https://elevenlabs.io/app/settings/api-keys", "soniox": "https://console.soniox.com",
             "deepgram": "https://console.deepgram.com"}


def whisper_cli():
    """The whisper.cpp program; an app started by macOS does not have Homebrew in its PATH."""
    return next((p for p in (shutil.which("whisper-cli"), "/opt/homebrew/bin/whisper-cli", "/usr/local/bin/whisper-cli")
                 if p and os.access(p, os.X_OK)), None)


def whisper_model_path():
    """Speak's own copy, or the one other whisper.cpp tools already downloaded."""
    own = Path.home() / ".local/share/speak/models" / WHISPER_MODEL
    shared = Path.home() / ".cache/whisper.cpp/models" / WHISPER_MODEL
    return shared if shared.exists() and not own.exists() else own


def whisper_transcribe(audio, lang):
    program = whisper_cli()
    if not program:
        raise ValueError("Local transcription needs whisper.cpp: brew install whisper-cpp")
    model = ensure_whisper_model()
    # A file, not a pipe: whisper-cli prints no text when it reads from stdin. Mode 0600, deleted on close.
    with NamedTemporaryFile(suffix=".wav") as clip:
        clip.write(wav_bytes(Path(audio)))
        clip.flush()
        command = [program, "-m", str(model), "-f", clip.name, "-l", lang or "auto", "-nt", "-np", "-sns"]
        if vocabulary := read_vocabulary():
            command += ["--prompt", ", ".join(vocabulary)]
        try:
            done = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True,
                                  timeout=max(300, 4 * audio_seconds(audio)))
        except subprocess.TimeoutExpired:
            raise ValueError("Local transcription failed: it took too long") from None
    if done.returncode:
        lines = done.stderr.decode("utf-8", "replace").strip().splitlines()
        raise ValueError(f"Local transcription failed: {lines[-1] if lines else f'status {done.returncode}'}")
    text = " ".join(done.stdout.decode("utf-8", "replace").split())
    return text if any(c.isalnum() for c in text) else ""  # noise comes back as "."


def ensure_whisper_model():
    """Download the model once. Only one process at a time writes the file, and only a complete one is used."""
    path = whisper_model_path()
    if path.exists():
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(".part")
    with open(path.with_suffix(".lock"), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if path.exists():
            return path
        if not partial.exists() or partial.stat().st_size != WHISPER_MODEL_BYTES:
            print(f"Downloading {WHISPER_MODEL} (1.6 GB, once)", file=sys.stderr)
            try:
                subprocess.run(["curl", "-fL", "--retry", "5", "--retry-all-errors", "-C", "-", "-sS",
                                "-o", str(partial), WHISPER_MODEL_URL], check=True)
            except subprocess.CalledProcessError as exc:
                if partial.exists() and partial.stat().st_size > WHISPER_MODEL_BYTES:
                    partial.unlink()
                raise ValueError(f"The speech model could not be downloaded (curl status {exc.returncode})") from None
        if partial.stat().st_size != WHISPER_MODEL_BYTES:
            partial.unlink()
            raise ValueError("The download of the speech model was damaged, try again")
        partial.replace(path)
    return path


def local_model_path():
    if MACOS:
        return whisper_model_path()
    return data_dir() / "models" / LOCAL_MODEL


def local_model_ready():
    if MACOS and not whisper_cli():
        return False
    return local_model_path().exists()


def microphone(config=None):
    """The PulseAudio/PipeWire source to record from; "" means the system default."""
    config = read_config() if config is None else config
    name = config.get("microphone", "")
    return name if all(c.isalnum() or c in "._:-" for c in name) else ""


def microphones():
    """[(source name, description)] of every microphone, without the speaker monitors."""
    try:
        out = subprocess.run(["pactl", "-f", "json", "list", "sources"], capture_output=True, text=True,
                             timeout=3, check=True).stdout
        sources = json.loads(out or "[]")
    except (OSError, subprocess.SubprocessError, ValueError):
        return []
    return [(s["name"], s.get("description") or s["name"]) for s in sources
            if isinstance(s, dict) and s.get("name") and not s["name"].endswith(".monitor")
            and (s.get("properties") or {}).get("device.class") != "monitor"]


SOUND_STYLES = ("classic", "subtle", "off")
SOUND_VOLUMES = (25, 50, 75, 100)


def sound_style(config=None):
    config = read_config() if config is None else config
    style = config.get("sounds", "classic")
    return style if style in SOUND_STYLES else "classic"


def sound_volume(config=None):
    config = read_config() if config is None else config
    try:
        volume = int(config.get("sound_volume", "100"))
    except ValueError:
        return 100
    return volume if 1 <= volume <= 100 else 100


def sound_file(event, style):
    """The file bin/speak plays for start, stop, done or cancel (keep both in step)."""
    if style == "off":
        return None
    if style == "subtle":
        return data_dir() / "sounds" / f"subtle-{event}.oga"
    if event == "cancel":
        return data_dir() / "sounds" / "cancel.oga"
    name = {"start": "bell", "stop": "window-attention", "done": "complete"}[event]
    return Path("/usr/share/sounds/freedesktop/stereo") / f"{name}.oga"


def live_mode():
    """Stream the audio while recording, so the text is ready right after the stop press."""
    return read_config().get("live", "off") == "on"


def set_live_mode(enabled):
    save_config({**read_config(), "live": "on" if enabled else "off"})


def live_backend(config=None):
    config = read_config() if config is None else config
    provider = config.get("live_backend", "soniox")
    return provider if provider in LIVE_MODELS else "soniox"


def model_for(provider, config=None):
    config = read_config() if config is None else config
    return config.get(f"{provider}_model", "").strip() or DEFAULT_MODELS[provider]


def key_source(config, provider):
    """Where the key comes from: 'environment', 'settings', 'file <path>', 'gcloud <project>', or None."""
    if provider == "gemini" and (project := config.get("GEMINI_VERTEX_PROJECT", "").strip()):
        return f"gcloud {project}" if api_key(config, provider) else None
    name = KEY_NAMES[provider]
    if os.environ.get(name):
        return "environment"
    if config.get(name):
        return "settings"
    if config.get(f"{name}_FILE") and api_key(config, provider):
        return f"file {config[f'{name}_FILE']}"
    return None


def set_key(provider, key):
    """Store a key in the settings file (mode 0600); an empty key removes the stored one."""
    key = key.strip()
    if key and (not key.isascii() or not key.isprintable() or any(c.isspace() for c in key)):
        raise ValueError("The API key must contain only printable, non-space ASCII.")
    config = read_config()
    name = KEY_NAMES[provider]
    config.pop(name, None)
    if key:
        config[name] = key
    else:
        config.pop(f"{name}_FILE", None)
    save_config(config)


def check_key(provider, config=None):
    """Ask the provider whether the key works, without sending audio. Returns None or the problem."""
    config = read_config() if config is None else config
    key = api_key(config, provider)
    if not key:
        return "no key"
    if provider == "gemini" and config.get("GEMINI_VERTEX_PROJECT", "").strip():
        return None
    url, headers = {
        "openai": ("https://api.openai.com/v1/models", {"Authorization": f"Bearer {key}"}),
        "gemini": ("https://generativelanguage.googleapis.com/v1beta/models?pageSize=1", {"x-goog-api-key": key}),
        "elevenlabs": ("https://api.elevenlabs.io/v1/models", {"xi-api-key": key}),
        "soniox": ("https://api.soniox.com/v1/models", {"Authorization": f"Bearer {key}"}),
        "deepgram": ("https://api.deepgram.com/v1/projects", {"Authorization": f"Token {key}"}),
    }[provider]
    try:
        post_json(url, headers, None, 10, method="GET")
    except CloudError as exc:
        note_problem(provider, exc, desktop=False)
        return str(exc)
    clear_problem(provider, ("key", "network", "down"))  # a working key says nothing about credits
    return None


def audio_seconds(audio):
    """Length of a 16 kHz mono 16-bit recording, from its size."""
    try:
        return max(0.0, (Path(audio).stat().st_size - 44) / 32_000)
    except OSError:
        return 0.0


def usage_path():
    return history_path().with_name("usage.jsonl")


def add_usage(engine, seconds, mode="file", text="", wait=None, fallback=False, reported=None):
    """One line per transcription for the statistics page: lengths, counts and provider usage, never the text."""
    usage_path().parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    entry = {"time": datetime.now().isoformat(timespec="seconds"), "engine": engine,
             "audio_seconds": round(seconds, 1), "mode": mode, "words": len(text.split()), "chars": len(text)}
    if wait is not None:
        entry["wait_seconds"] = round(wait, 2)
    if fallback:
        entry["fallback"] = True
    entry.update(reported or {})
    line = json.dumps(entry)
    fd = os.open(usage_path(), os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    with os.fdopen(fd, "a", encoding="utf-8") as file:
        file.write(line + "\n")


def read_usage():
    entries = []
    try:
        for line in usage_path().read_text(encoding="utf-8").splitlines():
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if isinstance(entry, dict) and isinstance(entry.get("audio_seconds"), (int, float)):
                entries.append(entry)
    except FileNotFoundError:
        pass
    return entries


def cost(entry):
    return entry["audio_seconds"] / 60 * PRICES.get(entry.get("engine"), 0.0)


def auto_paste():
    return read_config().get("auto_paste", "on") != "off"


def set_auto_paste(enabled):
    save_config({**read_config(), "auto_paste": "on" if enabled else "off"})


def mute_others():
    """Mute other apps' microphone streams (calls, browsers) while speak records."""
    return read_config().get("mute_others", "on") != "off"


def set_mute_others(enabled):
    save_config({**read_config(), "mute_others": "on" if enabled else "off"})


# ---- Provider problems --------------------------------------------------------------------
# The last problem of each provider, until it works again: the window shows it, a notification says it once a day.
def problems_path():
    return history_path().with_name("problems.json")


def read_problems():
    """{provider: {kind, text, time}} worth showing: what needs the user for a week, a hiccup for an hour."""
    try:
        stored = json.loads(problems_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    current = {}
    for provider, problem in stored.items() if isinstance(stored, dict) else ():
        if provider in PROVIDER_NAMES and isinstance(problem, dict) and problem.get("kind") in PROBLEMS \
                and isinstance(problem.get("time"), (int, float)):
            if time.time() - problem["time"] < (7 * 86400 if problem.get("kind") in NEEDS_USER else 3600):
                current[provider] = problem
    return current


def notify(title, body):
    command = ["osascript", "-e", "on run argv", "-e", "display notification (item 2 of argv) with title (item 1 of argv)",
               "-e", "end run", title, body] if MACOS else ["notify-send", "-a", "Speak", title, body]
    try:
        subprocess.run(command, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=1, check=False)
    except (OSError, subprocess.SubprocessError):
        pass


def note_problem(provider, exc, desktop=None):
    """Remember what is wrong with a provider. What only the user can fix is also said once a day, even if
    another engine did the job: otherwise an empty balance stays unnoticed."""
    kind = getattr(exc, "kind", "")
    if not kind:
        return
    try:
        known = read_problems()
        before = known.get(provider, {})
        told = before.get("told", 0) if before.get("kind") == kind else 0
        tell = kind in NEEDS_USER and time.time() - told > 86400
        known[provider] = {"kind": kind, "text": str(exc), "time": time.time(), "told": time.time() if tell else told}
        write_private(problems_path(), json.dumps(known) + "\n")
    except OSError:
        return
    if tell and (os.environ.get("SPEAK_DESKTOP") == "1" if desktop is None else desktop):
        notify(f"{PROVIDER_NAMES[provider]}: {PROBLEMS[kind]}",
               "Speak uses your other engines until this is fixed. Open Speak → Settings → Engine.")


def clear_problem(provider, kinds=tuple(PROBLEMS)):
    try:
        known = read_problems()
        if known.get(provider, {}).get("kind") in kinds:
            del known[provider]
            write_private(problems_path(), json.dumps(known) + "\n")
    except OSError:
        pass


# ---- Recordings --------------------------------------------------------------------------
# bin/speak records to recordings/current.wav (on disk, so a crash or a reboot does not take it along) and
# renames it to <clip>.wav when it is kept. A <clip>.txt next to it says why it was not transcribed.
KEEP_MODES = ("failed", "all")
KEEP_DAYS = (1, 7, 30, 90, 0)  # 0: until deleted by hand


def recordings_dir():
    return history_path().with_name("recordings")


def keep_mode(config=None):
    config = read_config() if config is None else config
    mode = config.get("keep_recordings", "failed")
    return mode if mode in KEEP_MODES else "failed"


def keep_days(config=None):
    config = read_config() if config is None else config
    value = config.get("keep_days", "30")
    return int(value) if value.isdecimal() else 30


def clip_path(clip):
    """The recording with this name, or None. Names come from history entries, so never leave the folder."""
    if not isinstance(clip, str) or not clip or not all(c.isalnum() or c in "-_" for c in clip) or clip == "current":
        return None
    path = recordings_dir() / f"{clip}.wav"
    return path if path.is_file() else None


def recordings():
    """The kept recordings, oldest first: clip, path, time, seconds, bytes, and reason if not transcribed."""
    found = []
    for path in recordings_dir().glob("*.wav"):
        if path.stem == "current":
            continue
        try:
            stat = path.stat()
            reason = path.with_suffix(".txt").read_text(encoding="utf-8", errors="replace").strip() \
                if path.with_suffix(".txt").exists() else None
        except OSError:
            continue
        found.append({"clip": path.stem, "path": path, "time": datetime.fromtimestamp(stat.st_mtime),
                      "seconds": audio_seconds(path), "bytes": stat.st_size,
                      "reason": reason if reason is None else reason or "Not transcribed"})
    return sorted(found, key=lambda r: (r["time"], r["clip"]))


def delete_recording(clip):
    if path := clip_path(clip):
        path.unlink(missing_ok=True)
        path.with_suffix(".txt").unlink(missing_ok=True)


def prune_recordings():
    """Delete recordings older than the chosen number of days."""
    if days := keep_days():
        for recording in recordings():
            if time.time() - recording["time"].timestamp() > days * 86400:
                delete_recording(recording["clip"])


# ---- Long recordings ----------------------------------------------------------------------
# A forgotten stop press must not cost money: from this length on, Speak asks before it transcribes, live mode
# stops streaming, and "try all again" leaves the clip alone.
CONFIRM_MINUTES = (5, 10, 20, 30, 60, 0)  # 0: never ask


def confirm_seconds(config=None):
    config = read_config() if config is None else config
    value = config.get("confirm_minutes", "10")
    return (int(value) if value.isdecimal() else 10) * 60


def is_long(seconds):
    return 0 < confirm_seconds() <= seconds


def estimate(seconds, provider=None):
    """Which engine would take a clip of this length, what it costs (US$) and how long it takes (s, or None)."""
    config = read_config()
    if provider is None:
        broken = {p for p, problem in read_problems().items() if problem["kind"] in NEEDS_USER}
        fitting = [p for p in cloud_order(config) if seconds <= MAX_SECONDS[p] and api_key(config, p)]
        provider = next((p for p in fitting if p not in broken), fitting[0] if fitting else "local")
    engine = MODELS.get(provider, "local")
    # This PC's own experience with the engine, once there is some; else what we measured.
    speeds = sorted(e["wait_seconds"] / e["audio_seconds"] for e in read_usage()
                    if e.get("engine") == engine and e.get("mode") == "file" and e["audio_seconds"] >= 30
                    and isinstance(e.get("wait_seconds"), (int, float)))
    if len(speeds) >= 3:
        wait = seconds * speeds[len(speeds) // 2]
    else:
        wait = None if provider == "local" else 3 + seconds * 0.03
    return {"provider": provider, "cost": seconds / 60 * PRICES.get(engine, 0.0), "wait": wait}


def duration(seconds):
    minutes = round(seconds / 60)
    return f"{minutes // 60} h {minutes % 60} min" if minutes >= 60 else f"{minutes} min" if minutes else \
        f"{round(seconds)} s"


def about(seconds):
    return f"about {duration(seconds) if seconds >= 90 else f'{max(5, round(seconds / 5) * 5)} s'}"


def describe(plan):
    """E.g. "Soniox, about $0.08, ready in about 45 s"."""
    if plan["provider"] == "local":
        parts = ["On this PC", "free"]
    else:
        parts = [PROVIDER_NAMES[plan["provider"]],
                 f"about ${plan['cost']:.2f}" if plan["cost"] >= 0.01 else "less than $0.01"]
    return ", ".join(parts + ([f"ready in {about(plan['wait'])}"] if plan["wait"] else []))


def smart_spacing():
    """A space between the dictation and the word or sentence it lands behind (spacing.py)."""
    return read_config().get("spacing", "on") != "off"


def current_clip():
    """The name bin/speak gave the running dictation, so a history entry can find its recording."""
    try:
        return (runtime_dir() / "clip").read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def retry(clip=None):
    """Transcribe the named recording again, or every one that failed. Yields (clip, text or None, problem)."""
    if clip is not None and not clip_path(clip):
        raise ValueError(f"No recording named {clip}.")
    for recording in recordings():
        if recording["clip"] != clip if clip is not None else recording["reason"] is None:
            continue
        if clip is None and is_long(recording["seconds"]):
            plan = describe(estimate(recording["seconds"]))
            yield recording["clip"], None, f"{duration(recording['seconds'])} long ({plan}), only on its own: " \
                                           f"speak retry {recording['clip']}"
            continue
        name, path, note = recording["clip"], recording["path"], recording["path"].with_suffix(".txt")
        try:
            text = finish(path, clip=name)
            if not text:
                raise NotTranscribed("No speech recognized")
        except Exception as exc:  # noqa: BLE001  (one bad clip must not stop the others)
            problem = str(exc) or type(exc).__name__
            if recording["reason"] is not None and path.exists():
                write_private(note, problem + "\n")
            yield name, None, problem
            continue
        if recording["reason"] is not None:
            # Done: from here on it is a transcribed clip, which stays only if all are kept.
            note.unlink(missing_ok=True)
            if keep_mode() != "all":
                path.unlink(missing_ok=True)
        yield name, text, None


def vocabulary_path():
    return config_path().with_name("vocabulary.txt")


def history_path():
    root = os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state"
    return Path(root) / "speak" / "history.jsonl"


def data_dir():
    return Path(__file__).resolve().parent


def runtime_dir():
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    path = Path(runtime) / "speak" if runtime else Path(f"/tmp/speak-{os.getuid()}")
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.is_symlink() or path.stat().st_uid != os.getuid():
        raise OSError("Speak runtime directory is unsafe.")
    return path


def read_vocabulary():
    """One term per line; the cloud models bias towards these spellings."""
    try:
        lines = vocabulary_path().read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    terms = [line.strip() for line in lines if line.strip() and not line.startswith("#")]
    return [term for term in dict.fromkeys(terms) if not set(term) & set("<>{}[]\\")][:MAX_VOCABULARY]


def vertex_host():
    location = VERTEX["location"]
    if location in ("us", "eu"):
        return f"aiplatform.{location}.rep.googleapis.com"
    return "aiplatform.googleapis.com" if location == "global" else f"{location}-aiplatform.googleapis.com"


def vertex_token():
    """An access token from gcloud's application default login, cached for 45 minutes."""
    cache = history_path().with_name("vertex-token")
    try:
        if time.time() - cache.stat().st_mtime < 45 * 60 and (token := cache.read_text(encoding="ascii").strip()):
            return token
    except (OSError, UnicodeError):
        pass
    try:
        token = subprocess.run(["gcloud", "auth", "application-default", "print-access-token"], capture_output=True,
                               text=True, timeout=20, check=True).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    if token:
        write_private(cache, token)
    return token or None


def api_key(config, provider):
    """The key from the environment, the config, or an env-style file named by NAME_FILE."""
    if provider == "gemini" and config.get("GEMINI_VERTEX_PROJECT", "").strip():
        return vertex_token()
    name = KEY_NAMES[provider]
    if key := os.environ.get(name) or config.get(name):
        return key
    if not (source := config.get(f"{name}_FILE")):
        return None
    try:
        for line in Path(source).expanduser().read_text(encoding="utf-8").splitlines():
            left, _, value = line.strip().removeprefix("export ").partition("=")
            if left.strip() == name:
                return value.strip().strip("'\"") or None
    except OSError:
        pass
    return None


def write_private(path, text):
    """Replace a file atomically; NamedTemporaryFile creates it with mode 0600."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as file:
        staging = Path(file.name)
        try:
            file.write(text)
            file.close()
            staging.replace(path)
        finally:
            staging.unlink(missing_ok=True)


def save_config(config):
    write_private(config_path(), json.dumps(config, indent=2) + "\n")


def read_history():
    entries = []
    try:
        for line in history_path().read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                entries.append(json.loads(line))
            except ValueError:
                continue
    except FileNotFoundError:
        pass
    return entries


def add_history(text, engine, seconds, audio=0.0, clip="", failed=""):
    """`seconds`: the wait after the stop press; `audio`: the recording's length; `clip`: the recording's name;
    `failed`: why the engines before this one did not do it."""
    entries = read_history()[-(HISTORY_ENTRIES - 1):]
    entries.append({"time": datetime.now().isoformat(timespec="seconds"), "text": text,
                    "engine": engine, "seconds": round(seconds, 1), "audio_seconds": round(audio, 1),
                    **({"clip": clip} if clip else {}), **({"failed": failed} if failed else {})})
    write_private(history_path(), "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in entries))


def read_config():
    path = config_path()
    try:
        with path.open(encoding="utf-8") as file:
            config = json.load(file)
    except FileNotFoundError:
        return {}
    if not isinstance(config, dict):
        raise ValueError("Expected a JSON object in the dictation configuration.")
    if not all(isinstance(value, str) for value in config.values()):
        raise ValueError("Dictation configuration values must be strings.")
    MODELS.update({p: config.get(f"{p}_model", "").strip() or m for p, m in DEFAULT_MODELS.items()})
    VERTEX.update(project=config.get("GEMINI_VERTEX_PROJECT", "").strip(),
                  location=config.get("GEMINI_VERTEX_LOCATION", "").strip() or "us")
    HOSTS["gemini"] = vertex_host() if VERTEX["project"] else "generativelanguage.googleapis.com"
    return config


def configure(provider):
    config = read_config()
    if provider in KEY_NAMES:
        key_name = KEY_NAMES[provider]
        if not sys.stdin.isatty():
            raise ValueError("Run cloud setup in an interactive terminal.")
        key = getpass(f"{key_name} (Enter to keep the current key): ").strip()
        typed = bool(key)
        key = key or api_key(config, provider)
        if not key:
            raise ValueError(f"A {key_name} is required to enable {provider}.")
        if not key.isascii() or not key.isprintable() or any(c.isspace() for c in key):
            raise ValueError("The API key must contain only printable, non-space ASCII.")
        if typed or f"{key_name}_FILE" not in config:
            config[key_name] = key
    config["backend"] = provider
    save_config(config)
    print(f"Speak backend: {provider}")


def reason(exc):
    """What the system said, e.g. 'No route to host'."""
    exc = getattr(exc, "reason", exc)
    return getattr(exc, "strerror", None) or str(exc) or type(exc).__name__


def connect(provider):
    """Find out fast whether the provider can be reached; one retry rides out a momentary dropout."""
    for last_try in (False, True):
        try:
            socket.create_connection((HOSTS[provider], 443), timeout=CONNECT_SECONDS).close()
            return
        except OSError as exc:
            if last_try or isinstance(exc, TimeoutError):
                raise Unreachable(f"no connection ({reason(exc)})") from None
        time.sleep(0.5)


def multipart(fields, audio):
    """The Content-Type header and body of a form with the recording in its `file` field."""
    boundary = uuid4().hex
    parts = [
        (f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n'
         f'{value}\r\n').encode("utf-8")
        for name, value in fields
    ]
    parts.extend((
        (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="dictation.wav"\r\n'
         'Content-Type: audio/wav\r\n\r\n').encode("ascii"),
        audio,
        f"\r\n--{boundary}--\r\n".encode("ascii"),
    ))
    return {"Content-Type": f"multipart/form-data; boundary={boundary}"}, b"".join(parts)


def text_of(result):
    if not isinstance(result.get("text"), str):
        raise CloudError("invalid transcription response")
    return result["text"]


def post_json(url, headers, body, timeout, method="POST"):
    request = Request(url, data=body, headers={"User-Agent": "Speak/1", **headers}, method=method)
    try:
        with build_opener(NoRedirects).open(request, timeout=timeout) as response:
            data = {} if response.status == 204 else json.load(response)
    except HTTPError as exc:
        try:
            body = exc.read(65536)
        except (OSError, HTTPException):
            body = b""
        exc.close()
        # Only its codes are used: provider error bodies can contain excerpts of the audio or request.
        raise http_problem(exc.code, body, "gemini" if HOSTS["gemini"] in url else "") from None
    except HTTPException as exc:
        raise CloudError(f"network error ({type(exc).__name__})", "network") from None
    except OSError as exc:
        raise CloudError(f"network error ({reason(exc)})", "network") from None
    except (UnicodeError, ValueError):
        raise CloudError("invalid JSON response") from None
    if not isinstance(data, dict):
        raise CloudError("invalid response")
    return data


def note_usage(**values):
    LAST_USAGE.clear()
    LAST_USAGE.update({k: v for k, v in values.items() if isinstance(v, (int, float)) and not isinstance(v, bool)})


def vertex_transcribe(audio, token, timeout, vocabulary):
    parts = [{"inlineData": {"mimeType": "audio/wav", "data": base64.b64encode(audio).decode("ascii")}}]
    if vocabulary:
        parts.append({"text": "Vocabulary: " + ", ".join(vocabulary)})
    result = post_json(
        f"https://{vertex_host()}/v1/projects/{VERTEX['project']}/locations/{VERTEX['location']}"
        f"/publishers/google/models/{MODELS['gemini']}:generateContent",
        {"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        json.dumps({"contents": [{"role": "user", "parts": parts}]}).encode("utf-8"), timeout,
    )
    usage = result.get("usageMetadata") if isinstance(result.get("usageMetadata"), dict) else {}
    note_usage(input_tokens=usage.get("promptTokenCount"), output_tokens=usage.get("candidatesTokenCount"))
    try:
        return "".join(part.get("text", "") for part in result["candidates"][0]["content"]["parts"])
    except (KeyError, IndexError, TypeError, AttributeError):
        raise CloudError("invalid transcription response") from None


def gemini_transcribe(audio, key, lang, timeout, vocabulary=()):
    if VERTEX["project"]:
        return vertex_transcribe(audio, key, timeout, vocabulary)
    options = {"language_codes": [lang] if lang else list(LANGUAGES), "mode": "smart"}
    if vocabulary:
        options["custom_vocabulary"] = list(vocabulary)
    payload = {
        "model": MODELS["gemini"],
        "input": [{"type": "audio", "mime_type": "audio/wav",
                   "data": base64.b64encode(audio).decode("ascii")}],
        "store": False,
        "generation_config": {"transcription_config": options},
    }
    result = post_json(
        "https://generativelanguage.googleapis.com/v1beta/interactions",
        {"x-goog-api-key": key, "Content-Type": "application/json", "Api-Revision": "2026-05-20"},
        json.dumps(payload).encode("utf-8"), timeout,
    )
    if result.get("status") != "completed":
        raise CloudError("incomplete transcription")
    usage = result.get("usage") if isinstance(result.get("usage"), dict) else {}
    note_usage(input_tokens=usage.get("total_input_tokens"), output_tokens=usage.get("total_output_tokens"))
    try:
        return "".join(
            part["text"] for step in result["steps"] if step["type"] == "model_output"
            for part in step["content"] if part["type"] == "text"
        )
    except (KeyError, TypeError):
        raise CloudError("invalid transcription response") from None


def openai_transcribe(audio, key, lang, timeout, vocabulary=()):
    fields = [("model", MODELS["openai"])]
    fields += [("languages[]", code) for code in ([lang] if lang else LANGUAGES)]
    fields += [("keywords[]", term) for term in vocabulary]
    form, body = multipart(fields, audio)
    result = post_json("https://api.openai.com/v1/audio/transcriptions",
                       {"Authorization": f"Bearer {key}", **form}, body, timeout)
    usage = result.get("usage") if isinstance(result.get("usage"), dict) else {}
    if usage.get("type") == "duration":
        note_usage(billed_seconds=usage.get("seconds"))
    elif usage.get("type") == "tokens":
        note_usage(input_tokens=usage.get("input_tokens"), output_tokens=usage.get("output_tokens"))
    return text_of(result)


def elevenlabs_transcribe(audio, key, lang, timeout, vocabulary=()):
    first, *others = [lang] if lang else LANGUAGES
    fields = [("model_id", MODELS["elevenlabs"]), ("language_code", first),
              ("tag_audio_events", "false"), ("no_verbatim", "true")]
    fields += [("secondary_language_codes", code) for code in others]
    # Longer terms make the API reject the whole request.
    fields += [("keyterms", term) for term in vocabulary if len(term) <= 50 and len(term.split()) <= 5]
    form, body = multipart(fields, audio)
    return text_of(post_json("https://api.elevenlabs.io/v1/speech-to-text",
                             {"xi-api-key": key, **form}, body, timeout))


def soniox_transcribe(audio, key, lang, timeout, vocabulary=()):
    """Upload, start, poll, fetch; Soniox keeps both objects until they are deleted."""
    deadline = time.monotonic() + timeout
    auth = {"Authorization": f"Bearer {key}"}

    def call(method, path, body=None, headers=()):
        left = max(1, deadline - time.monotonic())
        return post_json(f"https://api.soniox.com/v1/{path}", {**auth, **dict(headers)}, body, left, method)

    created = []
    try:
        form, body = multipart([], audio)
        file_id = call("POST", "files", body, form)["id"]
        created.append(f"files/{file_id}")
        job = {"model": MODELS["soniox"], "file_id": file_id,
               "language_hints": [lang] if lang else list(LANGUAGES)}
        if vocabulary:
            job["context"] = {"terms": list(vocabulary)}
        path = "transcriptions/" + call("POST", "transcriptions", json.dumps(job).encode("utf-8"),
                                        {"Content-Type": "application/json"})["id"]
        created.insert(0, path)
        while (status := (job := call("GET", path))["status"]) != "completed":
            if status == "error":
                raise CloudError("transcription failed")
            if time.monotonic() > deadline:
                raise CloudError("timed out")
            time.sleep(0.3)
        if isinstance(job.get("audio_duration_ms"), (int, float)):
            note_usage(billed_seconds=job["audio_duration_ms"] / 1000)
        return text_of(call("GET", f"{path}/transcript"))
    except KeyError:
        raise CloudError("invalid transcription response") from None
    finally:
        for path in created:
            try:
                call("DELETE", path)
            except CloudError as exc:
                print(f"[speak] soniox: could not delete {path}: {exc}", file=sys.stderr)


def deepgram_transcribe(audio, key, lang, timeout, vocabulary=()):
    # mip_opt_out: do not keep the audio for model training.
    query = [("model", MODELS["deepgram"]), ("language", lang or "multi"), ("smart_format", "true"),
             ("mip_opt_out", "true"), *(("keyterm", term) for term in vocabulary)]
    result = post_json(f"https://api.deepgram.com/v1/listen?{urlencode(query)}",
                       {"Authorization": f"Token {key}", "Content-Type": "audio/wav"}, audio, timeout)
    note_usage(billed_seconds=(result.get("metadata") or {}).get("duration"))
    try:
        return result["results"]["channels"][0]["alternatives"][0]["transcript"]
    except (KeyError, IndexError, TypeError):
        raise CloudError("invalid transcription response") from None


def wav_bytes(audio):
    """The clip with a correct header: a recorder that was killed never wrote the length, and some engines
    then hear nothing."""
    try:
        samples = read_wav(audio)
    except (wave.Error, EOFError, ValueError):
        return audio.read_bytes()
    out = io.BytesIO()
    with wave.open(out, "wb") as file:
        file.setparams((1, 2, 16000, len(samples), "NONE", "not compressed"))
        file.writeframes(samples.tobytes())
    return out.getvalue()


def read_wav(audio):
    with wave.open(str(audio), "rb") as file:
        if (file.getframerate(), file.getnchannels(), file.getsampwidth()) != (16000, 1, 2):
            raise ValueError("Expected a 16 kHz mono 16-bit WAV recording.")
        # ffmpeg can leave a too large frame count in the header, so read what is there.
        data = file.readframes(min(file.getnframes(), audio.stat().st_size // 2))
        return array("h", data[:len(data) & ~1])


def ensure_local_model():
    if MACOS:
        return ensure_whisper_model()
    path = data_dir() / "models" / LOCAL_MODEL
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        partial = path.with_suffix(".part")
        print(f"Downloading {LOCAL_MODEL} (2.4 GB, once)", file=sys.stderr)
        subprocess.run(["curl", "-fL", "--retry", "5", "--retry-all-errors", "-C", "-", "-sS",
                        "-o", str(partial), LOCAL_MODEL_URL], check=True)
        partial.replace(path)
    return path


def load_local_model():
    import numpy
    import transcribe_cpp

    path = ensure_local_model()
    device = "cpu" if (data_dir() / "local-cpu").exists() else os.environ.get("SPEAK_DEVICE", "auto")
    try:
        model = transcribe_cpp.Model(path, backend=device)
    except Exception as exc:
        if device == "cpu":
            raise
        print(f"[speak] GPU load failed: {exc!r}. Using the CPU.", file=sys.stderr)
        model = transcribe_cpp.Model(path, backend="cpu")
    session = model.session()

    def run(audio, lang):
        samples = numpy.array(read_wav(audio), dtype=numpy.float32) / 32768
        # The model wants a language hint on very short clips.
        hint = lang or (LANGUAGES[0] if len(samples) < 4 * 16000 else None)
        return session.run(samples, language=hint, transcript_style="clean").text

    return run


def serve_local():
    """Keep the local model warm; answer one clip per connection, exit when idle."""
    lock = open(runtime_dir() / "local.lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return
    path = runtime_dir() / "local.sock"
    path.unlink(missing_ok=True)
    with socket.socket(socket.AF_UNIX) as server:
        server.bind(str(path))
        server.listen()
        server.settimeout(LOCAL_IDLE_SECONDS)
        try:
            # Clients that connect while the model loads wait in the queue.
            try:
                run, failure = load_local_model(), None
            except Exception as exc:
                run, failure = None, f"{type(exc).__name__}: {exc}"
            while True:
                connection, _ = server.accept()
                with connection:
                    try:
                        request = json.loads(connection.makefile("r").readline())
                        reply = {"error": failure} if failure else {
                            "text": run(Path(request["audio"]), request.get("lang"))}
                    except Exception as exc:
                        # E.g. a game took the GPU memory. Make room for a server on the CPU.
                        failure = f"{type(exc).__name__}: {exc}"
                        reply = {"error": failure}
                    try:
                        connection.sendall((json.dumps(reply) + "\n").encode())
                    except OSError:
                        pass
                if failure:
                    return
        except TimeoutError:
            pass
        finally:
            path.unlink(missing_ok=True)


def start_local_server(device=None):
    log = open(data_dir() / "local.log", "a" if device else "w")
    subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "--serve"], stdin=subprocess.DEVNULL,
                     stdout=log, stderr=log, start_new_session=True,
                     env={**os.environ, "SPEAK_DEVICE": device} if device else None)


def local_transcribe(audio, lang):
    """The local model; if it fails or its process dies (GPU memory, driver), once more on the CPU."""
    if MACOS:
        return whisper_transcribe(audio, lang)
    try:
        return ask_local_model(audio, lang)
    except TimeoutError:
        raise ValueError("Local transcription failed: it took too long") from None
    except (ValueError, OSError) as exc:
        if not local_model_ready():
            raise
        print(f"[speak] {exc}. Trying the CPU.", file=sys.stderr)
    return ask_local_model(audio, lang, "cpu")


def ask_local_model(audio, lang, device=None):
    request = (json.dumps({"audio": str(Path(audio).resolve()), "lang": lang}) + "\n").encode()
    path = runtime_dir() / "local.sock"
    # The first use may have to download the model before the server answers.
    timeout = 1800 if not local_model_ready() else max(300, 4 * audio_seconds(audio))
    started = None
    deadline = time.monotonic() + 15
    while True:
        with socket.socket(socket.AF_UNIX) as client:
            client.settimeout(timeout)
            try:
                client.connect(str(path))
            except (FileNotFoundError, ConnectionRefusedError):
                # Again every 2 s: a server that is just exiting still holds the lock.
                if started is None or time.monotonic() - started > 2:
                    start_local_server(device)
                    started = time.monotonic()
                if time.monotonic() > deadline:
                    raise ValueError(f"The local model did not start, see {data_dir() / 'local.log'}") from None
                time.sleep(0.05)
                continue
            client.sendall(request)
            line = client.makefile("r").readline()
        reply = json.loads(line) if line else {"error": "the local model server stopped"}
        if "error" in reply:
            raise ValueError(f"Local transcription failed: {reply['error']}")
        return reply["text"]


def report_fallback(problems):
    detail = f"{'; '.join(problems)}. Using the local model."
    print(f"[speak] {detail}", file=sys.stderr)
    if os.environ.get("SPEAK_DESKTOP") == "1":
        notify("Cloud dictation unavailable", detail)


def cloud_order(config):
    """The chosen engine, then every other one with a key. Empty if everything stays on this PC."""
    first = selected_backend(config)
    if first == "local":
        return []
    return [first, *(p for p in MODELS if p != first and api_key(config, p))]


def preload():
    """Warm up the local model if this dictation will need it: chosen, or the cloud is unreachable."""
    if MACOS:
        return  # whisper.cpp loads in about a second
    for provider in cloud_order(read_config())[:OFFLINE_AFTER]:
        try:
            connect(provider)
            return
        except Unreachable:
            pass
    if selected_backend(read_config()) == "local" or local_model_ready():
        start_local_server()


def selected_backend(config):
    provider = os.environ.get("SPEAK_BACKEND", config.get("backend", "local"))
    if provider not in PROVIDERS:
        raise ValueError(f"Unknown backend. Choose one of: {', '.join(PROVIDERS)}")
    return provider


def cloud_transcribe(provider, audio, config, lang):
    key = api_key(config, provider)
    if not key:
        raise CloudError(f"{KEY_NAMES[provider]} is missing")
    seconds = audio_seconds(audio)
    if seconds > MAX_SECONDS[provider]:
        raise CloudError(f"takes at most {MAX_SECONDS[provider] // 60} minutes")
    # Half the clip's length up to 2 minutes; very long clips get a fifth.
    timeout = min(120, max(12, seconds / 2)) if seconds < 600 else seconds / 5
    if custom := os.environ.get("SPEAK_CLOUD_TIMEOUT"):
        timeout = float(custom)
        if not 0 < timeout <= 300:
            raise ValueError("SPEAK_CLOUD_TIMEOUT must be between 0 and 300 seconds.")
    connect(provider)
    backend = {"openai": openai_transcribe, "gemini": gemini_transcribe, "elevenlabs": elevenlabs_transcribe,
               "soniox": soniox_transcribe, "deepgram": deepgram_transcribe}[provider]
    return backend(wav_bytes(audio), key, lang, timeout, read_vocabulary())


def is_silent(audio):
    try:
        samples = read_wav(audio)
    except (wave.Error, EOFError, ValueError):
        return False
    return max(map(abs, samples), default=0) < SILENT_PEAK


def transcribe(audio):
    """Return the text and the engine that produced it. Every engine gets its chance: the chosen one, the other
    cloud engines with a key, the local model. Raises NotTranscribed if none could do it."""
    config = read_config()
    order = cloud_order(config)
    lang = os.environ.get("SPEAK_LANG", "").strip() or None
    if is_silent(audio):
        return "", "silence"
    LAST_USAGE.clear()
    if not order:
        return local_transcribe(audio, lang), "local"
    problems, empty = [], []

    def cloud_round(providers):
        """The first text, or None. Returns the providers that may work again in a moment, too."""
        unreachable, passing = 0, []
        for provider in providers:
            try:
                text = cloud_transcribe(provider, audio, config, lang)
            except Exception as exc:  # noqa: BLE001  (whatever one engine does, the next one gets the clip)
                expected = isinstance(exc, (CloudError, ValueError))
                problems.append(f"{PROVIDER_NAMES[provider]}: {exc if expected else type(exc).__name__}")
                note_problem(provider, exc)
                if getattr(exc, "passing", False):
                    passing.append(provider)
                unreachable = unreachable + 1 if isinstance(exc, Unreachable) else 0
                if unreachable == OFFLINE_AFTER:
                    break
                continue
            clear_problem(provider)
            if text.strip():
                if problems:
                    print(f"[speak] {'; '.join(problems)}. Used {PROVIDER_NAMES[provider]}.", file=sys.stderr)
                LAST_USAGE["fallback"] = "; ".join(dict.fromkeys(problems))
                return (text, MODELS[provider]), []
            # Not silent, but no text. Believe it for a short clip or when a second engine agrees.
            empty.append(provider)
            problems.append(f"{PROVIDER_NAMES[provider]}: no text")
            unreachable = 0
            if len(empty) == 2 or audio_seconds(audio) < KEEP_EMPTY_SECONDS:
                return ("", MODELS[provider]), []
        return None, passing

    result, passing = cloud_round(order)
    if result:
        return result
    if not local_model_ready():
        # Never make the user wait for a 2.4 GB download here. One more round for errors that pass.
        if passing:
            time.sleep(RETRY_AFTER)
            result, _ = cloud_round(passing)
            if result:
                return result
        if empty:
            return "", MODELS[empty[0]]
        raise NotTranscribed("; ".join(dict.fromkeys(problems)) + "; the local model is not downloaded")
    report_fallback(problems)
    try:
        text = local_transcribe(audio, lang)
    except (ValueError, OSError) as exc:
        raise NotTranscribed(f"{'; '.join(problems)}; {exc}") from None
    LAST_USAGE.clear()
    LAST_USAGE["fallback"] = "; ".join(dict.fromkeys(problems))
    return text, "local"


def finish(audio, clip="", output=None):
    """Transcribe a dictation, hand over the text, then note it in the history and the statistics."""
    began = time.monotonic()
    text, engine = transcribe(audio)
    text = text.strip()
    if output:
        output.write(text)
        output.flush()
    # The text is out. A full disk or a damaged history must not turn it into a failure.
    try:
        length, wait = audio_seconds(audio), time.monotonic() - began
        reported = dict(LAST_USAGE)
        fallback = reported.pop("fallback", "")
        if engine != "silence":
            add_usage(engine, length, text=text, wait=wait, fallback=bool(fallback), reported=reported)
        if text:
            add_history(text, engine, wait, length, clip, fallback)
    except (ValueError, OSError) as exc:
        print(f"[speak] history not written: {exc}", file=sys.stderr)
    if not text and engine != "silence" and audio_seconds(audio) >= KEEP_EMPTY_SECONDS:
        raise NotTranscribed("No speech recognized")
    return text


def compare(audio):
    """Run one clip through every usable engine, so the choice rests on the user's own voice."""
    config = read_config()
    lang = os.environ.get("SPEAK_LANG", "").strip() or None

    def run(provider):
        began = time.monotonic()
        try:
            text = local_transcribe(audio, lang) if provider == "local" else \
                cloud_transcribe(provider, audio, config, lang)
            result = {"text": text.strip()}
        except (CloudError, ValueError, OSError) as exc:
            result = {"error": str(exc)}
        return {"engine": MODELS.get(provider, "local"), **result,
                "seconds": round(time.monotonic() - began, 1)}

    usable = [p for p in PROVIDERS if p == "local" or api_key(config, p)]
    with ThreadPoolExecutor(len(usable)) as pool:
        return list(pool.map(run, usable))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("audio", nargs="?", type=Path)
    parser.add_argument("--configure", choices=PROVIDERS, metavar="BACKEND",
                        help="Choose the first engine (%(choices)s) and save it for the desktop shortcut.")
    parser.add_argument("--compare", action="store_true", help="Print every engine's result as JSON.")
    parser.add_argument("--preload", action="store_true",
                        help="Warm up the local model if the next dictation will need it.")
    parser.add_argument("--download-model", action="store_true", help="Fetch the local model now.")
    parser.add_argument("--retry", nargs="?", const="", metavar="CLIP",
                        help="Transcribe the recordings that failed again, or the named one.")
    parser.add_argument("--serve", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    actions = (args.audio, args.configure, args.preload, args.download_model, args.serve,
               args.retry is not None)
    if sum(map(bool, actions)) != 1 or (args.compare and not args.audio):
        parser.error("provide one audio file or one action")
    if MACOS:
        # Discard stops us with SIGTERM. Leave through the normal way out, so that whisper-cli or the download
        # stops too and the temporary copy of the recording is deleted.
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    try:
        if args.configure:
            configure(args.configure)
        elif args.download_model:
            ensure_local_model()
        elif args.serve:
            serve_local()
        elif args.preload:
            prune_recordings()
            preload()
        elif args.retry is not None:
            failed = False
            for clip, text, problem in retry(args.retry or None):
                failed = failed or text is None
                print(text if text is not None else f"{clip}: {problem}",
                      file=sys.stdout if text is not None else sys.stderr, flush=True)
            if failed:
                sys.exit(1)
        elif args.compare:
            print(json.dumps(compare(args.audio), ensure_ascii=False))
        else:
            if os.environ.get("SPEAK_DESKTOP") == "1":
                finish(args.audio, current_clip(), sys.stdout)
            else:
                sys.stdout.write(transcribe(args.audio)[0].strip())
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"speak: {exc}\n")


if __name__ == "__main__":
    main()
