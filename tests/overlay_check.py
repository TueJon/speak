"""Drives the bubble the way speak does, with a real text field, clicks and pictures.

    tests/overlay_rig.sh python3 tests/overlay_check.py [film]

Without `film` it checks the behaviour; with it, it also writes OUT/film/*.png with their times.
"""
import itertools
import json
import math
import os
from pathlib import Path
import random
import struct
import subprocess
import sys
import threading
import time

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib

RIG, OUT = Path(os.environ["RIG"]), Path(os.environ["OUT"])
RUN = RIG / "run/speak"
WAV = RIG / "state/speak/recordings/current.wav"
FILM = "film" in sys.argv
SLOW = float(os.environ.get("RIG_SLOW", 1))
WIDTH, HEIGHT = map(int, os.environ["RIG_SIZE"].split("x"))
SAID = ("See you at ten in front of the museum. I will bring the tickets and a map, and if it rains we start with the "
        "old town hall. After lunch we can walk along the river, there is a small cafe near the second bridge.")

EDITOR = r"""
import gi, os, sys
gi.require_version("Gtk", "4.0")
from gi.repository import Gtk, GLib
app = Gtk.Application(application_id="at.speak.Editor")
def activate(app):
    window = Gtk.ApplicationWindow(application=app, title="Editor", default_width=860, default_height=560)
    text = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD, left_margin=28, right_margin=28, top_margin=24, monospace=False)
    css = Gtk.CssProvider(); css.load_from_string("textview { font-size: 15px; }")
    Gtk.StyleContext.add_provider_for_display(window.get_display(), css, 800)
    text.get_buffer().set_text(sys.argv[1].replace("\\n", "\n"))
    window.set_child(text); window.present(); text.grab_focus()
    def look():
        path = sys.argv[2] + "/paste"
        try: said = open(path).read(); os.unlink(path)
        except OSError: return True
        text.get_buffer().insert_at_cursor(said); return True
    GLib.timeout_add(15, look)
app.connect("activate", activate); app.run([])
"""


def rig(method, signature="", *args):
    bus = Gio.bus_get_sync(Gio.BusType.SESSION)
    return bus.call_sync("at.speak.Rig", "/at/speak/Rig", "at.speak.Rig", method,
                         GLib.Variant(f"({signature})", args) if signature else None, None, 0, 5000, None).unpack()


def parts():
    return json.loads(rig("Parts")[0])


def put(name, text):
    """As speak does: a rename, so that nobody reads half a file."""
    staging = RUN / f"{name}.tmp"
    staging.write_text(text)
    staging.replace(RUN / name)


def shot(name, area=None):
    rig("Shot", "sai", str(OUT / f"{name}.png"), area or [0, 0, WIDTH, HEIGHT])


def until(what, test, seconds=4):
    end = time.monotonic() + seconds * SLOW
    while time.monotonic() < end:
        if value := test():
            print("ok  ", what, flush=True)
            return value
        time.sleep(0.05)
    shot("fail")
    raise SystemExit(f"FAIL {what}: {parts()}")


def nap(seconds):
    time.sleep(seconds * SLOW)


def middle(box):
    return box[0] + box[2] / 2, box[1] + box[3] / 2


class Voice(threading.Thread):
    """Writes a WAV the way ffmpeg does, with noise that rises and falls like syllables."""

    def __init__(self):
        super().__init__(daemon=True)
        self.loud, self.on, self.spoken = True, True, 0

    def run(self):
        with WAV.open("wb", buffering=0) as file:
            file.write(b"RIFF" + bytes(74))
            start, blocks = time.monotonic(), 0
            while self.on:
                t = blocks * 0.05
                swing = (0.25 + 0.75 * abs(math.sin(t * 9.4))) * (0.55 + 0.45 * math.sin(t * 2.7)) * (math.sin(t * 1.7) > -0.85)
                size = 60 + 3800 * swing if self.loud else 0
                file.write(struct.pack("<800h", *(int(random.gauss(0, size)) if size else 0 for _ in range(800))))
                blocks += 1
                time.sleep(max(0, start + blocks * 0.05 * SLOW - time.monotonic()))


class Camera(threading.Thread):
    def __init__(self, name):
        super().__init__(daemon=True)
        self.folder, self.on, self.times = OUT / "film" / name, FILM, []
        self.folder.mkdir(parents=True, exist_ok=True)

    def run(self):
        start = time.monotonic()
        while self.on:
            self.times.append(time.monotonic() - start)
            shot(f"film/{self.folder.name}/{len(self.times):05}", [200, 130, 640, 260])
        (self.folder / "times.json").write_text(json.dumps(self.times))


