import { test } from 'node:test'
import assert from 'node:assert/strict'
import { once } from 'node:events'
import {
  mkdtempSync,
  mkdirSync,
  rmSync,
  writeFileSync,
  readFileSync,
} from 'node:fs'
import { execFileSync, spawn } from 'node:child_process'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { createInterface } from 'node:readline'
import { acquire, watchMode } from '../scripts/native-lease.mjs'

function home(t) {
  const dir = mkdtempSync(
    join(process.platform === 'darwin' ? '/tmp' : tmpdir(), 'dash-menu-'),
  )
  t.after(() => rmSync(dir, { recursive: true, force: true }))
  return dir
}

test(
  'observing the bridge is read-only and reports the active connection at subscription',
  { timeout: 4000 },
  async (t) => {
    const dir = home(t)
    const lease = await acquire('sample', true, dir)
    const received = []
    let stopped = false
    lease.stop = () => {
      stopped = true
    }
    lease.publish('Bluetooth')
    const viewer = watchMode('sample', (mode) => received.push(mode), dir)
    t.after(() => viewer.destroy())
    try {
      await once(viewer, 'data')
      assert.deepEqual(received, ['Bluetooth'])
      lease.publish('Bluetooth')
      lease.publish('private-data')
      lease.publish('USB')
      await once(viewer, 'data')
      assert.deepEqual(received, ['Bluetooth', 'USB'])
      lease.publish('offline')
      await once(viewer, 'data')
      assert.equal(received.at(-1), 'offline')
      assert.equal(stopped, false)
    } finally {
      lease.release()
    }
    await once(viewer, 'close')
  },
)

test('the menu worker cannot start temporary displays or claim unpaired devices', async () => {
  const child = spawn(
    'python3',
    ['-I', '-B', 'scripts/native.py', '--menu', 'other'],
    {
      env: { ...process.env, BLOOD_THING_BUNDLE: '1' },
      stdio: ['pipe', 'pipe', 'pipe'],
    },
  )
  const result = once(child, 'close')
  const lines = createInterface({ input: child.stdout })
  const [state] = await once(lines, 'line')
  assert.equal(state, 'DASH\towned\tunpaired')
  assert.equal((await result)[0], 0)
})

test(
  'macOS builds an accessory app in a private home and refuses to replace unrelated apps',
  { skip: process.platform !== 'darwin' },
  (t) => {
    const dir = home(t)
    const target = join(dir, 'Applications', 'Dash Bridge.app')
    const build = () =>
      execFileSync('/bin/sh', ['scripts/menu.sh', '--build-only'], {
        env: { ...process.env, HOME: dir, ADB: '/usr/bin/true' },
        stdio: 'pipe',
      })
    mkdirSync(target, { recursive: true })
    writeFileSync(join(target, 'sentinel'), 'other')
    assert.throws(build, /Another app/)
    assert.equal(readFileSync(join(target, 'sentinel'), 'utf8'), 'other')
    rmSync(target, { recursive: true })
    build()
    const info = join(target, 'Contents', 'Info.plist')
    const value = (key) =>
      execFileSync('/usr/bin/plutil', ['-extract', key, 'raw', info], {
        encoding: 'utf8',
      }).trim()
    assert.equal(value('LSUIElement'), 'true')
    assert.equal(value('DashRoot'), process.cwd())
    const python = value('DashPython')
    assert.ok(python.startsWith('/'))
    execFileSync(python, ['-I', '-B', '-c', 'import sys; assert sys.version_info >= (3,11)'])
    assert.equal(value('CFBundleIdentifier'), 'org.blood-thing.DashBridge')
    execFileSync('/usr/bin/codesign', ['--verify', '--strict', target])
  },
)
