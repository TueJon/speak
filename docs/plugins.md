# Plugins

[← Speak](../README.md)

Every executable in `~/.config/speak/hooks.d/` runs as `<plugin> start dictate` right
before the microphone opens and `<plugin> stop dictate` right after it closes, for
example to pause music. Plugins run in name order after the
built-in mute, get 3 seconds each, and a failing one is only logged to
`$XDG_RUNTIME_DIR/speak/hooks.log`.

```bash
mkdir -p ~/.config/speak/hooks.d
printf '#!/bin/sh\n[ "$1" != start ] || playerctl pause\n' > ~/.config/speak/hooks.d/pause-music
chmod +x ~/.config/speak/hooks.d/pause-music
```
