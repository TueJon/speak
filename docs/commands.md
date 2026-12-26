# Voice commands

[← Speak](../README.md)

Start a dictation with a phrase you chose, and Speak runs your script instead of pasting. What you say after the phrase
goes to the script. With a command for the phrase "new session", saying *"New session, look at yesterday's photos"*
opens a terminal with your coding agent, which starts with "look at yesterday's photos".

Set them up in **Settings → Voice commands** or with `speak command`; both show the same list, and changes count from the
next dictation.

```bash
speak command add "New session" --say "new session" --say "neue Session" --terminal --run 'claude "$SPEAK_TEXT"'
speak command add "Note" --say "note" --run 'printf "%s\n" "$SPEAK_TEXT" >> ~/notes.txt'
speak command test "New session, look at the photos"   # what would happen; runs nothing
speak command run "Note" "a text"                      # run it now
speak command list                                     # --json for programs
speak command off "Note"                               # on, remove
```

`add` with a name that exists replaces that command.

<p align="center"><img src="screenshots/voice-commands.png" width="560" alt="Settings with three voice commands, each with its phrases, an edit and a remove button and a switch"></p>

## The script

- It is shell code for bash. The text is in `$SPEAK_TEXT`, without the phrase; the command's name is in `$SPEAK_COMMAND`.
  Keep the quotes, `"$SPEAK_TEXT"`: then nothing you say can become code.
- **Terminal** (`--terminal`): a new tab if a terminal has the focus (Ptyxis, GNOME Terminal, GNOME Console), otherwise a new
  window of your default terminal. Your aliases work, and the shell stays open when the script is done.
- **Background**: without a window. If it fails, a notification shows its last line. Output is not kept.

## When a phrase counts

- Only at the very start of a dictation. Capitals, punctuation and "ähm" do not matter; every word has to match. If
  several phrases fit, the longest wins.
- Choose a phrase you would not start a normal text with. Two words are safer than one.
- If the engine writes your phrase differently, look in the history and add that spelling as a second phrase.
- The history keeps the text of a command, too. If the command cannot start, the text is on the clipboard.
- *Try again* on a kept recording only transcribes; it never runs a command.

## For coding agents

Use `speak command`, not the file. Run `speak command list --json` first, `speak command test "…"` afterwards, and ask before
you replace a command you did not create. The list is `~/.config/speak/commands.json`:

```json
{"commands": [{"name": "Note", "say": ["note"], "run": "echo \"$SPEAK_TEXT\"", "terminal": false, "enabled": true}]}
```
