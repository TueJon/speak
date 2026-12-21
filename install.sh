#!/usr/bin/env bash
# Reproducible installer for speak.
# Idempotent: safe to re-run (e.g. after `git pull`).
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SPEAK_HOME="$HOME/.local/share/speak"
BIN_DIR="$HOME/.local/bin"
SHORTCUT="${SHORTCUT:-}"            # Optional override of the dictation shortcut
CANCEL_SHORTCUT="${CANCEL_SHORTCUT:-}"  # Optional override of the discard shortcut
APT_PKGS=(curl ffmpeg libnotify-bin pulseaudio-utils python3-venv python3-gi gir1.2-gtk-4.0 gir1.2-adw-1
    gir1.2-ayatanaappindicator3-0.1 libvulkan1)
case "${XDG_SESSION_TYPE:-}" in
    x11) APT_PKGS+=(xdotool xclip) ;;
    wayland) APT_PKGS+=(wl-clipboard) ;;
    *) APT_PKGS+=(xdotool xclip wl-clipboard) ;;
esac

skip_model=false
cpu_only=false
[[ ! -f "$SPEAK_HOME/local-cpu" ]] || cpu_only=true
update_only=false
for arg in "$@"; do
    case "$arg" in
        --no-model) skip_model=true ;;
        --cpu) cpu_only=true ;;
        --gpu) cpu_only=false ;;
        --update) update_only=true ;;
        *) printf 'Usage: %s [--no-model] [--cpu|--gpu] [--update]\n' "$0" >&2; exit 2 ;;
    esac
done

say()  { printf '\033[1;36m==>\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m[!]\033[0m %s\n' "$*" >&2; }

install_script() {
    local staging
    staging="$(mktemp "${2}.XXXXXX")"
    if install -m 0755 "$1" "$staging" && mv -fT "$staging" "$2"; then
        return
    fi
    rm -f "$staging"
    return 1
}

