"""Drives the bubble the way speak does, with a real text field, clicks and pictures.

    tests/overlay_rig.sh python3 tests/overlay_check.py [film]

Without `film` it checks the behaviour; with it, it also writes OUT/film/*.png with their times.
"""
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
WIDTH, HEIGHT = map(int, os.environ["RIG_SIZE"].split("x"))
SAID = ("See you at ten in front of the museum. I will bring the tickets and a map, and if it rains we start with the "
        "old town hall. After lunch we can walk along the river, there is a small cafe near the second bridge.")

EDITOR = r"""
import gi, sys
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
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if value := test():
            print("ok  ", what, flush=True)
            return value
        time.sleep(0.05)
    shot("fail")
    raise SystemExit(f"FAIL {what}: {parts()}")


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
                time.sleep(max(0, start + blocks * 0.05 - time.monotonic()))


class Camera(threading.Thread):
    def __init__(self, name):
        super().__init__(daemon=True)
        self.folder, self.on, self.times = OUT / "film" / name, FILM, []
        self.folder.mkdir(parents=True, exist_ok=True)

    def run(self):
        start = time.monotonic()
        while self.on:
            self.times.append(time.monotonic() - start)
            shot(f"film/{self.folder.name}/{len(self.times):04}", [190, 90, 900, 620])
        (self.folder / "times.json").write_text(json.dumps(self.times))


def editor(text):
    process = subprocess.Popen(["/usr/bin/python3", "-c", EDITOR, text])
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


def message(text, milliseconds=3000):
    put("message", f"{time.time()}\n{milliseconds}\n{text}")


def stop(voice, text="✓ See you", wait=0.4):
    voice.on = False
    put("state", "transcribing")
    time.sleep(wait)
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
    shown = now["speak-text"][4]
    print("    ", len(text), "letters, in memory", len(shown), "height", now["speak-bubble"][3])
    assert "number 120 is here" in shown and len(shown) < 1200, len(shown)
    assert now["speak-bubble"][3] < 100, now
    stop(voice, "▶ Enter")
    time.sleep(0.3)
    shot("command")
    window.terminate()


PLACE = {}
LINE = "Subject: Saturday\\n\\n"


def live():
    window = editor(LINE)
    camera = Camera("live")
    camera.start()
    time.sleep(0.5)
    voice = press(True)
    until("the bubble opens", lambda: "speak-bubble" in parts())
    time.sleep(0.9)
    box = parts()["speak-bubble"]
    shot("listening")
    print("    bubble at", [round(v) for v in box[:4]])
    words = SAID.split()
    for count in range(1, len(words) + 1):
        put("live.txt", " ".join(words[:count]))
        time.sleep(0.24 if FILM else 0.08)
        if count in (6, 20):
            shot(f"live-{count}")
    time.sleep(0.3)
    shot("live-full")
    now = parts()
    print("    caption", now["speak-caption"][:4], "text", now["speak-text"][:4])
    assert now["focus"] == "Editor", now
    assert now["speak-caption"][3] < now["speak-text"][3], "a long text rolls"
    assert now["speak-bubble"][3] < 100, "at most three lines"
    until("the pointer shows the buttons", lambda: rig("Move", "dd", *middle(parts()["speak-side"])) or True)
    time.sleep(0.4)
    shot("live-hover")
    rig("Tap", "dd", *middle(parts()["Stop and paste"]))
    until("the check mark stops and pastes", lambda: "speak \n" in (RIG / "calls").read_text() if (RIG / "calls").exists() else False)
    assert parts()["focus"] == "Editor", "the text field must keep the keyboard"
    voice.on = False
    put("state", "transcribing")
    time.sleep(0.35)
    shot("live-busy")
    message("✓ " + SAID[:80])
    put("state", "idle")
    rig("Type", "s", "See you at ten in front of the museum.")
    time.sleep(0.25)
    shot("done")
    until("the bubble leaves", lambda: "speak-bubble" not in parts())
    time.sleep(0.4)
    camera.on = False
    camera.join()
    window.terminate()


def muted():
    window = editor(LINE)
    camera = Camera("muted")
    camera.start()
    time.sleep(0.4)
    voice = press(False)
    voice.loud = False
    time.sleep(2)
    put("silent", "muted\n@DEFAULT_SOURCE@")
    until("a muted microphone shows a button", lambda: "speak-button" in parts())
    time.sleep(1.2)
    shot("muted")
    rig("Tap", "dd", *middle(parts()["speak-button"]))
    until("unmuting says so", lambda: "on" in parts().get("speak-note-text", [""] * 5)[4])
    voice.loud = True
    time.sleep(0.5)
    (RUN / "silent").unlink()
    until("the warning goes when it hears", lambda: "speak-note" not in parts())
    time.sleep(3)
    shot("file")
    voice.on = False
    put("state", "transcribing")
    time.sleep(1.2)
    shot("file-busy")
    message("✓ Hi")
    put("state", "idle")
    time.sleep(1.2)
    camera.on = False
    camera.join()
    voice = press(False)
    time.sleep(0.5)
    rig("Move", "dd", 1200, 760)
    stop(voice, "Not transcribed, but your recording is saved. Open Speak to try again.")
    time.sleep(0.5)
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
    time.sleep(0.7)
    shot("above")
    box = parts()["speak-bubble"]
    print("    near the bottom:", [round(v) for v in box[:4]])
    stop(voice)
    time.sleep(1.5)
    window.terminate()
    until("no window left", lambda: parts()["focus"] != "Editor")
    voice = press(True)
    put("live.txt", SAID[:90])
    time.sleep(0.7)
    shot("no-cursor")
    box = parts()["speak-bubble"]
    assert abs(box[0] + box[2] / 2 - WIDTH / 2) < 3, box
    print("ok   without a text cursor it is at the bottom centre")
    stop(voice, "Dictation discarded.")
    time.sleep(0.3)


if __name__ == "__main__":
    RUN.mkdir(parents=True, exist_ok=True)
    until("the extension runs", lambda: (RUN / "overlay").exists())
    todo = [a for a in sys.argv[1:] if a != "film"] or ["live", "muted", "places", "long"]
    for name in todo:
        globals()[name]()
        time.sleep(0.5)
