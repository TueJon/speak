#!/usr/bin/python3
"""Mute every other app's microphone while speak records.

Calls, browsers and recorders hear silence; you still hear them. Only their
own audio streams are muted (PulseAudio or PipeWire, like a per-app mute in the
sound settings); the microphone itself and speak's recorder stay untouched.
A stream you had muted yourself stays muted.

    mute_mics.py start   mute every unmuted microphone stream open right now
    mute_mics.py stop    unmute them, and streams the same apps opened meanwhile

speak calls start before its recorder opens the microphone, so its own stream
is never among them. An app that first opens the microphone during the recording
is not muted.

PipeWire (WirePlumber) remembers a stream's mute per app and applies it to the
app's next stream. So a stream that a muted app opens during the recording starts
muted too; stop unmutes it. If the app has no stream left, stop opens a short one
under the same app identity and unmutes it, so the app's next stream is not
muted. speak's own recorder is named "Speak" and opts out of that
memory (state.restore-props=false), so it can never start muted.
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

RUNTIME = os.environ.get("XDG_RUNTIME_DIR") or f"/tmp/speak-{os.getuid()}"
STATE = Path(RUNTIME) / "speak" / "muted-streams.json"


OWN_NAME = "Speak"
# WirePlumber's key for a stream's remembered settings: the first of these that is set.
IDENTITY = ("media.role", "application.id", "application.name", "media.name")


def identity(properties):
    for name in IDENTITY:
        if properties.get(name):
            return [name, properties[name]]
    return None


def streams():
    """{index: (program, muted, identity, pid)} for every stream that reads from a microphone."""
    out = subprocess.run(["pactl", "-f", "json", "list", "source-outputs"],
                         check=True, capture_output=True, text=True, timeout=2).stdout
    found = {}
    for stream in json.loads(out or "[]"):
        properties = stream.get("properties", {})
        if properties.get("application.name") == OWN_NAME:
            continue
        found[stream["index"]] = (properties.get("application.process.binary", ""), stream.get("mute", False),
                                  identity(properties), properties.get("application.process.id"))
    return found


def set_mute(index, mute):
    subprocess.run(["pactl", "set-source-output-mute", str(index), "1" if mute else "0"],
                   check=True, timeout=2)


def load_state():
    """{index: [program, identity]}, or None for a stream that was already muted before the recording."""
    try:
        return {int(index): entry for index, entry in json.loads(STATE.read_text()).items()}
    except (OSError, ValueError, AttributeError):
        return {}


def save_state(muted):
    if not muted:
        STATE.unlink(missing_ok=True)
        return
    STATE.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(muted))
    tmp.replace(STATE)


def start():
    # A start without a stop (crash) keeps the earlier list, so stop still undoes it.
    muted = load_state()
    for index, (program, is_muted, ident, _) in streams().items():
        if not is_muted:
            set_mute(index, True)
            muted[index] = [program, ident]
        else:
            muted.setdefault(index, None)
    save_state(muted)


def forget_mute(ident):
    """Open a short stream as the closed app and unmute it, so PipeWire stores "not muted"."""
    name, value = ident
    recorder = subprocess.Popen(["parec", f"--property={name}={value}", "--raw"],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(30):
            for index, (_, is_muted, _, pid) in streams().items():
                if pid == str(recorder.pid):
                    if is_muted:
                        set_mute(index, False)
                    time.sleep(0.2)  # let WirePlumber save it before the stream closes
                    return
            time.sleep(0.05)
    finally:
        recorder.terminate()
        recorder.wait(timeout=2)


def stop():
    state = load_state()
    muted = {index: entry for index, entry in state.items() if entry}
    apps = [ident for _, ident in muted.values() if ident]
    left = {}
    now = streams()
    for index, (program, is_muted, ident, _) in now.items():
        # An index can be reused by another program: only unmute the one that was muted.
        ours = index in muted and muted[index][0] == program
        # Opened during the recording by an app that start muted: PipeWire muted it from memory.
        inherited = is_muted and index not in state and ident in apps
        if ours or inherited:
            try:
                set_mute(index, False)
            except (subprocess.SubprocessError, OSError):
                left[index] = [program, ident]
    still_open = [ident for _, _, ident, _ in now.values()]
    reopened = []
    for index, (program, ident) in muted.items():
        if ident and ident not in still_open and ident not in reopened:
            reopened.append(ident)
            try:
                forget_mute(ident)
            except (subprocess.SubprocessError, OSError):
                left[index] = [program, ident]
    save_state(left)


if __name__ == "__main__":
    action = sys.argv[1] if len(sys.argv) > 1 else ""
    if action == "start":
        start()
    elif action == "stop":
        stop()
    else:
        sys.exit(__doc__)
