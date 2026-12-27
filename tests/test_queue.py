"""Dictate again while earlier clips are still transcribed: order, joining, discarding."""
from pathlib import Path
import os
import shutil
import subprocess
import time
import unittest

import test_cancel
from test_cancel import HOOKS

REPO = Path(__file__).resolve().parents[1]
# Each clip is transcribed until its own number is released: the first one waits for "release1".
FAKE_PYTHON = """#!/bin/sh
[ "$2" = --preload ] && exit 0
case "$1" in */listen.py) exit 0 ;; esac
case "$1" in */live.py)
    trap 'sleep 0.2; echo "Live $SPEAK_CLIP" > "$3"; exit 0' USR1
    while :; do sleep 0.02; done ;; esac
n=1; while ! mkdir "$SPEAK_TEST_ROOT/clip$n" 2>/dev/null; do n=$((n + 1)); done
echo "transcribe $n $SPEAK_CLIP" >> "$SPEAK_TEST_ROOT/calls"
while [ -d "$SPEAK_TEST_ROOT" ] && [ ! -f "$SPEAK_TEST_ROOT/release$n" ]; do sleep 0.02; done
[ -f "$SPEAK_TEST_ROOT/fail$n" ] && { echo "speak: offline" >&2; exit 1; }
cat "$SPEAK_TEST_ROOT/say$n" 2>/dev/null || echo "Clip $n."
"""
WAYLAND = HOOKS + r"""
wl-copy() { local t; t="$(cat)"; [[ "${1:-}" == --primary ]] || log "copied [${t//$'\n'/|}]"; }
"""
# Stands in for pasted.py: the text stays unpasted if the test says so.
PASTED = """import os, pathlib, sys, time
if os.path.exists(os.environ["SPEAK_TEST_ROOT"] + "/nobody"):
    pathlib.Path(sys.argv[1]).write_text(sys.stdin.read())
"""


