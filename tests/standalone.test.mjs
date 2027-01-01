import { test } from 'node:test'
import assert from 'node:assert/strict'
import {
  mkdtempSync,
  writeFileSync,
  rmSync,
  statSync,
  existsSync,
} from 'node:fs'
import { once } from 'node:events'
import { createConnection } from 'node:net'
import { createInterface } from 'node:readline'
import { spawn, execFileSync } from 'node:child_process'
import { join } from 'node:path'
import { packCatalog } from '../bridge/native.mjs'

const catalog = (first = 'relay') =>
  packCatalog(
    [first, 'mac', 'inbox', 'clock'].map((id) => ({
      menu: { id, name: id },
      index: 0,
      visual: 'presence',
      channels: [{ id: 'test', title: 'Fixture' }],
    })),
    {
      presets: [first, 'mac', 'inbox', 'clock'],
      disabled: [],
      accent: '#ff383d',
      holdMs: 520,
      idleSeconds: 0,
      refreshMs: 5000,
      steps: {},
    },
  ).data

function lines(stream) {
  const it = createInterface({ input: stream })[Symbol.asyncIterator]()
  return async (expected) => {
    for (;;) {
      const { value, done } = await it.next()
      assert.ok(!done, 'EOF waiting for ' + expected)
      if (/^(RATE|PAINTED|FIRST_SWAP)\t/.test(value)) continue
      if (
        expected.startsWith('STATE ') &&
        value.startsWith('STATE ') &&
        value !== expected
      )
        continue
      assert.equal(value, expected)
      return
    }
  }
}

test(
  'standalone accepts trusted local peers, prioritizes BT, restores local state and exits on Back',
  { skip: process.platform === 'win32', timeout: 12000 },
  async (t) => {
    const dir = mkdtempSync('/tmp/blood-shell-')
    const bin = join(dir, 'standalone')
    const socket = join(dir, 'fixture.sock')
    const children = []
    t.after(() => {
      for (const child of children)
        if (child.exitCode === null) child.kill('SIGKILL')
      rmSync(dir, { recursive: true, force: true })
    })
    writeFileSync(
      join(dir, 'blood_wave.h'),
      'uint32_t shell_dash(int32_t,int32_t,int32_t,int32_t,int32_t*,size_t);\n' +
        'uint32_t shell_input(const int32_t*, size_t, int32_t*, size_t);\n',
    )
    writeFileSync(join(dir, 'catalog.tsv'), catalog())
    execFileSync(process.env.CC || 'cc', [
      '-Wall',
      '-Wextra',
      '-Werror',
      '-std=gnu11',
      '-I' + dir,
      'tests/standalone.c',
      '-o',
      bin,
    ])
    function launch(...args) {
      const child = spawn(bin, args, { cwd: dir })
      children.push(child)
      child.stdin.on('error', () => {})
      return { child, line: lines(child.stdout), closed: once(child, 'close') }
    }
    const app = launch('--standalone')
    app.child.stdin.end()
    await app.line('READY')
    await app.line('STATE relay 0 0 0 0 0 1')
    assert.equal(statSync(socket).mode & 0o777, 0o600)
    const usb = launch('--attach')
    await usb.line('READY')
    await usb.line('OPEN\trelay')
    usb.child.stdin.write(
      'S\t1\nC\t1\tsecret\tAgent\tQuestion\tChoice\t\t\t\nD\trelay\t0\t0\t1\tPrev\tNext\tPrivate\tremote\tID\tTitle\t\t\t\t-1\t1\t0\t1\t\t\t\nPING\n',
    )
    await usb.line('CAP\tMEDIA1')
    await usb.line('CAP\tHINTS1')
    await usb.line('CAP\tGRID14')
    await usb.line('CAP\tSTREAM2')
    await usb.line('CAP\tGRID72')
    await usb.line('CAP\tSHELF1')
    await usb.line('CAP\tSHELF2')
    await usb.line('PONG')
    await app.line('STATE relay 1 1 1 1 1 1')
    // A read-only viewer cannot submit commands or displace the bridge.
    const viewer = createConnection(socket)
    viewer.write('HELLO\tVIEW\nQ\n')
    const [pixels] = await once(viewer, 'data')
    assert.ok(pixels.length && pixels.every(n => n === 42))
    viewer.destroy()
    usb.child.stdin.write('PING\n')
    await usb.line('PONG')
    const bt = createConnection(socket)
    const btLine = lines(bt)
    bt.write('HELLO\tBT\nPING\n')
    await usb.line('CLOSED')
    await btLine('READY')
    await btLine('OPEN\trelay')
    await btLine('PONG')
    await app.line('STATE relay 0 0 0 0 0 1')
    const blocked = launch('--attach')
    await blocked.line('BUSY')
    assert.equal((await blocked.closed)[0], 75)
    const force = launch('--attach', '--force-usb')
    await btLine('CLOSED')
    await force.line('READY')
    await force.line('OPEN\trelay')
    force.child.stdin.write(catalog('second') + 'Q\n')
    await force.line('OPEN\tsecond')
    await force.line('CATALOG')
    await force.line('CLOSED')
    const rogue = launch('--attach')
    await rogue.line('READY')
    await rogue.line('OPEN\trelay')
    rogue.child.stdin.write('HELLO\tBT\n')
    await rogue.line('CLOSED')
    const partial = launch('--attach')
    await partial.line('READY')
    partial.child.stdin.end('B\t1\tff383d\t520\t0\t0\t4\nA\tunfinished')
    await partial.line('OPEN\trelay')
    await partial.line('CLOSED')
    const final = launch('--attach')
    await final.line('READY')
    await final.line('OPEN\trelay')
    final.child.stdin.write('PING\n')
    await final.line('PONG')
    app.child.kill('SIGUSR1')
    await final.line('EXITING')
    await final.line('CLOSED')
    assert.equal((await app.closed)[0], 0)
    assert.equal(existsSync(socket), false)
    const original = launch()
    await original.line('OPEN\trelay')
    await original.line('CATALOG')
    await original.line('READY')
    original.child.stdin.end('Q\n')
    await original.line('CLOSED')
    assert.equal((await original.closed)[0], 0)

    const grid = spawn(bin, ['--standalone'], {
      cwd: dir,
      env: { ...process.env, BLOOD_THING_NATIVE: '1' },
    })
    children.push(grid)
    const view = lines(grid.stdout)
    const closed = once(grid, 'close')
    await view('READY')
    await view('VIEW grid relay')
    const bridge = launch('--attach')
    await bridge.line('READY')
    await bridge.line('COVER')
    bridge.child.stdin.write(catalog('second'))
    await bridge.line('COVER')
    await bridge.line('CATALOG')
    await view('VIEW grid second')
    bridge.child.stdin.write('Q\n')
    await bridge.line('CLOSED')
    await view('VIEW grid relay')
    grid.kill('SIGUSR1')
    await view('VIEW settings relay')
    grid.kill('SIGTERM')
    assert.equal((await closed)[0], 0)
  },
)
