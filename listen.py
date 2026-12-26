#!/usr/bin/env python3
"""Warn while a recording hears nothing: `listen.py WAV RECORDER_PID MICROPHONE`.

`speak` starts it with the recorder. It reads the growing WAV and shows a notification when no speech arrives,
so nobody talks for minutes into a muted microphone. The notification stays until it is clicked away, and closes by
itself once speech arrives or the recording ends. It never touches the recording.
"""
import os
from pathlib import Path
import re
import subprocess
import sys
import time

import numpy

from live import RATE, GrowingWav, write_atomic
import transcribe as core

POLL = 0.25
FRAME = RATE // 10      # samples that are judged together: 0.1 s
SPEECH = 100            # RMS of 16-bit samples; quiet speech is above it, a muted microphone far below
DEAD = 4                # peak that no open microphone stays under: a mute, or no signal at all
SPEECH_FRAMES = 3       # so the key press or the start sound alone does not count as speech
DEAD_SECONDS = 2        # no signal since the start
QUIET_SECONDS = 5       # a signal, but no speech since the start
LOST_SECONDS = 8        # no signal after speech; longer, as noise suppression sends plain silence in pauses


class Listener:
    """Decides from the audio and the time whether to warn."""

    def __init__(self, now):
        self.started = self.alive = now   # alive: the last time the microphone gave any signal
        self.speech = 0                   # frames with speech since the start or the last warning
        self.heard = False                # speech at any time
        self.warned = False
        self.rest = b""

    def feed(self, pcm, now):
        pcm = self.rest + pcm
        whole = len(pcm) - len(pcm) % (2 * FRAME)
        self.rest = pcm[whole:]
        if not whole:
            return
        frames = numpy.frombuffer(pcm[:whole], dtype="<i2").astype(numpy.float64).reshape(-1, FRAME)
        if numpy.abs(frames).max() > DEAD:
            self.alive = now
        # Around the mean: a constant offset is no sound.
        self.speech += int((frames.std(axis=1) >= SPEECH).sum())
        if self.speech >= SPEECH_FRAMES:
            self.heard, self.warned = True, False

    def silent(self, now):
        """True while the user should know that nothing is heard."""
        if not self.warned:
            dead = now - self.alive
            if self.heard:
                self.warned = dead >= LOST_SECONDS
            else:
                self.warned = dead >= DEAD_SECONDS or now - self.started >= QUIET_SECONDS
            if self.warned:
                self.speech = 0
        return self.warned


def muted(microphone):
    try:
        out = subprocess.run(["pactl", "get-source-mute", microphone], capture_output=True, text=True, timeout=2,
                             env=os.environ | {"LC_ALL": "C"}).stdout
    except (OSError, subprocess.SubprocessError):
        return False
    return "yes" in out


def runtime(name):
    return core.runtime_dir() / name


def overlay():
    """Whether the GNOME extension runs. It shows the warning itself, from the file "silent"."""
    try:
        pid = runtime("overlay").read_text().strip()
        return Path(f"/proc/{pid}/comm").read_text().strip() == "gnome-shell"
    except OSError:
        return False


def show(microphone):
    """Show the warning and return its id, or None."""
    silenced = muted(microphone)
    write_atomic(runtime("silent"), f"{'muted' if silenced else 'quiet'}\n{microphone}")
    if overlay():
        return None
    if silenced:
        text = "Your microphone is muted. Unmute it and say it again."
    else:
        text = "No speech arrives. Is the microphone muted, or the wrong one selected?"
    try:
        out = subprocess.run(["notify-send", "-a", "Speak", "-u", "critical", "-i", "microphone-disabled-symbolic",
                              "--print-id", "Recording, but Speak hears nothing", text],
                             capture_output=True, text=True, timeout=5).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    return out if out.isdigit() else None


def close(notification):
    try:
        subprocess.run(["gdbus", "call", "--session", "--dest", "org.freedesktop.Notifications",
                        "--object-path", "/org/freedesktop/Notifications",
                        "--method", "org.freedesktop.Notifications.CloseNotification", notification],
                       capture_output=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        pass


def recording(pid, wav):
    try:
        return os.fsencode(wav) in Path(f"/proc/{pid}/cmdline").read_bytes()
    except OSError:
        return False


def main():
    wav, pid, microphone = sys.argv[1:4]
    if not re.fullmatch(r"[1-9]\d*", pid):
        sys.exit(__doc__)
    source = GrowingWav(Path(wav))
    listener = Listener(time.monotonic())
    shown, notification = False, None
    while recording(pid, wav):
        now = time.monotonic()
        listener.feed(source.read(), now)
        silent = listener.silent(now)
        if silent and not shown:
            notification = show(microphone)
        elif shown and not silent:
            runtime("silent").unlink(missing_ok=True)
            if notification:
                close(notification)
                notification = None
        shown = silent
        time.sleep(POLL)
    runtime("silent").unlink(missing_ok=True)
    if notification:
        close(notification)


if __name__ == "__main__":
    main()
