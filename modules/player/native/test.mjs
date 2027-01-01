// These tests inject a fake ADB function. They never inspect a real device.
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { play } from './play.mjs'

const root = fileURLToPath(new URL('.', import.meta.url))
const env = { ADB: 'mock-adb', DASH_SERIAL: 'test' }
const dir = '/tmp/dash-player-ABC123'

test('explicit USB, device selection and local file are required', () => {
  let count = 0
  const fake = () => { count++; return '' }
  for (const args of [[], ['video'], ['--usb'], ['--usb', '--other'], ['--usb', 'https://example.org/']])
    assert.throws(() => play(args, env, fake))
  for (const invalid of [{}, { ...env, ADB: '' }, { ...env, DASH_SERIAL: 'ip:1234' }])
    assert.throws(() => play(['--usb', 'clip'], invalid, fake))
  assert.equal(count, 0)
})

for (const mode of ['offscreen', 'screen', 'wrong-device', 'checksum', 'crash', 'cleanup']) {
  test('simulated USB ' + mode, t => {
    mkdirSync(root + '.local', { recursive: true })
    const tmp = mkdtempSync(root + '.local/mock-')
    t.after(() => rmSync(tmp, { recursive: true, force: true }))
    mkdirSync(tmp + '/.local')
    const file = tmp + '/a clip with spaces.ivf'
    writeFileSync(file, 'DKIF')
    for (const name of ['guard.sh', '.local/player', '.local/libplayer.so'])
      writeFileSync(tmp + '/' + name, 'stub')
    let cleaned = false, started = false, hash
    function fake(binary, args) {
      assert.equal(binary, env.ADB)
      if (args[0] === 'devices')
        return mode === 'wrong-device' ? 'test device usb:1 model:Other' : 'test device usb:1 model:Car_Thing'
      assert.deepEqual(args.slice(0, 2), ['-s', env.DASH_SERIAL])
      if (args[2] === 'push') {
        hash = createHash('sha256').update(readFileSync(args[3])).digest('hex')
        return ''
      }
      const command = args[3]
      assert.ok(!command.includes('clip with spaces'))
      if (command.includes('mktemp')) return dir
      if (command.startsWith('sha256sum')) return mode === 'checksum' ? 'bad' : hash
      if (command.includes('rmdir')) {
        cleaned = true
        return mode === 'cleanup' ? 'failed' : 'clean'
      }
      assert.ok(command.includes('sh guard.sh ' + (mode === 'screen' ? 'screen' : 'offscreen')))
      started = true
      return mode === 'crash' ? 'EXIT=137' : 'Played 24 frames, 24.00 fps, max lateness 1.20 ms\nEXIT=0'
    }
    const run = () => play(mode === 'screen' ? ['--usb', '--display', file] : ['--usb', file], env, fake, tmp)
    if (mode === 'screen' || mode === 'offscreen') assert.match(run(), /^Played 24/)
    else assert.throws(run)
    assert.equal(started, !['wrong-device', 'checksum'].includes(mode))
    assert.equal(cleaned, mode !== 'wrong-device')
  })
}
