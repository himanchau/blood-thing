#!/bin/sh
# Optional integration test. Use actual local encoder output but no device.
set -eu
cd "$(dirname "$0")"
mkdir -p .local
tmp=$(mktemp -d .local/clips-XXXXXX)
trap 'for f in player.h libplayer.dylib libplayer.so check clip.ivf clip.webm payload; do if test -f "$tmp/$f"; then rm "$tmp/$f"; fi; done; rmdir "$tmp"' EXIT
case "$(uname -s)" in
    Darwin) lib=libplayer.dylib ;;
    Linux) lib=libplayer.so ;;
    *) exit 2 ;;
esac
"${BLOOD_BIN:-blood}" build dash_player --frozen --emit cdylib --emit-header "$tmp/player.h" -o "$tmp/$lib"
"${CC:-cc}" -O2 -Wall -Wextra -Werror -I"$tmp" test-clips.c "$tmp/$lib" -Wl,-rpath,"$PWD/$tmp" -o "$tmp/check"
encode(){
    "${FFMPEG:-ffmpeg}" -nostdin -v error -f lavfi -i "testsrc2=size=$1:rate=$2:duration=1" \
        -an -c:v "$3" -threads 2 -deadline realtime -cpu-used 5 -g 12 \
        -lag-in-frames 0 -auto-alt-ref 0 -b:v 500k -y "$tmp/clip.$4"
    "${FFMPEG:-ffmpeg}" -nostdin -v error -i "$tmp/clip.$4" -map 0:v:0 -c copy -f data -y "$tmp/payload"
    "$tmp/check" "$tmp/clip.$4" "$tmp/payload" "$2"
}
encode 800x450 24 libvpx ivf
encode 640x360 24 libvpx-vp9 webm
encode 640x360 30 libvpx-vp9 webm
