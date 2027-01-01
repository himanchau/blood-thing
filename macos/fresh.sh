# Additional checks for first-time compatibility installs. This fragment is
# embedded in both the read-only probe and the transaction under lock.
fresh() {
    [ "$installed" = 0 ] && [ "$running" = 0 ] &&
    absent "$base" && absent "$conf" &&
    absent /etc/supervisor.d/blood-thing-native.conf &&
    absent /etc/init.d/S09shift &&
    absent /run/blood-thing-service.pid &&
    absent /tmp/blood-thing.sock &&
    [ -f /usr/share/qt-superbird-app/webapp/index.html ] &&
    [ -x /usr/bin/supervisorctl ] &&
    [ -S /run/wayland/wayland-0 ] &&
    [ -b "$(readlink -f /dev/root)" ] &&
    [ ! -L /run/blood-thing-service.lock ] &&
    ! pidof blood-thing >/dev/null
}
