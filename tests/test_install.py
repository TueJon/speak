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
                .replace('SPEAK_HOME="$HOME/.local/share/speak"', f'SPEAK_HOME="{app}"')
                .replace('BIN_DIR="$HOME/.local/bin"', f'BIN_DIR="{bin_dir}"')
                .replace('AUTO="$HOME/.config/autostart/speak-indicator.desktop"',
                         f'AUTO="{root}/autostart/speak-indicator.desktop"')
            )
            for name in ("transcribe.py", "press_keys.py", "mute_mics.py", "requirements.txt",
                         "vocabulary.example.txt", "sounds", "live.py", "data"):
                (root / name).symlink_to(REPO / name)
            for program in ("speak", "speak-indicator", "speak-app"):
                (bin_dir / program).symlink_to(REPO / "bin" / program)

            def stub(path, command):
                path.write_text("#!/bin/sh\n" + command + "\n")
                path.chmod(0o755)

            stub(venv_bin / "python", "exit 0")
            stub(venv_bin / "pip", 'printf "%s\\n" "$*" >> "$SPEAK_TEST_LOG"')
            for program in ("dpkg", "setsid", "gnome-extensions", "pkill"):
                stub(bin_dir / program, "exit 0")

            env = os.environ | {
                "PATH": f'{bin_dir}:{os.environ["PATH"]}', "SPEAK_TEST_LOG": str(root / "pip.log"),
                "XDG_SESSION_TYPE": "x11", "XDG_CURRENT_DESKTOP": "",
                "XDG_CONFIG_HOME": str(root / "config"), "XDG_DATA_HOME": str(root / "share"),
                "HOME": str(root / "home"), "XDG_STATE_HOME": str(root / "state"),
            }

            def run(*args):
                subprocess.run(["bash", str(install), *args], env=env, check=True,
                               capture_output=True, timeout=5)
                return (root / "pip.log").read_text()

            self.assertIn("install -q -r", run("--cpu", "--no-model"))
            self.assertTrue((app / "local-cpu").exists())
            vocabulary = root / "config/speak/vocabulary.txt"
            vocabulary.write_text("Mein Begriff\n")
            run("--update")
            self.assertTrue((app / "local-cpu").exists())
            run("--no-model")
            self.assertTrue((app / "local-cpu").exists())
            run("--gpu", "--no-model")
            self.assertFalse((app / "local-cpu").exists())
            self.assertEqual(vocabulary.read_text(), "Mein Begriff\n")
            desktop = (root / "share/applications/at.jonastuechler.Speak.desktop").read_text()
            self.assertIn(f"Exec={bin_dir}/speak-app", desktop)
            self.assertTrue((root / "share/icons/hicolor/scalable/apps/at.jonastuechler.Speak.svg").exists())
            # The checkout's data/ is only read.
            self.assertEqual(sorted(p.name for p in (REPO / "data").iterdir()),
                             ["at.jonastuechler.Speak.desktop.in", "at.jonastuechler.Speak.metainfo.xml",
                              "at.jonastuechler.Speak.statistics-symbolic.svg", "at.jonastuechler.Speak.svg"])
            self.assertTrue((app / "live.py").exists())
            self.assertTrue((app / "sounds/cancel.oga").is_file())

    def test_update_moves_an_install_under_the_old_name(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            home = root / "home"
            bin_dir = root / "bin"
            bin_dir.mkdir()
            checkout = root / "checkout"
            checkout.mkdir()
            install = checkout / "install.sh"
            install.write_text(
                (REPO / "install.sh").read_text()
                .replace('BIN_DIR="$HOME/.local/bin"', f'BIN_DIR="{bin_dir}"'))
            for name in ("transcribe.py", "press_keys.py", "mute_mics.py", "requirements.txt",
                         "vocabulary.example.txt", "bin", "sounds", "live.py", "data"):
                (checkout / name).symlink_to(REPO / name)
            old = home / ".local/share/whisper-dictate"
            (old / "venv/bin").mkdir(parents=True)
            (old / "models").mkdir()
            (old / "models/model.gguf").write_text("weights")
            (old / "hooks").mkdir()
            (old / "hooks/mute-discord").write_text("old")
            (old / "venv/bin/python").write_text("#!/bin/sh\nexit 0\n")
            (old / "venv/bin/pip").write_text(f"#!{old}/venv/bin/python\n")
            for script in ("python", "pip"):
                (old / "venv/bin" / script).chmod(0o755)
            config = home / ".config/whisper-dictate"
            (config / "hooks.d").mkdir(parents=True)
            (config / "config.json").write_text("{}")
            (config / "hooks.d/mute-discord").symlink_to(old / "hooks/mute-discord")
            state = home / ".local/state/whisper-dictate"
            state.mkdir(parents=True)
            (state / "history.jsonl").write_text("{}\n")
            for program in ("whisper-dictate", "whisper-dictate-indicator", "whisper-dictate-app"):
                (bin_dir / program).write_text("old")
            autostart = home / ".config/autostart/whisper-dictate-indicator.desktop"
            autostart.parent.mkdir(parents=True)
            autostart.write_text("old")
            (old / "transcribe.py").write_text("old")
            for program in ("setsid", "pkill"):
                (bin_dir / program).write_text("#!/bin/sh\nexit 0\n")
                (bin_dir / program).chmod(0o755)
            env = os.environ | {"HOME": str(home), "PATH": f'{bin_dir}:{os.environ["PATH"]}',
                                "XDG_CURRENT_DESKTOP": ""}
            for key in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME"):
                env.pop(key, None)
            subprocess.run(["bash", str(install), "--update"], env=env, check=True,
                           capture_output=True, timeout=10)

            new = home / ".local/share/speak"
            self.assertFalse(old.exists())
            self.assertEqual((new / "models/model.gguf").read_text(), "weights")
            self.assertEqual((new / "venv/bin/pip").read_text(), f"#!{new}/venv/bin/python\n")
            self.assertEqual((home / ".config/speak/config.json").read_text(), "{}")
            self.assertEqual(os.readlink(home / ".config/speak/hooks.d/mute-discord"),
                             str(new / "hooks/mute-discord"))
            self.assertEqual((home / ".local/state/speak/history.jsonl").read_text(), "{}\n")
            self.assertFalse(any((bin_dir / p).exists() for p in
                                 ("whisper-dictate", "whisper-dictate-indicator", "whisper-dictate-app")))
            self.assertFalse(autostart.exists())
            self.assertIn("speak-indicator", (autostart.parent / "speak-indicator.desktop").read_text())
            self.assertTrue((bin_dir / "speak-indicator").exists())
            self.assertTrue(os.access(bin_dir / "speak", os.X_OK))
