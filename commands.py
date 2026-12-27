#!/usr/bin/python3
"""Voice commands: a dictation that starts with a set phrase runs a script instead of being pasted.

  speak command list [--json]                 what is set up
  speak command add NAME --say PHRASE [--say PHRASE ...] --run SCRIPT [--terminal]
                                              add one, or replace the one with this name
  speak command remove|on|off NAME
  speak command test "SENTENCE"               what this sentence would do; runs nothing
  speak command run NAME [TEXT]               run it now

SCRIPT is shell code for bash. What you say after the phrase is in the variable $SPEAK_TEXT, never in the code
itself; keep the quotes: "$SPEAK_TEXT". With --terminal it runs in a new tab of the focused terminal, or in
a new terminal window if another app has the focus. Without, it runs in the background.

Example, "new session for the holiday photos" starts Claude Code with "for the holiday photos":
  speak command add "New session" --say "new session" --run 'claude "$SPEAK_TEXT"' --terminal

Stored in ~/.config/speak/commands.json; the window shows the same list under Settings, Voice commands.
"""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import NamedTemporaryFile
import time
import unicodedata

import transcribe as core

WORD = re.compile(r"[^\W_]+")
FILLERS = {"äh", "ähm", "öh", "öhm", "hm", "hmm", "uh", "uhm"}  # not "um" and "eh": German words
SEPARATORS = re.compile(rf"^(?:[\s,.:;!?…–—-]+|(?:{'|'.join(sorted(FILLERS, key=len, reverse=True))})\b)+", re.IGNORECASE)
NO_MATCH = 3        # exit status of `dictated`: paste the text as usual
PICKUP_SECONDS = 8  # for a terminal to open and start the script

# AT-SPI name of a terminal -> how it opens a tab in its active window. GNOME Terminal needs gnome_terminal_tab().
TABS = {"ptyxis": ["ptyxis", "--tab", "--"], "org.gnome.ptyxis": ["ptyxis", "--tab", "--"],
        "kgx": ["kgx", "--tab", "--"], "org.gnome.console": ["kgx", "--tab", "--"]}
GNOME_TERMINAL = ("org.gnome.terminal", "gnome-terminal-server", "gnome-terminal")
# The first one that is installed opens a window. xdg-terminal-exec follows the desktop's default terminal.
WINDOWS = (["xdg-terminal-exec"], ["ptyxis", "--"], ["gnome-terminal", "--"], ["kgx", "--"], ["konsole", "-e"],
           ["x-terminal-emulator", "-e"])


# ---- The list -----------------------------------------------------------------------------
def commands_path():
    return core.config_path().with_name("commands.json")


def words(text):
    """[(word, where it ends)], without fillers, so "Ähm, new session:" starts like "new session"."""
    found = ((match.group().casefold(), match.end()) for match in WORD.finditer(text))
    return [(word, end) for word, end in found if word not in FILLERS]


def spoken(phrase):
    return [word for word, _ in words(unicodedata.normalize("NFC", phrase))]


def check(command):
    """The command with every field in place; ValueError says what is wrong with it."""
    if not isinstance(command, dict):
        raise ValueError("A command must be a JSON object.")
    name, say, run = command.get("name"), command.get("say"), command.get("run")
    if not isinstance(name, str) or not name.strip():
        raise ValueError("The command needs a name.")
    if not isinstance(say, list) or not all(isinstance(phrase, str) for phrase in say):
        raise ValueError(f"{name}: \"say\" must be a list of phrases.")
    say = [phrase.strip() for phrase in say if spoken(phrase)]
    if not say:
        raise ValueError(f"{name}: needs at least one phrase to say.")
    if not isinstance(run, str) or not run.strip():
        raise ValueError(f"{name}: needs a script to run.")
    return {**command, "name": name.strip(), "say": say, "run": run.strip(),
            "terminal": command.get("terminal") is True, "enabled": command.get("enabled") is not False}


