#!/bin/sh
set -eu
mkdir -p /tmp/root
cd /tmp/root
mkdir -p bin dev sys proc run
touch dash-lab
cp /work/init ./init
case "$1" in
  normal) cp /work/dash bin/dash ;;
  retry) cp /work/dash bin/dash; touch fail-once ;;
  missing) ;;
  badmount) rmdir sys ;;
  *) exit 2 ;;
esac
find . -print | LC_ALL=C sort | cpio -o --format=newc >/tmp/initramfs.cpio
cp /tmp/initramfs.cpio /results/"$1".cpio
timeout 22s qemu-system-arm -M virt -cpu cortex-a15 -m 256M -smp 1 -nodefaults -display none -serial stdio -monitor none -nic none -no-reboot -kernel /vmlinuz -initrd /tmp/initramfs.cpio -append 'console=ttyAMA0 rdinit=/init panic=1'
