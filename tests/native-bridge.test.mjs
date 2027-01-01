import { test } from 'node:test'
import assert from 'node:assert/strict'
import { setImmediate as settle } from 'node:timers/promises'
import {
  cardRecord,
  packCatalog,
  session,
  snapshotRecords,
} from '../bridge/native.mjs'

function config() {
  return {
    presets: ['relay', 'mac', 'skydive', 'spotify'],
    disabled: [],
    accent: '#ff383d',
    holdMs: 520,
    idleSeconds: 90,
    refreshMs: 60_000,
    steps: { mac: 2 },
  }
}

function app(id, visual = 'signal') {
  return {
    menu: { id, name: id.toUpperCase() },
    visual,
    index: 0,
    channels: [{ id: 'one', title: 'First' }],
  }
}

function apps() {
  return [
    app('mac', 'bars'),
    app('inbox'),
    app('skydive', 'orb'),
    app('spotify', 'record'),
    app('relay'),
    app('custom'),
  ]
}

const ticket = {
  count: 1,
  id: 'q-1',
  source: 'Codex',
  prompt: 'Which target?',
  choices: ['USB', 'Simulator'],
}

function frame(id, live = true, selected = 'one') {
  return {
    app: id,
    live,
    index: selected === 'one' ? 0 : 1,
    count: 2,
    item: { id: selected, title: selected, command: true },
    previous: 'Prev',
    next: 'Next',
    note: '',
  }
}

// Exercise the real USB record parser and request queue. The host boundary is
// injected so the tests never contact live adapters or answer real questions.
function bridge(reply, cfg = config()) {
  const sent = [],
    calls = []
  const usb = session(
    packCatalog(apps(), cfg),
    (record) => sent.push(record),
    async (path, body) => {
      calls.push({ path, ...body })
      return reply(path, body)
    },
  )
  return {
    ...usb,
    sent,
    calls,
    actions: () => calls.filter(({ action }) => action && action !== 'read'),
    async open(id) {
      usb.receive('OPEN\t' + id)
      await settle()
      usb.tick()
      await settle()
    },
  }
}

test('catalog packs ordered presets, visuals, channel overrides and bounded TSV fields', () => {
  const cfg = config()
  cfg.disabled = ['custom']
  const list = apps()
  list[0].channels[0] = {
    id: 'speaker',
    title: 'Audio\toutput',
    label: 'Left\nRight',
    description: 'Mac\x00volume',
    subtitle: 'Level',
    status: 'OK',
    level: 56,
    step: 9,
    on: true,
    command: true,
    transport: true,
    metrics: ['One', 'Two', 'Three', 'Ignored'],
  }
  const { data, ids } = packCatalog(list, cfg, 128)
  assert.deepEqual(ids, [...cfg.presets, 'inbox'])
  const rows = data.split('\n')
  assert.equal(rows[0], 'B\t1\tff383d\t520\t90\t128\t5')
  assert.deepEqual(
    rows.filter((r) => r.startsWith('A\t')),
    [
      'A\trelay\tRELAY\t0\t0\t1',
      'A\tmac\tMAC\t0\t0\t1',
      'A\tskydive\tSKYDIVE\t2\t0\t1',
      'A\tspotify\tSPOTIFY\t3\t0\t1',
      'A\tinbox\tINBOX\t6\t0\t1',
    ],
  )
  assert.equal(
    rows[4],
    'R\tspeaker\tLeft Right\tAudio output\tLevel\tMac volume\tOK\t56\t2\t1\t3\tOne\tTwo\tThree',
  )
  assert.deepEqual(rows.slice(-2), ['END', ''])
  assert.equal(
    cardRecord(ticket),
    'C\t1\tq-1\tCodex\tWhich target?\tUSB\tSimulator\t\t\n',
  )
})

