#!/usr/bin/env bash
# Reproducible installer for speak.
# Idempotent: safe to re-run (e.g. after `git pull`).
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SPEAK_HOME="$HOME/.local/share/speak"
BIN_DIR="$HOME/.local/bin"
SHORTCUT="${SHORTCUT:-}"            # Optional override of the dictation shortcut
CANCEL_SHORTCUT="${CANCEL_SHORTCUT:-}"  # Optional override of the discard shortcut

with_model=false
cpu_only=false
[[ ! -f "$SPEAK_HOME/local-cpu" ]] || cpu_only=true
update_only=false
for arg in "$@"; do
    case "$arg" in
        --with-model) with_model=true ;;
        --no-model) ;;   # the default now; kept so old command lines still work
        --cpu) cpu_only=true ;;
        --gpu) cpu_only=false ;;
        --update) update_only=true ;;
        *) printf 'Usage: %s [--with-model] [--cpu|--gpu] [--update]\n' "$0" >&2; exit 2 ;;
    esac
done

say()  { printf '\033[1;36m==>\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m[!]\033[0m %s\n' "$*" >&2; }

is_gnome() { [[ "${XDG_CURRENT_DESKTOP:-}" == *GNOME* ]]; }

# System packages ---------------------------------------------------------
# apt, dnf, pacman or zypper; SPEAK_PKG_MANAGER overrides the guess (or `none` skips the step).
detect_pkg_manager() {
    if [[ -n "${SPEAK_PKG_MANAGER:-}" ]]; then
        printf '%s' "$SPEAK_PKG_MANAGER"
        return
    fi
    local pm
    for pm in apt-get dnf pacman zypper; do
        if command -v "$pm" >/dev/null; then
            printf '%s' "${pm%-get}"
            return
        fi
    done
    printf none
}

# One entry per need, "what it is for:package|alternative", in this package manager's names.
set_deps() {
    case "$1" in
        apt) DEPS=("curl:curl" "ffmpeg:ffmpeg" "notify-send:libnotify-bin"
            "pactl, paplay and parec:pulseaudio-utils" "Python venv:python3-venv" "PyGObject:python3-gi"
            "PyGObject cairo:python3-gi-cairo" "GTK 3 typelib:gir1.2-gtk-3.0" "GTK 4 typelib:gir1.2-gtk-4.0"
            "libadwaita typelib:gir1.2-adw-1"
            "AppIndicator typelib:gir1.2-ayatanaappindicator3-0.1|gir1.2-appindicator3-0.1"
            "Vulkan loader:libvulkan1") ;;
        dnf) DEPS=("curl:curl" "ffmpeg:ffmpeg|ffmpeg-free" "notify-send:libnotify"
            "pactl, paplay and parec:pulseaudio-utils" "Python:python3" "PyGObject with cairo:python3-gobject"
            "GTK 3:gtk3" "GTK 4:gtk4" "libadwaita:libadwaita"
            "AppIndicator typelib:libayatana-appindicator-gtk3|libappindicator-gtk3"
            "Vulkan loader:vulkan-loader") ;;
        pacman) DEPS=("curl:curl" "ffmpeg:ffmpeg" "notify-send:libnotify" "pactl, paplay and parec:libpulse"
            "Python:python" "PyGObject:python-gobject" "PyGObject cairo:python-cairo" "GTK 3:gtk3" "GTK 4:gtk4"
            "libadwaita:libadwaita" "AppIndicator typelib:libayatana-appindicator|libappindicator-gtk3"
            "Vulkan loader:vulkan-icd-loader") ;;
        zypper) DEPS=("curl:curl" "ffmpeg:ffmpeg" "notify-send:libnotify-tools"
            "pactl, paplay and parec:pulseaudio-utils" "Python:python3" "PyGObject:python3-gobject"
            "PyGObject cairo:python3-gobject-cairo" "PyGObject GTK overrides:python3-gobject-Gdk"
            "GTK 3 typelib:typelib-1_0-Gtk-3_0" "GTK 4 typelib:typelib-1_0-Gtk-4_0"
            "libadwaita typelib:typelib-1_0-Adw-1"
            "AppIndicator typelib:typelib-1_0-AyatanaAppIndicator3-0_1|typelib-1_0-AppIndicator3-0_1"
            "Vulkan loader:libvulkan1") ;;
        *) DEPS=() ;;
    esac
    # The same names everywhere. Without a known session, both sets.
    case "${XDG_SESSION_TYPE:-}" in
        x11) DEPS+=("X11 paste:xdotool" "X11 clipboard:xclip") ;;
        wayland) DEPS+=("Wayland clipboard:wl-clipboard") ;;
        *) DEPS+=("X11 paste:xdotool" "X11 clipboard:xclip" "Wayland clipboard:wl-clipboard") ;;
    esac
}

