from pathlib import Path
import json
import os
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


REPO = Path(__file__).resolve().parents[1]

FAKE_PACTL = """#!{python}
import json, sys
from pathlib import Path
db = Path({db!r})
streams = json.loads(db.read_text())
args = sys.argv[1:]
if args == ["-f", "json", "list", "source-outputs"]:
    print(json.dumps(streams))
elif args[0] == "set-source-output-mute":
    for s in streams:
        if s["index"] == int(args[1]):
            s["mute"] = args[2] == "1"
            break
    else:
        sys.exit("no such stream")
    db.write_text(json.dumps(streams))
else:
    sys.exit("unexpected: " + " ".join(args))
"""


# Stands in for a stream that PipeWire opens muted, because it remembers the app's last mute.
FAKE_PAREC = """#!{python}
import json, os, signal, sys, time
from pathlib import Path
db, log = Path({db!r}), Path({log!r})
name, value = next(a for a in sys.argv if a.startswith("--property="))[11:].split("=", 1)
streams = json.loads(db.read_text())
streams.append({{"index": 99, "mute": True, "properties": {{name: value, "application.process.id": str(os.getpid())}}}})
db.write_text(json.dumps(streams))
def bye(*_):
    streams = json.loads(db.read_text())
    mine = next(s for s in streams if s["index"] == 99)
    log.write_text(f"{{name}}={{value}} muted={{mine['mute']}}")
    db.write_text(json.dumps([s for s in streams if s["index"] != 99]))
    sys.exit(0)
signal.signal(signal.SIGTERM, bye)
while True:
    time.sleep(0.05)
"""


def stream(index, binary, mute=False, name=None):
    properties = {"application.process.binary": binary}
    if name:
        properties["application.name"] = name
    return {"index": index, "mute": mute, "properties": properties}


class MuteMicsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        root = Path(self.tmp.name)
        self.db = root / "streams.json"
        bin_dir = root / "bin"
        bin_dir.mkdir()
        pactl = bin_dir / "pactl"
        pactl.write_text(FAKE_PACTL.format(python=sys.executable, db=str(self.db)))
        pactl.chmod(0o755)
        self.parec_log = root / "parec.log"
        parec = bin_dir / "parec"
        parec.write_text(FAKE_PAREC.format(python=sys.executable, db=str(self.db), log=str(self.parec_log)))
        parec.chmod(0o755)
        self.env = os.environ | {"PATH": f"{bin_dir}:{os.environ['PATH']}",
                                 "XDG_RUNTIME_DIR": str(root / "run")}

    def tearDown(self):
        self.tmp.cleanup()

    def hook(self, action):
        subprocess.run([sys.executable, str(REPO / "mute_mics.py"), action],
                       env=self.env, check=True, timeout=10)

    def mutes(self):
        return {s["index"]: s["mute"] for s in json.loads(self.db.read_text())}

    def test_mutes_every_open_stream_and_keeps_a_manual_mute(self):
        self.db.write_text(json.dumps([
            stream(1, "Discord"), stream(2, "chrome"), stream(3, "Discord", mute=True)]))
        self.hook("start")
        self.assertEqual(self.mutes(), {1: True, 2: True, 3: True})
        self.hook("stop")
        self.assertEqual(self.mutes(), {1: False, 2: False, 3: True})

    def test_stop_without_start_and_without_streams_does_nothing(self):
        self.db.write_text(json.dumps([stream(1, "Discord", mute=True)]))
        self.hook("stop")
        self.db.write_text(json.dumps([]))
        self.hook("start")
        self.hook("stop")
        self.assertEqual(self.mutes(), {})

    def test_reused_index_of_another_program_is_not_unmuted(self):
        self.db.write_text(json.dumps([stream(1, "Discord")]))
        self.hook("start")
        self.db.write_text(json.dumps([stream(1, "obs", mute=True)]))
        self.hook("stop")
        self.assertEqual(self.mutes(), {1: True})


    def test_a_stream_closed_while_muted_does_not_leave_its_app_muted(self):
        self.db.write_text(json.dumps([stream(1, "ffmpeg", name="Lavf62"), stream(2, "Discord", name="Discord")]))
        self.hook("start")
        self.db.write_text(json.dumps([stream(2, "Discord", mute=True, name="Discord")]))
        self.hook("stop")
        self.assertEqual(self.mutes(), {2: False})
        # A short stream under the closed app's name was opened and unmuted, so PipeWire forgets the mute.
        self.assertEqual(self.parec_log.read_text(), "application.name=Lavf62 muted=False")

    def test_a_stream_reopened_during_the_recording_is_unmuted(self):
        # PipeWire opens the app's next stream muted, because it remembers the mute of the first one.
        chrome = "Google Chrome input"
        for still_open in ([], [stream(1, "chrome", mute=True, name=chrome)]):
            with self.subTest(first_stream_still_open=bool(still_open)):
                self.db.write_text(json.dumps([stream(1, "chrome", name=chrome)]))
                self.hook("start")
                self.db.write_text(json.dumps(still_open + [stream(2, "chrome", mute=True, name=chrome)]))
                self.hook("stop")
                self.assertEqual(set(self.mutes().values()), {False})

    def test_a_manual_mute_of_the_same_app_stays(self):
        self.db.write_text(json.dumps([
            stream(1, "chrome", name="Chrome"), stream(2, "chrome", mute=True, name="Chrome")]))
        self.hook("start")
        self.hook("stop")
        self.assertEqual(self.mutes(), {1: False, 2: True})

    def test_speaks_own_recorder_is_never_muted(self):
        self.db.write_text(json.dumps([stream(1, "ffmpeg", name="Speak"), stream(2, "chrome", name="Chrome")]))
        self.hook("start")
        self.assertEqual(self.mutes(), {1: False, 2: True})
        self.hook("stop")
        self.assertEqual(self.mutes(), {1: False, 2: False})