install_scripts() {
    install_script "$REPO_DIR/transcribe.py" "$SPEAK_HOME/transcribe.py"
    install_script "$REPO_DIR/press_keys.py" "$SPEAK_HOME/press_keys.py"
    install_script "$REPO_DIR/mute_mics.py" "$SPEAK_HOME/mute_mics.py"
    install_script "$REPO_DIR/live.py" "$SPEAK_HOME/live.py"
    install_script "$REPO_DIR/bin/speak" "$BIN_DIR/speak"
    install_script "$REPO_DIR/bin/speak-indicator" "$BIN_DIR/speak-indicator"
    install_script "$REPO_DIR/bin/speak-app" "$BIN_DIR/speak-app"
    mkdir -p "$SPEAK_HOME/sounds"
    install -m 0644 "$REPO_DIR"/sounds/*.oga "$SPEAK_HOME/sounds/"
    local share="${XDG_DATA_HOME:-$HOME/.local/share}"
    mkdir -p "$share/applications" "$share/icons/hicolor/scalable/apps" "$share/metainfo"
    sed "s|@BIN_DIR@|$BIN_DIR|g" "$REPO_DIR/data/at.jonastuechler.Speak.desktop.in" \
        > "$share/applications/at.jonastuechler.Speak.desktop"
    install -m 0644 "$REPO_DIR/data/at.jonastuechler.Speak.svg" "$share/icons/hicolor/scalable/apps/"
    mkdir -p "$share/icons/hicolor/symbolic/apps"
    install -m 0644 "$REPO_DIR/data/at.jonastuechler.Speak.statistics-symbolic.svg" "$share/icons/hicolor/symbolic/apps/"
    install -m 0644 "$REPO_DIR/data/at.jonastuechler.Speak.metainfo.xml" "$share/metainfo/"
    gtk-update-icon-cache -q -t "$share/icons/hicolor" 2>/dev/null || true
    local words="${XDG_CONFIG_HOME:-$HOME/.config}/speak/vocabulary.txt"
    if [[ ! -e "$words" ]]; then
        mkdir -p -m 700 "$(dirname "$words")"
        install -m 0600 "$REPO_DIR/vocabulary.example.txt" "$words"
    fi
}

# The indicator starts on login.
write_autostart() {
    AUTO="$HOME/.config/autostart/speak-indicator.desktop"
    mkdir -p "$(dirname "$AUTO")"
    cat > "$AUTO" <<EOF
[Desktop Entry]
Type=Application
Name=Speak Indicator
Comment=Top-bar recording/transcribing status for speak
Exec=$BIN_DIR/speak-indicator
X-GNOME-Autostart-enabled=true
NoDisplay=true
EOF
}

# So an update takes effect now.
restart_indicator() {
    pkill -u "$(id -u)" -f "^python3 $BIN_DIR/speak-indicator" || true
    sleep 0.3   # let it release its single-instance lock
    setsid -f "$BIN_DIR/speak-indicator" >/dev/null 2>&1 || true
}

# This app was called whisper-dictate until December 2026. Move such an install
# over, so config, history, the downloaded model and plugins are kept.
OLD=whisper-dictate
migrate_old_name() {
    local old_home="$HOME/.local/share/$OLD"
    local cfg="${XDG_CONFIG_HOME:-$HOME/.config}" state="${XDG_STATE_HOME:-$HOME/.local/state}"
    local pair from to link target
    for pair in "$old_home:$SPEAK_HOME" "$cfg/$OLD:$cfg/speak" "$state/$OLD:$state/speak"; do
        from="${pair%%:*}"
        to="${pair#*:}"
        if [[ -d "$from" && ! -e "$to" ]]; then
            mkdir -p "$(dirname "$to")"
            mv "$from" "$to"
            say "Moved $from to $to"
        fi
    done
    # Scripts in a venv carry its absolute path.
    if [[ -d "$SPEAK_HOME/venv/bin" ]]; then
        { grep -rlIZ -- "$old_home/" "$SPEAK_HOME/venv/bin" || true; } |
            xargs -0 -r sed -i "s|$old_home/|$SPEAK_HOME/|g"
    fi
    for link in "$cfg/speak/hooks.d"/*; do
        target="$(readlink "$link" || true)"
        if [[ "$target" == "$old_home/"* ]]; then ln -sfn "$SPEAK_HOME/${target#"$old_home/"}" "$link"; fi
    done
    if [[ -e "$BIN_DIR/$OLD-indicator" ]]; then
        pkill -u "$(id -u)" -f "^python3 $BIN_DIR/$OLD-indicator" || true
    fi
    rm -f "$BIN_DIR/$OLD" "$BIN_DIR/$OLD-indicator" "$BIN_DIR/$OLD-app" \
        "$HOME/.config/autostart/$OLD-indicator.desktop" \
        "${XDG_DATA_HOME:-$HOME/.local/share}/applications/at.jonastuechler.WhisperDictate.desktop"
}

register_shortcuts() {
    if command -v gsettings >/dev/null && [[ "${XDG_CURRENT_DESKTOP:-}" == *GNOME* ]]; then
        say "Registering GNOME shortcuts"
        register_shortcut() {
            python3 - "$@" <<'PY'
import ast, subprocess, sys
name, cmd, accel, default, legacy = sys.argv[1:]
B = "org.gnome.settings-daemon.plugins.media-keys"
base = "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings"

def get(path, key):
    return subprocess.check_output(
        ["gsettings", "get", f"{B}.custom-keybinding:{path}", key]).decode().strip()

def setk(path, key, val):
    subprocess.check_call(["gsettings", "set", f"{B}.custom-keybinding:{path}", key, val])

cur = subprocess.check_output(["gsettings", "get", B, "custom-keybindings"]).decode().strip()
lst = [] if cur in ("@as []", "[]") else ast.literal_eval(cur)

# Reuse a slot we installed before, also under the old name (idempotent).
slot = None
for p in lst:
    try:
        if ast.literal_eval(get(p, "command")) in (cmd, legacy):
            slot = p
            if not accel:
                accel = ast.literal_eval(get(p, "binding"))
            break
    except Exception:
        pass
if slot is None:
    i = 0
    while f"{base}/custom{i}/" in lst:
        i += 1
    slot = f"{base}/custom{i}/"
    lst.append(slot)
    subprocess.check_call(["gsettings", "set", B, "custom-keybindings", str(lst)])

accel = accel or default
setk(slot, "name", name)
setk(slot, "command", cmd)
setk(slot, "binding", accel)
print(f"  bound {accel} -> {cmd}  ({slot})")
PY
        }
        # Not Ctrl+Alt+D: GNOME already uses that for "show desktop".
        register_shortcut "Speak" "$BIN_DIR/speak" "$SHORTCUT" "<Control><Alt>space" "$BIN_DIR/$OLD"
        register_shortcut "Speak: discard" "$BIN_DIR/speak cancel" "$CANCEL_SHORTCUT" "<Control><Shift><Alt>space" \
            "$BIN_DIR/$OLD cancel"
        remove_talk_shortcut
    else
        warn "Not a GNOME session — bind $BIN_DIR/speak to a key yourself."
    fi
}

# Workbench talk left speak in December 2026 (it belongs to the Workbench); drop its shortcut.
remove_talk_shortcut() {
    python3 - "$BIN_DIR" "$OLD" <<'PY'
import ast, subprocess, sys
bin_dir, old = sys.argv[1:]
B = "org.gnome.settings-daemon.plugins.media-keys"
cur = subprocess.check_output(["gsettings", "get", B, "custom-keybindings"]).decode().strip()
lst = [] if cur in ("@as []", "[]") else ast.literal_eval(cur)
gone = [p for p in lst if ast.literal_eval(subprocess.check_output(
    ["gsettings", "get", f"{B}.custom-keybinding:{p}", "command"]).decode().strip())
    in (f"{bin_dir}/speak talk", f"{bin_dir}/{old} talk")]
if gone:
    subprocess.check_call(["gsettings", "set", B, "custom-keybindings", str([p for p in lst if p not in gone])])
    for p in gone:
        subprocess.call(["gsettings", "reset-recursively", f"{B}.custom-keybinding:{p}"])
    print("  removed the Workbench talk shortcut")
PY
}

install_engine() {
    "$SPEAK_HOME/venv/bin/pip" install -q -r "$REPO_DIR/requirements.txt"
}

migrate_old_name
if "$update_only"; then
    if [[ ! -x "$SPEAK_HOME/venv/bin/python" || ! -f "$SPEAK_HOME/transcribe.py" ]]; then
        warn "No existing install found. Run ./install.sh --no-model first."
        exit 1
    fi
    install_engine
    install_scripts
    register_shortcuts
    write_autostart
    restart_indicator
    say "Updated; the local model downloads on its first use. Run speak --configure gemini to enable cloud dictation."
    exit
fi

# 1) System packages -----------------------------------------------------
missing=()
for p in "${APT_PKGS[@]}"; do dpkg -s "$p" >/dev/null 2>&1 || missing+=("$p"); done
if [ "${#missing[@]}" -gt 0 ]; then
    if command -v apt-get >/dev/null; then
        say "Installing system packages (sudo): ${missing[*]}"
        sudo apt-get update
        sudo apt-get install -y "${missing[@]}"
    else
        warn "Not an apt system. Install equivalents of: ${missing[*]}"
    fi
else
    say "System packages already present."
fi

# 2) Python venv + local engine -----------------------------------------
say "Creating venv at $SPEAK_HOME/venv"
mkdir -p "$SPEAK_HOME" "$BIN_DIR"
[ -d "$SPEAK_HOME/venv" ] || python3 -m venv "$SPEAK_HOME/venv"
"$SPEAK_HOME/venv/bin/pip" install -q -U pip wheel
say "Installing the local engine (transcribe.cpp, Vulkan or CPU)"
install_engine
if "$cpu_only"; then touch "$SPEAK_HOME/local-cpu"; else rm -f "$SPEAK_HOME/local-cpu"; fi

# 3) Install the scripts -------------------------------------------------
say "Installing scripts"
install_scripts

# 4) Pre-download the model (skip with --no-model) ----------------------
if ! "$skip_model"; then
    say "Downloading the local model (Cohere Transcribe 2, 2.4 GB; once)"
    "$SPEAK_HOME/venv/bin/python" "$SPEAK_HOME/transcribe.py" --download-model
fi

# 5) GNOME keyboard shortcut (idempotent) -------------------------------
register_shortcuts

# 6) Top-bar status indicator -------------------------------------------
# The indicator needs an AppIndicator/SNI GNOME extension to be visible.
if command -v gnome-extensions >/dev/null; then
    for ext in ubuntu-appindicators@ubuntu.com appindicatorsupport@rgcjonas.gmail.com; do
        if gnome-extensions list 2>/dev/null | grep -qx "$ext"; then
            gnome-extensions enable "$ext" 2>/dev/null \
                && say "Enabled GNOME extension: $ext" && break
        fi
    done
    gnome-extensions list --enabled 2>/dev/null | grep -qiE 'appindicator' \
        || warn "No AppIndicator extension active — the top-bar icon won't show. Install 'gnome-shell-extension-appindicator' and enable it."
fi

write_autostart
restart_indicator

say "Done. Make sure $BIN_DIR is on your PATH, then press the shortcut to dictate."
