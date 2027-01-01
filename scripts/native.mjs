// Start the native shell on a trusted, paired Car Thing. Use an existing ADB
// stream for both directions. Nothing listens on a device or LAN TCP port.
import { execFileSync, spawn } from 'node:child_process'
import {
  existsSync,
  readFileSync,
  writeFileSync,
  mkdirSync,
  mkdtempSync,
  rmSync,
} from 'node:fs'
import { createHash } from 'node:crypto'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createInterface } from 'node:readline'
import { once } from 'node:events'
import { setTimeout as pause } from 'node:timers/promises'
import { checkDisplay } from './car-thing.mjs'
import {
  connections,
  credentials,
  installed,
  wireless,
  wired,
} from '../bridge/links.mjs'
import { acquire, watchMode } from './native-lease.mjs'
import { readCatalog, session, snapshotRecords } from '../bridge/native.mjs'
import { bundledCatalog } from '../installer/bundle.mjs'
import { checkApps } from './check-apps.mjs'
import { nativeBuild, watchCatalog } from './native-sources.mjs'

const root = fileURLToPath(new URL('../', import.meta.url))
process.chdir(root)
const bundled = process.env.BLOOD_THING_BUNDLE === '1'
const automatic = process.env.BLOOD_THING_AUTO === '1'
let closing = false
let stopAuto
if (automatic && process.channel) {
  const finish = () => {
    closing = true
    stopAuto?.()
  }
  process.on('message', (message) => {
    if (message === 'stop') finish()
  })
  process.once('disconnect', finish)
  process.channel.unref()
}
const out = bundled ? 'installer/bundle/' : '.local/native-build/'
const config = resolve(process.env.BLOOD_THING_CONFIG || 'blood-thing.json')
const args = process.argv.slice(2)
const menu = args[0] === '--menu'
if (menu) args.shift()
const captureApp = args[0] === '--snapshot' ? args[1] : undefined
const verify = args[0] === '--check' || !!captureApp
if (captureApp) args.splice(0, 2)
else if (verify) args.shift()
const settled = captureApp && args[0] === '--settled'
if (settled) args.shift()
const pairing = '.local/paired-device'
const serial =
  args[0] || (existsSync(pairing) ? readFileSync(pairing, 'utf8').trim() : '')
const adb =
  process.env.ADB ||
  (existsSync('.local/platform-tools/adb')
    ? '.local/platform-tools/adb'
    : 'adb')
