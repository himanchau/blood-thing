// Fullscreen renderer benchmark on a paired Thing Labs 8.9.2 display.
// The normal deck stays running behind this temporary Wayland surface.
import { execFileSync } from 'node:child_process'
import { existsSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { checkDisplay } from './car-thing.mjs'

const root = fileURLToPath(new URL('../', import.meta.url))
const out = root + '.local/native-build/'
const [serial, duration = '7000', strands = '0', ...extra] =
  process.argv.slice(2)
if (
  !serial ||
  serial.startsWith('-') ||
  extra.length ||
  !/^\d{1,3}$/.test(strands) ||
  Number(strands) > 128 ||
  !/^(0|[1-9]\d{0,4})$/.test(duration) ||
  Number(duration) > 60000
)
  throw Error('Usage: npm run bench:native -- SERIAL [0-60000] [0-128 strands]')
const adb =
  process.env.ADB ||
  (existsSync(root + '.local/platform-tools/adb')
    ? root + '.local/platform-tools/adb'
    : 'adb')
const run = (...args) =>
  execFileSync(adb, ['-s', serial, ...args], {
    timeout: 30000 + Number(duration),
    encoding: 'utf8',
    stdio: ['ignore', 'pipe', 'pipe'],
  }).trim()
for (const name of ['gl-bench', 'libwave.so'])
  if (!existsSync(out + name)) throw Error('Run npm run build:native first')
checkDisplay(run)
const dir = run('shell', 'mktemp -d /tmp/blood-gl-XXXXXX')
if (!/^\/tmp\/blood-gl-[a-zA-Z0-9]{6}$/.test(dir))
  throw Error('Cannot create temporary benchmark folder')
try {
  run('push', out + 'gl-bench', out + 'libwave.so', dir + '/')
  const result = run(
    'shell',
    'cd ' +
      dir +
      ' && ulimit -c 0 && chmod 700 gl-bench && ' +
      'XDG_RUNTIME_DIR=/run/wayland WAYLAND_DISPLAY=wayland-0 LD_LIBRARY_PATH=. ./gl-bench ' +
      duration +
      ' ' +
      strands +
      '; echo exit=$?',
  )
  console.log(result)
  if (!result.endsWith('exit=0')) process.exitCode = 1
} finally {
  run(
    'shell',
    'rm -f ' + dir + '/gl-bench ' + dir + '/libwave.so && rmdir ' + dir,
  )
}
