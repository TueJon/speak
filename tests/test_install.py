from pathlib import Path
import os
import subprocess
from tempfile import TemporaryDirectory
import unittest


REPO = Path(__file__).resolve().parents[1]


class InstallTests(unittest.TestCase):
    def test_cpu_preset_survives_update_and_reinstall_and_can_be_changed(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            app = root / "app"
            bin_dir = root / "bin"
            venv_bin = app / "venv" / "bin"
            venv_bin.mkdir(parents=True)
            bin_dir.mkdir()
            install = root / "install.sh"
            install.write_text(
                (REPO / "install.sh").read_text()
                .replace('WD_HOME="$HOME/.local/share/whisper-dictate"', f'WD_HOME="{app}"')
                .replace('BIN_DIR="$HOME/.local/bin"', f'BIN_DIR="{bin_dir}"')
                .replace('AUTO="$HOME/.config/autostart/whisper-dictate-indicator.desktop"',
                         f'AUTO="{root}/autostart/whisper-dictate-indicator.desktop"')
            )
            for name in ("transcribe.py", "press_keys.py", "requirements.txt", "vocabulary.example.txt"):
                (root / name).symlink_to(REPO / name)
            for program in ("whisper-dictate", "whisper-dictate-indicator", "whisper-dictate-app"):
                (bin_dir / program).symlink_to(REPO / "bin" / program)

            def stub(path, command):
                path.write_text("#!/bin/sh\n" + command + "\n")
                path.chmod(0o755)

            stub(venv_bin / "python", "exit 0")
            stub(venv_bin / "pip", 'printf "%s\\n" "$*" >> "$WD_TEST_LOG"')
            for program in ("dpkg", "setsid", "gnome-extensions", "pkill"):
                stub(bin_dir / program, "exit 0")

            env = os.environ | {
                "PATH": f'{bin_dir}:{os.environ["PATH"]}', "WD_TEST_LOG": str(root / "pip.log"),
                "XDG_SESSION_TYPE": "x11", "XDG_CURRENT_DESKTOP": "",
                "XDG_CONFIG_HOME": str(root / "config"), "XDG_DATA_HOME": str(root / "data"),
            }

            def run(*args):
                subprocess.run(["bash", str(install), *args], env=env, check=True,
                               capture_output=True, timeout=5)
                return (root / "pip.log").read_text()

            self.assertIn("install -q -r", run("--cpu", "--no-model"))
            self.assertTrue((app / "local-cpu").exists())
            vocabulary = root / "config/whisper-dictate/vocabulary.txt"
            vocabulary.write_text("Mein Begriff\n")
            run("--update")
            self.assertTrue((app / "local-cpu").exists())
            run("--no-model")
            self.assertTrue((app / "local-cpu").exists())
            run("--gpu", "--no-model")
            self.assertFalse((app / "local-cpu").exists())
            self.assertEqual(vocabulary.read_text(), "Mein Begriff\n")
            self.assertTrue((root / "data/applications/at.jonastuechler.WhisperDictate.desktop").exists())
