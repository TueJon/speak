import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
import unittest
from unittest import mock


REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
import commands  # noqa: E402

SESSION = {"name": "New session", "say": ["neue Session", "new session"], "run": "true"}


class CommandsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.env = {"XDG_CONFIG_HOME": str(self.root / "config"), "XDG_RUNTIME_DIR": str(self.root / "run"),
                    "XDG_STATE_HOME": str(self.root / "state")}
        patch = mock.patch.dict(os.environ, self.env)
        patch.start()
        self.addCleanup(patch.stop)

    def said(self, text, *more):
        found = commands.match(text, [commands.check(c) for c in (SESSION, *more)])
        return found and (found[0]["name"], found[1])


class MatchTests(CommandsTest):
    def test_the_phrase_starts_the_command_and_the_rest_is_its_text(self):
        for text, rest in (("Neue Session für die Urlaubsfotos.", "für die Urlaubsfotos."),
                           ("Neue Session: Schau dir das an!", "Schau dir das an!"),
                           ("Ähm, neue, äh, Session – ähm, schau mal", "schau mal"),
                           ("NEW SESSION", ""), ("Neue Session.", ""),
                           ("Neue-Session \"$(rm -rf x)\"; `y`", "\"$(rm -rf x)\"; `y`")):
            with self.subTest(text):
                self.assertEqual(self.said(text), ("New session", rest))

    def test_anything_else_is_ordinary_text(self):
        for text in ("Ich mache eine neue Session auf", "Neue Sessions sind gut", "Neue", "", "…", "Session neue"):
            with self.subTest(text):
                self.assertIsNone(self.said(text))

    def test_the_longest_phrase_wins_and_a_command_can_be_off(self):
        work = {"name": "Work", "say": ["neue Session Arbeit"], "run": "true"}
        self.assertEqual(self.said("Neue Session Arbeit, Rechnung", work), ("Work", "Rechnung"))
        self.assertEqual(self.said("Neue Session Arbeit", {**work, "enabled": False}), ("New session", "Arbeit"))

    def test_composed_and_decomposed_umlauts_are_the_same(self):
        self.assertEqual(self.said("O\u0308ffne Mail", {"name": "Mail", "say": ["öffne"], "run": "true"}), ("Mail", "Mail"))


class ListTests(CommandsTest):
    def cli(self, *args):
        return subprocess.run([sys.executable, str(REPO / "commands.py"), *args], capture_output=True, text=True,
                              timeout=20)

    def test_an_agent_can_add_change_and_remove(self):
        self.assertEqual(self.cli("add", "Note", "--say", "Notiz", "--say", "note", "--run", "x").returncode, 0)
        self.assertEqual(self.cli("add", "note", "--say", "Notiz", "--run", "y", "--terminal").returncode, 0)
        self.assertEqual(json.loads(self.cli("list", "--json").stdout), [
            {"name": "note", "say": ["Notiz"], "run": "y", "terminal": True, "enabled": True}])
        self.assertEqual(commands.commands_path().stat().st_mode & 0o777, 0o600)
        self.assertIn("SPEAK_TEXT=Milch kaufen", self.cli("test", "Notiz: Milch kaufen").stdout)
        self.cli("off", "Note")
        self.assertEqual(self.cli("test", "Notiz: Milch kaufen").returncode, commands.NO_MATCH)
        self.assertEqual(self.cli("remove", "Note").returncode, 0)
        self.assertEqual(json.loads(self.cli("list", "--json").stdout), [])
        self.assertEqual(self.cli("remove", "Note").returncode, 1)

    def test_a_phrase_belongs_to_one_command(self):
        commands.put(SESSION)
        with self.assertRaisesRegex(ValueError, "already starts 'New session'"):
            commands.put({"name": "Other", "say": ["Neue Session!"], "run": "x"})
        for bad in ({"name": " "}, {"say": ["…"]}, {"say": "neue"}, {"run": ""}):
            with self.subTest(bad), self.assertRaises(ValueError):
                commands.put({"name": "Other", "say": ["other"], "run": "x", **bad})
        self.assertEqual(len(commands.read_commands()), 1)

    def test_renaming_keeps_the_place_and_never_swallows_another_command(self):
        commands.put(SESSION)
        commands.put({"name": "Note", "say": ["Notiz"], "run": "x"})
        commands.put({**SESSION, "name": "Agent"}, replaces="New session")
        self.assertEqual([c["name"] for c in commands.read_commands()], ["Agent", "Note"])
        with self.assertRaisesRegex(ValueError, "already is"):
            commands.put({**SESSION, "name": "note"}, replaces="Agent")