test('catalog rejects invalid presets, identifiers, bounds and oversized UTF-8 fields', () => {
  const cfg = config()
  for (const strands of [-1, 1.5, 129])
    assert.throws(() => packCatalog(apps(), cfg, strands))
  for (const bad of [
    { disabled: ['mac'] },
    { accent: 'ff383d' },
    { presets: ['mac', 'relay', 'mac', 'spotify'] },
  ])
    assert.throws(() => packCatalog(apps(), { ...cfg, ...bad }))
  for (const id of ['bad/id', 'A', 'a'.repeat(33), 'x\nEND'])
    assert.throws(() => packCatalog([...apps(), app(id)], cfg))
  const oversized = apps()
  oversized[0].channels[0].title = 'é'.repeat(121)
  assert.throws(() => packCatalog(oversized, cfg))
  assert.throws(() => cardRecord({ ...ticket, choices: ['é'.repeat(19)] }))
  const full = apps()
  for (const a of full.slice(0, 4))
    a.channels = Array.from({ length: 1024 }, (_, i) => ({ id: 'c' + i }))
  assert.throws(() => packCatalog(full, cfg))
  const crowded = Array.from({ length: 59 }, (_, i) => app('extra-' + i))
  assert.throws(() => packCatalog([...apps(), ...crowded], cfg))
})

test('MCP answers bind to the last published ticket and an existing choice exactly once', async () => {
  const answer = Promise.withResolvers()
  let card = ticket
  const usb = bridge((_, body) =>
    body.action === 'read' ? card : answer.promise,
  )
  usb.tick()
  await settle()
  usb.tick()
  await settle()
  assert.equal(usb.sent.filter((s) => s === cardRecord(ticket)).length, 1)
  card = { ...ticket, id: 'q-2' }
  usb.tick()
  await settle()
  for (const event of [
    'q-1\t1',
    'q-2\t2',
    'q-2\t-1',
    'q-2\t4',
    'q-2\t01',
    'q-2\t',
  ])
    usb.receive('ANSWER\t' + event)
  assert.deepEqual(usb.actions(), [])
  usb.receive('ANSWER\tq-2\t1')
  usb.receive('ANSWER\tq-2\t0')
  answer.resolve({ count: 0, id: '', choices: [], status: 'answered' })
  await settle()
  usb.receive('ANSWER\tq-2\t1')
  assert.deepEqual(usb.actions(), [
    { path: '/inbox', action: 'answer', id: 'q-2', index: 1 },
  ])
  assert.ok(usb.sent.includes('N\tAnswer sent\n'))
})

test('uninstalled names, local apps and forged selections never reach live actions', async () => {
  const usb = bridge((path, body) =>
    path === '/inbox' ? ticket : frame(body.app),
  )
  await usb.open('custom')
  for (const id of [
    'custom',
    'unknown',
    'constructor',
    'Spotify',
    'relay/other',
  ]) {
    usb.receive('OPEN\t' + id)
    usb.receive('EVENT\t' + id + '\t1\t2\t0\tone')
  }
  await settle()
  assert.equal(usb.calls.filter((c) => c.path === '/input').length, 0)
  await usb.open('relay')
  for (const message of [
    'mac\t1\t2\t0\tone',
    'relay\t2\t2\t0\tother',
    'relay\t3\t99\t0\tone',
    'relay\t4\t1\t101\tone',
  ])
    usb.receive('EVENT\t' + message)
  await settle()
  assert.deepEqual(usb.actions(), [])
  usb.receive('EVENT\trelay\t5\t2\t0\tone')
  await settle()
  assert.deepEqual(usb.actions(), [
    {
      path: '/input',
      app: 'relay',
      action: 'press',
      delta: 0,
      live: true,
      selected: 'one',
    },
  ])
  assert.ok(usb.sent.some((s) => s.startsWith('D\trelay\t5\t0\t2\t')))
})

test('a demo frame cannot run a command, and obsolete live reads cannot supersede it', async () => {
  const old = Promise.withResolvers()
  const usb = bridge((path, body) => {
    if (path === '/inbox') return ticket
    return body.app === 'relay' ? old.promise : frame(body.app, false)
  })
  usb.tick()
  await settle()
  usb.receive('OPEN\trelay')
  await settle()
  usb.receive('OPEN\tmac')
  old.resolve(frame('relay'))
  await settle()
  usb.tick()
  await settle()
  usb.receive('EVENT\tmac\t1\t2\t0\tone')
  await settle()
  assert.deepEqual(usb.actions(), [])
  assert.equal(
    usb.sent.some((s) => s.startsWith('D\t')),
    false,
  )
})