def editor(text):
    process = subprocess.Popen(["/usr/bin/python3", "-c", EDITOR, text, str(RIG)])
    until("the text field has the keyboard", lambda: parts()["focus"] == "Editor", 15)
    time.sleep(0.6)
    return process


def press(live):
    (RIG / "config/speak").mkdir(parents=True, exist_ok=True)
    (RIG / "config/speak/config.json").write_text(json.dumps({"live": "on" if live else "off", **PLACE}))
    for name in ("live.txt", "silent"):
        (RUN / name).unlink(missing_ok=True)
    put("state", "starting")
    voice = Voice()
    voice.start()
    time.sleep(0.1)
    put("state", "recording")
    return voice


def paste(text):
    """All at once, as a real paste."""
    (RIG / "paste.tmp").write_text(text)
    (RIG / "paste.tmp").replace(RIG / "paste")


def message(text, milliseconds=3000):
    put("message", f"{time.time()}\n{milliseconds}\n{text}")


def stop(voice, text="✓ See you", wait=0.4):
    voice.on = False
    put("state", "transcribing")
    nap(wait)
    message(text)
    put("state", "idle")


def long():
    """Minutes of live text: still three lines, the newest words in view, and only the last lines in memory."""
    window = editor(LINE)
    voice = press(True)
    text = ""
    for number in range(1, 121):
        text += f"Sentence number {number} is here. "
        put("live.txt", text)
        time.sleep(0.03)
    time.sleep(0.5)
    shot("long")
    now = parts()
    shown = now["words"]
    print("    ", len(text), "letters, in memory", len(shown), "height", now["speak-bubble"][3])
    assert "number 120 is here" in shown and len(shown) < 1200, len(shown)
    assert now["speak-bubble"][3] < 100, now
    stop(voice, "▶ Enter")
    time.sleep(0.3)
    shot("command")
    window.terminate()


PLACE = {}
LINE = "Subject: Saturday\\n\\n"


def smooth(frames, what):
    """No picture may turn away from the movement of the two before it by more than the springs do.

    The largest change, 375 px in width, turns by 5.4 px per 60th of a second; a jump of 10 px by 10 or more."""
    names, limits = ("x", "y", "width", "height", "opacity", "scale"), (3, 3, 8, 4, 90, 0.09)
    frames = [f for i, f in enumerate(frames) if f[6] > 0 and (not i or f[0] > frames[i - 1][0])]
    gaps = sorted((b[1] - a[1]) / SLOW for a, b in zip(frames, frames[1:]))
    print(f"    {what}: {len(frames)} pictures, one every {gaps[len(gaps) // 2]:.1f} ms (95 %: {gaps[int(len(gaps) * .95)]:.1f})")
    cost = sorted(f[8] for f in frames)
    print(f"    own work per picture: {cost[len(cost) // 2]:.2f} ms, 99 %: {cost[int(len(cost) * .99)]:.2f}, most {cost[-1]:.2f}")
    worst = [0] * 6
    for a, b, c in zip(frames, frames[1:], frames[2:]):
        first, second = b[0] - a[0], c[0] - b[0]
        for i in range(6):
            turn = abs((c[i + 2] - b[i + 2]) / second - (b[i + 2] - a[i + 2]) / first) * 16.7
            worst[i] = max(worst[i], turn * min(1, 16.7 / ((first + second) / 2)))
    print("    sharpest turn:", ", ".join(f"{n} {w:.2f}/{l}" for n, w, l in zip(names, worst, limits)))
    for name, value, limit in zip(names, worst, limits):
        assert value <= limit, f"{what}: {name} jumps ({value:.2f} > {limit})"


def track(on):
    return json.loads(rig("Track", "b", on)[0] or "[]")