def read_commands():
    try:
        data = json.loads(commands_path().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except ValueError as exc:
        raise ValueError(f"{commands_path()} is not valid JSON: {exc}") from None
    if not isinstance(data, dict) or not isinstance(data.get("commands"), list):
        raise ValueError(f'{commands_path()} must look like {{"commands": [...]}}.')
    return [check(command) for command in data["commands"]]


def save_commands(commands):
    core.write_private(commands_path(), json.dumps({"commands": commands}, indent=2, ensure_ascii=False) + "\n")


def find(commands, name):
    for command in commands:
        if command["name"].casefold() == name.strip().casefold():
            return command
    raise ValueError(f"No voice command named {name!r}.")


def put(command, replaces=None):
    """Add the command, or replace the one called `replaces` (default: the same name). Returns it."""
    command = check(command)
    commands = read_commands()
    names = {(replaces or command["name"]).strip().casefold(), command["name"].casefold()}
    if replaces and replaces.strip().casefold() != command["name"].casefold() and \
            any(c["name"].casefold() == command["name"].casefold() for c in commands):
        raise ValueError(f"There already is a voice command named {command['name']!r}.")
    others = [c for c in commands if c["name"].casefold() not in names]
    for other in others:
        for phrase in command["say"]:
            if spoken(phrase) in map(spoken, other["say"]):
                raise ValueError(f"{phrase!r} already starts {other['name']!r}.")
    at = next((i for i, c in enumerate(commands) if c["name"].casefold() in names), len(others))
    others.insert(at, command)
    save_commands(others)
    return command


def remove(name):
    commands = read_commands()
    commands.remove(find(commands, name))
    save_commands(commands)


def enable(name, enabled):
    commands = read_commands()
    find(commands, name)["enabled"] = enabled
    save_commands(commands)


def match(text, commands):
    """(command, what was said after its phrase), or None. The longest phrase wins."""
    text = unicodedata.normalize("NFC", text)
    said = words(text)
    best = None
    for command in commands:
        if not command["enabled"]:
            continue
        for phrase in map(spoken, command["say"]):
            if [word for word, _ in said[:len(phrase)]] == phrase and (not best or len(phrase) > best[0]):
                best = len(phrase), command
    if not best:
        return None
    rest = text[said[best[0] - 1][1]:]
    return best[1], SEPARATORS.sub("", rest).strip()


# ---- Running one --------------------------------------------------------------------------
def focused_window():
    """What has the focus: {"app": name, "index": which of its windows, "windows": how many}. Run as its own
    process (`focused`), because a frozen app can block AT-SPI for longer than any limit."""
    import spacing
    _, window = spacing.Cursor().find(1.5)
    if not window:
        return {}
    app, top = window
    frames = [frame for i in range(app.get_child_count())
              if (frame := app.get_child_at_index(i)) and frame.get_role_name() == "frame"]
    return {"app": app.get_name(), "index": next((i for i, frame in enumerate(frames) if frame == top), None),
            "windows": len(frames)}


def ask_focus():
    try:
        done = subprocess.run([sys.executable, __file__, "focused"], capture_output=True, text=True, timeout=2.5)
        return json.loads(done.stdout)
    except (OSError, ValueError, subprocess.SubprocessError):
        return {}


def gnome_terminal_tab(argv, focus):
    """A tab in GNOME Terminal's focused window. `gnome-terminal --tab` opens a window when it is called from
    outside a terminal, so this talks to the terminal the way its own command line does."""
    from gi.repository import Gio, GLib

    bus, name, root = Gio.bus_get_sync(Gio.BusType.SESSION), "org.gnome.Terminal", "/org/gnome/Terminal"

    def call(path, interface, method, args):
        return bus.call_sync(name, path, interface, method, args, None, 0, 3000, None).unpack()

    xml, = call(root + "/window", "org.freedesktop.DBus.Introspectable", "Introspect", None)
    windows = sorted(int(number) for number in re.findall(r'<node name="(\d+)"', xml))
    # Both lists are in the order the windows were opened.
    if focus.get("index") is None or len(windows) != focus.get("windows"):
        raise OSError("cannot tell which terminal window has the focus")
    screen, = call(root + "/Factory0", name + ".Factory0", "CreateInstance", GLib.Variant("(a{sv})", ({
        "window-id": GLib.Variant("u", windows[focus["index"]]), "active": GLib.Variant("b", True)},)))
    environ = [f"{key}={value}".encode(errors="surrogateescape") + b"\0" for key, value in os.environ.items()
               if not key.startswith(("GNOME_TERMINAL_", "VTE_", "PTYXIS_"))]
    call(screen, name + ".Terminal0", "Exec", GLib.Variant("(a{sv}aay)", (
        {"cwd": GLib.Variant("ay", os.fsencode(Path.home()) + b"\0"), "environ": GLib.Variant("aay", environ)},
        [os.fsencode(arg) + b"\0" for arg in argv])))


def start(argv):
    log = (core.runtime_dir() / "commands.log").open("ab")
    with log:
        return subprocess.Popen(argv, cwd=Path.home(), stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                                start_new_session=True)


def picked_up(job, process=None):
    """Wait until the script's own process has taken the job file: only then it really runs."""
    end = time.monotonic() + PICKUP_SECONDS
    while time.monotonic() < end:
        if not job.exists():
            return True
        if process and process.poll():
            return False
        time.sleep(0.02)
    return False


def launch(command, text):
    """Start the command's script; OSError if it did not start."""
    # The text travels in a private file, so no terminal has to pass it on and it is in no process list.
    with NamedTemporaryFile("w", encoding="utf-8", dir=core.runtime_dir(), prefix="command-", delete=False) as file:
        json.dump({"name": command["name"], "run": command["run"], "text": text, "terminal": command["terminal"]}, file)
    job = Path(file.name)
    argv = ["/usr/bin/python3", str(Path(__file__).resolve()), "job", str(job)]
    try:
        if not command["terminal"]:
            if picked_up(job, start(argv)):
                return
            raise OSError("the script did not start")
        focus = ask_focus()
        app = (focus.get("app") or "").casefold()
        if app in GNOME_TERMINAL:
            try:
                gnome_terminal_tab(argv, focus)
                if picked_up(job):
                    return
            except Exception as exc:  # noqa: BLE001  (D-Bus or a changed terminal: a window does it, too)
                print(f"[speak] no tab in GNOME Terminal: {exc}", file=sys.stderr)
        elif app in TABS and picked_up(job, start(TABS[app] + argv)):
            return
        for window in WINDOWS:
            if job.exists() and shutil.which(window[0]):
                if picked_up(job, start(window + argv)):
                    return
                break
        if job.exists():
            raise OSError("no terminal opened")
    finally:
        job.unlink(missing_ok=True)


def run_job(path):
    """In the background or inside the new terminal: take the job and run its script."""
    path = Path(path)
    try:
        job = json.loads(path.read_text(encoding="utf-8"))
        path.unlink()
    except OSError:
        sys.exit("speak: this voice command took too long to start; the text is on the clipboard.")
    env = os.environ | {"SPEAK_TEXT": job["text"], "SPEAK_COMMAND": job["name"]}
    if job["terminal"]:
        # Like typed into the terminal: with your aliases, and the shell stays when the script is done.
        os.chdir(Path.home())
        env["SPEAK_RUN"] = job["run"]
        os.execvpe("bash", ["bash", "-ic", 'eval "$SPEAK_RUN"\nunset SPEAK_RUN; exec "${SHELL:-bash}"'], env)
    done = subprocess.run(["bash", "-c", job["run"]], env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, text=True, errors="replace")
    if done.returncode:
        last = (done.stdout.strip().splitlines() or [""])[-1]
        core.notify(f"{job['name']} failed (status {done.returncode})", last[:200])


def dictated():
    """For bin/speak: the text on stdin. Runs the command it starts and prints a line for the notification;
    exit status NO_MATCH if it starts none, 1 if the command did not start."""
    try:
        found = match(sys.stdin.read(), read_commands())
    except (OSError, ValueError) as exc:
        print(f"[speak] voice commands: {exc}", file=sys.stderr)
        return NO_MATCH
    if not found:
        return NO_MATCH
    command, text = found
    try:
        launch(command, text)
    except Exception as exc:  # noqa: BLE001  (whatever went wrong, the text must not be pasted as if nothing was)
        print(f"{command['name']}: {exc}")
        return 1
    print(f"{command['name']}: {text}" if text else command["name"])
    return 0


def main():
    if sys.argv[1:] == ["dictated"]:
        sys.exit(dictated())
    if sys.argv[1:] == ["matches"]:  # would `dictated` start something? Starts nothing.
        sys.exit(0 if match(sys.stdin.read(), read_commands()) else NO_MATCH)
    if sys.argv[1:] == ["focused"]:
        print(json.dumps(focused_window()))
        return
    if len(sys.argv) == 3 and sys.argv[1] == "job":
        run_job(sys.argv[2])
        return
    parser = argparse.ArgumentParser(prog="speak command", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter, usage=argparse.SUPPRESS)
    actions = parser.add_subparsers(dest="action", metavar="ACTION")
    actions.add_parser("list").add_argument("--json", action="store_true")
    add = actions.add_parser("add")
    add.add_argument("name")
    add.add_argument("--say", action="append", required=True, metavar="PHRASE")
    add.add_argument("--run", required=True, metavar="SCRIPT")
    add.add_argument("--terminal", action="store_true")
    for action in ("remove", "on", "off"):
        actions.add_parser(action).add_argument("name")
    actions.add_parser("test").add_argument("sentence")
    run = actions.add_parser("run")
    run.add_argument("name")
    run.add_argument("text", nargs="?", default="")
    args = parser.parse_args()
    try:
        if args.action == "add":
            command = put({"name": args.name, "say": args.say, "run": args.run, "terminal": args.terminal})
            print(f"Saved. Say: {' / '.join(command['say'])}")
        elif args.action == "remove":
            remove(args.name)
        elif args.action in ("on", "off"):
            enable(args.name, args.action == "on")
        elif args.action == "test":
            found = match(args.sentence, read_commands())
            if not found:
                print("No voice command: this would be pasted.")
                sys.exit(NO_MATCH)
            print(f"{found[0]['name']} ({'terminal' if found[0]['terminal'] else 'background'}): {found[0]['run']}")
            print(f"SPEAK_TEXT={found[1]}")
        elif args.action == "run":
            launch(find(read_commands(), args.name), args.text)
        elif args.action == "list":
            commands = read_commands()
            if args.json:
                print(json.dumps(commands, indent=2, ensure_ascii=False))
            for command in commands if not args.json else ():
                print(f"{command['name']}{'' if command['enabled'] else ' (off)'}\n  say: {' / '.join(command['say'])}\n"
                      f"  run: {command['run']} ({'terminal' if command['terminal'] else 'background'})")
            if not commands and not args.json:
                print("No voice commands yet. See: speak command --help")
        else:
            parser.print_help()
    except (OSError, ValueError) as exc:
        parser.exit(1, f"speak: {exc}\n")


if __name__ == "__main__":
    main()