function device(...args) {
  try {
    return execFileSync(adb, ['-s', serial, ...args], {
      encoding: 'utf8',
      timeout: 30000,
      stdio: 'pipe',
    }).trim()
  } catch {
    throw Error(
      'Cannot complete USB ' +
        args[0] +
        ' operation. Check the device and data connection.',
    )
  }
}
function catalog() {
  if (bundled) return bundledCatalog(config)
  const data = readCatalog()
  checkApps(
    JSON.parse(
      execFileSync('./blood_thing', ['catalog', '--raw'], {
        encoding: 'utf8',
        maxBuffer: 16 * 1024 * 1024,
      }),
    ),
    data.cfg,
  )
  return data
}
function build(attach = false) {
  if (bundled) return
  const run = (script) =>
    execFileSync(process.execPath, ['scripts/' + script + '.mjs'], {
      stdio: 'inherit',
    })
  run('build')
  if (attach) return
  const script = nativeBuild(root, out)
  if (script) run(script)
}
function monitor(link) {
  let timer,
    pending = false,
    running = false,
    rebuild = false
  async function reload() {
    if (running) {
      pending = true
      return
    }
    running = true
    const start = performance.now()
    try {
      if (rebuild) {
        rebuild = false
        const child = spawn(process.execPath, ['scripts/build.mjs'], {
          stdio: 'inherit',
        })
        const [code] = await once(child, 'exit')
        if (code !== 0) {
          rebuild = true
          throw Error('Blood build failed')
        }
        // A newer source edit already scheduled another build.
        if (rebuild) return
      }
      const snapshot = catalog()
      link.reset(snapshot)
      console.log(
        'Sent ' +
          snapshot.ids.length +
          ' apps in ' +
          Math.round(performance.now() - start) +
          ' ms',
      )
    } catch (error) {
      console.error('Keeping previous catalog · ' + error.message)
    } finally {
      running = false
      if (pending) {
        pending = false
        reload()
      }
    }
  }
  function schedule(source) {
    if (source) rebuild = true
    clearTimeout(timer)
    timer = setTimeout(reload, 250)
  }
  const unwatch = watchCatalog({ root, config, bundled }, schedule)
  return () => {
    unwatch()
    clearTimeout(timer)
  }
}
async function host() {
  async function alive() {
    try {
      const response = await fetch('http://127.0.0.1:8174/boot', {
        signal: AbortSignal.timeout(900),
        redirect: 'error',
      })
      const info = await response.json()
      if (!info.native || info.preview) throw Error('Wrong host')
      return true
    } catch {
      return false
    }
  }
  if (await alive()) return
  if (bundled && !(menu && existsSync('./blood_thing'))) {
    console.log(
      'Local apps ready · start the Blood host for live services and MCP',
    )
    return
  }
  const processHost = spawn('./blood_thing', [], {
    stdio: 'ignore',
    env: {
      ...process.env,
      PATH:
        dirname(process.execPath) +
        (process.platform === 'win32' ? ';' : ':') +
        (process.env.PATH || ''),
    },
  })
  for (let i = 0; i < 25; i++) {
    await pause(100)
    if (await alive()) return processHost
    if (processHost.exitCode !== null) break
  }
  processHost.kill()
  throw Error('Cannot start local Blood host on 8174')
}
async function run(dir, snapshot, command, lease) {
  const child = spawn(adb, ['-s', serial, 'shell', command], {
    stdio: ['pipe', 'pipe', 'pipe'],
  })
  let poll,
    unwatch,
    ready = false,
    closed = false,
    stop = false
  const send = (s) => {
    if (!child.stdin.destroyed && !child.stdin.writableEnded)
      child.stdin.write(s)
  }
  const link = session(snapshot, send)
  const stopShell = () => {
    if (!stop) {
      stop = true
      send('Q\n')
      setTimeout(() => child.kill(), 2500).unref()
    }
  }
  lease.stop = stopAuto = stopShell
  if (closing) stopShell()
  process.once('SIGTERM', stopShell)
  process.once('SIGINT', stopShell)
  const timeout = setTimeout(stopShell, 20000)
  child.stdin.on('error', () => {})
  child.stderr.resume()
  const lines = createInterface({ input: child.stdout })
  lines.on('line', (line) => {
    if (line === 'READY' && !ready) {
      ready = true
      clearTimeout(timeout)
      unwatch = monitor(link)
      link.tick()
      poll = setInterval(() => link.tick(), 600)
      console.log('Native shell ready · Hold Back for 1.5 s to exit')
    } else if (line === 'CLOSED') closed = true
    else if (line === 'CATALOG') console.log('Catalog active')
    else if (line.startsWith('RATE\t')) {
      if (process.env.BLOOD_THING_PROFILE === '1') console.log(line)
    } else if (
      line === 'COVER' ||
      /^(CAP|OPEN|EVENT|ANSWER|MIRROR)\t/.test(line)
    )
      link.receive(line)
    else if (line && line.length < 200) console.error('Device · ' + line)
  })
  try {
    await once(child, 'close')
    if (!closed || !ready)
      throw Error('Native display interrupted or could not start')
  } finally {
    lines.close()
    clearTimeout(timeout)
    clearInterval(poll)
    unwatch?.()
    process.off('SIGINT', stopShell)
    process.off('SIGTERM', stopShell)
  }
}
function check(dir, snapshot, command) {
  const result = device('shell', command + ' --check')
  if (!result.includes('CHECKED') || !result.endsWith('CLOSED'))
    throw Error('Offscreen check failed · ' + result.slice(-250))
  const captures = '.local/native-captures/'
  mkdirSync(captures, { recursive: true })
  const names = [...snapshot.ids, 'menu', 'settings', 'dash-boot', 'dash-spin', 'dash-grid']
  const marks = new Map()
  for (const [i, id] of names.entries()) {
    const name = i >= snapshot.ids.length ? id : 'app-' + i
    const dest = captures + name + '.ppm'
    device('pull', dir + '/' + name + '.ppm', dest)
    const bytes = readFileSync(dest)
    const magic = 'P6\n800 480\n255\n'
    if (
      bytes.length !== magic.length + 800 * 480 * 3 ||
      !bytes.toString('ascii', 0, magic.length).startsWith(magic) ||
      !bytes.subarray(magic.length).some((x) => x > 130)
    )
      throw Error('Missing pixels on ' + id)
    if (['menu', 'dash-grid', 'dash-spin'].includes(name)) {
      const rows = Array.from({ length: 72 }, (_, y) => {
        const start = magic.length + y * 800 * 3
        return bytes.subarray(start, start + 80 * 3)
      })
      marks.set(name, Buffer.concat(rows))
    }
    console.log(name + ' · ' + id)
  }
  if (!marks.get('menu').equals(marks.get('dash-grid')))
    throw Error('Dash must settle into the original blinking eyes')
  if (marks.get('menu').equals(marks.get('dash-spin')))
    throw Error('Dash eyes did not rotate with the dial')
  console.log('GPU readback verified at 800 × 480 · ' + captures)
}
function report(mode, owner = 'owned') {
  if (menu && !closing) console.log('DASH\t' + owner + '\t' + mode)
}