def live():
    window = editor(LINE)
    camera = Camera("live")
    camera.start()
    nap(0.5)
    track(True)
    voice = press(True)
    until("the bubble opens", lambda: "speak-bubble" in parts())
    nap(0.9)
    box = parts()["speak-bubble"]
    shot("listening")
    print("    bubble at", [round(v) for v in box[:4]])
    words = SAID.split()
    count = 0
    # In the film like an engine: one to three words at once.
    for size in itertools.cycle([1, 2, 1, 3, 2, 1, 2, 3, 1, 2] if FILM else [1]):
        if count >= len(words):
            break
        count += size
        put("live.txt", " ".join(words[:count]))
        nap(0.22 * size if FILM else 0.08)
        if count in (6, 20):
            shot(f"live-{count}")
    nap(0.3)
    shot("live-full")
    now = parts()
    assert now["focus"] == "Editor", now
    assert now["words"].endswith(words[-1]), now["words"]
    assert now["speak-bubble"][3] < 100, "at most three lines"
    until("the pointer shows the buttons", lambda: rig("Move", "dd", *middle(parts()["speak-bubble"])) or "speak-buttons" in parts())
    nap(0.4)
    shot("live-hover")
    rig("Tap", "dd", *middle(parts()["Stop and paste"]))
    until("the check mark stops and pastes", lambda: "speak \n" in (RIG / "calls").read_text() if (RIG / "calls").exists() else False)
    assert parts()["focus"] == "Editor", "the text field must keep the keyboard"
    voice.on = False
    put("state", "transcribing")
    nap(0.35)
    shot("live-busy")
    put("pasting", "")
    until("a lit cursor flies to the text field", lambda: "speak-spark" in parts(), 1)
    nap(0.12)
    shot("sent")
    paste("See you at ten in front of the museum. I will bring the tickets and a map, and if it rains we start with "
          "the old town hall.")
    nap(0.1)
    message("✓ " + SAID[:80])
    (RUN / "pasting").unlink()
    put("state", "idle")
    nap(0.25)
    until("and melts into its cursor", lambda: "speak-spark" not in parts())
    shot("done")
    until("the bubble leaves", lambda: "speak-bubble" not in parts())
    smooth(track(False), "from the first word to the check mark")
    nap(0.4)
    camera.on = False
    camera.join()
    window.terminate()


def muted():
    window = editor(LINE)
    camera = Camera("muted")
    camera.start()
    nap(0.4)
    track(True)
    voice = press(False)
    voice.loud = False
    nap(2)
    put("silent", "muted\n@DEFAULT_SOURCE@")
    until("a muted microphone shows a button", lambda: "speak-button" in parts())
    nap(1.2)
    shot("muted")
    rig("Tap", "dd", *middle(parts()["speak-button"]))
    until("unmuting says so", lambda: "on" in parts().get("speak-note-text", [""] * 5)[4])
    voice.loud = True
    nap(0.5)
    (RUN / "silent").unlink()
    until("the warning goes when it hears", lambda: "speak-note-text" not in parts())
    nap(3)
    shot("file")
    voice.on = False
    put("state", "transcribing")
    nap(1.2)
    shot("file-busy")
    message("✓ Hi")
    put("state", "idle")
    nap(1.2)
    smooth(track(False), "warning, waveform and check mark")
    camera.on = False
    camera.join()
    voice = press(False)
    nap(0.5)
    rig("Move", "dd", 1200, 760)
    stop(voice, "Not transcribed, but your recording is saved. Open Speak to try again.")
    nap(0.5)
    shot("failed")
    rig("Tap", "dd", *middle(parts()["speak-button"]))
    until("Open Speak opens it", lambda: (RIG / "calls").exists() and "speak app" in (RIG / "calls").read_text())
    until("and the bubble leaves", lambda: "speak-bubble" not in parts())
    window.terminate()


def places():
    window = editor("\\n".join(f"Line {n}" for n in range(1, 24)) + "\\n")
    rig("Type", "s", "x")
    voice = press(True)
    put("live.txt", SAID[:90])
    nap(0.7)
    shot("above")
    box = parts()["speak-bubble"]
    print("    near the bottom:", [round(v) for v in box[:4]])
    stop(voice)
    nap(1.5)
    window.terminate()
    until("no window left", lambda: parts()["focus"] != "Editor")
    voice = press(True)
    put("live.txt", SAID[:90])
    nap(0.7)
    shot("no-cursor")
    box = parts()["speak-bubble"]
    assert abs(box[0] + box[2] / 2 - WIDTH / 2) < 3, box
    print("ok   without a text cursor it is at the bottom centre")
    stop(voice, "Dictation discarded.")
    nap(0.3)


if __name__ == "__main__":
    RUN.mkdir(parents=True, exist_ok=True)
    until("the extension runs", lambda: (RUN / "overlay").exists())
    todo = [a for a in sys.argv[1:] if a != "film"] or ["live", "muted", "places", "long"]
    for name in todo:
        globals()[name]()
        nap(0.5)
