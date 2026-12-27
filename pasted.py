#!/usr/bin/python3
"""Notice when the text of a dictation is pasted: `pasted.py MARK`, with the text on stdin.

Wayland does not tell who pastes what. But wl-copy keeps the text in a file and reads it each time an app asks for
it, which shows in the file's access time. (Not inotify: a user has 128 of those, and a desktop can use them up.)
Whoever reads the clipboard for its own sake (GNOME, a clipboard history) does so at once when it changes (measured:
within 0.1 s); a read after that is a paste. Start this right after the copy.

MARK holds the text as long as it is on the clipboard and nobody has pasted it: it appears when the watch is on, and
goes with the first paste, with the next copy, or KEEP_SECONDS after Speak has become idle. If the text cannot be
watched (X11, another version of wl-copy, a /tmp without access times), there is no MARK, and the text counts as pasted.
"""
import os
from pathlib import Path
import sys
import time

KEEP_SECONDS = 60
SETTLE = 0.15  # seconds without a read, then the clipboard histories are through


def holders(text, proc=Path("/proc")):
    """{"clipboard": file, "primary": file}: where the wl-copy processes that offer this text keep it."""
    found = {}
    for process in sorted((p for p in proc.iterdir() if p.name.isdecimal()), key=lambda p: int(p.name)):
        try:
            if process.stat().st_uid != os.getuid() or (process / "comm").read_text().strip() != "wl-copy":
                continue
            which = "primary" if b"--primary" in (process / "cmdline").read_bytes().split(b"\0") else "clipboard"
            for file in (process / "fd").iterdir():
                # Deleted as soon as it is open, so the way to it leads through the process.
                if "/wl-copy-buffer-" in os.readlink(file) and file.read_bytes() == text:
                    found[which] = file
        except OSError:
            continue
    return found


class Watch:
    """Tells whether a file was read since the last look. Setting its access time back needs no right but to own it."""

    def __init__(self, files):
        self.files = files
        self.reset()

    def reset(self):
        # Older than the last change: with relatime, the next read updates it.
        for file in self.files:
            os.utime(file, ns=(0, file.stat().st_mtime_ns))

    def read(self):
        """OSError if the clipboard has something else. A new primary selection is only a mouse drag somewhere."""
        for file in self.files[1:]:
            try:
                file.stat()
            except OSError:
                self.files.remove(file)
        return any(file.stat().st_atime_ns for file in self.files)

    def works(self):
        for file in self.files:
            self.reset()
            with file.open("rb") as reader:
                reader.read(1)
            if not self.read():
                return False
        self.reset()
        return True


def idle(state):
    try:
        return state.read_text().strip() in ("", "idle")
    except OSError:
        return True


def main():
    mark = Path(sys.argv[1])
    text = sys.stdin.buffer.read()
    found = holders(text)
    if len(found) < 2:
        sys.exit("cannot tell when this text is pasted")
    watch = Watch([found["clipboard"], found["primary"]])
    if not watch.works():
        sys.exit("no access times here, cannot tell when this text is pasted")
    begin = quiet = time.monotonic()
    while time.monotonic() - quiet < SETTLE and time.monotonic() - begin < 0.5:
        time.sleep(0.01)
        if watch.read():
            watch.reset()
            quiet = time.monotonic()
    staging = mark.with_name(mark.name + ".tmp")
    staging.write_bytes(text)
    staging.replace(mark)
    try:
        used = time.monotonic()
        while mark.exists() and not watch.read() and time.monotonic() - used < KEEP_SECONDS:
            if not idle(mark.with_name("state")):
                used = time.monotonic()
            time.sleep(0.02 if time.monotonic() - begin < 2 else 0.1)
    except OSError:
        pass  # something else is on the clipboard
    finally:
        mark.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
