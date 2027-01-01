import test from 'node:test'
import assert from 'node:assert/strict'
import { Duplex } from 'node:stream'
import { setImmediate as flush } from 'node:timers/promises'
import { connections, credentials, fingerprint } from '../bridge/links.mjs'
import { mkdtempSync, writeFileSync, rmSync, chmodSync } from 'node:fs'
import { join } from 'node:path'
import { tmpdir } from 'node:os'

function peer() {
  const writes = []
  const stream = new Duplex({
    read() {},
    write(data, encoding, done) {
      writes.push(data.toString())
      done()
    },
  })
  return {
    stream,
    writes,
    send(value) {
      stream.push(value)
    },
  }
}
function setup(t) {
  const usb = [],
    bt = [],
    modes = [],
    messages = []
  let now = 10000
  const open = (arr) => () => {
    const p = peer()
    arr.push(p)
    return p.stream
  }
  const links = connections({
    usb: open(usb),
    bluetooth: open(bt),
    clock: () => now,
    catalog: () => ({
      ids: ['relay'],
      cfg: { refreshMs: 1000 },
      data: 'B\t1\nEND\n',
    }),
    monitor: () => () => {},
    log: () => {},
    onMode: (mode) => modes.push(mode),
    request: async (path, body) => {
      messages.push([path, body])
      return { app: 'relay', live: false }
    },
  })
  t.after(() => links.stop())
  return {
    usb,
    bt,
    messages,
    modes,
    links,
    advance: (n) => {
      now += n
      links.step()
    },
  }
}
test('USB carries the session while Bluetooth connects and resumes when wireless drops', async (t) => {
  const { links, usb, bt, advance, modes } = setup(t)
  links.step()
  usb[0].send('READY\nOPEN\trelay\n')
  await flush()
  assert.equal(links.mode(), 'USB')
  assert.ok(usb[0].writes.includes('B\t1\nEND\n'))
  bt[0].send('REA')
  await flush()
  assert.equal(links.mode(), 'USB')
  bt[0].send('DY\nOPEN\trelay\n')
  await flush()
  assert.equal(links.mode(), 'Bluetooth')
  assert.ok(usb[0].stream.destroyed)
  advance(4200)
  assert.ok(bt[0].writes.includes('PING\n'))
  bt[0].send('PONG\n')
  await flush()
  advance(9000)
  assert.equal(links.mode(), 'Bluetooth')
  bt[0].stream.destroy()
  await flush()
  advance(1)
  usb[1].send('READY\r\n')
  await flush()
  assert.equal(links.mode(), 'USB')
  usb[1].send('EXITING\nCLOSED\n')
  await links.done
  advance(20000)
  assert.deepEqual(modes, ['USB', 'Bluetooth', 'offline', 'USB', 'offline'])
  assert.equal(usb.length, 2)
})
test('an unauthenticated or stalled candidate cannot issue live requests', async (t) => {
  const { links, usb, bt, advance, messages } = setup(t)
  links.step()
  bt[0].send('OPEN\trelay\nANSWER\t1\t1\n')
  usb[0].send('a'.repeat(4097))
  await flush()
  assert.deepEqual(messages, [])
  advance(12000)
  assert.equal(links.mode(), 'offline')
  assert.ok(bt[0].stream.destroyed)
  assert.ok(usb[0].stream.destroyed)
})
test('expired heartbeats close the active transport', async (t) => {
  const { links, bt, advance } = setup(t)
  links.step()
  bt[0].send('READY\n')
  await flush()
  advance(13000)
  assert.equal(links.mode(), 'offline')
  assert.ok(bt[0].stream.destroyed)
})
test('credentials are tied to the paired USB identity and private file permissions', (t) => {
  const dir = mkdtempSync(join(tmpdir(), 'keys-'))
  t.after(() => rmSync(dir, { recursive: true, force: true }))
  const file = join(dir, 'radio.json')
  const data = {
    unit: fingerprint('unit-one'),
    address: '12:34:56:78:9a:bc',
    key: '01'.repeat(32),
  }
  writeFileSync(file, JSON.stringify(data), { mode: 0o600 })
  assert.equal(credentials('unit-one', file).key.length, 32)
  assert.throws(() => credentials('unit-two', file))
  if (process.platform !== 'win32') {
    chmodSync(file, 0o644)
    assert.throws(() => credentials('unit-one', file))
  }
})

test('the app grid suspends reads on the active transport', async (t) => {
  const { links, usb, messages, advance } = setup(t)
  links.step()
  usb[0].send('READY\nOPEN\trelay\n')
  await flush()
  const reads = () => messages.filter(([path]) => path === '/input').length
  const before = reads()
  assert.ok(before > 0)
  usb[0].send('COVER\n')
  await flush()
  advance(2000)
  await flush()
  assert.equal(reads(), before)
  usb[0].send('OPEN\trelay\n')
  await flush()
  assert.equal(reads(), before + 1)
})