test('queued presses are checked against the selection returned by the preceding turn', async () => {
  const turned = Promise.withResolvers()
  const usb = bridge((path, body) => {
    if (path === '/inbox') return ticket
    return body.action === 'turn' ? turned.promise : frame(body.app)
  })
  await usb.open('relay')
  usb.receive('EVENT\trelay\t1\t1\t1\tone')
  usb.receive('EVENT\trelay\t2\t2\t0\tone')
  await settle()
  turned.resolve(frame('relay', true, 'two'))
  await settle()
  assert.deepEqual(
    usb.actions().map((c) => c.action),
    ['turn'],
  )
  assert.ok(usb.sent.some((s) => s.startsWith('D\trelay\t2\t1\t2\t')))
  assert.ok(usb.sent.some((s) => s.includes('Check the selection')))
  usb.receive('EVENT\trelay\t3\t2\t0\ttwo')
  await settle()
  assert.equal(usb.actions()[1].selected, 'two')
})

test('losing the host blocks both MCP answers and live commands until fresh state arrives', async () => {
  let available = true
  const usb = bridge((path, body) => {
    if (!available) throw Error('host offline')
    return path === '/inbox' ? ticket : frame(body.app)
  })
  await usb.open('relay')
  available = false
  usb.tick()
  await settle()
  assert.ok(usb.sent.includes('S\t0\n'))
  usb.receive('ANSWER\tq-1\t0')
  usb.receive('EVENT\trelay\t1\t2\t0\tone')
  await settle()
  assert.deepEqual(usb.actions(), [])
  available = true
  usb.tick()
  await settle()
  assert.equal(usb.calls.filter((c) => c.path === '/input').length, 2)
  usb.receive('EVENT\trelay\t2\t2\t0\tone')
  await settle()
  assert.equal(usb.actions().length, 1)
})

test('a catalog reset while an answer is pending discards the previous response', async () => {
  const answer = Promise.withResolvers()
  const usb = bridge((_, body) =>
    body.action === 'read' ? ticket : answer.promise,
  )
  usb.tick()
  await settle()
  usb.receive('ANSWER\tq-1\t0')
  usb.reset(packCatalog(apps(), { ...config(), disabled: ['inbox'] }))
  const boundary = usb.sent.length
  answer.resolve({ ...ticket, id: 'q-2', status: 'answered' })
  await settle()
  assert.equal(
    usb.sent.slice(boundary).some((s) => s.startsWith('C\t')),
    false,
  )
  usb.receive('ANSWER\tq-2\t0')
  assert.equal(usb.actions().length, 1)
})

test('the disabled inbox uses a boot heartbeat without silencing live apps', async () => {
  const usb = bridge(
    (path, body) => (path === '/boot' ? {} : frame(body.app)),
    { ...config(), disabled: ['inbox'] },
  )
  await usb.open('mac')
  usb.receive('EVENT\tmac\t1\t2\t0\tone')
  await settle()
  assert.deepEqual(
    usb.calls.map((c) => c.path),
    ['/boot', '/input', '/input'],
  )
  assert.equal(usb.actions()[0].selected, 'one')
  assert.equal(
    usb.sent.some((s) => s.startsWith('C\t')),
    false,
  )
})

test('an answer during polling takes priority and an older poll cannot restore the ticket', async () => {
  const pending = Promise.withResolvers()
  let reads = 0
  const usb = bridge((_, body) => {
    if (body.action === 'answer')
      return { count: 0, choices: [], status: 'answered' }
    return ++reads === 1 ? ticket : pending.promise
  })
  usb.tick()
  await settle()
  usb.tick()
  usb.receive('ANSWER\tq-1\t0')
  await settle()
  assert.equal(usb.actions().length, 1)
  pending.resolve(ticket)
  await settle()
  usb.receive('ANSWER\tq-1\t0')
  assert.equal(usb.actions().length, 1)
  assert.equal(usb.sent.filter((s) => s === cardRecord(ticket)).length, 1)
})

