#!/bin/sh
# Package the same media-control revision as its Homebrew release, targeting
# macOS 15. Keep all source downloads pinned and out of the repository.
set -eu
root=$PWD
app=$1
image=$2
cache=$root/.local/media
identity=${DASH_SIGN_IDENTITY:--}
mkdir -p "$cache"
cd "$cache"
fetch() {
  if [ ! -f "$1" ]; then
    curl -fLsS --retry 2 --proto '=https' --proto-redir '=https' "$2" -o "$1.part"
    mv "$1.part" "$1"
  fi
  echo "$3  $1" | shasum -a 256 -c -
}
fetch control.tgz https://codeload.github.com/ungive/media-control/tar.gz/b80ad0489268cdd9cc47b00410e133e5efcec49b 0059cb98c79149995a590025d4f038f0fd79887bcd160faf88dac5da3c5dc2af
fetch adapter.tgz https://codeload.github.com/ungive/mediaremote-adapter/tar.gz/ca788dc4375c50433e64c7891a8002eda2018a3d bccf5d8b06592c55385f804e9a55b36d45feffdc801f7e4733f40a9e571d3e26
fetch libvpx-1.17.0.tar.gz https://codeload.github.com/webmproject/libvpx/tar.gz/refs/tags/v1.17.0 1020f184046187baa2985dbde38e0691f49c44088bca7a1842b0236c6081dc0a
fetch ffmpeg-8.1.4.tar.xz https://ffmpeg.org/releases/ffmpeg-8.1.4.tar.xz 8155bdaf6640bfcec206d543a152832d1737a225eb64edf7d9e4f912f0f04bac
tmp=$(mktemp -d /tmp/dash-media.XXXXXXXX)
trap 'rm -rf "$tmp"' EXIT
tar xf adapter.tgz -C "$tmp"
tar xf control.tgz -C "$tmp"
res=$app/Contents/Resources
media=$res/media
mkdir -p "$media/bin" "$media/lib/media-control"
# Preserve the upstream Perl command and its relative adapter lookup.
sed "s/'\.\.', 'Frameworks'/'..', '..', '..', 'Frameworks'/" "$tmp"/media-control-*/bin/media-control > "$media/bin/media-control"
chmod 755 "$media/bin/media-control"
(
  cd "$tmp"/mediaremote-adapter-*
  cp bin/mediaremote-adapter.pl "$media/lib/media-control/"
  cp LICENSE "$res/licenses/mediaremote-adapter.txt"
  sed 's/Jonas van den Berg and contributors/Jonas van den Berg/' LICENSE > "$res/licenses/media-control.txt"
  fw=$app/Contents/Frameworks/MediaRemoteAdapter.framework
  mkdir -p "$fw/Versions/A/Resources"
  ln -s A "$fw/Versions/Current"
  ln -s Versions/Current/Resources "$fw/Resources"
  ln -s Versions/Current/MediaRemoteAdapter "$fw/MediaRemoteAdapter"
  cat > "$fw/Resources/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<plist version="1.0"><dict>
<key>CFBundleIdentifier</key><string>com.vandenbe.MediaRemoteAdapter</string>
<key>CFBundleExecutable</key><string>MediaRemoteAdapter</string>
<key>CFBundlePackageType</key><string>FMWK</string>
<key>CFBundleVersion</key><string>0.1.0</string>
</dict></plist>
PLIST
  clang -dynamiclib -O2 -fobjc-arc -Iinclude -Isrc -framework Foundation -framework AppKit \
    -framework UniformTypeIdentifiers src/adapter/*.m src/private/*.m src/utility/*.m \
    -install_name @rpath/MediaRemoteAdapter.framework/Versions/A/MediaRemoteAdapter \
    -o "$fw/Versions/A/MediaRemoteAdapter"
  codesign -f -s "$identity" "$fw"
)
# Rebuild on changes to the build recipe or either source archive.
stamp=$(cat "$root/macos/media.sh" "$root/macos/build-video.sh" libvpx-1.17.0.tar.gz ffmpeg-8.1.4.tar.xz | shasum -a 256 | cut -c1-64)
if [ ! -x "encoder-$stamp" ]; then
  tar xf libvpx-1.17.0.tar.gz -C "$tmp"
  tar xf ffmpeg-8.1.4.tar.xz -C "$tmp"
  (cd "$tmp" && sh "$root/macos/build-video.sh")
  cp "$tmp/ffmpeg-8.1.4/ffmpeg" "encoder-$stamp"
fi
cp "encoder-$stamp" "$app/Contents/MacOS/dash-ffmpeg"
tar xOf ffmpeg-8.1.4.tar.xz ffmpeg-8.1.4/COPYING.LGPLv2.1 > "$res/licenses/ffmpeg.txt"
tar xOf libvpx-1.17.0.tar.gz libvpx-1.17.0/LICENSE libvpx-1.17.0/PATENTS > "$res/licenses/libvpx.txt"
source="$image/Video Sources"
mkdir -p "$source"
cp ffmpeg-8.1.4.tar.xz libvpx-1.17.0.tar.gz "$root/macos/build-video.sh" "$source/"
cat > "$source/README.txt" <<'TXT'
Dash includes a separate, unmodified FFmpeg 8.1.4 executable under LGPL 2.1+
with libvpx 1.17.0. Both source archives are here. To rebuild on Apple silicon
with Command Line Tools and pkg-config, copy this folder to a writable disk.
Run tar xf ffmpeg-8.1.4.tar.xz and tar xf libvpx-1.17.0.tar.gz, then run
sh build-video.sh. The resulting ffmpeg-8.1.4/ffmpeg is the dash-ffmpeg tool.
See https://ffmpeg.org and https://github.com/webmproject/libvpx.
TXT
