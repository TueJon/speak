from pathlib import Path
import os
import subprocess
from tempfile import TemporaryDirectory
import time
import unittest


REPO = Path(__file__).resolve().parents[1]

# Stand-ins for the programs the wrapper starts; each logs its call.
HOOKS = r"""
log() { printf '%s\n' "$*" >> "$SPEAK_TEST_ROOT/calls"; }
ffmpeg() {
    log "ffmpeg $*"
    exec -a ffmpeg python3 -c '
import signal, sys, time
signal.signal(signal.SIGINT, lambda *_: sys.exit(0))
open(sys.argv[-1], "wb").write(b"audio" * 8000)
while True: time.sleep(0.05)
' "$@"
}
notify-send() { log "notify $*"; }
paplay() { log "sound $*"; }
xclip() { cat >/dev/null; log "clipboard"; }
xdotool() { log "paste"; }
"""

# The venv python: --preload returns, a clip "transcribes" until released or killed.
FAKE_PYTHON = """#!/bin/sh
[ "$2" = --preload ] && exit 0
case "$1" in */listen.py) exit 0 ;; esac
echo "transcribe $2" >> "$SPEAK_TEST_ROOT/calls"
while [ ! -f "$SPEAK_TEST_ROOT/release" ]; do sleep 0.02; done
[ -f "$SPEAK_TEST_ROOT/fail" ] && { echo "speak: openai: HTTP 500; offline" >&2; exit 1; }
echo "Hallo Welt"
"""


class CancelTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.root = root = Path(self.tmp.name)
        app = root / "app"
        (app / "venv/bin").mkdir(parents=True)
        python = app / "venv/bin/python"
        python.write_text(FAKE_PYTHON)
        python.chmod(0o755)
        (app / "sounds").symlink_to(REPO / "sounds")
        self.wrapper = root / "speak"
        self.wrapper.write_text((REPO / "bin/speak").read_text().replace("$HOME/.local/share/speak", str(app)))
        (root / "hooks.bash").write_text(HOOKS)
        self.state = root / "runtime/speak"
        self.clips = root / "state/speak/recordings"
        self.env = os.environ | {
            "BASH_ENV": str(root / "hooks.bash"), "SPEAK_TEST_ROOT": str(root),
            "XDG_RUNTIME_DIR": str(root / "runtime"), "XDG_CONFIG_HOME": str(root / "config"),
            "XDG_STATE_HOME": str(root / "state"),
            "XDG_SESSION_TYPE": "x11",
        }

    def tearDown(self):
        (self.root / "release").touch()
        self.tmp.cleanup()

    def speak(self, *args):
        return subprocess.run(["bash", str(self.wrapper), *args], env=self.env, timeout=10).returncode

    def recordings(self):
        return sorted(p.name for p in self.clips.iterdir())

    def calls(self):
        try:
            return (self.root / "calls").read_text()
        except FileNotFoundError:
            return ""

    def wait_for(self, text):
        deadline = time.monotonic() + 5
        while text not in self.calls() and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertIn(text, self.calls())

    def test_with_the_gnome_extension_messages_go_to_its_file(self):
        self.state.mkdir(parents=True, exist_ok=True)
        shell = self.root / "gnome-shell"   # the wrapper asks for the name of the process
        shell.symlink_to("/usr/bin/sleep")
        process = subprocess.Popen([str(shell), "30"])
        try:
            (self.state / "overlay").write_text(f"{process.pid}\n")
            self.assertEqual(self.speak(), 0)
            self.assertEqual(self.speak("cancel"), 0)
            self.assertIn("Dictation discarded.", (self.state / "message").read_text())
            self.assertNotIn("notify", self.calls())
        finally:
            process.kill()
            process.wait()
        # A Shell that crashed left its file behind: notifications again.
        self.assertEqual(self.speak(), 0)
        self.assertEqual(self.speak("cancel"), 0)
        self.assertIn("notify", self.calls())

    def test_cancel_while_recording_discards_the_clip_without_transcribing(self):
        self.assertEqual(self.speak(), 0)
        self.assertEqual((self.state / "state").read_text(), "recording")
        self.assertEqual(self.speak("cancel"), 0)
        calls = self.calls()
        self.assertIn("sounds/cancel.oga", calls)
        self.assertNotIn("window-attention", calls)
        self.assertNotIn("transcribe", calls)
        self.assertEqual(self.recordings(), [])
        self.assertFalse((self.state / "rec.pid").exists())
        self.assertEqual((self.state / "state").read_text(), "idle")

    def test_cancel_while_transcribing_stops_it_and_pastes_nothing(self):
        self.assertEqual(self.speak(), 0)
        stop = subprocess.Popen(["bash", str(self.wrapper)], env=self.env)
        try:
            self.wait_for("transcribe ")
            self.assertEqual((self.state / "state").read_text(), "transcribing")
            self.assertEqual(self.speak("cancel"), 0)
            self.assertEqual(stop.wait(timeout=5), 0)
        finally:
            if stop.poll() is None:
                stop.kill()
        calls = self.calls()
        self.assertIn("sounds/cancel.oga", calls)
        self.assertNotIn("clipboard", calls)
        self.assertNotIn("paste", calls)
        self.assertEqual((self.state / "state").read_text(), "idle")
        for leftover in ("cancelled", "transcribe.pid", "text", "rec.pid"):
            self.assertFalse((self.state / leftover).exists(), leftover)
        self.assertEqual(self.recordings(), [])
        # The transcription was stopped, not left to finish.
        self.assertNotIn(b"transcribe.py", subprocess.run(["pgrep", "-af", str(self.root)],
                                                          capture_output=True).stdout)

    def test_records_from_the_chosen_microphone_or_the_default(self):
        self.assertEqual(self.speak(), 0)
        self.assertEqual(self.speak("cancel"), 0)
        self.assertIn("-name Speak -i default ", self.calls())
        config = self.root / "config" / "speak" / "config.json"
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text('{\n  "microphone": "alsa_input.usb-Mic-00.mono-fallback"\n}\n')
        self.assertEqual(self.speak(), 0)
        self.assertEqual(self.speak("cancel"), 0)
        self.assertIn("-i alsa_input.usb-Mic-00.mono-fallback ", self.calls())
        config.write_text('{\n  "microphone": "x; touch pwned"\n}\n')
        self.assertEqual(self.speak(), 0)
        self.assertEqual(self.speak("cancel"), 0)
        self.assertEqual(self.calls().count("-i default "), 2)

    def write_config(self, text):
        config = self.root / "config" / "speak" / "config.json"
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text(text)

    def test_subtle_sounds_play_at_the_chosen_volume(self):
        self.write_config('{\n  "sounds": "subtle",\n  "sound_volume": "50"\n}\n')
        self.assertEqual(self.speak(), 0)
        self.assertEqual(self.speak("cancel"), 0)
        sounds = [line for line in self.calls().splitlines() if line.startswith("sound ")]
        self.assertEqual([line.split("/")[-1] for line in sounds], ["subtle-start.oga", "subtle-cancel.oga"])
        self.assertTrue(all("--volume=32768 " in line for line in sounds))

    def test_sounds_off_plays_nothing_and_a_bad_volume_falls_back(self):
        self.write_config('{\n  "sounds": "off"\n}\n')
        self.assertEqual(self.speak(), 0)
        self.assertEqual(self.speak("cancel"), 0)
        self.assertNotIn("sound ", self.calls())
        self.write_config('{\n  "sound_volume": "999"\n}\n')
        self.assertEqual(self.speak(), 0)
        self.assertEqual(self.speak("cancel"), 0)
        self.assertIn("sound --volume=65536 ", self.calls())

    def test_cancel_when_idle_does_nothing(self):
        self.assertEqual(self.speak("cancel"), 0)
        self.assertEqual(self.calls(), "")

    def test_dictation_still_pastes(self):
        self.assertEqual(self.speak(), 0)
        (self.root / "release").touch()
        self.assertEqual(self.speak(), 0)
        calls = self.calls()
        self.assertIn("clipboard", calls)
        self.assertIn("paste", calls)
        self.assertNotIn("cancel.oga", calls)
        self.assertEqual(self.recordings(), [])

    def test_a_failed_transcription_keeps_the_recording_and_the_reason(self):
        for name in ("release", "fail"):
            (self.root / name).touch()
        self.assertEqual(self.speak(), 0)
        self.assertEqual(self.speak(), 1)
        note, clip = self.recordings()
        self.assertEqual(clip, note.replace(".txt", ".wav"))
        self.assertEqual((self.clips / clip).stat().st_size, 40000)
        self.assertEqual((self.clips / clip).stat().st_mode & 0o777, 0o600)
        self.assertEqual((self.clips / note).read_text(), "openai: HTTP 500; offline\n")
        self.assertEqual((self.state / "clip").read_text().strip() + ".wav", clip)
        self.assertIn("your recording is saved", self.calls())
        self.assertNotIn("paste", self.calls())
        self.assertEqual((self.state / "state").read_text(), "idle")

    def test_keeps_every_recording_when_asked_to(self):
        self.write_config('{\n  "keep_recordings": "all"\n}\n')
        (self.root / "release").touch()
        self.assertEqual(self.speak(), 0)
        self.assertEqual(self.speak(), 0)
        self.assertEqual(self.recordings(), [(self.state / "clip").read_text().strip() + ".wav"])

    def test_a_recording_cut_off_by_a_crash_is_recovered(self):
        self.clips.mkdir(parents=True)
        for action in ("recover", None):
            (self.clips / "current.wav").write_bytes(b"x" * 40000)
            self.assertEqual(self.speak(*([action] if action else [])), 0)
            self.assertIn("interrupted recording was saved", self.calls())
        self.assertEqual(self.speak("cancel"), 0)
        self.assertEqual(sum(name.endswith(".wav") for name in self.recordings()), 2)
        self.assertEqual(sum(name.endswith(".txt") for name in self.recordings()), 2)

    def long_recording(self, answer):
        """A 2 min recording with the limit at 1 min; the dialog is a stand-in that answers at once."""
        self.write_config('{\n  "confirm_minutes": "1"\n}\n')
        (self.root / "app/confirm.py").write_text(
            f"import sys; open({str(self.root / 'asked')!r}, 'w').write(sys.argv[1]); print({answer!r})\n")
        (self.root / "release").touch()
        self.assertEqual(self.speak(), 0)
        clip = self.clips / "current.wav"
        deadline = time.monotonic() + 5  # the stand-in recorder writes shortly after the start press returned
        while (not clip.exists() or clip.stat().st_size < 40000) and time.monotonic() < deadline:
            time.sleep(0.01)
        with open(clip, "ab") as file:
            file.truncate(120 * 32000)
        self.assertEqual(self.speak(), 0)
        self.assertEqual((self.root / "asked").read_text(), "120")
        self.assertEqual((self.state / "state").read_text(), "idle")

    def test_a_long_recording_is_transcribed_only_after_a_yes(self):
        self.long_recording("yes")
        self.assertIn("transcribe ", self.calls())
        self.assertIn("paste", self.calls())
        self.assertEqual(self.recordings(), [])

    def test_a_long_recording_without_an_answer_is_kept_and_not_sent(self):
        self.long_recording("later")
        self.assertNotIn("\ntranscribe ", self.calls())
        note, clip = self.recordings()
        self.assertIn("waiting for your OK", (self.clips / note).read_text())

    def test_a_long_recording_can_be_discarded(self):
        self.long_recording("discard")
        self.assertNotIn("\ntranscribe ", self.calls())
        self.assertEqual(self.recordings(), [])

    def test_a_short_recording_is_not_asked_about(self):
        (self.root / "app/confirm.py").write_text(f"open({str(self.root / 'asked')!r}, 'w')\n")
        (self.root / "release").touch()
        self.assertEqual(self.speak(), 0)
        self.assertEqual(self.speak(), 0)
        self.assertFalse((self.root / "asked").exists())

    def test_the_spaced_text_is_pasted_and_a_broken_helper_changes_nothing(self):
        (self.root / "hooks.bash").write_text(HOOKS.replace("cat >/dev/null; log", 'log "[$(cat)]"; log'))
        (self.root / "release").touch()
        for helper, pasted in (
            ("import sys, time, pathlib\nsource = pathlib.Path(sys.argv[1])\nwhile not source.exists(): time.sleep(.01)\n"
             "pathlib.Path(sys.argv[2]).write_text(' ' + source.read_text() + ' ')\n", "[ Hallo Welt ]"),
            ("raise SystemExit(1)\n", "[Hallo Welt]"),
        ):
            (self.root / "calls").unlink(missing_ok=True)
            (self.root / "app/spacing.py").write_text(helper)
            self.assertEqual(self.speak(), 0)
            self.assertEqual(self.speak(), 0)
            self.assertIn(pasted, self.calls())

    def test_recover_leaves_a_running_recording_alone(self):
        self.assertEqual(self.speak(), 0)
        self.assertEqual(self.speak("recover"), 0)
        self.assertEqual(self.recordings(), ["current.wav"])
        self.assertEqual((self.state / "state").read_text(), "recording")
        self.assertEqual(self.speak("cancel"), 0)


if __name__ == "__main__":
    unittest.main()
