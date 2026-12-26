# Contributing

Thanks for helping. Bug reports, tested fixes and support for more desktops are welcome.

- **Run the tests** before you open a pull request: `python3 -m unittest discover -s tests`. The live-mode tests need
  `numpy` and `websockets` (`pip install numpy websockets`); they are skipped without them.
- **Keep the hot path safe.** `bin/speak` runs on every shortcut press. Read the [design notes](docs/architecture.md) first:
  backgrounded children must close the lock fd (`9>&-`), and nothing may block the paste.
- **Never log dictated text or audio**, and never send it anywhere except the engine the user chose.
- **Update every place that describes your change.** [AGENTS.md](AGENTS.md) lists them; `tests/test_docs.py` checks some.
- **Other desktops**: paste and shortcuts are the parts that differ. Pull requests that add KDE Plasma, Sway or
  Hyprland support are welcome when you tested them on that desktop; say how in the pull request.
- One topic per pull request, with a short description of what changed and how you tested it.
