#!/bin/sh
# Build the macOS app from source. No checkout paths, personal data, or ADB binary in the image.
set -eu
cd "$(dirname "$0")/.."
export PATH="$HOME/.blood/bin:$PATH"
export MACOSX_DEPLOYMENT_TARGET=15.0
test "$(uname -sm)" = "Darwin arm64" || { echo "Build Dash on an Apple silicon Mac." >&2; exit 1; }
mkdir -p dist
work=$(mktemp -d /tmp/dash-build.XXXXXXXX)
trap 'rm -rf "$work"' EXIT
app="$work/image/Dash.app"
res="$app/Contents/Resources"
bin="$app/Contents/MacOS"
mkdir -p "$bin" "$res" "$work/Dash.iconset"
cp macos/Info.plist "$app/Contents/"
for f in blood-thing.json web/index.html web/style.css web/ui.js web/icons.js web/embedded.css renderer/wave.wasm \
         apps/standby/view.js apps/spotify/spotify.js scripts/mac.sh LICENSE licenses/*.txt; do
    mkdir -p "$res/$(dirname "$f")"
    cp "$f" "$res/$f"
done
cp installer/bundle/catalog.tsv "$res/"
sh macos/make-probe.sh > "$res/verify-display.sh"
sh -n "$res/verify-display.sh"
! grep -E '(^|[[:space:]])(mount|rm|mv|reboot|python3)[[:space:]]' "$res/verify-display.sh" || exit 1
BLOOD_CPU=generic blood build --release -o "$bin/dash-host"
swiftc -swift-version 5 -target arm64-apple-macosx15.0 -O apps/spotify/Library.swift apps/spotify/SpotifyAPI.swift apps/spotify/SpotifyLogin.swift macos/Mark.swift macos/Runtime.swift macos/Pairing.swift macos/Standalone.swift macos/Sharing.swift macos/Dash.swift -o "$bin/Dash"
swiftc -target arm64-apple-macosx15.0 -O apps/agents/provider.swift -o "$bin/dash-agents"
swiftc -parse-as-library -D LIBRARY_TOOL -target arm64-apple-macosx15.0 -O apps/spotify/Library.swift -o "$bin/dash-library"
swiftc -swift-version 5 -parse-as-library -target arm64-apple-macosx15.0 -O apps/video/ChromePiP.swift apps/video/YouTubeControl.swift apps/video/YouTube.swift -o "$bin/dash-pip"
swiftc -swift-version 5 -parse-as-library -D HANDOFF_TOOL -target arm64-apple-macosx15.0 -O apps/video/VideoHandoff.swift -o "$bin/dash-handoff"
swiftc macos/Mark.swift macos/Icon.swift -o "$work/icon"
"$work/icon" "$work/Dash.iconset"
iconutil -c icns "$work/Dash.iconset" -o "$res/Dash.icns"
clang -fobjc-arc -Wall -Wextra -Werror -O2 -framework Foundation -framework ImageIO -framework CoreGraphics bridge/native/session.m -o "$bin/dash-session"
clang -O2 -fobjc-arc -framework AppKit scripts/view.m -o "$bin/dash-viewer"
clang -O2 -fobjc-arc -framework AppKit -framework CoreGraphics -framework CoreAudio scripts/mac.m -o "$bin/dash-mac"
sh macos/media.sh "$app" "$work/image"
sh bridge/bluetooth/build.sh "$bin" "$res/licenses"
sh bridge/usb/build.sh "$bin"
sh bridge/share/build.sh "$bin"
sh system/recovery/build-arm.sh
sh macos/device-package.sh "$res"
cp system/recovery/.local/dash-verify "$bin/"
identity=${DASH_SIGN_IDENTITY:--}
for file in "$bin"/*; do
    strip -x "$file"
    codesign --force -s "$identity" "$file"
    if otool -L "$file" | tail -n +2 | grep -Eq '(/Users/|/opt/homebrew/|/usr/local/|[Pp]ython)'; then
        echo "Unexpected library dependency in $(basename "$file")" >&2
        exit 1
    fi
done
codesign --force -s "$identity" "$app"
codesign --verify --deep --strict "$app"
ln -s /Applications "$work/image/Applications"
hdiutil create -quiet -format UDZO -fs HFS+ -volname Dash -srcfolder "$work/image" "$work/Dash.dmg"
hdiutil verify -quiet "$work/Dash.dmg"
mv "$work/Dash.dmg" dist/Dash-arm64.dmg
(cd dist && shasum -a 256 Dash-arm64.dmg > Dash-arm64.dmg.sha256)
echo "Built dist/Dash-arm64.dmg"