class RunTests(CommandsTest):
    def wait_for(self, path):
        end = time.monotonic() + 5
        while not (path.exists() and path.read_text().endswith("\n")) and time.monotonic() < end:
            time.sleep(0.01)
        return path.read_text()

    def test_the_text_reaches_the_script_as_data(self):
        text = "\"; touch hacked; $(touch hacked) `touch hacked` 'ü\nzweite Zeile"
        out = self.root / "out"
        commands.launch(commands.check({**SESSION, "run": f'cd {self.root}; printf "%s|%s\\n" "$SPEAK_COMMAND" "$SPEAK_TEXT" > out'}), text)
        self.assertEqual(self.wait_for(out), f"New session|{text}\n")
        self.assertFalse((self.root / "hacked").exists())
        self.assertEqual(list((self.root / "run/speak").glob("command-*")), [])

    def terminal(self, focus, *names):
        """Which terminal command is used; fake terminals run what they are given."""
        tools = self.root / "bin"
        tools.mkdir(exist_ok=True)
        for name in names:
            (tools / name).write_text(
                f'#!/bin/sh\necho "{name} $1" >> {self.root}/calls\nwhile [ "$1" != /usr/bin/python3 ]; do shift; done\n"$@"\n')
            (tools / name).chmod(0o755)
        (tools / "bash").write_text(f'#!/bin/sh\necho "$SPEAK_RUN: $SPEAK_TEXT" > {self.root}/ran\n')
        (tools / "bash").chmod(0o755)
        (tools / "sh").symlink_to("/bin/sh")
        with mock.patch.dict(os.environ, {"PATH": str(tools)}), mock.patch.object(commands, "ask_focus", lambda: focus), \
                mock.patch.object(commands, "PICKUP_SECONDS", 3):
            commands.launch(commands.check({**SESSION, "terminal": True, "run": "go"}), "los")
        self.assertEqual(self.wait_for(self.root / "ran"), "go: los\n")
        return (self.root / "calls").read_text()

    def test_a_focused_terminal_gets_a_tab(self):
        self.assertEqual(self.terminal({"app": "ptyxis"}, "ptyxis", "xdg-terminal-exec"), "ptyxis --tab\n")

    def test_another_app_in_front_means_a_new_window(self):
        self.assertEqual(self.terminal({"app": "Google Chrome"}, "ptyxis", "xdg-terminal-exec"),
                         "xdg-terminal-exec /usr/bin/python3\n")

    def test_gnome_terminal_falls_back_to_a_window(self):
        with mock.patch.object(commands, "gnome_terminal_tab", side_effect=OSError("no")):
            self.assertEqual(self.terminal({"app": "org.gnome.Terminal"}, "gnome-terminal"), "gnome-terminal --\n")

    def test_no_terminal_is_an_error_and_leaves_no_text_behind(self):
        with mock.patch.dict(os.environ, {"PATH": str(self.root)}), mock.patch.object(commands, "ask_focus", dict):
            with self.assertRaises(OSError):
                commands.launch(commands.check({**SESSION, "terminal": True}), "geheim")
        self.assertEqual(list((self.root / "run/speak").glob("command-*")), [])


