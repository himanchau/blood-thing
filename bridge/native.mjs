// The USB process exchanges bounded records over its existing ADB stdio.
// No TCP listener on the Car Thing. Only the Blood host can run live actions.
import { startMirror } from '../apps/video/mirror.mjs'
import { createHash } from 'node:crypto'
import { cover } from '../apps/spotify/artwork.mjs'
import { setTimeout as pause } from 'node:timers/promises'
import { execFileSync } from 'node:child_process'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'

const root = fileURLToPath(new URL('../', import.meta.url))
const host = 'http://127.0.0.1:8174'
const visuals = new Map([
  ['signal', 0],
  ['bars', 0],
  ['orb', 2],
  ['record', 3],
  ['presence', 4],
  ['camera', 5],
  ['sun', 1],
])
const safeId = /^[a-z][a-z0-9-]{0,31}$/
const adapters = new Set(['relay', 'video', 'mac', 'spotify'])
const actions = new Map([
  [1, 'turn'],
  [2, 'press'],
  [3, 'hold'],
  [4, 'back'],
  [9, 'previous'],
  [10, 'next'],
])
function field(value, limit = 240) {
  const s = String(value ?? '').replace(/[\x00-\x1f\x7f]/g, ' ')
  if (Buffer.byteLength(s) > limit)
    throw Error('Display field exceeds ' + limit + ' bytes')
  return s
}
function bounded(value, min, max, name) {
  if (!Number.isInteger(value) || value < min || value > max)
    throw Error(name + ' must be ' + min + '..' + max)
  return value
}
function identifier(value, limit) {
  if (typeof value !== 'string' || !value || value !== field(value, limit))
    throw Error('Invalid display identifier')
  return value
}
const row = (item, step) => [
  identifier(item.id, 100),
  field(item.label),
  field(item.title),
  field(item.subtitle),
  field(item.description),
  field(item.status),
  bounded(item.level ?? -1, -1, 100, 'level'),
  bounded(step ?? item.step ?? 1, 1, 100, 'step'),
  +!!item.on,
  (item.command ? 1 : 0) |
    (item.transport ? 2 : 0) |
    (item.status_hint ? 64 : 0),
  ...[0, 1, 2].map((i) => field(item.metrics?.[i], 72)),
]
function line(...fields) {
  return fields.join('\t') + '\n'
}

export function packCatalog(apps, cfg, strands = 0) {
  bounded(strands, 0, 128, 'BLOOD_THING_STRANDS')
  bounded(cfg.holdMs, 200, 2000, 'holdMs')
  bounded(cfg.idleSeconds, 0, 86400, 'idleSeconds')
  bounded(cfg.refreshMs, 1000, 60000, 'refreshMs')
  if (cfg.dragPixels !== undefined)
    bounded(cfg.dragPixels, 3, 100, 'dragPixels')
  for (const step of Object.values(cfg.steps)) bounded(step, 1, 100, 'step')
  if (new Set(apps.map((a) => a.menu.id)).size !== apps.length)
    throw Error('Duplicate app id')
  if (
    typeof cfg.accent !== 'string' ||
    !/^#[a-f0-9]{6}$/i.test(cfg.accent) ||
    !Array.isArray(cfg.presets) ||
    cfg.presets.length !== 4 ||
    new Set(cfg.presets).size !== 4
  )
    throw Error('Check accent and four presets')
  const installed = new Map(
    apps
      .filter((a) => !cfg.disabled.includes(a.menu.id))
      .map((a) => [a.menu.id, a]),
  )
  const ids = [...new Set([...cfg.presets, ...installed.keys()])]
  if (ids.length > 64) throw Error('Native shell supports up to 64 apps')
  let count = 0
  const records = [
    line(
      'B',
      1,
      cfg.accent.slice(1),
      cfg.holdMs,
      cfg.idleSeconds,
      strands,
      ids.length,
    ),
  ]
  for (const id of ids) {
    const app = installed.get(id)
    if (
      !app ||
      typeof id !== 'string' ||
      !safeId.test(id) ||
      !app.channels.length ||
      app.channels.length > 1024 ||
      !Number.isInteger(app.index) ||
      app.index < 0 ||
      app.index >= app.channels.length
    )
      throw Error('Invalid native app ' + id)
    if (new Set(app.channels.map((c) => c.id)).size !== app.channels.length)
      throw Error('Duplicate channel id in ' + id)
    count += app.channels.length
    if (count > 4096) throw Error('Native catalog exceeds 4096 channels')
    records.push(
      line(
        'A',
        id,
        field(app.menu.name, 62),
        id === 'inbox' ? 6 : (visuals.get(app.visual) ?? 0),
        app.index,
        app.channels.length,
      ),
    )
    for (const channel of app.channels)
      records.push(
        line(
          'R',
          ...row(
            channel,
            Object.hasOwn(cfg.steps, id) ? cfg.steps[id] : undefined,
          ),
        ),
      )
  }
  return { data: records.join('') + line('END'), ids, cfg }
}
export function readCatalog() {
  const cfg = JSON.parse(
    readFileSync(
      process.env.BLOOD_THING_CONFIG || root + 'blood-thing.json',
      'utf8',
    ),
  )
  const apps = JSON.parse(
    execFileSync(root + 'blood_thing', ['catalog'], {
      cwd: root,
      encoding: 'utf8',
      maxBuffer: 16 * 1024 * 1024,
    }),
  )
  return packCatalog(apps, cfg, Number(process.env.BLOOD_THING_STRANDS || 16))
}
export function cardRecord(card) {
  bounded(card.count, 0, 12, 'inbox count')
  const choices = card.choices ?? []
  if (
    !Array.isArray(choices) ||
    choices.length > 4 ||
    !!choices.length !== !!card.count ||
    choices.some((c) => typeof c !== 'string' || !c.trim())
  )
    throw Error('Invalid choices')
  return line(
    'C',
    card.count,
    card.count ? identifier(card.id, 64) : '',
    field(card.source, 32),
    field(card.prompt, 100),
    ...[0, 1, 2, 3].map((i) => field(card.choices?.[i], 36)),
  )
}
async function hostRequest(path, body) {
  const res = await fetch(host + path, {
    method: path === '/boot' ? 'GET' : 'POST',
    headers: {
      origin: host,
      'Content-Type': 'application/json',
      'X-Blood-Thing': 'dial',
    },
    body: JSON.stringify(body),
    signal: AbortSignal.timeout(4500),
    redirect: 'error',
  })
  if (!res.ok) throw Error('Blood host returned ' + res.status)
  return res.json()
}

