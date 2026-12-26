#!/usr/bin/env bash
# Try the experiment on this desktop:  extension/try.sh on | off
# GNOME on Wayland loads a new extension only at login, so log out and in after "on".
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
ID=speak@jonastuechler.at
LINK="${XDG_DATA_HOME:-$HOME/.local/share}/gnome-shell/extensions/$ID"
SOURCE="$HOME/.local/share/speak/source"
BEFORE="$HOME/.local/share/speak/source-before-overlay"
enabled() {
    python3 - "$ID" "$1" <<'PY'
import ast, subprocess, sys
name, on = sys.argv[1], sys.argv[2] == "on"
key = ["org.gnome.shell", "enabled-extensions"]
now = subprocess.run(["gsettings", "get", *key], check=True, capture_output=True, text=True).stdout.strip()
found = [e for e in ast.literal_eval(now.removeprefix("@as ")) if e != name]
subprocess.run(["gsettings", "set", *key, str(found + [name] * on)], check=True)
PY
}
case "${1:-}" in
    on)
        [[ "$(cat "$SOURCE" 2>/dev/null)" == "$ROOT" ]] || cp "$SOURCE" "$BEFORE"
        bash "$ROOT/install.sh" --update
        mkdir -p "$(dirname "$LINK")"
        ln -sfn "$ROOT/extension/$ID" "$LINK"
        enabled on
        echo "Log out and in, then dictate. Back: $0 off" ;;
    off)
        enabled off
        if [[ -L "$LINK" ]]; then rm "$LINK"; fi
        before="$(cat "$BEFORE" 2>/dev/null)" || before=
        if [[ -n "$before" && -f "$before/install.sh" ]]; then
            bash "$before/install.sh" --update
            rm "$BEFORE"
        fi
        echo "The top-bar icon and notifications are back." ;;
    *) sed -n '2,3p' "$0"; exit 2 ;;
esac
