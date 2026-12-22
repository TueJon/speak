from pathlib import Path
import os
import signal
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
import unittest


REPO = Path(__file__).resolve().parents[1]


class ToggleTests(unittest.TestCase):
    def test_second_press_during_recorder_exec_stops_the_recording(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            app = root / "app"
            runtime = root / "runtime"
            state = runtime / "speak"
            app.mkdir()
            wrapper = root / "speak"
            wrapper.write_text(
                (REPO / "bin/speak").read_text().replace(
                    '$HOME/.local/share/speak', str(app)
                )
            )
            recorder = root / "recorder.py"
            recorder.write_text(
                "import signal, sys, time\n"
                "signal.signal(signal.SIGINT, lambda *_: sys.exit(0))\n"
                "while True: time.sleep(0.1)\n"
            )
            hooks = root / "hooks.bash"
            hooks.write_text(
                "ffmpeg() {\n"
                "    printf '%s' \"$BASHPID\" > \"$SPEAK_TEST_ROOT/pre-exec.tmp\"\n"
                "    mv \"$SPEAK_TEST_ROOT/pre-exec.tmp\" \"$SPEAK_TEST_ROOT/pre-exec\"\n"
                "    while [[ ! -f \"$SPEAK_TEST_ROOT/release\" ]]; do sleep 0.01; done\n"
                # A recorder stopped during startup can leave an empty WAV.
                "    : > \"${@: -1}\"\n"
                "    exec -a ffmpeg \"$SPEAK_TEST_PYTHON\" \"$SPEAK_TEST_ROOT/recorder.py\" \"$@\"\n"
                "}\n"
                "flock() {\n"
                "    if [[ $1 == -w ]]; then touch \"$SPEAK_TEST_ROOT/stop-waiting\"; fi\n"
                "    command flock \"$@\"\n"
                "}\n"
                "notify-send() { :; }\n"
                "paplay() { :; }\n"
            )
            venv_bin = app / "venv" / "bin"
            venv_bin.mkdir(parents=True)
            python = venv_bin / "python"
            python.write_text("#!/bin/sh\nexit 0\n")
            python.chmod(0o755)
            env = os.environ | {
                "BASH_ENV": str(hooks), "SPEAK_TEST_ROOT": str(root),
                "SPEAK_TEST_PYTHON": sys.executable, "XDG_RUNTIME_DIR": str(runtime),
                "XDG_STATE_HOME": str(root / "state"),
                "XDG_CONFIG_HOME": str(root / "config"),
            }

            def wait_for(path):
                deadline = time.monotonic() + 3
                while not path.exists() and time.monotonic() < deadline:
                    time.sleep(0.005)
                self.assertTrue(path.exists(), path.name)

            start = subprocess.Popen(["bash", str(wrapper)], env=env)
            stop = None
            pid = None
            try:
                wait_for(root / "pre-exec")
                pid = int((root / "pre-exec").read_text())
                self.assertFalse((state / "rec.pid").exists())
                stop = subprocess.Popen(["bash", str(wrapper)], env=env)
                wait_for(root / "stop-waiting")
                (root / "release").touch()
                self.assertEqual(start.wait(timeout=4), 0)
                self.assertEqual(stop.wait(timeout=9), 0)
                self.assertFalse((state / "rec.pid").exists())
                self.assertEqual(list((root / "state/speak/recordings").iterdir()), [])
                self.assertEqual((state / "state").read_text(), "idle")
                # An init that delays reaping can leave the process as a zombie.
                cmdline = Path(f"/proc/{pid}/cmdline")
                if cmdline.exists():
                    self.assertEqual(cmdline.read_bytes(), b"")
            finally:
                (root / "release").touch()
                for process in (start, stop):
                    if process is not None and process.poll() is None:
                        process.kill()
                        process.wait(timeout=3)
                if pid is not None:
                    try:
                        cmdline = Path(f"/proc/{pid}/cmdline").read_bytes()
                        if os.fsencode(root) in cmdline:
                            os.kill(pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    except FileNotFoundError:
                        pass