// Seven 48px or fourteen 36px RGB565 tiles share the existing bounded cover transport.
// Page identity stays stable while the dial moves between those tiles.
function switcherPage(frame) {
  if (frame.app !== 'mac' || !frame.icons?.length) return null
  const icons = frame.icons
  const grid = icons[0]?.length === 3456
  const side = grid ? 36 : 48, cols = 144 / side, stride = side * 2
  if (!Array.isArray(icons) || icons.length > (grid ? 14 : 7))
    throw Error('Invalid app strip')
  const bytes = Buffer.alloc(41472)
  for (const [i, icon] of icons.entries()) {
    if (!icon) continue
    if (typeof icon !== 'string' || icon.length !== side * stride * 4 / 3)
      throw Error('Invalid app icon')
    const tile = Buffer.from(icon, 'base64')
    if (tile.length !== stride * side) throw Error('Invalid app tile')
    const base = Math.floor(i / cols) * side * 288 + (i % cols) * stride
    for (let y = 0; y < side; y++)
      tile.copy(bytes, base + y * 288, y * stride, (y + 1) * stride)
  }
  const id =
    (grid ? 'icons-g-' : 'icons-') + createHash('sha256').update(bytes).digest('hex').slice(0, 24)
  return { id, artwork: id, bytes, volume: icons.indexOf('') + 1 }
}

function frameRecord(frame, seq, catalog, media, hints, page) {
  const count = bounded(frame.count, 1, 1024, 'channel count')
  const index = bounded(frame.index, 0, count - 1, 'channel index')
  const fields = row(frame.item, catalog.cfg.steps[frame.app])
  if (page) {
    if (frame.detail) fields[9] |= 32
    fields[11] = page.volume
    fields[12] = page.id
  }
  if (!hints) fields[9] &= ~64
  if (frame.app === 'spotify' && media)
    fields[9] |=
      (frame.item.dial === 'volume' ? 16 : 0) | (frame.detail ? 32 : 0)
  return line(
    'D',
    frame.app,
    seq,
    index,
    count,
    field(frame.previous),
    field(frame.next),
    field(frame.note),
    ...fields,
  )
}
// Read only the requested adapter. Do not reset its mode or include Inbox.
export async function snapshotRecords(
  catalog,
  app,
  request = hostRequest,
  loadCover = cover,
) {
  if (!catalog.ids.includes(app) || !adapters.has(app))
    throw Error('Choose an installed live adapter')
  const frame = await request('/input', { app, action: 'read' })
  if (!frame.live || frame.app !== app) throw Error('Live app unavailable')
  const page = switcherPage(frame)
  let data = frameRecord(frame, 0, catalog, true, true, page)
  if (page || (app === 'spotify' && frame.item.artwork)) {
    const bytes = page?.bytes ?? (await loadCover(frame.item.artwork))
    if (bytes.length !== 41472) throw Error('Invalid artwork size')
    for (let i = 0; i < bytes.length; i += 1728)
      data += line(
        'ART',
        page?.id ?? frame.item.id,
        i,
        bytes.subarray(i, i + 1728).toString('base64'),
      )
  }
  return data
}

