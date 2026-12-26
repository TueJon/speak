# Troubleshooting

[← Speak](../README.md)

- **Nothing pastes:** see `~/.local/share/speak/last-run.log`. The text is on the clipboard either way.
- **"Not transcribed, but your recording is saved":** every engine failed. Open Speak → *Try again*, or run `speak retry`.
- **Local model fails:** see `~/.local/share/speak/local.log`;
  from a source checkout, `./install.sh --cpu` avoids the GPU.
- **"Recording, but Speak hears nothing" or "Nothing heard":** the microphone is muted (in the system or with its own
  button), or the wrong one is selected in Settings.
- **No top-bar icon:** enable the AppIndicator extension:
  `gnome-extensions enable ubuntu-appindicators@ubuntu.com`.

From the repository root, run the tests with `python3 -m unittest discover -s tests`.
