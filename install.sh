#!/usr/bin/env bash
# Reproducible installer for whisper-dictate.
# Idempotent: safe to re-run (e.g. after `git pull`).
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WD_HOME="$HOME/.local/share/whisper-dictate"
BIN_DIR="$HOME/.local/bin"
SHORTCUT="${SHORTCUT:-}"            # Optional override of the dictation shortcut
TALK_SHORTCUT="${TALK_SHORTCUT:-}"  # Optional override of the Workbench talk shortcut
APT_PKGS=(curl ffmpeg libnotify-bin pulseaudio-utils python3-venv gir1.2-gtk-4.0 gir1.2-adw-1
    gir1.2-ayatanaappindicator3-0.1 libvulkan1)
case "${XDG_SESSION_TYPE:-}" in
    x11) APT_PKGS+=(xdotool xclip) ;;
    wayland) APT_PKGS+=(ydotool wl-clipboard) ;;
    *) APT_PKGS+=(xdotool xclip ydotool wl-clipboard) ;;
esac

skip_model=false
cpu_only=false
[[ ! -f "$WD_HOME/local-cpu" ]] || cpu_only=true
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
    install_script "$REPO_DIR/transcribe.py" "$WD_HOME/transcribe.py"
    install_script "$REPO_DIR/bin/whisper-dictate" "$BIN_DIR/whisper-dictate"
    install_script "$REPO_DIR/bin/whisper-dictate-indicator" "$BIN_DIR/whisper-dictate-indicator"
    install_script "$REPO_DIR/bin/whisper-dictate-app" "$BIN_DIR/whisper-dictate-app"
    local apps="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
    mkdir -p "$apps"
    cat > "$apps/at.jonastuechler.WhisperDictate.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Whisper Dictate
Comment=Dictate into any app and talk to the Workbench
Exec=$BIN_DIR/whisper-dictate-app
Icon=audio-input-microphone
Categories=Utility;
Keywords=dictation;speech;voice;Diktat;Sprache;
EOF
    local words="${XDG_CONFIG_HOME:-$HOME/.config}/whisper-dictate/vocabulary.txt"
    if [[ ! -e "$words" ]]; then
        mkdir -p -m 700 "$(dirname "$words")"
        install -m 0600 "$REPO_DIR/vocabulary.example.txt" "$words"
    fi
}

# So an update takes effect now.
restart_indicator() {
    pkill -u "$(id -u)" -f "^python3 $BIN_DIR/whisper-dictate-indicator" || true
    sleep 0.3   # let it release its single-instance lock
    setsid -f "$BIN_DIR/whisper-dictate-indicator" >/dev/null 2>&1 || true
}

install_engine() {
    "$WD_HOME/venv/bin/pip" install -q -r "$REPO_DIR/requirements.txt"
}

if "$update_only"; then
    if [[ ! -x "$WD_HOME/venv/bin/python" || ! -x "$BIN_DIR/whisper-dictate" ]]; then
        warn "No existing install found. Run ./install.sh --no-model first."
        exit 1
    fi
    install_engine
    install_scripts
    restart_indicator
    say "Updated; the local model downloads on its first use. Run whisper-dictate --configure gemini to enable cloud dictation."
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

# /dev/uinput access is required for ydotool to synthesize the paste.
if [[ "${XDG_SESSION_TYPE:-}" != x11 ]] && ! [ -w /dev/uinput ]; then
    warn "/dev/uinput is not writable by you. Add yourself to the 'input'"
    warn "group or add a udev rule, then re-login:"
    warn "  echo 'KERNEL==\"uinput\", GROUP=\"input\", MODE=\"0660\"' | sudo tee /etc/udev/rules.d/99-uinput.rules"
    warn "  sudo usermod -aG input \"$USER\"   # then log out and back in"
fi

# 2) Python venv + local engine -----------------------------------------
say "Creating venv at $WD_HOME/venv"
mkdir -p "$WD_HOME" "$BIN_DIR"
[ -d "$WD_HOME/venv" ] || python3 -m venv "$WD_HOME/venv"
"$WD_HOME/venv/bin/pip" install -q -U pip wheel
say "Installing the local engine (transcribe.cpp, Vulkan or CPU)"
install_engine
if "$cpu_only"; then touch "$WD_HOME/local-cpu"; else rm -f "$WD_HOME/local-cpu"; fi

# 3) Install the scripts -------------------------------------------------
say "Installing scripts"
install_scripts

# 4) Pre-download the model (skip with --no-model) ----------------------
if ! "$skip_model"; then
    say "Downloading the local model (Cohere Transcribe 2, 2.4 GB; once)"
    "$WD_HOME/venv/bin/python" "$WD_HOME/transcribe.py" --download-model
fi

# 5) GNOME keyboard shortcut (idempotent) -------------------------------
if command -v gsettings >/dev/null && [[ "${XDG_CURRENT_DESKTOP:-}" == *GNOME* ]]; then
    say "Registering GNOME shortcut"
    register_shortcut() {
        python3 - "$@" <<'PY'
import ast, subprocess, sys
name, cmd, accel, default = sys.argv[1:]
B = "org.gnome.settings-daemon.plugins.media-keys"
base = "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings"

def get(path, key):
    return subprocess.check_output(
        ["gsettings", "get", f"{B}.custom-keybinding:{path}", key]).decode().strip()

def setk(path, key, val):
    subprocess.check_call(["gsettings", "set", f"{B}.custom-keybinding:{path}", key, val])

cur = subprocess.check_output(["gsettings", "get", B, "custom-keybindings"]).decode().strip()
lst = [] if cur in ("@as []", "[]") else ast.literal_eval(cur)

# Reuse an existing slot if we already installed one (idempotent).
slot = None
for p in lst:
    try:
        if ast.literal_eval(get(p, "command")) == cmd:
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
    register_shortcut "Whisper Dictate" "$BIN_DIR/whisper-dictate" "$SHORTCUT" "<Control><Alt>space"
    if [[ -x "${WD_WB_VOICE:-$HOME/workbench/bin/wb-voice}" ]]; then
        register_shortcut "Talk to the Workbench" "$BIN_DIR/whisper-dictate talk" "$TALK_SHORTCUT" "<Control><Alt>w"
    fi
else
    warn "Not a GNOME session — bind $BIN_DIR/whisper-dictate to a key yourself."
fi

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

# Autostart on login.
AUTO="$HOME/.config/autostart/whisper-dictate-indicator.desktop"
mkdir -p "$(dirname "$AUTO")"
cat > "$AUTO" <<EOF
[Desktop Entry]
Type=Application
Name=Whisper Dictate Indicator
Comment=Top-bar recording/transcribing status for whisper-dictate
Exec=$BIN_DIR/whisper-dictate-indicator
X-GNOME-Autostart-enabled=true
NoDisplay=true
EOF

restart_indicator

say "Done. Make sure $BIN_DIR is on your PATH, then press the shortcut to dictate."
