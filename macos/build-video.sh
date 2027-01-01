#!/bin/sh
# Run inside the extracted, unmodified source pair. Also shipped with the DMG.
set -eu
export MACOSX_DEPLOYMENT_TARGET=15.0
export LC_ALL=C
export PATH="/usr/bin:/bin:/usr/sbin:/sbin:/opt/homebrew/bin:/usr/local/bin"
export PKG_CONFIG_PATH="$PWD/codec/lib/pkgconfig"
jobs=${JOBS:-8}
(
  cd libvpx-1.17.0
  ./configure --target=arm64-darwin24-gcc --disable-examples --disable-tools \
      --disable-docs --disable-unit-tests --disable-vp9 --disable-vp8-decoder \
      --prefix="$PWD/../codec"
  make -j"$jobs"
  make install
)
(
  cd ffmpeg-8.1.4
  ./configure --disable-everything --disable-autodetect --disable-network \
    --disable-debug --disable-doc --disable-ffplay --disable-ffprobe \
    --disable-avdevice --enable-libvpx --enable-encoder=libvpx_vp8 \
    --enable-protocol=file,pipe --enable-demuxer=mov,matroska,rawvideo \
    --enable-parser=h264,hevc,vp8,vp9,mpeg4video --enable-muxer=ivf \
    --enable-decoder=rawvideo,h264,hevc,vp8,vp9,mpeg4,mjpeg \
    --enable-filter=fps,scale,pad,format,trim,setpts
  make -j"$jobs" ffmpeg
  ./ffmpeg -hide_banner -encoders | grep 'libvpx '
)
