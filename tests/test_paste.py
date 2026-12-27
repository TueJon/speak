from pathlib import Path
import os
import subprocess
from tempfile import TemporaryDirectory
import unittest


REPO = Path(__file__).resolve().parents[1]


class PasteTests(unittest.TestCase):
    """The stop press on Wayland: GNOME gets the paste keys, other desktops keep the text on the clipboard."""

    COPY = 'wl-copy() { cat >> "$SPEAK_TEST_ROOT/clipboard"; }\n'

    def stop(self, desktop, copy=COPY):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            app = root / "app"
            (app / "venv/bin").mkdir(parents=True)
            run = root / "run/speak"
            run.mkdir(parents=True)
            # A finished recording whose recorder is gone.
            clips = root / "state/speak/recordings"
            clips.mkdir(parents=True)
            (clips / "current.wav").write_bytes(b"audio")
            (run / "rec.pid").write_text("999999999\n")
            wrapper = root / "speak"
            wrapper.write_text((REPO / "bin/speak").read_text().replace("$HOME/.local/share/speak", str(app)))
            python = app / "venv/bin/python"
            python.write_text("#!/bin/sh\necho 'Hallo Welt'\n")
            python.chmod(0o755)
            (app / "press_keys.py").write_text(
                f"import sys; open({str(root / 'pressed')!r}, 'w').write(sys.argv[1])\n")
            hooks = root / "hooks.bash"
            hooks.write_text(
                'notify-send() { printf "%s\\n" "${@: -1}" >> "$SPEAK_TEST_ROOT/notes"; }\n'
                + copy +
                "paplay() { :; }\n"
            )
            env = os.environ | {
                "BASH_ENV": str(hooks), "SPEAK_TEST_ROOT": str(root), "XDG_RUNTIME_DIR": str(root / "run"),
                "XDG_CONFIG_HOME": str(root / "config"), "XDG_STATE_HOME": str(root / "state"),
                "XDG_SESSION_TYPE": "wayland",
                "WAYLAND_DISPLAY": "wayland-0", "XDG_CURRENT_DESKTOP": desktop,
            }
            result = subprocess.run(["bash", str(wrapper)], env=env, capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)
            pressed = (root / "pressed").read_text() if (root / "pressed").exists() else None
            return pressed, (root / "clipboard").read_text(), (root / "notes").read_text()

    def test_gnome_wayland_presses_the_paste_keys(self):
        pressed, clipboard, notes = self.stop("ubuntu:GNOME")
        self.assertEqual(pressed, "shift+insert")
        self.assertEqual(clipboard, "Hallo WeltHallo Welt")
        self.assertIn("✓ Hallo Welt", notes)

    def test_with_a_full_tmp_the_text_goes_to_wl_copy_as_an_argument(self):
        # wl-copy without its file, as with "Disk quota exceeded"
        pressed, clipboard, notes = self.stop("ubuntu:GNOME", (
            'wl-copy() { [[ "${*: -2:1}" == -- ]] || { cat >/dev/null; return 1; }\n'
            'printf "%s" "${@: -1}" >> "$SPEAK_TEST_ROOT/clipboard"; }\n'))
        self.assertEqual(pressed, "shift+insert")
        self.assertEqual(clipboard, "Hallo WeltHallo Welt")
        self.assertIn("✓ Hallo Welt", notes)

    def test_other_wayland_desktops_keep_the_text_on_the_clipboard(self):
        for desktop in ("KDE", "sway", "Hyprland"):
            with self.subTest(desktop):
                pressed, clipboard, notes = self.stop(desktop)
                self.assertIsNone(pressed)
                self.assertEqual(clipboard, "Hallo WeltHallo Welt")
                self.assertIn("On the clipboard, paste with Ctrl+V", notes)
                self.assertNotIn("failed", notes)


if __name__ == "__main__":
    unittest.main()
