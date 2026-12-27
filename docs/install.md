# Install, update and uninstall

[← Speak](../README.md)

```bash
curl -fsSL https://raw.githubusercontent.com/TueJon/speak/main/get.sh | bash
```

Works on Ubuntu, Debian, Fedora, Arch and openSUSE (apt, dnf, pacman, zypper). It asks
for sudo once, only to install missing system packages, then installs Speak for your
user in `~/.local`. Ubuntu has no curl by default: `sudo apt install curl` first. On
Arch, run `sudo pacman -Syu` first. Fedora without RPM Fusion gets `ffmpeg-free`.

```bash
speak update      # the latest release; prints the old and the new version
speak version
```

The 2.4 GB local model downloads when you choose it in the app, with a progress bar. To
fetch it during the install: `curl -fsSL https://raw.githubusercontent.com/TueJon/speak/main/get.sh | bash -s -- --with-model`. `--cpu`
keeps the local model off the GPU, `--gpu` undoes that.

From a git checkout: `./install.sh` (same options), and `git pull --ff-only` plus
`./install.sh --update` (or `speak update`) to update. Needs Python 3.10+. Until December
2026 this app was called whisper-dictate; the installer moves such an install over.

The first start opens a short setup: pick an engine and paste its API key (or choose
the private local model), check the microphone, done.

## Uninstall


```bash
pkill -f speak-indicator
rm -f ~/.local/bin/speak{,-indicator,-app}
gnome-extensions disable speak@jonastuechler.at; rm -rf ~/.local/share/gnome-shell/extensions/speak@jonastuechler.at
rm -f ~/.config/autostart/speak-indicator.desktop
rm -f ~/.local/share/applications/at.jonastuechler.Speak.desktop
rm -rf ~/.local/share/speak ~/.config/speak ~/.local/state/speak
rm -f ~/.local/share/icons/hicolor/{scalable/apps/at.jonastuechler.Speak.svg,symbolic/apps/at.jonastuechler.Speak.statistics-symbolic.svg} ~/.local/share/metainfo/at.jonastuechler.Speak.metainfo.xml
# then remove the Speak entries in Settings → Keyboard → Keyboard Shortcuts
```
