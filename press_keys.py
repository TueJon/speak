#!/usr/bin/python3
"""Press one key chord in the live GNOME Wayland session, e.g. `press_keys.py shift+insert`.

Uses mutter's own RemoteDesktop D-Bus interface, like gnome-remote-desktop: no root, no
/dev/uinput, no portal dialog. A uinput keyboard (ydotool) is not reliable for a single
chord, because mutter may open the new device only after it is gone again.
"""
import sys
import time

from gi.repository import Gio, GLib

# evdev codes: key positions, independent of the keyboard layout
KEYS = {"ctrl": 29, "shift": 42, "alt": 56, "super": 125, "insert": 110, "enter": 28, "v": 47}
NAME = "org.gnome.Mutter.RemoteDesktop"


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    names = sys.argv[1].lower().split("+")
    if unknown := [name for name in names if name not in KEYS]:
        sys.exit(f"Unknown key {unknown[0]!r}. Known: {', '.join(KEYS)}")
    codes = [KEYS[name] for name in names]
    bus = Gio.bus_get_sync(Gio.BusType.SESSION)

    def call(path, interface, method, *args):
        signature = GLib.Variant("(ub)", args) if args else None
        return bus.call_sync(NAME, path, interface, method, signature, None, 0, 3000, None).unpack()

    session, = call("/org/gnome/Mutter/RemoteDesktop", NAME, "CreateSession")

    def key(code, down):
        call(session, NAME + ".Session", "NotifyKeyboardKeycode", code, down)
        time.sleep(0.02)

    call(session, NAME + ".Session", "Start")
    try:
        # mutter swallows the first key of a new session
        key(KEYS["shift"], True)
        key(KEYS["shift"], False)
        time.sleep(0.1)
        for code in codes:
            key(code, True)
        for code in reversed(codes):
            key(code, False)
        time.sleep(0.05)
    finally:
        call(session, NAME + ".Session", "Stop")


if __name__ == "__main__":
    try:
        main()
    except GLib.Error as exc:
        sys.exit(f"GNOME did not accept the key press: {exc.message}")