pkg_installed() {
    case "$1" in
        apt) [[ $'\n'"$(dpkg -s "$2" 2>/dev/null)" == *$'\nStatus: install ok installed'* ]] ;;
        dnf|zypper) rpm -q --whatprovides "$2" >/dev/null 2>&1 ;;
        pacman) pacman -T "$2" >/dev/null 2>&1 ;;
        *) return 1 ;;
    esac
}

pkg_available() {
    case "$1" in
        apt) [[ "$(LC_ALL=C apt-cache policy "$2" 2>/dev/null)" =~ Candidate:\ [^\(] ]] ;;
        dnf) [[ -n "$(dnf -q repoquery --whatprovides "$2" 2>/dev/null)" ]] ;;
        pacman) pacman -Si "$2" >/dev/null 2>&1 ;;
        zypper) zypper -q --non-interactive search --provides --match-exact "$2" >/dev/null 2>&1 ;;
        *) return 1 ;;
    esac
}

# Fresh package lists, so the availability check is right. pacman stays as it is: -Sy without -u
# would make a partial upgrade.
pkg_refresh() {
    case "$1" in
        apt) "${SUDO[@]}" env DEBIAN_FRONTEND=noninteractive apt-get update -qq ;;
        dnf) "${SUDO[@]}" dnf -q makecache ;;
        zypper) "${SUDO[@]}" zypper --non-interactive --quiet refresh ;;
    esac
}

pkg_install_cmd() {
    case "$1" in
        apt) PKG_CMD=(env DEBIAN_FRONTEND=noninteractive apt-get install -y) ;;
        dnf) PKG_CMD=(dnf install -y) ;;
        pacman) PKG_CMD=(pacman -S --needed --noconfirm) ;;
        zypper) PKG_CMD=(zypper --non-interactive install) ;;
        *) PKG_CMD=() ;;
    esac
}

# What to do when none of an entry's packages can be installed.
unavailable_hint() {
    local pm="$1" need="$2" names="$3"
    case "$pm:$need" in
        dnf:ffmpeg) warn "ffmpeg is not in your enabled repositories. On Fedora: sudo dnf install ffmpeg-free," \
            "or enable RPM Fusion (https://rpmfusion.org/Configuration) and run sudo dnf install ffmpeg." \
            "On RHEL, Alma or Rocky enable EPEL and RPM Fusion first. Then run this installer again." ;;
        pacman:*) warn "$need: ${names//|/ or } is not in the pacman sync database. Run sudo pacman -Syu," \
            "then this installer again." ;;
        *) warn "$need: ${names//|/ or } is not available from $pm. Install it (or your distro's equivalent)" \
            "yourself, then run this installer again." ;;
    esac
}

# Fills MISSING with the entries that no installed package covers.
find_missing() {
    local entry name installed
    local -a names
    MISSING=()
    for entry in "${DEPS[@]}"; do
        installed=false
        IFS='|' read -r -a names <<<"${entry#*:}"
        for name in "${names[@]}"; do
            if pkg_installed "$1" "$name"; then installed=true; break; fi
        done
        "$installed" || MISSING+=("$entry")
    done
}

