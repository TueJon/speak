import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import pasted


class PastedTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.files = [Path(self.tmp.name) / name for name in ("clipboard", "primary")]
        for file in self.files:
            file.write_text("Hello")

    def watch(self):
        watch = pasted.Watch(list(self.files))
        if not watch.works():
            self.skipTest("no access times on this file system")
        return watch

    def test_it_sees_a_read_of_either_file_and_only_that(self):
        for file in self.files:
            watch = self.watch()
            self.assertFalse(watch.read())
            file.read_text()
            self.assertTrue(watch.read())
            watch.reset()
            self.assertFalse(watch.read())

    def test_a_new_primary_selection_does_not_end_the_watch_but_a_new_clipboard_does(self):
        watch = self.watch()
        self.files[1].unlink()
        self.assertFalse(watch.read())
        self.files[0].unlink()
        with self.assertRaises(OSError):
            watch.read()

    def test_it_finds_the_file_through_the_process_that_holds_it(self):
        root = Path(self.tmp.name)
        buffer = root / "wl-copy-buffer-abc"
        buffer.mkdir()
        (buffer / "stdin").write_text("Hello")
        for number, name, command, text in (("7", "wl-copy", b"wl-copy\0", "Hello"), ("9", "cat", b"cat\0", "Hello"),
                                            ("12", "wl-copy", b"wl-copy\0--primary\0", "Hello")):
            (root / "proc" / number / "fd").mkdir(parents=True)
            (root / "proc" / number / "comm").write_text(name + "\n")
            (root / "proc" / number / "cmdline").write_bytes(command)
            os.symlink(buffer / "stdin", root / "proc" / number / "fd" / "4")
        self.assertEqual({which: file.parts[-3] for which, file in pasted.holders(b"Hello", root / "proc").items()},
                         {"clipboard": "7", "primary": "12"})
        self.assertEqual(pasted.holders(b"Other", root / "proc"), {})


if __name__ == "__main__":
    unittest.main()
