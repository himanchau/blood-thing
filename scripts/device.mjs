// USB readiness and opt-in inbox bridge. No flashing or firmware commands.
import { execFileSync, spawn } from 'node:child_process'
import { existsSync, readFileSync } from 'node:fs'
import { createServer } from 'node:http'
import { setTimeout as delay } from 'node:timers/promises'
import { fileURLToPath } from 'node:url'
import { checkBrowserDisplay, mountDisplay } from './car-thing.mjs'
import { deckAssets, watchDeck } from './deck.mjs'
import { resolve } from 'node:path'

const root = fileURLToPath(new URL('../', import.meta.url))
const adb =
  process.env.ADB ||
  (existsSync(root + '.local/platform-tools/adb')
    ? root + '.local/platform-tools/adb'
    : 'adb')
const host = 'http://127.0.0.1:8174'
const port = 8177
const run = (args) =>
  execFileSync(adb, args, {
    encoding: 'utf8',
    timeout: 18000,
    stdio: ['ignore', 'pipe', 'pipe'],
  }).trim()
export function devices(text) {
  return text
    .split(/\r?\n/)
    .filter((line) => /^\S+\s+(device|unauthorized|offline)\b/.test(line))
    .map((line) => {
      const [id, state] = line.split(/\s+/)
      return {
        id,
        state,
        usb: /\busb:/.test(line),
        thing: /superbird|spotify|car_?thing/i.test(line),
      }
    })
}
// Amlogic USB boot mode can appear without a product name or an ADB serial.
export function hasAmlogicBootDevice(tree) {
  return tree.split(/\+-o /).some((node) => {
    const vendor = node.match(/"idVendor" = (\d+)/)
    const product = node.match(/"idProduct" = (\d+)/)
    return Number(vendor?.[1]) === 0x1b8e && Number(product?.[1]) === 0xc003
  })
}
function usb() {
  if (process.platform !== 'darwin') return
  const tree = execFileSync(
    '/usr/sbin/ioreg',
    ['-p', 'IOUSB', '-l', '-w', '0'],
    { encoding: 'utf8' },
  )
  const names = Array.from(
    tree.matchAll(/"USB Product Name" = "([^"]+)"/g),
    (m) => m[1],
  )
  console.log('Mac USB products ·', names.join(', ') || 'none named')
  return hasAmlogicBootDevice(tree)
}
async function local() {
  const boot = await fetch(host + '/boot', {
    signal: AbortSignal.timeout(1000),
  })
    .then((r) => r.json())
    .catch(() => null)
  if (!boot) return false
  if (!boot.native || boot.preview || !boot.apps.some((a) => a.id === 'inbox'))
    throw Error('Port 8174 needs the local Blood host with Inbox enabled.')
  return true
}
async function ensureHost() {
  if (await local()) return
  const child = spawn(root + 'blood_thing', [], { cwd: root, stdio: 'inherit' })
  child.on('error', () => console.error('Run npm run build first.'))
  process.on('exit', () => child.kill())
  for (const signal of ['SIGTERM', 'SIGINT'])
    process.on(signal, () => process.exit(0))
  for (let i = 0; i < 30; i++) {
    await delay(100)
    if (await local()) return
  }
  throw Error('Could not start blood-thing.')
}
export function bridge(target = host, deck = false) {
  const strands = Number(process.env.BLOOD_THING_STRANDS || 0)
  if (deck && (!Number.isInteger(strands) || strands < 0 || strands > 128))
    throw Error('Choose 0 to 128 for BLOOD_THING_STRANDS')
  const preferred = process.env.BLOOD_THING_RENDERER || 'gl'
  if (deck && !['canvas', 'blood', 'gl'].includes(preferred))
    throw Error('Choose gl, blood or canvas for BLOOD_THING_RENDERER')
  let assets = deck ? deckAssets() : null
  let revision = Date.now().toString()
  let connected = false
  const server = createServer(async (req, res) => {
    const end = (code, data = '', type = 'text/plain') => {
      if (deck) res.setHeader('X-Screen-Version', revision)
      res.writeHead(code, {
        'content-type': type,
        'cache-control': 'no-store',
        'x-frame-options': 'DENY',
        'content-security-policy':
          deck && req.url === '/renderer/wave.js' && code === 200
            ? "default-src 'none'; script-src 'unsafe-eval'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'"
            : "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; object-src 'none'",
      })
      res.end(data)
    }
    const address = req.headers.host
    if (!['127.0.0.1:' + port, 'localhost:' + port].includes(address))
      return end(403)
    if (deck && req.method === 'GET') {
      if (req.url === '/') {
        res.writeHead(302, {
          location: '/device#inbox',
          'cache-control': 'no-store',
        })
        return res.end()
      }
      if (assets.has(req.url)) {
        const [type, data] = assets.get(req.url)
        if (req.url === '/device')
          return end(
            200,
            data.replace(
              '<head>',
              '<head><meta name="deck-version" content="' +
                revision +
                '"' +
                (assets.has('/renderer/wave.wasm')
                  ? ' data-wave="blood" data-renderer="' +
                    preferred +
                    '" data-strands="' +
                    strands +
                    '"'
                  : '') +
                '>',
            ),
            type,
          )
        return end(200, data, type)
      }
      if (req.url === '/boot') {
        try {
          const reply = await fetch(target + '/boot', {
            signal: AbortSignal.timeout(1500),
            redirect: 'error',
          })
          return end(reply.status, await reply.text(), 'application/json')
        } catch {
          return end(502)
        }
      }
    }
    if (req.method === 'GET' && req.url === '/ready.svg')
      return end(
        200,
        '<svg xmlns="http://www.w3.org/2000/svg" width="1" height="1"/>',
        'image/svg+xml',
      )
    if (req.method === 'GET' && (req.url === '/' || req.url === '/panel.js')) {
      const js = req.url === '/panel.js'
      return end(
        200,
        readFileSync(root + 'apps/inbox/panel.' + (js ? 'js' : 'html')),
        js ? 'text/javascript' : 'text/html; charset=utf-8',
      )
    }
    const input = deck && req.url === '/input'
    if (req.method !== 'POST' || (!input && req.url !== '/inbox'))
      return end(404)
    if (
      req.headers.origin !== 'http://' + address ||
      req.headers['x-blood-thing'] !== 'dial' ||
      req.headers['content-type'] !== 'application/json'
    )
      return end(403)
    try {
      let body = ''
      for await (const chunk of req) {
        body += chunk
        if (body.length > 512) return end(413)
      }
      const data = JSON.parse(body)
      if (
        !input &&
        !['read', 'answer', ...(deck ? ['count'] : [])].includes(data?.action)
      )
        return end(400)
      const reply = await fetch(target + (input ? '/input' : '/inbox'), {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-Blood-Thing': 'dial',
          Origin: target,
        },
        body,
        signal: AbortSignal.timeout(1500),
        redirect: 'error',
      })
      const response = await reply.text()
      if (!input && reply.ok && !connected && target === host) {
        connected = true
        server.emit('display')
        console.log('Display connected · Inbox responding')
      }
      end(reply.status, response, 'application/json')
    } catch {
      end(502)
    }
  })
  if (deck)
    watchDeck(server, (next) => {
      assets = next
      revision = Date.now().toString()
      console.log('Display assets updated')
    })
  return server
}
async function main() {
  const [mode = 'ready', serial] = process.argv.slice(2)
  if (!['ready', 'usb', 'panel', 'deck'].includes(mode))
    throw Error('Expected ready, usb, deck or panel')
  await ensureHost()
  console.log('Live inbox · ' + host + '/device#inbox')
  let forward = false
  if (mode !== 'panel') {
    const bootDevice = usb()
    if (bootDevice) {
      console.log(
        'Amlogic USB boot device detected (1b8e:c003). The USB data link works. ADB is unavailable in this mode.',
      )
    }
    const list = devices(run(['devices', '-l']))
    for (const d of list)
      console.log(
        'ADB ·',
        d.id,
        d.state,
        d.thing ? 'Car Thing candidate' : 'verify identity',
      )
    if (mode === 'ready') {
      if (bootDevice && !list.length) return
      console.log(
        list.length
          ? 'For a trusted Car Thing, use npm run usb -- SERIAL'
          : 'No ADB device yet. Check the data cable and firmware, then rerun npm run ready.',
      )
      return
    }
    if (
      !serial ||
      serial.startsWith('-') ||
      !list.some((d) => d.id === serial && d.state === 'device')
    )
      throw Error('Choose an authorized Car Thing serial from npm run ready.')
    console.log(
      run([
        '-s',
        serial,
        'shell',
        'uname -m; cat /sys/class/graphics/fb0/virtual_size 2>/dev/null; cat /proc/bus/input/devices 2>/dev/null | grep -E "N: Name|H: Handlers"; command -v chromium || command -v qt-superbird-app || true',
      ]),
    )
  }
  const onDevice = (...args) => run(['-s', serial, ...args])
  if (mode === 'deck') checkBrowserDisplay(onDevice)
  const server = bridge(host, mode === 'deck')
  await new Promise((ok, fail) =>
    server.once('error', fail).listen(port, '127.0.0.1', ok),
  )
  if (mode === 'usb' || mode === 'deck') {
    const reverse = (...args) => run(['-s', serial, 'reverse', ...args])
    process.on('exit', () => {
      if (forward)
        try {
          reverse('--remove', 'tcp:' + port)
        } catch {}
    })
    for (const sig of ['SIGTERM', 'SIGINT'])
      process.on(sig, () => process.exit(0))
    // During a bridge upgrade a mounted deck can still be polling over USB.
    // Only reuse its tunnel after receiving a live inbox poll.
    let resume = false
    if (mode === 'deck' && process.env.BLOOD_THING_RESUME === '1') {
      const poll = () => {
        resume = true
      }
      server.once('display', poll)
      for (let i = 0; i < 25 && !resume; i++) await delay(100)
      server.off('display', poll)
    }
    if (!resume) reverse('--no-rebind', 'tcp:' + port, 'tcp:' + port)
    forward = true
    if (mode === 'deck') {
      if (!resume) mountDisplay(onDevice)
      // Recreate the tunnel and RAM-only launcher after a normal USB power cycle.
      let state = 'connected'
      let lastFailure = ''
      const timer = setInterval(() => {
        try {
          const current = devices(run(['devices', '-l'])).find(
            (d) => d.id === serial,
          )
          if (current?.state !== 'device') {
            if (state !== 'waiting')
              console.log('USB disconnected · Waiting for the paired Car Thing')
            state = 'waiting'
            forward = false
            return
          }
          if (state === 'connected') return
          checkBrowserDisplay(onDevice)
          if (!forward) {
            reverse('--no-rebind', 'tcp:' + port, 'tcp:' + port)
            forward = true
          }
          mountDisplay(onDevice)
          lastFailure = ''
          state = 'connected'
        } catch (err) {
          if (lastFailure !== err.message)
            console.warn('Reconnecting ·', err.message)
          lastFailure = err.message
        }
      }, 3000)
      server.once('close', () => clearInterval(timer))
    }
  }
  if (mode === 'deck') {
    console.log('Keep this terminal running for USB. Press Ctrl+C to stop.')
    return
  }
  console.log(
    'Open http://127.0.0.1:' +
      port +
      '/ in ' +
      (forward ? 'the device browser' : 'a local browser') +
      '. Press Ctrl+C to stop.',
  )
}
if (
  process.argv[1] &&
  resolve(process.argv[1]) === fileURLToPath(import.meta.url)
)
  main().catch((e) => {
    console.error(e.message)
    process.exit(1)
  })