class WrapperHookTests(unittest.TestCase):
    def test_hooks_run_around_the_recording_and_a_failing_hook_is_ignored(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            app = root / "app"
            venv_bin = app / "venv" / "bin"
            venv_bin.mkdir(parents=True)
            (venv_bin / "python").write_text("#!/bin/sh\nexit 0\n")
            (venv_bin / "python").chmod(0o755)
            events = root / "events"
            (app / "mute_mics.py").write_text(
                f"import sys\nopen({str(events)!r}, 'a').write('mute ' + sys.argv[1] + '\\n')\n")
            wrapper = root / "speak"
            wrapper.write_text((REPO / "bin/speak").read_text().replace(
                "$HOME/.local/share/speak", str(app)))
            recorder = root / "recorder.py"
            recorder.write_text(
                "import signal, sys, time\n"
                "from pathlib import Path\n"
                "signal.signal(signal.SIGINT, lambda *_: sys.exit(0))\n"
                "Path(sys.argv[-1]).write_bytes(b'audio')\n"
                "while True: time.sleep(0.1)\n")
            shims = root / "shims.bash"
            shims.write_text(
                'ffmpeg() { exec -a ffmpeg "$SPEAK_TEST_PYTHON" "$SPEAK_TEST_ROOT/recorder.py" "$@"; }\n'
                "notify-send() { :; }\n"
                "paplay() { :; }\n")
            hooks = root / "config" / "speak" / "hooks.d"
            hooks.mkdir(parents=True)
            (hooks / "10-record").write_text(f'#!/bin/sh\necho "$*" >> {events}\n')
            (hooks / "20-broken").write_text("#!/bin/sh\nexit 1\n")
            (hooks / "30-not-executable").write_text(f"#!/bin/sh\necho bad >> {events}\n")
            for name in ("10-record", "20-broken"):
                (hooks / name).chmod(0o755)
            env = os.environ | {
                "BASH_ENV": str(shims), "SPEAK_TEST_ROOT": str(root),
                "SPEAK_TEST_PYTHON": sys.executable, "XDG_RUNTIME_DIR": str(root / "run"),
                "XDG_STATE_HOME": str(root / "state"),
                "XDG_CONFIG_HOME": str(root / "config"),
            }
            subprocess.run(["bash", str(wrapper)], env=env, check=True, timeout=10)
            self.assertEqual(events.read_text(), "mute start\nstart dictate\n")
            subprocess.run(["bash", str(wrapper), "cancel"], env=env, check=True, timeout=10)
            self.assertEqual(events.read_text(), "mute start\nstart dictate\nmute stop\nstop dictate\n")
            # Switched off: nothing is muted, but stop still runs and undoes an earlier mute.
            events.unlink()
            config = root / "config" / "speak" / "config.json"
            config.write_text('{"mute_others": "off"}')
            subprocess.run(["bash", str(wrapper)], env=env, check=True, timeout=10)
            subprocess.run(["bash", str(wrapper), "cancel"], env=env, check=True, timeout=10)
            self.assertEqual(events.read_text(), "start dictate\nmute stop\nstop dictate\n")
            log = (root / "run" / "speak" / "hooks.log").read_text()
            self.assertIn("20-broken start dictate failed", log)


if __name__ == "__main__":
    unittest.main()