class StopPressTests(CommandsTest):
    """The whole stop press of bin/speak, with a finished recording."""

    def stop(self, text, stored):
        app = self.root / "app"
        (app / "venv/bin").mkdir(parents=True)
        for name in ("commands.py", "transcribe.py", "spacing.py"):
            (app / name).symlink_to(REPO / name)
        python = app / "venv/bin/python"
        python.write_text(f"#!/bin/sh\necho '{text}'\n")
        python.chmod(0o755)
        (self.root / "run/speak").mkdir(parents=True)
        (self.root / "run/speak/rec.pid").write_text("999999999\n")
        clips = self.root / "state/speak/recordings"
        clips.mkdir(parents=True)
        (clips / "current.wav").write_bytes(b"audio")
        (self.root / "config/speak").mkdir(parents=True)
        (self.root / "config/speak/config.json").write_text('{\n  "spacing": "off"\n}\n')
        (self.root / "config/speak/commands.json").write_text(stored)
        wrapper = self.root / "speak"
        wrapper.write_text((REPO / "bin/speak").read_text().replace("$HOME/.local/share/speak", str(app)))
        (self.root / "hooks.bash").write_text(
            'notify-send() { printf "%s\\n" "${@: -1}" >> "$SPEAK_TEST_ROOT/notes"; }\n'
            'xclip() { cat > "$SPEAK_TEST_ROOT/clipboard"; }\n'
            'xdotool() { echo pasted > "$SPEAK_TEST_ROOT/pasted"; }\npaplay() { :; }\n')
        env = os.environ | self.env | {"BASH_ENV": str(self.root / "hooks.bash"), "SPEAK_TEST_ROOT": str(self.root),
                                       "XDG_SESSION_TYPE": "x11"}
        done = subprocess.run(["bash", str(wrapper)], env=env, capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual((self.root / "run/speak/state").read_text(), "idle")
        clipboard = self.root / "clipboard"
        return (self.root / "pasted").exists(), clipboard.read_text() if clipboard.exists() else None, \
            (self.root / "notes").read_text()

    def command(self, run):
        return json.dumps({"commands": [{**SESSION, "run": run}]})

    def test_a_command_runs_and_nothing_is_pasted(self):
        pasted, clipboard, notes = self.stop("Neue Session, los", self.command(f'echo "$SPEAK_TEXT" > {self.root}/ran'))
        self.assertEqual((pasted, clipboard), (False, None))
        self.assertEqual(self.wait_for_text(self.root / "ran"), "los\n")
        self.assertIn("▶ New session: los", notes)

    wait_for_text = RunTests.wait_for

    def test_ordinary_text_is_pasted(self):
        self.assertEqual(self.stop("Hallo Welt", self.command("false"))[:2], (True, "Hallo Welt"))

    def test_a_broken_list_never_costs_the_dictation(self):
        self.assertEqual(self.stop("Neue Session, los", "{nonsense")[:2], (True, "Neue Session, los"))

    def test_a_command_that_does_not_start_leaves_the_text_on_the_clipboard(self):
        with mock.patch.dict(os.environ, {"XDG_CURRENT_DESKTOP": "none"}):
            stored = json.dumps({"commands": [{**SESSION, "terminal": True}]})
            tools = self.root / "tools"
            tools.mkdir()
            # First in the PATH: a terminal that fails at once.
            (tools / "xdg-terminal-exec").write_text("#!/bin/sh\nexit 1\n")
            (tools / "xdg-terminal-exec").chmod(0o755)
            with mock.patch.dict(os.environ, {"PATH": f"{tools}:{os.environ['PATH']}", "DBUS_SESSION_BUS_ADDRESS": "none:",
                                              "AT_SPI_BUS_ADDRESS": "none:"}):
                pasted, clipboard, notes = self.stop("Neue Session, los", stored)
        self.assertEqual((pasted, clipboard), (False, "Neue Session, los"))
        self.assertIn("not started, the text is on the clipboard", notes)


if __name__ == "__main__":
    unittest.main()
