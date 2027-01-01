import { test } from 'node:test'
import assert from 'node:assert/strict'
import {
  mkdtempSync,
  rmSync,
  existsSync,
  readFileSync,
  writeFileSync,
  mkdirSync,
} from 'node:fs'
import { join, dirname } from 'node:path'
import { tmpdir } from 'node:os'
import { execFileSync } from 'node:child_process'
import { configure, job, reconnect } from '../installer/autoboot.mjs'
import { acquire } from '../scripts/native-lease.mjs'

function home(t) {
  const dir = mkdtempSync(
    join(process.platform === 'darwin' ? '/tmp' : tmpdir(), 'bt-'),
  )
  t.after(() => rmSync(dir, { recursive: true, force: true }))
  return dir
}
test('login items use absolute executables, paired USB only and platform escaping', (t) => {
  const options = {
    home: home(t),
    node: '/Node Tools/node',
    entry: '/Apps/Test & Tools/installer/autoboot.mjs',
    adb: '/Platform Tools/adb',
    platform: 'darwin',
  }
  const mac = job('fake123', options)
  assert.match(mac.data, /Test &amp; Tools/)
  assert.match(mac.data, /<string>watch<\/string>/)
  assert.match(mac.data, /<string>\/Platform Tools\/adb<\/string>/)
  assert.ok(!mac.path.includes('fake123'))
  if (process.platform === 'darwin') {
    const file = join(options.home, 'test.plist')
    writeFileSync(file, mac.data)
    execFileSync('/usr/bin/plutil', ['-lint', file])
  }
  const linux = job('fake123', {
    ...options,
    platform: 'linux',
    adb: '/a%b/$c',
  })
  assert.match(linux.data, /ExecStart="\/Node Tools\/node"/)
  assert.ok(linux.data.includes('/a%%b/$$c'))
  const win = job('fake123', {
    ...options,
    platform: 'win32',
    appData: options.home,
  })
  assert.ok(win.path.endsWith('.cmd'))
  assert.ok(win.data.includes('"/Apps/Test & Tools/installer/autoboot.mjs"'))
  for (const serial of ['', '-a', 'host:5555', 'abc\nmore', 't; shutdown'])
    assert.throws(() => job(serial, options))
})

test('per-user enable, status and disable are reversible and idempotent', (t) => {
  const events = []
  const options = {
    home: home(t),
    platform: 'darwin',
    adb: '/tools/adb',
    activate: (enable, spec) => {
      assert.ok(existsSync(spec.path))
      events.push(enable)
    },
  }
  const run = (action) => configure(action, 'test', options)
  assert.equal(run('status'), false)
  assert.equal(run('enable'), true)
  assert.equal(run('enable'), true)
  assert.equal(run('status'), true)
  assert.equal(run('disable'), false)
  assert.equal(run('disable'), false)
  assert.equal(run('status'), false)
  assert.deepEqual(events, [true, false])
})

test('failed registration is rolled back, unrelated files are never replaced', (t) => {
  const opts = {
    home: home(t),
    platform: 'darwin',
    adb: '/tools/adb',
    activate() {
      throw Error('no GUI')
    },
  }
  const { path } = job('test', opts)
  assert.throws(() => configure('enable', 'test', opts), /no GUI/)
  assert.ok(!existsSync(path))
  mkdirSync(dirname(path), { recursive: true })
  writeFileSync(path, 'foreign')
  for (const action of ['enable', 'disable'])
    assert.throws(() => configure(action, 'test', opts), /unrelated/)
  assert.equal(readFileSync(path, 'utf8'), 'foreign')
})

test('Back, an existing deck and bounded startup failures require physical reconnect', () => {
  const s = reconnect()
  assert.equal(s.step('waiting'), false)
  assert.equal(s.step('ready'), true)
  assert.equal(s.step('ready'), false)
  s.closed(0)
  assert.equal(s.step('waiting'), false)
  assert.equal(s.step('ready'), false)
  s.step('absent')
  s.step('busy')
  assert.equal(s.step('ready'), false)
  s.step('absent')
  for (let i = 0; i < 3; i++) {
    assert.equal(s.step('ready'), true)
    s.closed(1)
  }
  assert.equal(s.step('ready'), false)
  s.step('absent')
  assert.equal(s.step('ready'), true)
  s.closed(75)
  assert.equal(s.step('ready'), false)
})

test('manual USB launch waits for an automatic owner to exit, never evicts another manual session', async (t) => {
  const dir = home(t)
  const auto = await acquire('paired', true, dir)
  let stopped = false
  auto.stop = () => {
    stopped = true
    setImmediate(() => auto.release())
  }
  await assert.rejects(acquire('paired', true, dir), { code: 'SESSION_BUSY' })
  assert.equal(stopped, false)
  const manual = await acquire('paired', false, dir)
  try {
    assert.equal(stopped, true)
    await assert.rejects(acquire('paired', false, dir), {
      code: 'SESSION_BUSY',
    })
    await assert.rejects(acquire('paired', true, dir), { code: 'SESSION_BUSY' })
  } finally {
    manual.release()
  }
  const later = await acquire('paired', true, dir)
  later.release()
})
