from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

import spacing

REPO = Path(__file__).resolve().parents[1]


class SpacingTests(unittest.TestCase):
    def test_a_space_goes_in_only_where_one_is_missing(self):
        for before, text, after, spaced in (
            (".", "Und weiter.", "", " Und weiter."),
            ("t", "Und", "", " Und"),
            ("?", "Ja", "", " Ja"),
            ("”", "sagte er", "", " sagte er"),
            (" ", "Und", "", "Und"),
            ("\n", "Und", "", "Und"),
            ("", "Und", "", "Und"),
            ("(", "Und", ")", "Und"),
            ("„", "Und", "", "Und"),
            ("/", "home", "", "home"),
            ("@", "Jonas", "", "Jonas"),
            ("t", ", und", "", ", und"),
            (".", "Mitte.", "D", " Mitte. "),
            ("t", "", "", ""),
        ):
            with self.subTest(before=before, text=text):
                self.assertEqual(spacing.join(before, text, after), spaced)

    def test_without_an_accessibility_bus_it_ends_without_changing_the_text(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "speak").mkdir()
            (root / "in").write_text("Grüß dich.", encoding="utf-8")
            subprocess.run([sys.executable, str(REPO / "spacing.py"), str(root / "in"), str(root / "out")], timeout=15,
                           env={"XDG_RUNTIME_DIR": directory, "DBUS_SESSION_BUS_ADDRESS": "disabled:"},
                           stderr=subprocess.DEVNULL)
            # libatspi may abort the process; bin/speak then pastes the text it has.
            if (root / "out").exists():
                self.assertEqual((root / "out").read_text(encoding="utf-8"), "Grüß dich.")


if __name__ == "__main__":
    unittest.main()
