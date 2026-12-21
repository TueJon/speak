#!/usr/bin/env bash
# Install or update speak from GitHub:
#   curl -fsSL https://raw.githubusercontent.com/TueJon/speak/main/get.sh | bash
#   curl -fsSL https://raw.githubusercontent.com/TueJon/speak/main/get.sh | bash -s -- --with-model
# Fetches the latest release (the main branch while there is none) to ~/.local/share/speak/src and
# runs its install.sh with these arguments. `speak update` runs this same script with --update.
#
# For tests and forks: SPEAK_RELEASE_URL (the GitHub "latest release" API answer) and SPEAK_MAIN_URL
# (the fallback tarball) replace the GitHub URLs.
set -euo pipefail

# Everything runs from here, called on the last line, so a cut-off download runs nothing.
speak_get() {
    local repo=TueJon/speak
    local release_url="${SPEAK_RELEASE_URL:-https://api.github.com/repos/$repo/releases/latest}"
    local main_url="${SPEAK_MAIN_URL:-https://codeload.github.com/$repo/tar.gz/refs/heads/main}"
    local share="$HOME/.local/share/speak"
    local -a fetch=(curl -fsSL --retry 3 --connect-timeout 15)
    if [[ -z "${SPEAK_RELEASE_URL:-}${SPEAK_MAIN_URL:-}" ]]; then
        fetch+=(--proto '=https' --proto-redir '=https')
    fi

    say()  { printf '\033[1;36m==>\033[0m %s\n' "$*"; }
    fail() { printf '\033[1;31m[x]\033[0m %s\n' "$*" >&2; exit 1; }
    # A top-level string field of GitHub's JSON answer, pretty-printed or not.
    json_field() {
        { printf '%s' "$2" | grep -o "\"$1\": *\"[^\"]*\"" || true; } | head -n 1 | sed 's/.*"\([^"]*\)"$/\1/'
    }

    local tool
    for tool in curl tar; do
        command -v "$tool" >/dev/null || fail "$tool is needed; install it with your package manager first."
    done

    # The release's tarball, else the main branch's.
    local json url tag label
    if json="$("${fetch[@]}" -H 'Accept: application/vnd.github+json' "$release_url" 2>/dev/null)"; then
        url="$(json_field tarball_url "$json")"
        tag="$(json_field tag_name "$json")"
    else
        url='' tag=''
    fi
    if [[ -n "$url" ]]; then
        label="release ${tag:-?}"
    else
        say "No release found (or GitHub's API did not answer); using the main branch."
        url="$main_url"
        label="main branch"
    fi
    if [[ -z "${SPEAK_RELEASE_URL:-}${SPEAK_MAIN_URL:-}" && ! "$url" =~ ^https://(api\.|codeload\.)?github\.com/ ]]; then
        fail "Unexpected download URL: $url"
    fi

    local old_umask work new old_target
    old_umask="$(umask)"
    umask 077
    mkdir -p "$share"
    work="$(mktemp -d "$share/.get-XXXXXX")"
    # shellcheck disable=SC2064  # expand now: $work is local
    trap "rm -rf '$work'" EXIT
    say "Downloading speak ($label)"
    "${fetch[@]}" -o "$work/speak.tar.gz" "$url" || fail "Download failed: $url"
    mkdir "$work/tree"
    tar -xzf "$work/speak.tar.gz" -C "$work/tree" --strip-components=1 --no-same-owner ||
        fail "The download is not a valid tarball: $url"
    [[ -f "$work/tree/install.sh" && -f "$work/tree/VERSION" ]] ||
        fail "The download has no install.sh or VERSION: $url"

    # src is a symlink to the unpacked copy, swapped in one rename; then the old copy goes.
    new="$(mktemp -d "$share/.src-XXXXXX")"
    rmdir "$new"
    mv "$work/tree" "$new"
    old_target=
    if [[ -L "$share/src" ]]; then
        old_target="$(readlink "$share/src")"
    elif [[ -e "$share/src" ]]; then
        old_target="$(mktemp -u ".src-old-XXXXXX")"
        mv "$share/src" "$share/$old_target"
    fi
    ln -s "${new##*/}" "$work/src"
    mv -fT "$work/src" "$share/src"
    if [[ "$old_target" == .src-* && "$old_target" != */* ]]; then
        rm -rf "${share:?}/$old_target"
    fi
    umask "$old_umask"

    local before after
    before="$(cat "$share/VERSION" 2>/dev/null || true)"
    after="$(cat "$share/src/VERSION")"
    if [[ -n "$before" ]]; then
        say "speak $before -> $after ($label)"
    else
        say "Installing speak $after ($label)"
    fi
    bash "$share/src/install.sh" "$@" </dev/null
}

speak_get "$@"
