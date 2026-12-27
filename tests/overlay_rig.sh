#!/bin/bash
# Runs a command inside a private headless GNOME Shell with the extension, its own home, bus and runtime folder.
# Nothing in it reaches the real desktop, its sound or its settings, nor a graphics card (a headless Shell can
# stall the NVIDIA driver of the real one).   tests/overlay_rig.sh COMMAND [ARGS...]
# RIG_SIZE, RIG_SLOW (4: everything four times slower, for a smooth film), RIG_SCHEME (default or prefer-dark) and OUT (folder for pictures) can be set.
set -eu
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
RIG="$(mktemp -d "${TMPDIR:-/tmp}/speak-rig-XXXXXX")"
trap 'rm -rf --one-file-system "$RIG" || true' EXIT
mkdir -p "$RIG"/{home/.local/bin,run,config,data/gnome-shell/extensions,state/speak/recordings,cache}
chmod 700 "$RIG/run"
printf '#!/bin/sh\necho "speak $*" >> "%s/calls"\n' "$RIG" > "$RIG/home/.local/bin/speak"
chmod 755 "$RIG/home/.local/bin/speak"
ln -s "$ROOT/extension/speak@jonastuechler.at" "$ROOT/tests/rig@speak" "$RIG/data/gnome-shell/extensions/"
env -i PATH="$PATH" LANG=en_US.UTF-8 HOME="$RIG/home" RIG="$RIG" ROOT="$ROOT" OUT="${OUT:-$PWD}" \
  XDG_RUNTIME_DIR="$RIG/run" XDG_CONFIG_HOME="$RIG/config" XDG_DATA_HOME="$RIG/data" XDG_STATE_HOME="$RIG/state" \
  XDG_CACHE_HOME="$RIG/cache" XDG_CURRENT_DESKTOP=ubuntu:GNOME XDG_SESSION_TYPE=wayland GSETTINGS_BACKEND=keyfile \
  LIBGL_ALWAYS_SOFTWARE=1 GDK_DEBUG=no-portals GTK_A11Y=none NO_AT_BRIDGE=1 PULSE_SERVER=none \
  RIG_SIZE="${RIG_SIZE:-1280x800}" RIG_SLOW="${RIG_SLOW:-1}" RIG_SCHEME="${RIG_SCHEME:-prefer-dark}" \
  bwrap --dev-bind / / --dev /dev --unshare-pid --proc /proc --die-with-parent dbus-run-session -- bash -c '
    exec 3>&2 2>/dev/null
    export DBUS_SYSTEM_BUS_ADDRESS="$DBUS_SESSION_BUS_ADDRESS"
    gsettings set org.gnome.shell enabled-extensions "[\"speak@jonastuechler.at\", \"rig@speak\"]"
    gsettings set org.gnome.shell welcome-dialog-last-shown-version 99
    gsettings set org.gnome.desktop.interface color-scheme "$RIG_SCHEME"
    gsettings set org.gnome.desktop.notifications show-banners false
    gsettings set org.gnome.desktop.background picture-options none
    gsettings set org.gnome.desktop.background primary-color "#3d4654"
    gnome-shell --headless --no-x11 --wayland-display=speak-rig --virtual-monitor "$RIG_SIZE" >"$RIG/shell.log" 2>&1 &
    shell=$!
    for _ in $(seq 80); do gdbus call --session -d at.speak.Rig -o /at/speak/Rig -m at.speak.Rig.Ready >/dev/null 2>&1 && break; sleep 0.2; done
    export WAYLAND_DISPLAY=speak-rig GDK_BACKEND=wayland
    "$@" 2>&3; code=$?
    grep -E "speak@|rig@|JS ERROR|Speak:" -A6 "$RIG/shell.log" | head -60 >&3
    kill $shell; wait $shell 2>/dev/null
    exit $code' rig "$@"