test('disconnect discards a delayed frame and queued events before a fresh read', async () => {
  let available = true
  const old = Promise.withResolvers()
  const refreshed = Promise.withResolvers()
  let reads = 0
  const usb = bridge((path, body) => {
    if (path === '/inbox') {
      if (!available) throw Error('host offline')
      return ticket
    }
    if (body.action === 'read')
      return ++reads === 1 ? frame('mac') : refreshed.promise
    return old.promise
  })
  await usb.open('mac')
  usb.receive('EVENT\tmac\t1\t1\t1\tone')
  usb.receive('EVENT\tmac\t2\t2\t0\tone')
  await settle()
  available = false
  usb.tick()
  await settle()
  const boundary = usb.sent.length
  available = true
  usb.tick()
  await settle()
  old.resolve(frame('mac', true, 'obsolete'))
  await settle()
  usb.receive('EVENT\tmac\t3\t2\t0\tone')
  refreshed.resolve(frame('mac', true, 'two'))
  await settle()
  assert.ok(!usb.sent.slice(boundary).some((s) => s.includes('obsolete')))
  assert.deepEqual(
    usb.actions().map((c) => c.action),
    ['turn'],
  )
  assert.ok(
    usb.sent.slice(boundary).some((s) => s.startsWith('D\tmac\t0\t1\t')),
  )
})

test('local time is emitted once per minute, including rollover at midnight', async (t) => {
  const now = new Date(2026, 0, 10, 23, 59, 55)
  t.mock.timers.enable({ apis: ['Date'], now })
  const usb = bridge(() => ticket)
  usb.tick()
  await settle()
  t.mock.timers.tick(4000)
  usb.tick()
  await settle()
  t.mock.timers.tick(1000)
  usb.tick()
  await settle()
  assert.deepEqual(
    usb.sent.filter((s) => s.startsWith('T\t')),
    ['T\t1439\n', 'T\t0\n'],
  )
})

test('catalog rejects invalid numeric configuration, duplicate IDs and record separators', () => {
  for (const bad of [
    { holdMs: '400\nEND' },
    { holdMs: 2001 },
    { idleSeconds: -1 },
    { idleSeconds: 86401 },
    { refreshMs: 0 },
    { refreshMs: 60000.5 },
    { dragPixels: 1 },
    { steps: { mac: NaN } },
  ])
    assert.throws(() => packCatalog(apps(), { ...config(), ...bad }))
  const invalid = apps()
  invalid[0].channels[0].level = '20\t3'
  assert.throws(() => packCatalog(invalid, config()))
  assert.throws(() => packCatalog([...apps(), app('mac')], config()))
  const duplicated = apps()
  duplicated[0].channels.push({ id: 'one' })
  assert.throws(() => packCatalog(duplicated, config()))
  assert.throws(() => cardRecord({ ...ticket, count: '1\t2' }))
})

test('a burst of turns follows the host cursor while forged turn IDs are refused', async () => {
  const second = Promise.withResolvers()
  let turns = 0
  const usb = bridge((path, body) => {
    if (path === '/inbox') return ticket
    if (body.action !== 'turn') return frame(body.app)
    if (++turns === 2) return second.promise
    return frame(body.app, true, 'two')
  })
  await usb.open('mac')
  usb.receive('EVENT\tmac\t1\t1\t1\tforged')
  await settle()
  assert.deepEqual(usb.actions(), [])
  usb.receive('EVENT\tmac\t2\t1\t1\tone')
  usb.receive('EVENT\tmac\t3\t1\t1\tone')
  await settle()
  usb.receive('EVENT\tmac\t4\t1\t1\tone')
  second.resolve(frame('mac'))
  await settle()
  assert.deepEqual(
    usb.actions().map((a) => a.selected),
    ['one', 'two', 'one'],
  )
  assert.ok(usb.sent.some((s) => s.startsWith('D\tmac\t4\t1\t2\t')))
})

