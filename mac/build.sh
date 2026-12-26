#!/usr/bin/env bash
# Build Speak.app. `mac/build.sh --install` also puts it into ~/Applications and opens it.
set -euo pipefail
cd "$(dirname "$0")"
app=build/Speak.app
rm -rf "$app"
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources"
swiftc -O -module-name Speak -swift-version 5 -target "$(uname -m)-apple-macos14.4" Sources/*.swift -o "$app/Contents/MacOS/Speak"
cp ../transcribe.py "$app/Contents/Resources/"
cat > "$app/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleExecutable</key><string>Speak</string>
<key>CFBundleIdentifier</key><string>at.jonastuechler.Speak</string>
<key>CFBundleName</key><string>Speak</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleShortVersionString</key><string>$(cat ../VERSION)</string>
<key>LSMinimumSystemVersion</key><string>14.4</string>
<key>LSUIElement</key><true/>
<key>NSMicrophoneUsageDescription</key><string>Speak records your dictation and passes your voice on to calls.</string>
</dict></plist>
PLIST
# Ad hoc by default: macOS then asks for the permissions again after each rebuild. A certificate of your own
# keeps them, but it must be valid: macOS reports an app signed with a revoked one as malware.
identity="${SPEAK_SIGN_IDENTITY:--}"
codesign --force --sign "$identity" "$app"
echo "Built mac/$app"
if [[ "${1:-}" == --install ]]; then
    osascript -e 'if application id "at.jonastuechler.Speak" is running then tell application id "at.jonastuechler.Speak" to quit' 2>/dev/null || true
    # Opening the new copy while the old one is still quitting fails.
    for _ in {1..50}; do pgrep -qf 'Speak.app/Contents/MacOS/Speak' || break; sleep 0.1; done
    mkdir -p ~/Applications
    rm -rf ~/Applications/Speak.app
    ditto "$app" ~/Applications/Speak.app
    open ~/Applications/Speak.app
    echo "Installed ~/Applications/Speak.app"
fi
