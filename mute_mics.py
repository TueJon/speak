#!/usr/bin/python3
"""Mute every other app's microphone while speak records.

Calls, browsers and recorders hear silence; you still hear them. Only their
own audio streams are muted (PulseAudio or PipeWire, like a per-app mute in the
sound settings); the microphone itself and speak's recorder stay untouched.
A stream you had muted yourself stays muted.

    mute_mics.py start   mute every unmuted microphone stream open right now
    mute_mics.py stop    unmute exactly the streams that start muted

speak calls start before its recorder opens the microphone, so its own stream
is never among them. An app that opens the microphone during the recording is
not muted.

PipeWire (WirePlumber) remembers a stream's mute per app and applies it to the
app's next stream. If a muted stream closes during the recording, stop opens a
short stream under the same app identity and unmutes it, so the app's next
stream is not muted. speak's own recorder is named "Speak" and opts out of that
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
    """{index: [program, identity]}; older files stored only the program."""
    try:
        state = json.loads(STATE.read_text())
        return {int(index): entry if isinstance(entry, list) else [entry, None] for index, entry in state.items()}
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
    left = {}
    now = streams()
    reopened = set()
    for index, (program, ident) in load_state().items():
        # An index can be reused by another program: only unmute the one that was muted.
        try:
            if index in now and now[index][0] == program:
                set_mute(index, False)
            elif ident and tuple(ident) not in reopened and not any(
                    s[2] == ident for s in now.values()):
                reopened.add(tuple(ident))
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
