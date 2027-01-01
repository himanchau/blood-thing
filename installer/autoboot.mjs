// Optional per-user companion. Standalone devices start their own display.
import { execFileSync, spawn } from 'node:child_process'
import {
  accessSync,
  constants,
  existsSync,
  mkdirSync,
  readFileSync,
  unlinkSync,
  writeFileSync,
} from 'node:fs'
import { homedir } from 'node:os'
import { dirname, join, resolve, delimiter } from 'node:path'
import { fileURLToPath } from 'node:url'
import { installed } from '../bridge/links.mjs'
import { deviceKey } from '../scripts/native-lease.mjs'

const script = fileURLToPath(import.meta.url)
const root = dirname(dirname(script))
function valid(serial) {
  if (!/^[A-Za-z0-9_][.a-zA-Z0-9_-]{0,127}$/.test(serial ?? ''))
    throw Error('Expected a paired USB serial')
}
function findAdb() {
  const exe = process.platform === 'win32' ? 'adb.exe' : 'adb'
  const candidates = process.env.ADB
    ? [resolve(process.env.ADB)]
    : [
        join(root, '.local', 'platform-tools', exe),
        ...process.env.PATH.split(delimiter)
          .filter(Boolean)
          .map((dir) => resolve(dir, exe)),
      ]
  for (const path of candidates) {
    try {
      accessSync(path, constants.X_OK)
      return path
    } catch {}
  }
  throw Error('Set ADB to the absolute path to Android Platform Tools adb')
}
const xml = (s) =>
  s.replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;')
const quote = (s) =>
  JSON.stringify(s.replaceAll('%', '%%').replaceAll('$', () => '$$'))
export function job(
  serial,
  {
    platform = process.platform,
    home = homedir(),
    appData = process.env.APPDATA,
    node = process.execPath,
    entry = script,
    adb = '',
  } = {},
) {
  valid(serial)
  const label = 'org.blood-thing.usb.' + deviceKey(serial)
  const args = [node, entry, 'watch', serial, adb]
  if (args.some((s) => /[\r\n\0]/.test(s)))
    throw Error('Invalid login item path')
  if (platform === 'darwin') {
    const path = join(home, 'Library', 'LaunchAgents', label + '.plist')
    const data = `<?xml version="1.0" encoding="UTF-8"?>
<plist version="1.0"><dict>
<key>Label</key><string>${label}</string>
<key>RunAtLoad</key><true/>
<key>ProgramArguments</key><array>
${args.map((s) => '<string>' + xml(s) + '</string>').join('\n')}
</array>
</dict></plist>
`
    return { label, path, data }
  }
  if (platform === 'linux') {
    const path = join(home, '.config', 'systemd', 'user', label + '.service')
    const data = `[Unit]
Description=Dash USB watcher ${label}
[Service]
Type=simple
ExecStart=${args.map(quote).join(' ')}
[Install]
WantedBy=default.target
`
    return { label, path, data }
  }
  if (platform === 'win32' && appData) {
    if (args.some((s) => s.includes('"')))
      throw Error('Invalid Startup command')
    const path = join(
      appData,
      'Microsoft',
      'Windows',
      'Start Menu',
      'Programs',
      'Startup',
      label + '.cmd',
    )
    const data =
      '@echo off\r\nrem ' +
      label +
      '\r\nsetlocal DisableDelayedExpansion\r\nstart "" /min ' +
      args.map((s) => '"' + s.replaceAll('%', '%%') + '"').join(' ') +
      '\r\n'
    return { label, path, data }
  }
  throw Error('Auto-launch supports macOS, Linux with user systemd and Windows')
}

function activate(enable, spec) {
  const run = (program, ...args) =>
    execFileSync(program, args, { stdio: 'pipe', timeout: 15000 })
  if (process.platform === 'darwin') {
    const domain = 'gui/' + process.getuid()
    run('/bin/launchctl', enable ? 'bootstrap' : 'bootout', domain, spec.path)
  } else if (process.platform === 'linux') {
    if (enable) run('systemctl', '--user', 'daemon-reload')
    run(
      'systemctl',
      '--user',
      enable ? 'enable' : 'disable',
      '--now',
      spec.label + '.service',
    )
  } else if (enable) {
    const child = spawn(
      process.execPath,
      [script, 'watch', spec.serial, spec.adb],
      { stdio: 'ignore', detached: true, windowsHide: true },
    )
    child.unref()
  }
}

