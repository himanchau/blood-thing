// Temporary display mount for a trusted Thing Labs 8.9.2 Car Thing.
// The existing webapp stays on its read-only system partition.
import { createHash } from 'node:crypto'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'

const launcher = fileURLToPath(
  new URL('../web/usb-start.html', import.meta.url),
)
const target = '/usr/share/qt-superbird-app/webapp/index.html'
const source = '/tmp/blood-thing-launcher.html'

export function checkDisplay(adb) {
  const info = adb(
    'shell',
    'cat /etc/superbird/version; id -u; test -f ' +
      target +
      ' && test -x /usr/bin/supervisorctl && echo screen-ready',
  )
  if (
    !/SHORT_VERSION v8\.9\.2-release\b/.test(info) ||
    !/^0\r?$/m.test(info) ||
    !info.includes('screen-ready')
  )
    throw Error(
      'Expected the Thing Labs 8.9.2 display and its authorized ADB service.',
    )
}

// A browser watcher can outlive a move to standalone mode. Check the
// persistent marker on every USB reconnect, even before the shell starts.
export function checkBrowserDisplay(adb) {
  checkDisplay(adb)
  const mode = adb(
    'shell',
    'if test -f /etc/supervisor.d/blood-thing-native.conf || pidof blood-thing >/dev/null; then echo native; else echo browser; fi',
  )
  if (mode.trim() !== 'browser')
    throw Error(
      'Native desktop owns the display. Use ./install start for the companion.',
    )
}

export function mountDisplay(adb) {
  const digest = createHash('sha256')
    .update(readFileSync(launcher))
    .digest('hex')
  const mounts = adb('shell', 'cat /proc/mounts')
  const mounted = mounts
    .split('\n')
    .some((line) => line.split(' ')[1] === target)
  if (mounted) {
    if (!adb('shell', 'sha256sum ' + target).startsWith(digest + ' '))
      throw Error(
        'Another display is already mounted. Reconnect the Car Thing to clear temporary mounts.',
      )
  } else {
    adb('push', launcher, source)
    if (!adb('shell', 'sha256sum ' + source).startsWith(digest + ' '))
      throw Error('The uploaded launcher did not match the local file.')
    adb(
      'shell',
      'chmod 644 ' + source + ' && mount -o bind ' + source + ' ' + target,
    )
    if (!adb('shell', 'sha256sum ' + target).startsWith(digest + ' '))
      throw Error('Could not mount the temporary launcher.')
  }
  const result = adb('shell', 'supervisorctl restart chromium')
  if (!result.includes('started'))
    throw Error('Chromium did not restart. ' + result)
  console.log('Car Thing launcher mounted · Waiting for its browser')
}
