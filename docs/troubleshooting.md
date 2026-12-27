# Troubleshooting

[← Speak](../README.md)

- **Nothing pastes:** see `~/.local/share/speak/last-run.log`. The text is on the clipboard either way.
- **"On the clipboard, not pasted yet":** no text field had the focus. Click into one and press Ctrl+V, or dictate on: the
  next text is [added to this one](usage.md#dictate-again-while-the-last-clip-is-transcribed).
- **"Not transcribed, but your recording is saved":** every engine failed. Open Speak → *Try again*, or run `speak retry`.
- **Local model fails:** see `~/.local/share/speak/local.log`;
  from a source checkout, `./install.sh --cpu` avoids the GPU.
- **"Recording, but Speak hears nothing" or "Nothing heard":** the microphone is muted (in the system or with its own
  button), or the wrong one is selected in Settings.
- **A voice command does nothing:** `speak command test "what you said"` shows whether the phrase matches; the history shows
  what the engine wrote. If the script did not start, see `last-run.log`; if no terminal opened, `$XDG_RUNTIME_DIR/speak/commands.log`.
- **No bubble at the text cursor:** it needs GNOME 50 and one login after the install; see Settings → Output. If it is at the bottom
  of the screen, the app does not tell GNOME where its text cursor is.
- **No top-bar icon:** the bubble replaces it. With the bubble off, enable the AppIndicator extension:
  `gnome-extensions enable ubuntu-appindicators@ubuntu.com`.

From the repository root, run the tests with `python3 -m unittest discover -s tests`.
