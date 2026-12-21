#!/usr/bin/python3
"""Give a dictation the space it needs at the cursor.

The character before the cursor comes from the desktop's accessibility bus (AT-SPI): after a word or a
sentence a space goes in front, after a space, a line break or an opening bracket it does not. Apps that do
not say (many browsers and Electron apps) get the space if the last dictation went into the same window a
moment ago. Nothing that is read here is stored or logged, except the window's name as a hash.

Best effort; whatever goes wrong, the text comes out unchanged.
"""
import hashlib
import json
import os
from pathlib import Path
import sys
import threading
import time

LIMIT = 0.4  # seconds for the last look before the paste
SKIP = ("gnome-shell", "mutter-x11-frames", "ibus-extension-gtk3")  # slow to answer, and never the target
SAME_WINDOW_SECONDS = 180
CLOSING = ".,;:!?…)]}%€“”’"  # after these a new word needs a space; other signs (/ - @ „ ( ") stay attached


def join(before, text, after=""):
    """`text` with a space in front if it would stick to `before`, and behind if `after` would stick to it."""
    if not text:
        return text
    if before and (before.isalnum() or before in CLOSING) and not (text[0].isspace() or text[0] in ".,;:!?…)]}%"):
        text = " " + text
    if after and after.isalnum() and not text[-1].isspace():
        text += " "
    return text


class Cursor:
    """Finds the focused text. The first look is the slow one, so it happens while the clip is transcribed."""

    def __init__(self):
        import gi
        gi.require_version("Atspi", "2.0")
        from gi.repository import Atspi
        Atspi.init()
        Atspi.set_timeout(200, 200)
        self.atspi = Atspi
        self.found = None  # (text node, window name)
        self.end = 0

    def children(self, node):
        for index in range(min(node.get_child_count(), 200)):
            if time.monotonic() > self.end:
                return
            if child := node.get_child_at_index(index):
                yield child

    def focused(self, node, depth=0):
        state = self.atspi.StateType
        if node.get_state_set().contains(state.FOCUSED) and node.get_text_iface():
            return node
        if depth < 60:
            for child in self.children(node):
                if child.get_state_set().contains(state.SHOWING) and (found := self.focused(child, depth + 1)):
                    return found
        return None

    def find(self, limit):
        """The focused text node and its window; no node if the app does not show one."""
        self.end = time.monotonic() + limit
        state = self.atspi.StateType
        window = None
        for app in self.children(self.atspi.get_desktop(0)):
            try:
                if app.get_name() in SKIP:
                    continue
                for top in self.children(app):
                    # Several apps can call a window active; the one with the focused text counts.
                    if top.get_state_set().contains(state.ACTIVE):
                        window = window or (app, top)
                        if node := self.focused(top):
                            return node, (app, top)
            except Exception:  # noqa: BLE001  (one app that hangs or quits must not hide the others)
                continue
        return None, window

    def still_there(self):
        """The text found before still has the focus, in a window that is still active."""
        state = self.atspi.StateType
        try:
            node, window = self.found
            return bool(node) and node.get_state_set().contains(state.FOCUSED) \
                and window[1].get_state_set().contains(state.ACTIVE)
        except Exception:  # noqa: BLE001
            return False

    def read(self, limit):
        """(character before, character after, window name); None for what the app does not say."""
        if not self.still_there():
            self.found = self.find(limit)
        node, window = self.found
        name = f"{window[0].get_name()}\0{window[1].get_name()}" if window else None
        if not node:
            return None, None, name
        text = self.atspi.Text
        at = text.get_caret_offset(node)
        if at < 0:
            return None, None, name
        before = text.get_text(node, at - 1, at) if at else ""
        # A terminal's cells right of the cursor are not text that follows.
        terminal = node.get_role() == self.atspi.Role.TERMINAL
        return before, "" if terminal else text.get_text(node, at, at + 1), name


def last_paste(window):
    """Whether the last dictation went into this window a moment ago; remembers this one."""
    path = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/tmp/speak-{os.getuid()}")
    path = path / "speak" / "last-paste" if os.environ.get("XDG_RUNTIME_DIR") else path / "last-paste"
    name = hashlib.sha256((window or "").encode()).hexdigest()
    try:
        last = json.loads(path.read_text())
    except (OSError, ValueError):
        last = {}
    path.write_text(json.dumps({"window": name, "time": time.time()}))
    return bool(window) and last.get("window") == name and time.time() - last.get("time", 0) < SAME_WINDOW_SECONDS


def main():
    """`spacing.py IN OUT`: get ready, wait for the file IN, write the spaced text to OUT, exit."""
    source, target = Path(sys.argv[1]), Path(sys.argv[2])
    parent = os.getppid()
    handed_over = threading.Lock()

    def wait_for_text():
        while not source.exists():
            if os.getppid() != parent:
                os._exit(0)
            time.sleep(0.01)
        return source.read_text(encoding="utf-8")

    def hand_over(text, before, after):
        if not handed_over.acquire(blocking=False):
            return
        staging = target.with_suffix(".tmp")
        staging.write_text(join(before or "", text, after or ""), encoding="utf-8")
        staging.replace(target)
        os._exit(0)  # do not wait for a hanging app

    def watchdog():
        # A call into a frozen app can take longer than any limit; then the text goes out as it is.
        text = wait_for_text()
        time.sleep(LIMIT + 0.2)
        hand_over(text, None, None)

    threading.Thread(target=watchdog, daemon=True).start()
    before = after = window = cursor = None
    try:
        cursor = Cursor()  # in the main thread: AT-SPI answers late or never in another one
        cursor.found = cursor.find(3)
    except Exception:  # noqa: BLE001  (no accessibility bus, no typelib: the text stays as it is)
        pass
    text = wait_for_text()
    try:
        before, after, window = cursor.read(LIMIT)
    except Exception:  # noqa: BLE001
        pass
    try:
        if last_paste(window) and before is None:
            before = "."
    except OSError:
        pass
    hand_over(text, before, after)


if __name__ == "__main__":
    main()
