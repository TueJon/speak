"""What AGENTS.md asks for and a program can check: places that are forgotten when Speak changes."""
from pathlib import Path
import re
import unittest


REPO = Path(__file__).resolve().parents[1]


def read(name):
    return (REPO / name).read_text(encoding="utf-8")


class DocsTests(unittest.TestCase):
    def test_every_place_names_the_same_version(self):
        version = read("VERSION").strip()
        released = re.findall(r"^## (\d+\.\d+\.\d+)", read("CHANGELOG.md"), re.M)
        self.assertEqual(released[0], version, "CHANGELOG.md")
        releases = re.findall(r'<release version="([^"]+)"', read("data/at.jonastuechler.Speak.metainfo.xml"))
        self.assertEqual(releases[0], version, "metainfo.xml")

    def test_every_program_file_is_installed_and_explained(self):
        for path in REPO.glob("*.py"):
            with self.subTest(path.name):
                self.assertIn(f'"$REPO_DIR/{path.name}"', read("install.sh"))
                self.assertIn(path.name, read("docs/architecture.md"))

    def test_the_readme_links_every_guide(self):
        for path in (REPO / "docs").glob("*.md"):
            with self.subTest(path.name):
                self.assertIn(f"(docs/{path.name})", read("README.md"))

    def test_every_command_is_in_the_usage_table(self):
        actions = re.findall(r"^#   speak (\w+) ", read("bin/speak"), re.M)
        self.assertIn("command", actions)
        for action in actions:
            with self.subTest(action):
                self.assertIn(f"`speak {action}`", read("docs/usage.md"))

    def test_links_between_the_documents_work(self):
        for path in [*REPO.glob("*.md"), *(REPO / "docs").rglob("*.md")]:
            for link in re.findall(r"\]\(([^)#\s]+)", path.read_text(encoding="utf-8")):
                if "://" not in link and not link.startswith("mailto:"):
                    with self.subTest(f"{path.name}: {link}"):
                        self.assertTrue((path.parent / link).exists())

    def test_agents_md_names_only_files_that_exist(self):
        names = re.findall(r"`((?:[\w.*-]+/)*[\w*-]+\.(?:md|py|sh|xml))`", read("AGENTS.md"))
        self.assertGreater(len(names), 10)
        for name in names:
            with self.subTest(name):
                self.assertTrue(list(REPO.glob(name)) or list((REPO / "docs").glob(name)))


if __name__ == "__main__":
    unittest.main()
