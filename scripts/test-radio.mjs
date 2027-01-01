// Offline fixture. The C test build only accepts an inherited stream on fd 3.
// It contains no Bluetooth listener and never reads a real provisioned key.
import assert from 'node:assert/strict'
import { execFileSync, spawn, spawnSync } from 'node:child_process'
import { randomBytes } from 'node:crypto'
import { once } from 'node:events'
import { chmodSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { createServer } from 'node:net'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import test from 'node:test'
import { connect } from 'node:tls'
import { secure } from '../bridge/links.mjs'
import { fileURLToPath } from 'node:url'

const opts = { timeout: 8000 }
const root = fileURLToPath(new URL('../', import.meta.url))
const cipher = 'PSK-AES256-GCM-SHA384'
const identity = 'blood-thing-v1'

test('TLS PSK worker over a socket pair', async (t) => {
  const dir = mkdtempSync(join(tmpdir(), 'bt-'))
  t.after(() => rmSync(dir, { recursive: true, force: true }))
  const bin = join(dir, 'worker')
  const secret = join(dir, 'fixture.key')
  const path = join(dir, 'shell.sock')
  const psk = randomBytes(32)
  execFileSync(
    process.env.CC || 'cc',
    [
      '-std=c11',
      '-O2',
      '-Wall',
      '-Wextra',
      '-Werror',
      '-DRADIO_FIXTURE',
      'native/radio.c',
      '-ldl',
      '-o',
      bin,
    ],
    { cwd: root, stdio: 'inherit' },
  )
  assert.equal(
    execFileSync(bin, ['--check'], { encoding: 'utf8' }),
    'TLS PSK OK\n',
  )

  await t.test('missing, malformed or public keys are refused', () => {
    const attempt = () => spawnSync(bin, [secret, path]).status
    assert.equal(attempt(), 2)
    for (const size of [31, 33]) {
      writeFileSync(secret, randomBytes(size), { mode: 0o600 })
      assert.equal(attempt(), 2)
    }
    writeFileSync(secret, psk)
    chmodSync(secret, 0o644)
    assert.equal(attempt(), 2)
    chmodSync(secret, 0o600)
  })

  async function fixture(t, onShell, overrides) {
    const server = createServer((socket) => {
      socket.on('error', () => {})
      t.after(() => socket.destroy())
      onShell(socket)
    })
    server.listen(path)
    await once(server, 'listening')
    t.after(() => server.close())
    const worker = spawn(bin, [secret, path], {
      stdio: ['ignore', 'ignore', 'inherit', 'pipe'],
    })
    const exit = once(worker, 'exit')
    t.after(() => worker.kill())
    const client = overrides
      ? connect({
          socket: worker.stdio[3],
          minVersion: 'TLSv1.2',
          maxVersion: 'TLSv1.2',
          ciphers: cipher,
          pskCallback: () => ({ identity, psk }),
          checkServerIdentity: () => undefined,
          ...overrides,
        })
      : secure(worker.stdio[3], psk)
    let result = ''
    client.on('data', (buf) => {
      result += buf
    })
    client.on('error', () => {})
    const closed = new Promise((resolve) => client.once('close', resolve))
    t.after(() => client.destroy())
    return {
      client,
      async finished() {
        await closed
        assert.deepEqual(await exit, [0, null])
        return result
      },
    }
  }

  for (const [reason, overrides] of [
    ['wrong key', { pskCallback: () => ({ identity, psk: randomBytes(32) }) }],
    ['wrong identity', { pskCallback: () => ({ identity: 'other', psk }) }],
    ['no matching cipher', { ciphers: 'PSK-AES128-GCM-SHA256' }],
  ])
    await t.test(reason + ' cannot open the local shell', opts, async (t) => {
      let opened = false
      const f = await fixture(
        t,
        () => {
          opened = true
        },
        overrides,
      )
      let secure = false
      f.client.on('secureConnect', () => {
        secure = true
      })
      assert.equal(await f.finished(), '')
      assert.equal(secure, false)
      assert.equal(opened, false)
    })

  await t.test(
    'HELLO comes first, large data is intact and CLOSED reaches the peer',
    opts,
    async (t) => {
      const data = 'R\tvalue\tTitle\n'.repeat(5000) + 'PING\n'
      let received = ''
      const f = await fixture(t, (shell) => {
        shell.write('READY\nOPEN\trelay\n')
        shell.on('data', (buf) => {
          received += buf
          if (received.endsWith('PING\n')) shell.end('PONG\nCLOSED\n')
        })
      })
      await once(f.client, 'secureConnect')
      assert.equal(f.client.authorized, true)
      assert.equal(f.client.getCipher().name, cipher)
      assert.equal(f.client.getProtocol(), 'TLSv1.2')
      f.client.write(data)
      assert.equal(await f.finished(), 'READY\nOPEN\trelay\nPONG\nCLOSED\n')
      assert.equal(received, 'HELLO\tBT\n' + data)
    },
  )

  await t.test('USB preemption closes the radio stream', opts, async (t) => {
    const f = await fixture(t, (shell) => {
      shell.once('data', () => shell.end('BUSY\n'))
    })
    assert.equal(await f.finished(), 'BUSY\n')
  })

  await t.test(
    'a silent peer loses access even when the shell keeps writing',
    opts,
    async (t) => {
      const f = await fixture(t, (shell) => {
        const ticker = setInterval(() => shell.write('RATE\t60\n'), 100)
        t.after(() => clearInterval(ticker))
      })
      assert.match(await f.finished(), /^RATE/)
    },
  )
})
