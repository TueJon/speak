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
            for name in ("transcribe.py", "press_keys.py", "mute_mics.py", "listen.py", "confirm.py", "spacing.py", "pasted.py", "commands.py", "overlay.py",
                         "requirements.txt", "vocabulary.example.txt", "sounds", "live.py", "data", "get.sh",
                         "VERSION"):
                (root / name).symlink_to(REPO / name)
            for program in ("speak", "speak-indicator", "speak-app"):
                (bin_dir / program).symlink_to(REPO / "bin" / program)

            def stub(path, command):
                path.write_text("#!/bin/sh\n" + command + "\n")
                path.chmod(0o755)

            stub(venv_bin / "python", "exit 0")
            stub(venv_bin / "pip", 'printf "%s\\n" "$*" >> "$SPEAK_TEST_LOG"')
            stub(bin_dir / "dpkg", "echo 'Status: install ok installed'")
            stub(bin_dir / "sudo", "exit 99")  # never the real one
            for program in ("setsid", "gnome-extensions", "pkill"):
                stub(bin_dir / program, "exit 0")

            env = os.environ | {
                "PATH": f'{bin_dir}:{os.environ["PATH"]}', "SPEAK_TEST_LOG": str(root / "pip.log"),
                "XDG_SESSION_TYPE": "x11", "XDG_CURRENT_DESKTOP": "", "SPEAK_PKG_MANAGER": "apt",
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
                             ["at.jonastuechler.Speak-symbolic.svg", "at.jonastuechler.Speak.desktop.in",
                              "at.jonastuechler.Speak.metainfo.xml",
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
            for name in ("transcribe.py", "press_keys.py", "mute_mics.py", "listen.py", "confirm.py", "spacing.py", "pasted.py", "commands.py", "overlay.py",
                         "requirements.txt", "vocabulary.example.txt", "bin", "sounds", "live.py", "data", "get.sh",
                         "VERSION"):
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
            for program in ("setsid", "pkill", "sudo"):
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


# Answers like dpkg, apt-cache, apt-get, rpm, dnf, pacman and zypper, from two lists in
# $SPEAK_TEST_DIR: `installed` (grows with every install) and `unavailable`.
PACKAGE_STUB = r'''#!/bin/sh
d="$SPEAK_TEST_DIR"; me="${0##*/}"
last=""; for a in "$@"; do last="$a"; done
has() { grep -qx -- "$1" "$d/$2" 2>/dev/null; }
add() { for a in "$@"; do case "$a" in -*|install) ;; *) echo "$a" >> "$d/installed" ;; esac; done; }
case "$me" in
    dpkg) if has "$last" installed; then echo "Status: install ok installed"; fi ;;
    apt-cache) if has "$last" unavailable; then echo "  Candidate: (none)"; else echo "  Candidate: 1.0"; fi ;;
    apt-get) [ "$1" != install ] || add "$@" ;;
    rpm) has "$last" installed ;;
    dnf) case " $* " in
            *" install "*) add "$@" ;;
            *" repoquery "*) has "$last" unavailable || echo "$last-1.0-1.x86_64" ;;
         esac ;;
    pacman) case "$1" in
            -T) has "$last" installed || exit 127 ;;
            -Si) ! has "$last" unavailable ;;
            -S) add "$@" ;;
         esac ;;
    zypper) case " $* " in
            *" install "*) add "$@" ;;
            *" search "*) ! has "$last" unavailable || exit 104 ;;
         esac ;;
esac
'''


class Sandbox:
    """A fake $HOME with a stub venv, stub package managers and a stub sudo that logs."""

    def __init__(self, root):
        self.root = root
        self.home = root / "home"
        self.app = self.home / ".local/share/speak"
        self.stubs = root / "stubs"
        self.stubs.mkdir()
        (self.app / "venv/bin").mkdir(parents=True)
        self.log = root / "commands.log"
        self.stub(self.app / "venv/bin/python", 'echo "venv-python $*" >> "$SPEAK_TEST_DIR/commands.log"')
        self.stub(self.app / "venv/bin/pip", 'echo "pip $*" >> "$SPEAK_TEST_DIR/commands.log"')
        self.stub(self.stubs / "sudo", 'echo "sudo $*" >> "$SPEAK_TEST_DIR/commands.log"; exec "$@"')
        self.stub(self.stubs / "gsettings", GSETTINGS_STUB)
        for program in ("setsid", "pkill", "gnome-extensions"):
            self.stub(self.stubs / program, "exit 0")
        for program in ("dpkg", "apt-cache", "apt-get", "rpm", "dnf", "pacman", "zypper"):
            (self.stubs / program).write_text(PACKAGE_STUB)
            (self.stubs / program).chmod(0o755)
        self.env = os.environ | {
            "HOME": str(self.home), "PATH": f'{self.stubs}:{os.environ["PATH"]}',
            "SPEAK_TEST_DIR": str(root), "XDG_SESSION_TYPE": "wayland", "XDG_CURRENT_DESKTOP": "",
        }
        for key in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME", "SPEAK_PKG_MANAGER"):
            self.env.pop(key, None)

    @staticmethod
    def stub(path, command):
        path.write_text("#!/bin/sh\n" + command + "\n")
        path.chmod(0o755)

    def run(self, *args, script=REPO / "install.sh", **env):
        return subprocess.run(["bash", str(script), *args], env=self.env | env, capture_output=True,
                              text=True, timeout=20)

    def commands(self):
        return self.log.read_text().splitlines() if self.log.exists() else []


# Keeps the custom keybindings in a file, enough for install.sh's register_shortcut.
GSETTINGS_STUB = r'''echo "gsettings $*" >> "$SPEAK_TEST_DIR/commands.log"
f="$SPEAK_TEST_DIR/gsettings.$(printf '%s' "$2$3" | tr '/:' '__')"
case "$1" in
    get) if [ -f "$f" ]; then cat "$f"; elif [ "$3" = custom-keybindings ]; then echo '@as []'; else echo "''"; fi ;;
    set) case "$4" in [\'[@]*) printf '%s\n' "$4" ;; *) printf "'%s'\n" "$4" ;; esac > "$f" ;;
esac'''


class PackageManagerTests(unittest.TestCase):
    EXPECTED = {
        "apt": ["sudo env DEBIAN_FRONTEND=noninteractive apt-get update -qq",
                "sudo env DEBIAN_FRONTEND=noninteractive apt-get install -y curl ffmpeg libnotify-bin "
                "pulseaudio-utils python3-venv python3-gi python3-gi-cairo gir1.2-gtk-3.0 gir1.2-gtk-4.0 "
                "gir1.2-adw-1 gir1.2-ayatanaappindicator3-0.1 libvulkan1 wl-clipboard"],
        "dnf": ["sudo dnf -q makecache",
                "sudo dnf install -y curl ffmpeg-free libnotify pulseaudio-utils python3 python3-gobject gtk3 "
                "gtk4 libadwaita libayatana-appindicator-gtk3 vulkan-loader wl-clipboard"],
        "pacman": ["sudo pacman -S --needed --noconfirm curl ffmpeg libnotify libpulse python python-gobject "
                   "python-cairo gtk3 gtk4 libadwaita libayatana-appindicator vulkan-icd-loader wl-clipboard"],
        "zypper": ["sudo zypper --non-interactive --quiet refresh",
                   "sudo zypper --non-interactive install curl ffmpeg libnotify-tools pulseaudio-utils python3 "
                   "python3-gobject python3-gobject-cairo python3-gobject-Gdk typelib-1_0-Gtk-3_0 "
                   "typelib-1_0-Gtk-4_0 typelib-1_0-Adw-1 typelib-1_0-AyatanaAppIndicator3-0_1 libvulkan1 "
                   "wl-clipboard"],
    }

    def test_each_package_manager_gets_its_own_package_names(self):
        for manager, expected in self.EXPECTED.items():
            with self.subTest(manager), TemporaryDirectory() as directory:
                box = Sandbox(Path(directory))
                # Fedora without RPM Fusion has ffmpeg-free only.
                (box.root / "unavailable").write_text("ffmpeg\n" if manager == "dnf" else "")
                result = box.run(SPEAK_PKG_MANAGER=manager)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual([c for c in box.commands() if c.startswith("sudo")], expected)
                self.assertIn("Installing system packages: " + expected[-1], result.stdout)
                # Everything is there now: a second run asks for nothing.
                box.log.unlink()
                result = box.run(SPEAK_PKG_MANAGER=manager)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertFalse([c for c in box.commands() if c.startswith("sudo")])
                self.assertIn("System packages already present.", result.stdout)

    def test_x11_needs_xdotool_and_xclip_and_installed_packages_are_skipped(self):
        with TemporaryDirectory() as directory:
            box = Sandbox(Path(directory))
            (box.root / "installed").write_text("curl\nffmpeg\nlibnotify-bin\npulseaudio-utils\npython3-venv\n"
                                                "python3-gi\npython3-gi-cairo\ngir1.2-gtk-3.0\ngir1.2-gtk-4.0\n"
                                                "gir1.2-adw-1\ngir1.2-appindicator3-0.1\nlibvulkan1\n")
            result = box.run(SPEAK_PKG_MANAGER="apt", XDG_SESSION_TYPE="x11")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("sudo env DEBIAN_FRONTEND=noninteractive apt-get install -y xdotool xclip",
                          box.commands())

    def test_an_unavailable_package_is_named_with_what_to_do(self):
        with TemporaryDirectory() as directory:
            box = Sandbox(Path(directory))
            (box.root / "unavailable").write_text("ffmpeg\nffmpeg-free\n")
            result = box.run(SPEAK_PKG_MANAGER="dnf")
            self.assertEqual(result.returncode, 1)
            self.assertIn("RPM Fusion", result.stderr)
            self.assertIn("Still missing: ffmpeg", result.stderr)
            install, = [c for c in box.commands() if c.startswith("sudo dnf install")]
            self.assertNotIn("ffmpeg", install)
            # The rest is installed anyway.
            self.assertTrue((box.home / ".local/bin/speak").exists())

    def test_update_only_reports_missing_packages(self):
        with TemporaryDirectory() as directory:
            box = Sandbox(Path(directory))
            (box.app / "transcribe.py").write_text("old")
            result = box.run("--update", SPEAK_PKG_MANAGER="pacman")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse([c for c in box.commands() if c.startswith("sudo")])
            self.assertIn("Missing system packages: curl ffmpeg", result.stderr)


class BubbleTests(unittest.TestCase):
    ID = "speak@jonastuechler.at"

    def box(self, directory, version="50.1"):
        box = Sandbox(Path(directory))
        box.stub(box.stubs / "gnome-shell", f"echo 'GNOME Shell {version}'")
        box.target = box.home / ".local/share/gnome-shell/extensions" / self.ID
        box.setting = box.root / "gsettings.org.gnome.shellenabled-extensions"
        box.setting.write_text("['other@example.org']\n")
        return box

    def run_install(self, box):
        result = box.run(SPEAK_PKG_MANAGER="none", XDG_CURRENT_DESKTOP="ubuntu:GNOME")
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def test_the_first_install_switches_it_on_and_updates_keep_the_choice(self):
        with TemporaryDirectory() as directory:
            box = self.box(directory)
            self.assertIn("next login", self.run_install(box))
            self.assertTrue((box.target / "extension.js").is_file())
            self.assertEqual(box.setting.read_text(), f"['other@example.org', '{self.ID}']\n")
            subprocess.run(["python3", str(box.app / "overlay.py"), "off"], env=box.env, check=True)
            self.assertEqual(box.setting.read_text(), "['other@example.org']\n")
            (box.target / "extension.js").write_text("old")
            self.assertNotIn("next login", self.run_install(box))
            self.assertNotEqual((box.target / "extension.js").read_text(), "old")
            self.assertEqual(box.setting.read_text(), "['other@example.org']\n")

    def test_a_link_to_a_checkout_is_replaced_and_the_checkout_stays(self):
        with TemporaryDirectory() as directory:
            box = self.box(directory)
            box.target.parent.mkdir(parents=True)
            box.target.symlink_to(REPO / "extension" / self.ID)
            self.run_install(box)
            self.assertFalse(box.target.is_symlink())
            self.assertTrue((REPO / "extension" / self.ID / "extension.js").is_file())

    def test_another_gnome_version_gets_none(self):
        with TemporaryDirectory() as directory:
            box = self.box(directory, "48.2")
            self.run_install(box)
            self.assertFalse(box.target.exists())
            self.assertEqual(box.setting.read_text(), "['other@example.org']\n")


class InstallBehaviourTests(unittest.TestCase):
    def test_the_model_downloads_only_with_with_model(self):
        with TemporaryDirectory() as directory:
            box = Sandbox(Path(directory))
            for args in ((), ("--no-model",)):
                result = box.run(*args, SPEAK_PKG_MANAGER="none")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertFalse([c for c in box.commands() if "--download-model" in c])
                self.assertIn("speak --download-model", result.stdout)
            result = box.run("--with-model", SPEAK_PKG_MANAGER="none")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(f"venv-python {box.app}/transcribe.py --download-model", box.commands())

    def test_version_source_and_get_sh_are_installed(self):
        with TemporaryDirectory() as directory:
            box = Sandbox(Path(directory))
            result = box.run(SPEAK_PKG_MANAGER="none")
            self.assertEqual(result.returncode, 0, result.stderr)
            version = (REPO / "VERSION").read_text().strip()
            self.assertEqual((box.app / "VERSION").read_text().strip(), version)
            self.assertEqual((box.app / "source").read_text().strip(), str(REPO))
            self.assertTrue(os.access(box.app / "get.sh", os.X_OK))
            self.assertIn(f"Installed speak {version}", result.stdout)
            speak = subprocess.run([str(box.home / ".local/bin/speak"), "--version"], env=box.env,
                                   capture_output=True, text=True, check=True)
            self.assertEqual(speak.stdout, f"speak {version}\n")

    def test_outside_gnome_it_prints_what_to_bind_and_touches_no_settings(self):
        for desktop, session in (("KDE", "wayland"), ("sway", "wayland"), ("XFCE", "x11")):
            with self.subTest(desktop), TemporaryDirectory() as directory:
                box = Sandbox(Path(directory))
                result = box.run(SPEAK_PKG_MANAGER="none", XDG_CURRENT_DESKTOP=desktop, XDG_SESSION_TYPE=session)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertFalse([c for c in box.commands() if c.startswith("gsettings")])
                bin_dir = box.home / ".local/bin"
                self.assertIn(f"Start or stop dictation:  {bin_dir}/speak\n", result.stdout)
                self.assertIn(f"Discard the recording:    {bin_dir}/speak cancel\n", result.stdout)
                self.assertIn("System Settings -> Keyboard -> Shortcuts", result.stdout)
                self.assertIn(f"bindsym Ctrl+Alt+space exec {bin_dir}/speak\n", result.stdout)
                self.assertIn(f"bind = CTRL SHIFT ALT, space, exec, {bin_dir}/speak cancel\n", result.stdout)
                self.assertIn(f"XDG_CURRENT_DESKTOP={desktop}", result.stderr)
                self.assertEqual("Auto-paste on Wayland works on GNOME only" in result.stderr,
                                 session == "wayland")

    def test_on_gnome_it_registers_both_shortcuts(self):
        with TemporaryDirectory() as directory:
            box = Sandbox(Path(directory))
            result = box.run(SPEAK_PKG_MANAGER="none", XDG_CURRENT_DESKTOP="ubuntu:GNOME")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn("bindsym", result.stdout)
            bin_dir = box.home / ".local/bin"
            self.assertIn(f"bound <Control><Alt>space -> {bin_dir}/speak ", result.stdout)
            self.assertIn(f"bound <Control><Shift><Alt>space -> {bin_dir}/speak cancel ", result.stdout)


def make_tarball(directory, name, version, top="TueJon-speak-abc1234"):
    """A source tarball whose install.sh only records how it was called."""
    tree = directory / f"{name}-tree" / top
    tree.mkdir(parents=True)
    (tree / "VERSION").write_text(version + "\n")
    (tree / "install.sh").write_text(
        '#!/bin/bash\necho "install.sh $* from $(cd "$(dirname "$0")" && pwd)" >> "$SPEAK_TEST_DIR/commands.log"\n'
        'cp "$(dirname "$0")/VERSION" "$HOME/.local/share/speak/VERSION"\n')
    (tree / "get.sh").symlink_to(REPO / "get.sh")
    tarball = directory / f"{name}.tar.gz"
    subprocess.run(["tar", "-czhf", str(tarball), "-C", str(tree.parent), top], check=True)
    return tarball


class GetTests(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.root = Path(self.directory.name)
        self.box = Sandbox(self.root)
        self.share = self.box.home / ".local/share/speak"

    def tearDown(self):
        self.directory.cleanup()

    def release(self, version):
        self.releases = getattr(self, "releases", 0) + 1
        tarball = make_tarball(self.root, f"v{version}-{self.releases}", version)
        answer = self.root / f"release-{version}.json"
        # As GitHub sends it, other fields around.
        answer.write_text('{\n  "url": "https://api.github.com/repos/TueJon/speak/releases/1",\n'
                          f'  "tag_name": "v{version}",\n  "tarball_url": "{tarball.as_uri()}",\n'
                          '  "author": {"login": "x"}\n}\n')
        return answer.as_uri()

    def get(self, *args, **env):
        return self.box.run(*args, script=REPO / "get.sh", **env)

    def test_installs_the_latest_release_and_replaces_it_on_update(self):
        result = self.get("--with-model", SPEAK_RELEASE_URL=self.release("1.2.0"))
        self.assertEqual(result.returncode, 0, result.stderr)
        src = self.share / "src"
        self.assertTrue(src.is_symlink())
        self.assertEqual((src / "VERSION").read_text(), "1.2.0\n")
        self.assertEqual(os.stat(src.resolve()).st_mode & 0o777, 0o700)
        self.assertIn(f"install.sh --with-model from {src}", self.box.commands())
        self.assertIn("Installing speak 1.2.0 (release v1.2.0)", result.stdout)

        result = self.get("--update", SPEAK_RELEASE_URL=self.release("1.3.0"))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("speak 1.2.0 -> 1.3.0 (release v1.3.0)", result.stdout)
        self.assertEqual((src / "VERSION").read_text(), "1.3.0\n")
        self.assertEqual(self.box.commands()[-1], f"install.sh --update from {src}")
        # The old copy and the download are gone.
        self.assertEqual(sorted(p.name for p in self.share.iterdir() if p.name.startswith(".")),
                         [src.resolve().name])

    def test_without_a_release_it_takes_the_main_branch(self):
        main = make_tarball(self.root, "main", "1.0.0", top="speak-main")
        result = self.get(SPEAK_RELEASE_URL=(self.root / "missing.json").as_uri(), SPEAK_MAIN_URL=main.as_uri())
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("using the main branch", result.stdout)
        self.assertEqual((self.share / "src/VERSION").read_text(), "1.0.0\n")

    def test_a_broken_download_keeps_the_installed_copy(self):
        self.assertEqual(self.get(SPEAK_RELEASE_URL=self.release("1.2.0")).returncode, 0)
        bad = self.root / "bad.tar.gz"
        bad.write_bytes(b"not a tarball")
        answer = self.root / "bad.json"
        answer.write_text(f'{{"tag_name": "v2", "tarball_url": "{bad.as_uri()}"}}')
        result = self.get(SPEAK_RELEASE_URL=answer.as_uri())
        self.assertEqual(result.returncode, 1)
        self.assertIn("not a valid tarball", result.stderr)
        self.assertEqual((self.share / "src/VERSION").read_text(), "1.2.0\n")
        self.assertEqual(len([p for p in self.share.iterdir() if p.name.startswith(".")]), 1)

    def test_a_cut_off_script_runs_nothing(self):
        text = (REPO / "get.sh").read_text()
        for cut in (len(text) // 2, text.rindex("speak_get")):
            result = subprocess.run(["bash"], input=text[:cut], env=self.box.env | {
                "SPEAK_RELEASE_URL": self.release("1.2.0")}, capture_output=True, text=True, timeout=10)
            self.assertFalse(self.share.joinpath("src").exists(), result)
            self.assertEqual(self.box.commands(), [])

    def test_speak_update_runs_get_sh_with_update(self):
        self.assertEqual(self.get(SPEAK_RELEASE_URL=self.release("1.2.0")).returncode, 0)
        # What install.sh leaves behind.
        (self.share / "get.sh").symlink_to(REPO / "get.sh")
        (self.share / "source").write_text(f"{self.share}/src\n")
        speak = [str(REPO / "bin/speak")]
        version = subprocess.run(speak + ["version"], env=self.box.env, capture_output=True, text=True)
        self.assertEqual(version.stdout, "speak 1.2.0\n")
        result = subprocess.run(speak + ["update"], env=self.box.env | {
            "SPEAK_RELEASE_URL": self.release("1.3.0")}, capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("speak 1.2.0 -> 1.3.0", result.stdout)
        self.assertEqual(self.box.commands()[-1], f"install.sh --update from {self.share}/src")

    def test_speak_update_pulls_a_git_checkout(self):
        git = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "init.defaultBranch=main"]
        upstream, checkout = self.root / "upstream", self.root / "checkout"
        upstream.mkdir()
        (upstream / "VERSION").write_text("1.0.0\n")
        (upstream / "install.sh").write_text('echo "install.sh $*" >> "$SPEAK_TEST_DIR/commands.log"\n')
        for command in (["init", "-q"], ["add", "."], ["commit", "-qm", "one"]):
            subprocess.run(git + command, cwd=upstream, check=True)
        subprocess.run(git + ["clone", "-q", str(upstream), str(checkout)], check=True)
        (upstream / "VERSION").write_text("1.1.0\n")
        subprocess.run(git + ["commit", "-qam", "two"], cwd=upstream, check=True)
        self.share.mkdir(parents=True, exist_ok=True)
        (self.share / "VERSION").write_text("1.0.0\n")
        (self.share / "source").write_text(f"{checkout}\n")
        result = subprocess.run([str(REPO / "bin/speak"), "update"], env=self.box.env, capture_output=True,
                                text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("speak 1.0.0 -> 1.1.0", result.stdout)
        self.assertEqual(self.box.commands(), ["install.sh --update"])