test('covering an app drops any pending remote frame and prevents further actions', async () => {
  const deferred = Promise.withResolvers()
  const usb = bridge(async (path, body) =>
    path === '/inbox'
      ? ticket
      : body.action === 'read'
        ? frame('relay')
        : deferred.promise,
  )
  await usb.open('relay')
  usb.receive('EVENT\trelay\t1\t1\t1\tone')
  await settle()
  const at = usb.sent.length
  usb.receive('COVER')
  usb.receive('EVENT\trelay\t2\t2\t0\tone')
  deferred.resolve(frame('relay', true, 'two'))
  await settle()
  assert.equal(usb.actions().length, 1)
  assert(!usb.sent.slice(at).some((s) => s.startsWith('D\t')))
})

test('Spotify folds a burst into the newest sequence and preserves press ordering', async () => {
  const slow = Promise.withResolvers()
  const usb = bridge(async (path, body) => {
    if (path === '/inbox') return ticket
    if (body.action === 'turn' && body.delta === 1) await slow.promise
    const f = frame('spotify')
    Object.assign(f.item, {
      command: false,
      transport: true,
      dial: 'volume',
      level: 50,
    })
    return f
  })
  usb.receive('CAP\tMEDIA1')
  await usb.open('spotify')
  usb.receive('EVENT\tspotify\t1\t1\t1\tone')
  await settle()
  for (let i = 2; i <= 18; i++)
    usb.receive('EVENT\tspotify\t' + i + '\t1\t1\tone')
  usb.receive('EVENT\tspotify\t19\t2\t0\tone')
  slow.resolve()
  await settle()
  assert.deepEqual(
    usb.actions().map((a) => [a.action, a.delta]),
    [
      ['turn', 1],
      ['turn', 17],
      ['press', 0],
    ],
  )
  assert.ok(
    usb.sent.some(
      (s) => s.startsWith('D\tspotify\t18\t') && s.includes('\t18\t\t\t'),
    ),
  )
})
test('media transfer requires capability and cancels on app switch', async () => {
  const sent = []
  const f = frame('spotify')
  Object.assign(f.item, { transport: true, artwork: 'mock' })
  const usb = session(
    packCatalog(apps(), config()),
    (s) => sent.push(s),
    async (p) => (p === '/inbox' ? ticket : f),
    async () => Buffer.alloc(41472),
  )
  usb.receive('OPEN\tspotify')
  usb.tick()
  await settle()
  assert.equal(
    sent.some((s) => s.startsWith('ART')),
    false,
  )
  usb.receive('CAP\tMEDIA1')
  usb.receive('OPEN\tspotify')
  await settle()
  assert.equal(sent.filter((s) => s.startsWith('ART\tone\t0\t')).length, 1)
  usb.receive('COVER')
  await new Promise((r) => setTimeout(r, 60))
  assert.equal(sent.filter((s) => s.startsWith('ART')).length, 1)
})

test('scrubbing opens in the default mode and merges turns without crossing a hold', async () => {
  const usb = bridge(async (path, body) => {
    if (path === '/inbox') return ticket
    const f = frame('spotify')
    Object.assign(f.item, {
      transport: true,
      dial: 'seek',
      level: 42,
      command: false,
    })
    return f
  })
  await usb.open('spotify')
  assert.ok(usb.calls.some((c) => c.app === 'spotify' && c.opening === true))
  usb.receive('EVENT\tspotify\t1\t1\t1\tone')
  usb.receive('EVENT\tspotify\t2\t1\t2\tone')
  usb.receive('EVENT\tspotify\t3\t3\t0\tone')
  usb.receive('EVENT\tspotify\t4\t1\t1\tone')
  await settle()
  assert.deepEqual(
    usb.actions().map((a) => [a.action, a.delta]),
    [
      ['turn', 3],
      ['hold', 0],
      ['turn', 1],
    ],
  )
})
test('GPU snapshot reads only the requested item and encodes a complete cover', async () => {
  const catalog = packCatalog(apps(), config())
  const f = frame('spotify')
  Object.assign(f.item, {
    transport: true,
    command: false,
    dial: 'volume',
    artwork: 'mock',
  })
  f.detail = true
  const data = await snapshotRecords(
    catalog,
    'spotify',
    async (path, body) => {
      assert.equal(path, '/input')
      assert.deepEqual(body, { app: 'spotify', action: 'read' })
      return f
    },
    async () => Buffer.alloc(41472),
  )
  const lines = data.trim().split('\n')
  assert.equal(lines.length, 25)
  assert.equal(lines[0].split('\t')[17], '50')
  assert.ok(lines[24].startsWith('ART\tone\t39744\t'))
  await assert.rejects(snapshotRecords(catalog, 'inbox'), /live adapter/)
})