DEPS_OK=true
install_system_packages() {
    local pm entry name picked
    local -a names want=() SUDO=(sudo) PKG_CMD=()
    pm="$(detect_pkg_manager)"
    case "$pm" in
        apt|dnf|pacman|zypper) ;;
        none)
            warn "No apt, dnf, pacman or zypper found; make sure these are installed: curl, ffmpeg, notify-send," \
                "pactl/paplay/parec, Python 3 with venv, PyGObject with cairo, the GTK 3, GTK 4, libadwaita and" \
                "AppIndicator typelibs, the Vulkan loader, and wl-clipboard (Wayland) or xdotool and xclip (X11)."
            return ;;
        *) warn "Unknown SPEAK_PKG_MANAGER=$pm (use apt, dnf, pacman, zypper or none)"; exit 2 ;;
    esac
    set_deps "$pm"
    find_missing "$pm"
    if [[ ${#MISSING[@]} -eq 0 ]]; then
        say "System packages already present."
        return
    fi
    if "$update_only"; then
        local list=()
        for entry in "${MISSING[@]}"; do list+=("${entry#*:}"); done
        warn "Missing system packages: ${list[*]//|/ or }. Run $REPO_DIR/install.sh (without --update) to install them."
        return
    fi
    [[ "$(id -u)" -ne 0 ]] || SUDO=()
    if [[ ${#SUDO[@]} -gt 0 ]] && ! command -v sudo >/dev/null; then
        warn "sudo is not installed; install the missing packages as root, then run this installer again."
        DEPS_OK=false
        return
    fi
    if [[ "$pm" != pacman ]]; then
        say "Refreshing the package lists to install what is missing${SUDO:+ (sudo)}"
        pkg_refresh "$pm" || warn "Could not refresh the package lists; trying with the ones there are."
    fi
    for entry in "${MISSING[@]}"; do
        IFS='|' read -r -a names <<<"${entry#*:}"
        picked=
        for name in "${names[@]}"; do
            if pkg_available "$pm" "$name"; then picked="$name"; break; fi
        done
        if [[ -n "$picked" ]]; then
            want+=("$picked")
        else
            unavailable_hint "$pm" "${entry%%:*}" "${entry#*:}"
        fi
    done
    if [[ ${#want[@]} -gt 0 ]]; then
        pkg_install_cmd "$pm"
        say "Installing system packages: ${SUDO[*]}${SUDO:+ }${PKG_CMD[*]} ${want[*]}"
        "${SUDO[@]}" "${PKG_CMD[@]}" "${want[@]}" || warn "The package install failed (see above)."
    fi
    find_missing "$pm"
    if [[ ${#MISSING[@]} -gt 0 ]]; then
        DEPS_OK=false
        for entry in "${MISSING[@]}"; do warn "Still missing: ${entry%%:*} (${entry#*:})"; done
    fi
}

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
    mkdir -p "$SPEAK_HOME" "$BIN_DIR"
    install_script "$REPO_DIR/transcribe.py" "$SPEAK_HOME/transcribe.py"
    install_script "$REPO_DIR/press_keys.py" "$SPEAK_HOME/press_keys.py"
    install_script "$REPO_DIR/mute_mics.py" "$SPEAK_HOME/mute_mics.py"
    install_script "$REPO_DIR/live.py" "$SPEAK_HOME/live.py"
    install_script "$REPO_DIR/listen.py" "$SPEAK_HOME/listen.py"
    install_script "$REPO_DIR/confirm.py" "$SPEAK_HOME/confirm.py"
    install_script "$REPO_DIR/spacing.py" "$SPEAK_HOME/spacing.py"
    install_script "$REPO_DIR/pasted.py" "$SPEAK_HOME/pasted.py"
    install_script "$REPO_DIR/commands.py" "$SPEAK_HOME/commands.py"
    install_script "$REPO_DIR/overlay.py" "$SPEAK_HOME/overlay.py"
    # `speak update` runs get.sh and needs to know where this copy came from.
    install_script "$REPO_DIR/get.sh" "$SPEAK_HOME/get.sh"
    install -m 0644 "$REPO_DIR/VERSION" "$SPEAK_HOME/VERSION"
    printf '%s\n' "$REPO_DIR" > "$SPEAK_HOME/source"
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
    install -m 0644 "$REPO_DIR/data/at.jonastuechler.Speak.statistics-symbolic.svg" \
        "$REPO_DIR/data/at.jonastuechler.Speak-symbolic.svg" "$share/icons/hicolor/symbolic/apps/"
    install -m 0644 "$REPO_DIR/data/at.jonastuechler.Speak.metainfo.xml" "$share/metainfo/"
    gtk-update-icon-cache -q -t "$share/icons/hicolor" 2>/dev/null || true
    local words="${XDG_CONFIG_HOME:-$HOME/.config}/speak/vocabulary.txt"
    if [[ ! -e "$words" ]]; then
        mkdir -p -m 700 "$(dirname "$words")"
        install -m 0600 "$REPO_DIR/vocabulary.example.txt" "$words"
    fi
}

# The bubble at the text cursor, a GNOME Shell extension. The first install switches it on, later ones leave the choice alone.
install_bubble() {
    local id=speak@jonastuechler.at version
    local target="${XDG_DATA_HOME:-$HOME/.local/share}/gnome-shell/extensions/$id"
    is_gnome && command -v gsettings >/dev/null || return 0
    version="$(gnome-shell --version 2>/dev/null)" || return 0
    [[ "$version" =~ ([0-9]+) ]] && grep -q "\"${BASH_REMATCH[1]}\"" "$REPO_DIR/extension/$id/metadata.json" || return 0
    local first=true
    if [[ -e "$target" ]]; then first=false; fi
    mkdir -p "${target%/*}"
    rm -rf "$target.new"
    cp -r "$REPO_DIR/extension/$id" "$target.new"
    rm -rf "$target"   # a link to a checkout goes, not what it points to
    mv "$target.new" "$target"
    if "$first"; then
        python3 "$SPEAK_HOME/overlay.py" first
        say "Speak shows a bubble at the text cursor from your next login on (Settings -> Output switches it off)."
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
    if command -v gsettings >/dev/null && is_gnome; then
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
lst = [] if cur in ("@as []", "[]", "") else ast.literal_eval(cur)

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
        shortcut_help
    fi
}

# Outside GNOME the desktop's own settings bind the keys.
shortcut_help() {
    if is_gnome; then
        warn "gsettings not found, so no shortcuts were registered. Bind these two commands to keys yourself:"
    else
        warn "Not GNOME (XDG_CURRENT_DESKTOP=${XDG_CURRENT_DESKTOP:-unset}), so no shortcuts were registered." \
            "Bind these two commands to keys yourself:"
    fi
    cat <<EOF
    Start or stop dictation:  $BIN_DIR/speak
    Discard the recording:    $BIN_DIR/speak cancel
  KDE Plasma: System Settings -> Keyboard -> Shortcuts -> Add New -> Application -> Speak, then give its
    actions "Start or stop dictation" and "Discard the recording" a key each.
  Sway (~/.config/sway/config):
    bindsym Ctrl+Alt+space exec $BIN_DIR/speak
    bindsym Ctrl+Shift+Alt+space exec $BIN_DIR/speak cancel
  Hyprland (~/.config/hypr/hyprland.conf):
    bind = CTRL ALT, space, exec, $BIN_DIR/speak
    bind = CTRL SHIFT ALT, space, exec, $BIN_DIR/speak cancel
EOF
    if [[ "${XDG_SESSION_TYPE:-}" == wayland ]] && ! is_gnome; then
        warn "Auto-paste on Wayland works on GNOME only for now: here the text stays on the clipboard," \
            "paste it with Ctrl+V or Shift+Insert."
    fi
}

# Workbench talk left speak in December 2026 (it belongs to the Workbench); drop its shortcut.
remove_talk_shortcut() {
    python3 - "$BIN_DIR" "$OLD" <<'PY'
import ast, subprocess, sys
bin_dir, old = sys.argv[1:]
B = "org.gnome.settings-daemon.plugins.media-keys"
cur = subprocess.check_output(["gsettings", "get", B, "custom-keybindings"]).decode().strip()
lst = [] if cur in ("@as []", "[]", "") else ast.literal_eval(cur)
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

model_note() {
    if [[ ! -d "$SPEAK_HOME/models" ]] || [[ -z "$(ls -A "$SPEAK_HOME/models" 2>/dev/null)" ]]; then
        say "The local model (2.4 GB) downloads when it is first needed; to fetch it now: speak --download-model"
    fi
}

finish() {
    local version
    version="$(cat "$SPEAK_HOME/VERSION")"
    if ! "$DEPS_OK"; then
        warn "speak $version is installed, but the system packages above are missing; it will not work until" \
            "they are installed. Then run this installer again."
        exit 1
    fi
    if [[ "$1" == Installed ]] && ! grep -q '"onboarded"' "${XDG_CONFIG_HOME:-$HOME/.config}/speak/config.json" 2>/dev/null; then
        say "Installed speak $version. Open Speak from your apps (or run speak app) to set it up."
    else
        say "$1 speak $version."
    fi
}

migrate_old_name
if "$update_only"; then
    if [[ ! -x "$SPEAK_HOME/venv/bin/python" || ! -f "$SPEAK_HOME/transcribe.py" ]]; then
        warn "No existing install found. Run $REPO_DIR/install.sh first."
        exit 1
    fi
    install_system_packages   # only reports what is missing
    install_engine
    install_scripts
    install_bubble
    register_shortcuts
    write_autostart
    restart_indicator
    model_note
    finish Updated
    exit
fi

# 1) System packages (the only step that uses sudo) ---------------------
install_system_packages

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
install_bubble

# 4) The local model only with --with-model; otherwise on first use -----
if "$with_model"; then
    say "Downloading the local model (Cohere Transcribe 2, 2.4 GB; once)"
    "$SPEAK_HOME/venv/bin/python" "$SPEAK_HOME/transcribe.py" --download-model
else
    model_note
fi

# 5) Keyboard shortcuts on GNOME, instructions elsewhere (idempotent) ---
register_shortcuts

# 6) Top-bar status indicator -------------------------------------------
# On GNOME it needs an AppIndicator/SNI extension to be visible.
if is_gnome && command -v gnome-extensions >/dev/null; then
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

case ":$PATH:" in
    *":$BIN_DIR:"*) ;;
    *) warn "$BIN_DIR is not on your PATH; the shortcuts work anyway, but add it to use speak in a terminal." ;;
esac
finish Installed
