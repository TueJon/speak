#!/usr/bin/python3
"""The bubble at the text cursor, a GNOME Shell extension: `overlay.py on | off | first`.

`first` (install.sh, after the first copy) switches it on. GNOME finds a new extension only at the next login, and until then
`gnome-extensions enable` refuses it, so this writes the setting itself.
"""
import ast
import json
import os
from pathlib import Path
import re
import subprocess
import sys

NAME = "speak@jonastuechler.at"
FOLDER = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "gnome-shell/extensions" / NAME


def output(*command):
    try:
        return subprocess.run(command, capture_output=True, text=True, timeout=5).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""


def extensions(key):
    try:
        found = ast.literal_eval(output("gsettings", "get", "org.gnome.shell", key).removeprefix("@as "))
    except (SyntaxError, ValueError):
        return []
    return found if isinstance(found, list) else []


def supported(folder=FOLDER):
    """Whether it is installed and made for this version of GNOME."""
    try:
        versions = json.loads((folder / "metadata.json").read_text())["shell-version"]
    except (OSError, ValueError, KeyError):
        return False
    version = re.search(r"\d+", output("gnome-shell", "--version"))
    return bool(version) and version[0] in versions


def enabled():
    return NAME in extensions("enabled-extensions") and NAME not in extensions("disabled-extensions")


def enable(on):
    for key, wanted in (("enabled-extensions", on), ("disabled-extensions", False)):
        now = extensions(key)
        new = [e for e in now if e != NAME] + [NAME] * wanted
        if new != now:
            subprocess.run(["gsettings", "set", "org.gnome.shell", key, str(new)], check=True)


def running(runtime):
    """The extension leaves its Shell's PID in the file "overlay" as long as it runs."""
    try:
        pid = (Path(runtime) / "overlay").read_text().strip()
        return Path(f"/proc/{pid}/comm").read_text().strip() == "gnome-shell"
    except OSError:
        return False


if __name__ == "__main__":
    if sys.argv[1:] not in (["on"], ["off"], ["first"]):
        sys.exit("usage: overlay.py on|off|first")
    enable(sys.argv[1] != "off")