// A physical selection is bound to the exact last published ticket. Do not
// retry actions or forward commands for apps outside the live adapter list.
export function session(
  catalog,
  send,
  request = hostRequest,
  loadCover = cover,
  kind = 'USB',
  capture = startMirror,
) {
  let mirror
  function stopMirror() {
    mirror?.stop()
    mirror = null
  }
  let grid14 = false,
    media = false,
    hints = false,
    artwork,
    batch
  async function publishCover(item, app) {
    const { artwork: url, id } = item
    if (!media || !url) {
      artwork = null
      return
    }
    if (
      artwork?.url === url &&
      artwork.id === id &&
      artwork.generation === generation &&
      !(artwork.retry <= Date.now())
    )
      return
    const job = (artwork = { url, id, generation })
    try {
      const bytes = item.bytes ?? (await loadCover(url))
      if (bytes.length !== 41472) throw Error('Invalid artwork size')
      for (let i = 0; i < bytes.length; i += 1728) {
        if (
          job !== artwork ||
          generation !== job.generation ||
          !online ||
          active !== app
        )
          return
        send(line('ART', id, i, bytes.subarray(i, i + 1728).toString('base64')))
        if (!item.bytes || kind !== 'USB') await pause(item.bytes ? 6 : 24)
      }
    } catch {
      job.retry = Date.now() + 30000
    }
  }
  let active = '',
    generation = 0,
    focusVersion = 0,
    latest,
    online = false,
    minute = -1
  let card,
    serialized = '',
    inboxVersion = 0,
    checking = false,
    waiting = false
  let lastRead = 0,
    busy = 0,
    dialOrigin,
    queue = Promise.resolve()
  function disconnect() {
    stopMirror()
    generation++
    inboxVersion++
    checking = waiting = false
    latest = card = null
    serialized = ''
    lastRead = 0
    if (online) send(line('S', 0))
    online = false
  }
  function publishCard(next) {
    const record = cardRecord(next)
    card = next
    if (record !== serialized) {
      send(record)
      serialized = record
    }
  }
  async function poll() {
    if (checking || waiting) return
    checking = true
    const token = inboxVersion
    const inbox = catalog.ids.includes('inbox')
    try {
      const data = inbox
        ? await request('/inbox', { action: 'read' })
        : await request('/boot')
      if (token !== inboxVersion) return
      if (!online) {
        online = true
        send(line('S', 1))
        if (active) dispatch(active)
      }
      if (inbox) publishCard(data)
    } catch {
      if (token === inboxVersion) disconnect()
    } finally {
      if (token === inboxVersion) checking = false
    }
  }
  async function answer(id, index) {
    if (
      waiting ||
      !online ||
      !id ||
      card?.id !== id ||
      !card.choices?.[index]
    ) {
      send(line('N', 'Check the current question and press again'))
      return
    }
    // A read in flight cannot erase a physical answer or overwrite its reply.
    // The host atomically verifies the ticket again before accepting the index.
    const token = ++inboxVersion
    checking = false
    waiting = true
    card = null
    try {
      const next = await request('/inbox', { action: 'answer', id, index })
      if (token !== inboxVersion) return
      publishCard(next)
      send(
        line(
          'N',
          next.status === 'answered'
            ? 'Answer sent'
            : next.status === 'dismissed'
              ? 'Dismissed'
              : 'Question changed',
        ),
      )
    } catch {
      if (token !== inboxVersion) return
      disconnect()
      send(line('N', 'Check connection before trying again'))
    } finally {
      if (token === inboxVersion) waiting = false
    }
  }
  function publishFrame(frame, seq) {
    const page = switcherPage(frame)
    send(frameRecord(frame, seq, catalog, media, hints, page))
    if (page || frame.app === 'spotify')
      void publishCover(page ?? frame.item, frame.app)
  }
  function dispatch(app, action = 'read', delta = 0, selected = '', seq = 0) {
    if (
      !online ||
      app !== active ||
      !catalog.ids.includes(app) ||
      !adapters.has(app)
    )
      return
    if (action !== 'read' && latest?.live !== true) return
    if (action !== 'read') focusVersion++
    const revision = focusVersion
    // Keep one in-flight write and fold adjacent same-direction turns
    // into its successor. Never combine across an input or track boundary.
    const adjustable =
      app === 'spotify' &&
      action === 'turn' &&
      selected === latest?.item.id &&
      ['volume', 'seek'].includes(latest.item.dial)
    if (
      adjustable &&
      batch?.token === generation &&
      batch.id === selected &&
      batch.delta * delta > 0
    ) {
      batch.delta = Math.max(-100, Math.min(100, batch.delta + delta))
      batch.seq = seq
      return
    }
    batch = null
    if (busy >= 24) {
      send(line('N', 'Host busy'))
      return
    }
    const token = generation
    // A burst of turns can carry the same starting ID until the device
    // receives its final sequence. Never allow an arbitrary ID to turn a
    // volume control or let a queued press activate a different selection.
    const turning = action === 'turn'
    const matched =
      selected === latest?.item?.id ||
      (turning &&
        busy > 0 &&
        dialOrigin?.token === token &&
        dialOrigin.id === selected)
    dialOrigin = turning && matched ? { token, id: selected } : null
    const job = adjustable
      ? (batch = { token, id: selected, delta, seq })
      : null
    busy++
    queue = queue
      .then(async () => {
        if (token !== generation) return
        if (job) {
          if (batch === job) batch = null
          delta = job.delta
          seq = job.seq
        }
        const body = { app, action, delta }
        if (app === 'mac' && grid14) body.grid14 = true
        if (
          (app === 'spotify' || app === 'mac') &&
          action === 'read' &&
          !latest
        )
          body.opening = true
        if (action !== 'read') {
          if (!online || latest?.live !== true || latest.app !== app) return
          if (
            !matched ||
            ((!turning || app === 'video' || app === 'spotify') &&
              latest.item.id !== selected)
          ) {
            // The device discards older sequence numbers. Reissue the last
            // confirmed frame at this sequence so the next press can succeed.
            publishFrame(latest, seq)
            send(line('N', 'State changed · Check the selection'))
            return
          }
          body.live = true
          body.selected = latest.item.id
        }
        try {
          const frame = await request('/input', body)
          if (token !== generation) return
          if (frame.app !== app) throw Error('Unexpected app')
          lastRead = Date.now()
          if (frame.live === true) publishFrame(frame, seq)
          else if (latest?.live) {
            stopMirror()
            artwork = null
            send(line('L', app))
          }
          latest = frame
          if (app === 'mac' && turning && delta && frame.live && !frame.detail &&
              !frame.note && frame.item.command && frame.item.id !== body.selected) {
            setTimeout(() => {
              if (revision === focusVersion && token === generation && latest === frame && !busy)
                dispatch('mac', 'focus', 0, frame.item.id, seq)
            }, 200)
          }
        } catch {
          if (token === generation) {
            stopMirror()
            latest = artwork = null
            send(line('L', app))
            send(line('N', 'Host action unavailable'))
          }
        }
      })
      .finally(() => busy--)
  }
  return {
    dispose() {
      // Discard queued actions and late host responses on transport handover.
      disconnect()
      active = ''
    },
    reset(next) {
      disconnect()
      catalog = next
      active = ''
      minute = -1
      send(next.data)
    },
    tick() {
      const now = new Date()
      const local = now.getHours() * 60 + now.getMinutes()
      if (local !== minute) {
        minute = local
        send(line('T', local))
      }
      void poll()
      if (
        active &&
        online &&
        !busy &&
        Date.now() - lastRead >=
          (active === 'video'
            ? 500
            : active === 'relay'
              ? 900
              : active === 'spotify'
                ? 1200
                : catalog.cfg.refreshMs)
      )
        dispatch(active)
    },
    receive(message) {
      const parts = message.split('\t')
      const [type, id, a, b, c, d] = parts
      if (message === 'MIRROR\tSTOP') stopMirror()
      else if (message === 'MIRROR\tACK') mirror?.ack()
      else if (
        message === 'MIRROR\tSTART' &&
        active === 'video' &&
        online &&
        latest?.live &&
        latest.item.id === 'media'
      ) {
        stopMirror()
        mirror = capture(send, kind)
      } else if (message === 'CAP\tHINTS1') hints = true
      else if (message === 'CAP\tMEDIA1') media = true
      else if (message === 'CAP\tGRID14') grid14 = true
      else if (type === 'COVER' && parts.length === 1) {
        stopMirror()
        generation++
        active = ''
        latest = dialOrigin = null
      } else if (
        type === 'OPEN' &&
        parts.length === 2 &&
        catalog.ids.includes(id)
      ) {
        generation++
        stopMirror()
        active = id
        latest = null
        lastRead = Date.now()
        dispatch(id)
      } else if (
        type === 'EVENT' &&
        parts.length === 6 &&
        id === active &&
        actions.has(+b) &&
        String(+b) === b &&
        /^[1-9][0-9]{0,7}$/.test(a) &&
        +a <= 10000000 &&
        /^-?\d{1,3}$/.test(c) &&
        Math.abs(+c) <= 100 &&
        d
      ) {
        dispatch(id, actions.get(+b), +c, d, +a)
      } else if (type === 'ANSWER' && parts.length === 3 && /^[0-3]$/.test(a))
        void answer(id, +a)
    },
  }
}
