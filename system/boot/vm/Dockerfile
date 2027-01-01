FROM debian:bookworm-slim
RUN dpkg --add-architecture armhf && apt-get update && \
    apt-get install -y --no-install-recommends qemu-system-arm cpio binutils-arm-linux-gnueabihf && \
    cd /tmp && pkg=$(apt-cache depends linux-image-armmp:armhf | awk '/Depends: linux-image-[0-9]/{print $2; exit}') && test -n "$pkg" && \
    apt-get download "$pkg" && dpkg-deb --fsys-tarfile linux-image-*.deb | tar -x -f - --wildcards './boot/vmlinuz-*' && \
    mv boot/vmlinuz-* /vmlinuz && rm linux-image-*.deb && rm -r /var/lib/apt/lists
WORKDIR /work
