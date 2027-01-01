// Only synthetic data, only loopback. This build cannot bind to any LAN address.
import test from 'node:test'
import assert from 'node:assert/strict'
import { spawn, execFileSync } from 'node:child_process'
import {
  mkdtempSync,
  mkdirSync,
  rmSync,
  readFileSync,
  writeFileSync,
  existsSync,
  statSync,
} from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { once } from 'node:events'
import { randomBytes } from 'node:crypto'
import { setTimeout as delay } from 'node:timers/promises'
import { createServer } from 'node:net'
import { fileURLToPath } from 'node:url'

test(
  'read-only sharing authenticates before starting the provider and filters to one agent',
  {
    timeout: 22000,
    skip: process.platform !== 'darwin',
  },
  async (t) => {
    const tmp = mkdtempSync(join(tmpdir(), 'dash-share-fixture-'))
    t.after(() => rmSync(tmp, { recursive: true, force: true }))
    const ssl = process.env.OPENSSL_PREFIX || '/opt/homebrew/opt/openssl@3'
    const exe = join(tmp, 'dash-share')
    execFileSync('clang', [
      '-arch',
      'arm64',
      '-fobjc-arc',
      '-O2',
      '-Wall',
      '-Wextra',
      '-Werror',
      '-framework',
      'Foundation',
      '-DDASH_SHARE_FIXTURE',
      '-I' + ssl + '/include',
      fileURLToPath(new URL('./share.m', import.meta.url)),
      ssl + '/lib/libssl.a',
      ssl + '/lib/libcrypto.a',
      '-o',
      exe,
    ])
    const source = join(tmp, 'source'),
      target = join(tmp, 'target')
    for (const folder of [source, target]) mkdirSync(folder, { mode: 0o700 })
    const id = 'agent:' + 'a'.repeat(24)
    const row = {
      id,
      label: 'Codex',
      command: false,
      title: 'Private original session title',
      status: 'Working   ·   Editing files   ·   Project',
      subtitle: 'Branch · main',
      metrics: ['42% context', '16K tokens', '1K / 100K'],
      description: 'Private',
      prompt: 'Private',
    }
    const rows = [
      row,
      { ...row, id: 'agent:' + 'b'.repeat(24) },
      { ...row, command: true, id: 't:one:321' },
    ]
    writeFileSync(
      join(tmp, 'dash-agents'),
      `#!/bin/sh
test "$1" = agents && test "$#" = 1 && test "$DASH_LOCAL_ONLY" = 1 && test "$BLOOD_THING_AGENTS" = 1 || exit 3
: > "$DASH_HOME/ran"
printf '%s' '${JSON.stringify(rows)}'
`,
      { mode: 0o700 },
    )
    const reservation = createServer()
    reservation.listen(0, '127.0.0.1')
    await once(reservation, 'listening')
    const { port } = reservation.address()
    await new Promise((resolve) => reservation.close(resolve))
    const config = {
      host: '127.0.0.1',
      port,
      key: randomBytes(32).toString('hex'),
    }
    const snapshot = join(target, 'remote-agents.json')
    function run(role, config) {
      const server = role === 'serve'
      const folder = server ? source : target
      writeFileSync(
        join(folder, server ? 'share.json' : 'peer.json'),
        JSON.stringify(config),
        { mode: 0o600 },
      )
      const p = spawn(exe, [role], {
        env: { HOME: tmp, DASH_HOME: folder },
        stdio: ['pipe', 'pipe', 'inherit'],
      })
      t.after(() => p.kill())
      p.lines = ''
      p.stdout.on('data', (b) => (p.lines += b))
      return p
    }
    async function until(check, proc) {
      for (let i = 0; i < 100; i++) {
        if (check()) return
        if (proc.exitCode != null) break
        await delay(50)
      }
      assert.fail(
        'Expected helper event. status=' +
          proc.exitCode +
          ' stdout=' +
          proc.lines,
      )
    }
    async function stop(p) {
      const close = once(p, 'close')
      p.stdin.end()
      const [status] = await close
      assert.equal(status, 0)
    }
    for (const bad of [
      { ...config, only: '' },
      { ...config, only: 't:one:34' },
      { ...config, host: '192.168.1.20' },
    ]) {
      const proc = run('serve', bad)
      const [status] = await once(proc, 'close')
      assert.notEqual(status, 0)
    }
    const sender = run('serve', { ...config, only: id })
    await until(() => sender.lines === 'READY\n', sender)
    const wrong = run('receive', {
      ...config,
      key: randomBytes(32).toString('hex'),
    })
    await delay(500)
    await stop(wrong)
    assert.equal(existsSync(join(source, 'ran')), false)
    assert.equal(existsSync(snapshot), false)
    const receiver = run('receive', config)
    await until(() => receiver.lines === 'CONNECTED\n', receiver)
    const original = statSync(snapshot)
    assert.equal(original.mode & 0o777, 0o600)
    assert.ok(original.size <= 65536)
    const records = JSON.parse(readFileSync(snapshot, 'utf8'))
    assert.deepEqual(records, [
      {
        id,
        label: row.label,
        title: 'Project',
        status: row.status,
        subtitle: row.subtitle,
        command: false,
        metrics: row.metrics,
      },
    ])
    await until(() => statSync(snapshot).mtimeMs > original.mtimeMs, receiver)
    await stop(sender)
    await until(() => !existsSync(snapshot), receiver)
    await stop(receiver)
    assert.ok(
      !receiver.lines.includes(config.key) &&
        !sender.lines.includes(config.key),
    )
  },
)