async function followBridge() {
  const watcher = watchMode(serial, (mode) => report(mode, 'external'))
  stopAuto = () => watcher.destroy()
  if (closing) stopAuto()
  await once(watcher, 'close')
}

async function main() {
  if (menu) {
    if (args.length || verify || !bundled || !serial || !installed(serial)) {
      report('unpaired')
      return
    }
    // The menu owns this pipe. A crash or Quit must not orphan a bridge.
    const quit = () => {
      if (closing) return
      closing = true
      stopAuto?.()
    }
    process.stdin.once('end', quit)
    process.stdout.on('error', quit)
    process.stdin.resume()
  }
  if (!serial || serial.startsWith('-') || args.length > 1)
    throw Error('Use npm run native -- SERIAL with an authorized Car Thing')
  const attach = !verify && installed(serial)
  if (!attach) checkDisplay(device)
  build(attach)
  const snapshot = catalog()
  let lease = null
  if (!verify) {
    try {
      lease = await acquire(serial, automatic || menu)
    } catch (error) {
      if (!menu || error.code !== 'SESSION_BUSY') throw error
      return followBridge()
    }
  }
  try {
    if (attach) await attachDeck(snapshot, lease)
    else await launch(snapshot, lease)
  } finally {
    lease?.release()
  }
  // A manual launch can take over the menu's automatic lease. Follow the
  // new owner once it has bound the socket, without reclaiming controls.
  if (menu && lease?.handedOver && !closing) {
    await pause(300)
    if (!closing) await followBridge()
  }
}
async function attachDeck(snapshot, lease) {
  const force = process.env.BLOOD_THING_TRANSPORT === 'usb'
  let bt = null
  if (!force) {
    try {
      bt = credentials(serial)
    } catch {
      console.error('Bluetooth credentials unavailable · using paired USB')
    }
  }
  const owned = await host()
  let live = snapshot
  report('offline')
  const links = connections({
    onMode(mode) {
      lease.publish(mode)
      report(mode)
    },
    bluetooth: bt ? () => wireless(bt) : null,
    usb: () => wired(adb, serial, force),
    catalog: () => live,
    handshake: process.platform === 'darwin' ? 45000 : 11000,
  })
  // Track source edits even with the deck on wall power and out of range.
  const unwatch = monitor({
    reset(next) {
      live = next
      links.update(next)
    },
  })
  const stop = (lease.stop = stopAuto = () => links.stop())
  process.once('SIGINT', stop)
  process.once('SIGTERM', stop)
  console.log(
    bt
      ? 'Waiting for Bluetooth or USB · Bluetooth preferred'
      : 'Waiting for standalone deck over USB',
  )
  if (bt && process.platform === 'darwin')
    console.log('Allow Bluetooth when macOS asks to connect to your Car Thing.')
  if (closing) stop()
  links.step()
  const poll = setInterval(links.step, 600)
  try {
    await links.done
  } finally {
    clearInterval(poll)
    unwatch()
    process.off('SIGTERM', stop)
    process.off('SIGINT', stop)
    owned?.kill()
  }
}
async function launch(snapshot, lease) {
  const scratch = '.local/native-build/'
  mkdirSync(scratch, { recursive: true })
  const catalogFile = scratch + (bundled ? 'portable.tsv' : 'catalog.tsv')
  writeFileSync(catalogFile, snapshot.data, { mode: 0o600 })
  const owned = verify ? null : await host()
  let dir
  try {
    dir = device('shell', 'mktemp -d /tmp/blood-runtime-XXXXXX')
    if (!/^\/tmp\/blood-runtime-[a-zA-Z0-9]{6}$/.test(dir))
      throw Error('Could not allocate temporary runtime')
    const names = ['blood-thing', 'libwave.so', 'catalog.tsv']
    const paths = [out + names[0], out + names[1], catalogFile]
    device('push', paths[0], paths[1], dir + '/')
    device('push', catalogFile, dir + '/catalog.tsv')
    const sums = device(
      'shell',
      'cd ' + dir + ' && sha256sum ' + names.join(' '),
    ).split(/\r?\n/)
    names.forEach((name, i) => {
      const digest = createHash('sha256')
        .update(readFileSync(paths[i]))
        .digest('hex')
      if (!sums[i]?.startsWith(digest + ' '))
        throw Error('USB verification failed for ' + name)
    })
    const command =
      'cd ' +
      dir +
      ' && chmod 700 blood-thing && ulimit -c 0 && ' +
      (verify ? '' : 'stty raw -echo && ') +
      'export XDG_RUNTIME_DIR=/run/wayland WAYLAND_DISPLAY=wayland-0 LD_LIBRARY_PATH=. && exec ./blood-thing'
    if (captureApp) {
      const data = await snapshotRecords(snapshot, captureApp)
      const folder = '.local/native-captures/'
      mkdirSync(folder, { recursive: true, mode: 0o700 })
      const dest =
        folder +
        captureApp +
        (settled ? '-settled-' : '-') +
        Date.now() +
        '.png'
      // Legacy ADB on the Car Thing uses a PTY. Stage the data in
      // owner-only temporary directories to keep the bytes intact.
      const temp = mkdtempSync(folder + 'frame-')
      try {
        writeFileSync(temp + '/frame.tsv', data, { mode: 0o600 })
        device('push', temp + '/frame.tsv', dir + '/frame.tsv')
        device(
          'shell',
          command +
            ' --snapshot ' +
            captureApp +
            (settled ? ' --settled' : '') +
            ' <frame.tsv',
        )
        device('pull', dir + '/snapshot.ppm', temp + '/snapshot.ppm')
        const ppm = readFileSync(temp + '/snapshot.ppm')
        if (
          ppm.length !== 800 * 480 * 3 + 15 ||
          !ppm.toString('ascii', 0, 15).startsWith('P6\n800 480\n255\n')
        )
          throw Error('Bad GPU readback')
        const png = execFileSync('magick', ['ppm:-', 'png:-'], {
          input: ppm,
          maxBuffer: 2000000,
          timeout: 10000,
        })
        writeFileSync(dest, png, { flag: 'wx', mode: 0o600 })
        console.log('Captured ' + dest)
      } finally {
        rmSync(temp, { recursive: true, force: true })
      }
    } else if (verify) check(dir, snapshot, command)
    else await run(dir, snapshot, command, lease)
  } finally {
    owned?.kill()
    if (/^\/tmp\/blood-runtime-[a-zA-Z0-9]{6}$/.test(dir))
      device(
        'shell',
        'cd ' +
          dir +
          ' && rm -f blood-thing libwave.so catalog.tsv app-*.ppm menu.ppm settings.ppm dash-*.ppm frame.tsv snapshot.ppm && cd /tmp && rmdir ' +
          dir,
      )
  }
}
main()
  .finally(() => {
    if (menu) process.stdin.destroy()
  })
  .catch((e) => {
    console.error('Native deck · ' + e.message)
    process.exitCode = e.code === 'SESSION_BUSY' ? 75 : 1
  })
