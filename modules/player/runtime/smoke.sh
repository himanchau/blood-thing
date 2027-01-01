#!/bin/sh
# Linux ARM64 ELF loader test. Never connect to a device, run a browser or open a network.
set -eu
cd "$(dirname "$0")"
docker run --pull=never --rm --platform=linux/arm64 --read-only --network=none \
  --tmpfs /test:exec,nosuid,nodev,size=850m --security-opt=no-new-privileges -i \
  "${DASH_GPGV_IMAGE:-debian:trixie-slim}" sh -ec '
    cd /test
    mkdir root
    tar -xpzf - -C root
    test ! -e root/etc/machine-id
    sh root/usr/lib/dash/init-machine-id root
    before=$(cat root/etc/machine-id)
    sh root/usr/lib/dash/init-machine-id root
    test "$before" = "$(cat root/etc/machine-id)"
    test "$(stat -c %a root/dev/shm)" = 1777
    test "$(stat -c %u root/home/dash/profile/user.js)" = 29988
    chroot --userspec=29988:29988 root /bin/sh -ec "
      test -r /home/dash/profile/user.js
      test -w /dev/shm
      test -w /var/lib/xkb
      test -s /usr/share/glib-2.0/schemas/gschemas.compiled
      test -s /etc/pulse/dash.pa
      test -s /etc/pulse/client.conf.d/99-dash.conf
      test -s /etc/ssl/certs/ca-certificates.crt
      LD_PRELOAD=/usr/lib/utc.so DASH_CLOCK_OFFSET=1 /bin/sh -ec true
      export LD_LIBRARY_PATH=/usr/lib/firefox-esr:/usr/lib/aarch64-linux-gnu/pulseaudio
      for binary in /usr/bin/Xvfb /usr/bin/pulseaudio /usr/lib/firefox-esr/firefox-esr /usr/bin/xkbcomp /usr/lib/firefox-esr/libxul.so \
          /usr/lib/aarch64-linux-gnu/libavcodec.so.61 /usr/lib/pulse-*/modules/*.so; do
        /lib/ld-linux-aarch64.so.1 --list \"\$binary\" >/tmp/deps
      done"
    echo "ARM64 dependencies and installation checks passed"
  ' < out/root.tgz