class QueueTests(test_cancel.CancelTests):
    def setUp(self):
        super().setUp()
        (self.root / "app/venv/bin/python").write_text(FAKE_PYTHON)
        (self.root / "app/pasted.py").write_text(PASTED)
        (self.root / "app/press_keys.py").write_text(
            "import os; open(os.environ['SPEAK_TEST_ROOT'] + '/calls', 'a').write('paste\\n')\n")
        (self.root / "hooks.bash").write_text(WAYLAND)
        self.env |= {"XDG_SESSION_TYPE": "wayland", "WAYLAND_DISPLAY": "wayland-0", "XDG_CURRENT_DESKTOP": "GNOME"}
        self.stops = []

    def tearDown(self):
        for n in range(1, 5):
            (self.root / f"release{n}").touch()
        for stop in self.stops:
            stop.wait(timeout=10)
        super().tearDown()

    def dictate(self):
        """Start and stop a recording; its transcription goes on."""
        number = len(self.stops) + 1
        self.assertEqual(self.speak(), 0)
        self.assertEqual(self.read("state"), "recording")
        self.stops.append(subprocess.Popen(["bash", str(self.wrapper)], env=self.env))
        self.wait_for(f"transcribe {number} ")

    def read(self, name):
        return (self.state / name).read_text()

    def release(self, number, wait=True):
        (self.root / f"release{number}").touch()
        if wait:
            self.assertEqual(self.stops[number - 1].wait(timeout=8), 0)

    def until(self, test):
        end = time.monotonic() + 5
        while not test() and time.monotonic() < end:
            time.sleep(0.01)
        self.assertTrue(test())

    def copied(self):
        return [line[8:-1] for line in self.calls().splitlines() if line.startswith("copied [")]

    def done(self):
        self.assertEqual(self.read("state"), "idle")
        self.assertEqual(self.recordings(), [])
        self.assertEqual(list((self.state / "jobs").iterdir()), [])

    def test_the_next_recording_starts_while_the_last_clip_is_transcribed(self):
        self.dictate()
        self.assertEqual(self.read("state"), "transcribing")
        self.assertEqual(self.speak(), 0)
        self.assertEqual(self.read("state"), "recording")
        self.release(1)  # pasted while the second one records
        self.assertEqual(self.copied(), ["Clip 1."])
        self.assertEqual(self.read("state"), "recording")
        self.assertNotIn("subtle-done", self.calls())
        self.assertNotIn("complete.oga", self.calls())
        (self.root / "release2").touch()
        self.assertEqual(self.speak(), 0)
        self.assertEqual(self.copied(), ["Clip 1.", "Clip 2."])
        self.done()

    def test_a_clip_that_is_ready_first_waits_and_both_are_pasted_at_once(self):
        self.dictate()
        self.dictate()
        self.release(2, wait=False)
        self.until(lambda: list((self.state / "jobs").glob("*/ready")))
        self.assertEqual(self.copied(), [])
        self.release(1)
        self.release(2)
        self.assertEqual(self.copied(), ["Clip 1.||Clip 2."])
        self.assertEqual(self.calls().count("\npaste"), 1)
        self.done()

    def test_three_clips_keep_their_order(self):
        for _ in range(3):
            self.dictate()
        self.release(3, wait=False)
        self.release(2, wait=False)
        self.until(lambda: len(list((self.state / "jobs").glob("*/ready"))) == 2)
        self.release(1)
        self.release(2)
        self.release(3)
        self.assertEqual("||".join(self.copied()), "Clip 1.||Clip 2.||Clip 3.")
        self.done()

    def test_what_nobody_pasted_gets_the_next_dictation_as_a_new_paragraph(self):
        (self.root / "nobody").touch()
        self.dictate()
        self.release(1)
        self.assertIn("not pasted yet: Clip 1.", self.calls())
        self.dictate()
        (self.root / "nobody").unlink()
        self.release(2)
        self.dictate()
        self.release(3)
        self.assertEqual(self.copied(), ["Clip 1.", "Clip 1.||Clip 2.", "Clip 3."])
        self.done()

    def test_without_auto_paste_an_unpasted_text_grows(self):
        self.write_config('{\n  "auto_paste": "off"\n}\n')
        (self.root / "nobody").touch()
        for number in (1, 2):
            self.dictate()
            self.release(number)
        self.assertEqual(self.copied(), ["Clip 1.", "Clip 1.||Clip 2."])
        self.assertNotIn("\npaste", self.calls())

    def test_a_failed_clip_does_not_hold_up_the_next_one(self):
        (self.root / "fail1").touch()
        self.dictate()
        self.dictate()
        self.release(2, wait=False)
        (self.root / "release1").touch()
        self.assertEqual(self.stops[0].wait(timeout=8), 1)
        self.release(2)
        self.assertEqual(self.copied(), ["Clip 2."])
        note, clip = self.recordings()
        self.assertEqual((self.clips / note).read_text(), "offline\n")

    def test_discard_takes_the_recording_first_and_then_the_newest_clip(self):
        self.dictate()
        self.dictate()
        self.assertEqual(self.speak(), 0)
        self.assertEqual(self.speak("cancel"), 0)
        self.assertEqual(self.read("state"), "transcribing")
        self.assertEqual(self.speak("cancel"), 0)
        self.assertEqual(self.stops[1].wait(timeout=8), 0)
        self.assertEqual(self.read("state"), "transcribing")
        self.release(1)
        self.assertEqual(self.copied(), ["Clip 1."])
        self.done()

    def test_discarding_a_waiting_clip_leaves_the_one_before_it(self):
        self.dictate()
        self.dictate()
        self.release(2, wait=False)
        self.until(lambda: list((self.state / "jobs").glob("*/ready")))
        self.assertEqual(self.speak("cancel"), 0)
        self.assertEqual(self.stops[1].wait(timeout=8), 0)
        self.release(1)
        self.assertEqual(self.copied(), ["Clip 1."])
        self.done()

    def test_a_voice_command_runs_after_the_text_before_it(self):
        for name in ("commands.py", "transcribe.py"):  # no spacing.py: it looks at the real cursor
            shutil.copy(REPO / name, self.root / "app" / name)
        self.write_config("{}")
        (self.root / "config/speak/commands.json").write_text(
            '{"commands": [{"name": "Go", "say": ["go now"], "run": "echo \\"ran $SPEAK_TEXT\\" >> \\"$SPEAK_TEST_ROOT/calls\\""}]}')
        (self.root / "say2").write_text("Go now, please.\n")
        self.dictate()
        self.dictate()
        self.release(2, wait=False)
        time.sleep(0.5)
        self.assertNotIn("ran ", self.calls())
        self.release(1)
        self.release(2)
        self.wait_for("ran please.")
        self.assertEqual(self.copied(), ["Clip 1."])
        self.assertLess(self.calls().index("copied"), self.calls().index("ran "))

    def test_two_live_dictations_do_not_mix(self):
        self.write_config('{\n  "live": "on"\n}\n')
        names = []
        for _ in range(2):
            self.assertEqual(self.speak(), 0)
            names.append(self.read("clip").strip())
            time.sleep(1.1)
            self.stops.append(subprocess.Popen(["bash", str(self.wrapper)], env=self.env))
            self.until(lambda: self.read("state") == "transcribing" and not (self.state / "rec.pid").exists())
        for stop in self.stops:
            self.assertEqual(stop.wait(timeout=8), 0)
        self.assertEqual("||".join(self.copied()), "||".join(f"Live {name}" for name in names))
        self.assertNotIn("transcribe ", self.calls())
        self.done()

    def test_every_clip_knows_its_own_name_and_a_crash_loses_none(self):
        self.dictate()
        time.sleep(1.1)  # names have seconds
        self.dictate()
        names = [line.split()[2] for line in self.calls().splitlines() if line.startswith("transcribe ")]
        self.assertEqual(len(set(names)), 2)
        for stop in self.stops:
            stop.kill()
            stop.wait()
        self.assertEqual(self.speak("recover"), 0)
        self.assertEqual([name for name in self.recordings() if name.endswith(".wav")], [f"{name}.wav" for name in names])


# Only the tests of this file, not the ones the set-up comes from.
for name in dir(test_cancel.CancelTests):
    if name.startswith("test_") and name not in vars(QueueTests):
        setattr(QueueTests, name, None)


if __name__ == "__main__":
    unittest.main()
