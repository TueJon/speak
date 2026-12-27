# Desktop support

[← Speak](../README.md)

| Desktop | Dictate | Paste at the cursor | Shortcuts set up by the installer | Top-bar icon |
|---|---|---|---|---|
| GNOME (Wayland, X11) | yes | yes | yes | yes, with the AppIndicator extension (preinstalled on Ubuntu) |
| KDE Plasma, Sway, Hyprland and others | yes | X11: yes; Wayland: the text goes to the clipboard | no, the installer prints what to bind | where the desktop shows tray icons |

The [bubble at the text cursor](usage.md#the-bubble-at-the-text-cursor) needs GNOME 50. Everywhere else, and while it is off, Speak
uses the top-bar icon and notifications.

[Voice commands](commands.md) work on every desktop. A new tab in the focused terminal needs Ptyxis, GNOME Terminal or GNOME
Console (not tested); otherwise a new window opens.

On other desktops, bind `~/.local/bin/speak` (start/stop) and `~/.local/bin/speak cancel`
(discard) yourself. KDE: System Settings → Keyboard → Shortcuts → Add New → Application →
Speak, then give its actions a key. Sway: `bindsym Ctrl+Alt+space exec ~/.local/bin/speak`.
Hyprland: `bind = CTRL ALT, space, exec, ~/.local/bin/speak`.
