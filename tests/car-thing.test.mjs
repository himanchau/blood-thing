import test from 'node:test'
import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { readFileSync } from 'node:fs'
import { checkBrowserDisplay, checkDisplay, mountDisplay } from '../scripts/car-thing.mjs'
import { deckAssets } from '../scripts/deck.mjs'

test('The deck declines other devices before uploading files', () => {
  assert.throws(() => checkDisplay(() => 'Android\n0\nscreen-ready'))
  assert.throws(() =>
    checkDisplay(() => 'SHORT_VERSION v8.9.2-release\n1000\nscreen-ready'),
  )
  checkDisplay(() => 'SHORT_VERSION v8.9.2-release\n0\nscreen-ready')
})

test('The USB launcher verifies uploaded bytes and uses a temporary bind mount', () => {
  const commands = []
  let digest
  mountDisplay((...args) => {
    const [action, command] = args
    commands.push(args.join(' '))
    if (action === 'push') {
      assert.equal(args[2], '/tmp/blood-thing-launcher.html')
      digest = createHash('sha256').update(readFileSync(command)).digest('hex')
    }
    if (command.startsWith('sha256sum ')) return digest + '  file'
    if (command === 'supervisorctl restart chromium') return 'chromium: started'
    return ''
  })
  assert.equal(commands.filter((c) => c.includes('mount -o bind')).length, 1)
  assert.equal(commands.filter((c) => c.includes('remount')).length, 0)
  assert.ok(commands.at(-1).includes('restart chromium'))
})

test('The launcher stops on a mismatched file or an unrelated mount', () => {
  for (const mounts of [
    '',
    'tmpfs /usr/share/qt-superbird-app/webapp/index.html tmpfs rw 0 0',
  ]) {
    const run = (_, cmd) => {
      if (cmd === 'cat /proc/mounts') return mounts
      if (cmd.includes('mount -o') || cmd.includes('restart'))
        assert.fail('must not replace launcher')
      return ''
    }
    assert.throws(() => mountDisplay(run), /Another display|did not match/)
  }
})
test('The full USB display resolves container units without exporting host files', () => {
  const assets = deckAssets()
  assert.doesNotMatch(assets.get('/style.css')[1], /\dcqw/)
  assert.ok(assets.get('/device')[1].includes('id="screen"'))
  assert.equal(assets.has('/agent'), false)
  assert.equal(assets.has('/.local/paired-device'), false)
})

test('a reconnecting USB browser must not cover a native desktop', () => {
  const probe = (mode) => (action, command) => {
    assert.equal(action, 'shell')
    if (command.includes('superbird/version')) return 'SHORT_VERSION v8.9.2-release\n0\nscreen-ready'
    assert.match(command, /blood-thing-native[.]conf/)
    assert.match(command, /pidof blood-thing/)
    return mode
  }
  checkBrowserDisplay(probe('browser'))
  for (const mode of ['native', '', 'unexpected'])
    assert.throws(() => checkBrowserDisplay(probe(mode)), /Native desktop/)
})