test('the native bridge marks temporary guidance separately from live status', async () => {
  const f = frame('spotify')
  Object.assign(f.item, {
    command: false,
    transport: true,
    dial: 'seek',
    status: 'Turn to scrub',
    status_hint: true,
  })
  const link = bridge(async (p) => (p === '/inbox' ? ticket : f))
  await link.open('spotify')
  const flags = () =>
    Number(link.sent.findLast((line) => line.startsWith('D\t')).split('\t')[17])
  assert.equal(flags(), 2)
  link.receive('CAP\tHINTS1')
  link.receive('OPEN\tspotify')
  await settle()
  assert.equal(flags(), 66)
  f.item.status = 'Connection unavailable'
  f.item.status_hint = false
  link.receive('OPEN\tspotify')
  await settle()
  assert.equal(flags(), 2)
})

test('Switcher focuses only the settled app and cancels when covered or on volume', async () => {
  let id = 'one'
  const usb = bridge((path, body) => {
    if (path === '/inbox') return ticket
    if (body.action === 'turn') id = id === 'one' ? 'two' : 'one'
    if (body.delta === 2) id = 'sound'
    const state = frame('mac', true, id)
    if (id === 'sound') state.item.command = false
    return state
  })
  await usb.open('mac')
  const wait = () => new Promise((resolve) => setTimeout(resolve, 270))
  const focused = () => usb.actions().filter((a) => a.action === 'focus').map((a) => a.selected)
  usb.receive('EVENT\tmac\t1\t1\t1\tone')
  await settle()
  usb.receive('EVENT\tmac\t2\t1\t1\ttwo')
  await settle()
  assert.deepEqual(focused(), [])
  await wait()
  assert.deepEqual(focused(), ['one'])
  usb.receive('EVENT\tmac\t3\t1\t2\tone')
  await wait()
  usb.receive('EVENT\tmac\t4\t1\t1\tsound')
  await settle()
  usb.receive('COVER')
  await wait()
  assert.deepEqual(focused(), ['one'])
  usb.dispose()
})

test('Switcher negotiates the second row and reuses unchanged page pixels', async () => {
  const grid = Array.from({ length: 14 }, (_, i) =>
    Buffer.alloc(36 * 36 * 2, i + 1).toString('base64'),
  )
  const legacy = Buffer.alloc(48 * 48 * 2, 1).toString('base64')
  const usb = bridge((path, body) => {
    if (path === '/inbox') return ticket
    const icons = body.grid14 ? grid : Array(7).fill(legacy)
    const selected = body.action === 'press' ? 'last' : 'one'
    const state = frame('mac', true, selected)
    return { ...state, count: 14, index: selected === 'last' ? 13 : 0, icons }
  })
  const blocks = () => usb.sent.filter((s) => s.startsWith('ART\ticons-g-'))
  usb.receive('CAP\tMEDIA1')
  await usb.open('mac')
  assert.equal(blocks().length, 0)
  assert.equal(usb.sent.filter((s) => s.startsWith('ART\ticons-')).length, 24)
  usb.receive('CAP\tGRID14')
  await usb.open('mac')
  assert.equal(blocks().length, 24)
  const page = Buffer.concat(blocks().map((s) => Buffer.from(s.split('\t')[3], 'base64')))
  assert.equal(page.length, 41472)
  assert.equal(page[2 * (108 * 144 + 36)], 14)
  usb.receive('EVENT\tmac\t1\t2\t13\tone')
  await settle()
  const [press] = usb.actions()
  assert.equal(press.grid14, true)
  assert.equal(press.delta, 13)
  assert.equal(blocks().length, 24)
  assert.ok(usb.sent.some((s) => s.startsWith('D\tmac\t1\t13\t14\t')))
  usb.dispose()
})