// services is injectable so tests never write real login settings.
export function configure(action, serial, services = {}) {
  if (!['status', 'enable', 'disable'].includes(action))
    throw Error('Use enable, disable or status')
  valid(serial)
  const adb = action === 'enable' ? services.adb || findAdb() : ''
  const spec = { ...job(serial, { ...services, adb }), serial, adb }
  const change = services.activate || activate
  const installed = existsSync(spec.path)
  if (installed && !readFileSync(spec.path, 'utf8').includes(spec.label))
    throw Error('Refusing to replace an unrelated login item')
  if (action === 'status') return installed
  if (action === 'disable') {
    if (installed) {
      // Removing the definition also stops the watcher if the service
      // manager already unloaded it or the user has no active GUI session.
      try {
        change(false, spec)
      } finally {
        unlinkSync(spec.path)
      }
    }
    return false
  }
  if (installed) {
    if (readFileSync(spec.path, 'utf8') !== spec.data)
      throw Error('Disable the previous login item before changing paths')
    return true
  }
  mkdirSync(dirname(spec.path), { recursive: true })
  writeFileSync(spec.path, spec.data, { flag: 'wx', mode: 0o600 })
  try {
    change(true, spec)
  } catch (err) {
    unlinkSync(spec.path)
    throw err
  }
  return true
}

function probe(adb, serial) {
  try {
    return execFileSync(
      adb,
      [
        '-s',
        serial,
        'shell',
        'if pidof blood-thing >/dev/null; then echo busy; elif test -S /run/wayland/wayland-0; then echo ready; fi',
      ],
      { stdio: 'pipe', encoding: 'utf8', timeout: 4000, windowsHide: true },
    ).trim()
  } catch (e) {
    return /device .*not found|no devices/i.test(String(e.stderr))
      ? 'absent'
      : 'waiting'
  }
}

// Never reopen a deck the user just exited. Require a real USB removal,
// not a transient timeout, before rearming. Bound startup failures too.
export function reconnect() {
  let held = false,
    running = false,
    failures = 0
  return {
    step(state) {
      if (running) return false
      if (state === 'absent') {
        held = false
        failures = 0
      }
      if (state === 'busy') held = true
      if (held || state !== 'ready') return false
      running = true
      return true
    },
    closed(code) {
      running = false
      if (code === 0 || code === 75 || ++failures >= 3) held = true
    },
  }
}
function watch(serial, adb) {
  const spec = job(serial, { adb })
  const state = reconnect()
  let child, timer
  const stop = () => {
    clearInterval(timer)
    if (child?.connected) child.send('stop', () => {})
  }
  function tick() {
    if (!existsSync(spec.path)) {
      stop()
      return
    }
    if (child) return
    const persistent = installed(serial)
    if (!state.step(persistent ? 'ready' : probe(adb, serial))) return
    child = spawn(
      process.execPath,
      [join(root, 'scripts', 'native.mjs'), serial],
      {
        cwd: root,
        env: {
          ...process.env,
          ADB: adb,
          BLOOD_THING_BUNDLE: '1',
          BLOOD_THING_AUTO: '1',
        },
        stdio: ['ignore', 'ignore', 'ignore', 'ipc'],
        windowsHide: true,
      },
    )
    child.on('error', () => {})
    child.once('close', (code) => {
      child = null
      state.closed(code)
      if (persistent && code === 0) state.step('absent')
    })
  }
  process.once('SIGTERM', stop)
  process.once('SIGINT', stop)
  timer = setInterval(tick, 2000)
  tick()
}

if (process.argv[1] && resolve(process.argv[1]) === script) {
  try {
    const [action, serial, adb] = process.argv.slice(2)
    if (action === 'watch' && adb) watch(serial, adb)
    else {
      const enabled = configure(action, serial)
      console.log(
        'USB auto-launch ' +
          (enabled ? 'enabled' : 'disabled') +
          ' for this user',
      )
    }
  } catch (err) {
    console.error('Auto-launch · ' + err.message)
    process.exitCode = 1
  }
}
