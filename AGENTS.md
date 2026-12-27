# Working on Speak

For people and coding agents. Speak is public: no private data, real dictations, keys or machine names in code, docs,
screenshots, commits or pull requests.

## Start
- [docs/architecture.md](docs/architecture.md): how it works and why. Read it before you touch `bin/speak`.
- [CONTRIBUTING.md](CONTRIBUTING.md): the rules for a change. [ROADMAP.md](ROADMAP.md): what is planned.
- Work on a branch, one topic per pull request. If others work in this checkout, use your own `git worktree`.
- Tests: `python3 -m unittest discover -s tests`. Test windows, terminals and shortcuts in a private headless GNOME session, not
  on the desktop somebody is using, and do not record from the microphone while somebody may be dictating.

## A change is done when every place that describes it is right

Go through this list for every feature you add, change or remove, in the same pull request. A place that does not
apply needs nothing; a place you skip will be wrong for users.

| What changed | Update |
|---|---|
| Anything a user notices | `CHANGELOG.md` under `## Unreleased`, and its guide in `docs/` (`usage.md` or its own page) |
| A feature worth choosing Speak for | `README.md` (At a glance), `data/*.metainfo.xml` (description), GitHub description and topics |
| A new guide in `docs/` | the Guides line in `README.md` |
| A command or option of `speak` | the comment at the top of `bin/speak`, the table in `docs/usage.md`, its `--help` |
| A setting | Settings in `bin/speak-app`, the top-bar menu in `bin/speak-indicator` if it belongs there, its guide |
| How the app looks | the pictures in `docs/screenshots/`, from invented dictations only |
| A new program file | `install.sh`, the lists in `tests/test_install.py`, the overview in `docs/architecture.md` |
| A file Speak writes, or a new system package | Uninstall in `docs/install.md`; packages in `install.sh` |
| What is sent, stored or paid | `docs/engines.md`, prices in `transcribe.py` |
| The bubble at the text cursor | `extension/README.md`, `tests/overlay_check.py`; a new GNOME version in its `metadata.json` once it was tried there |
| Desktops or terminals that work | `docs/desktop-support.md` |
| A new way to fail | `docs/troubleshooting.md`, logs in `.github/ISSUE_TEMPLATE/bug_report.md` |
| A decision that is not obvious from the code | Design notes in `docs/architecture.md` |
| Something from the roadmap | remove it from `ROADMAP.md` |

Then search for the old behaviour: `git grep -i "<feature>"`. Texts elsewhere that describe Speak, such as a website, are not in this
repository: name them in the pull request.

**This list is part of the change.** If you find a place that is missing here, or a place here no longer exists, correct
the list in the same pull request. `tests/test_docs.py` checks what a program can check (versions, file lists, links). Extend it
when something was forgotten that it could have caught.

## Release
1. `VERSION`, the heading in `CHANGELOG.md` (`## X.Y.Z (date)`) and `<releases>` in `data/*.metainfo.xml` get the same version.
2. Merge when CI is green, then `gh release create vX.Y.Z --title "Speak X.Y.Z"` with the changelog entry as the notes.
   `get.sh` and `speak update` install the latest release, not `main`.
3. Update an installation with `speak update` and check `speak version`.

Only the maintainer decides about merging, releasing and force-pushing.
