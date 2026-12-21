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
"""
import json
import os
import subprocess
import sys
from pathlib import Path

RUNTIME = os.environ.get("XDG_RUNTIME_DIR") or f"/tmp/speak-{os.getuid()}"
STATE = Path(RUNTIME) / "speak" / "muted-streams.json"


def streams():
    """{index: (program, muted)} for every stream that reads from a microphone."""
    out = subprocess.run(["pactl", "-f", "json", "list", "source-outputs"],
                         check=True, capture_output=True, text=True, timeout=2).stdout
    found = {}
    for stream in json.loads(out or "[]"):
        program = stream.get("properties", {}).get("application.process.binary", "")
        found[stream["index"]] = (program, stream.get("mute", False))
    return found


def set_mute(index, mute):
    subprocess.run(["pactl", "set-source-output-mute", str(index), "1" if mute else "0"],
                   check=True, timeout=2)


def load_state():
    try:
        return {int(index): program for index, program in json.loads(STATE.read_text()).items()}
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
    for index, (program, is_muted) in streams().items():
        if not is_muted:
            set_mute(index, True)
            muted[index] = program
    save_state(muted)


def stop():
    left = {}
    now = streams()
    for index, program in load_state().items():
        # An index can be reused by another program: only unmute the one that was muted.
        if index in now and now[index][0] == program:
            try:
                set_mute(index, False)
            except subprocess.SubprocessError:
                left[index] = program
    save_state(left)


if __name__ == "__main__":
    action = sys.argv[1] if len(sys.argv) > 1 else ""
    if action == "start":
        start()
    elif action == "stop":
        stop()
    else:
        sys.exit(__doc__)
