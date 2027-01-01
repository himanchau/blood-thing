// Optional network adapter. The native child is always in preview mode.
// Forward only the simulator routes, never cookies, credentials or host files.
import { createServer, request } from 'node:http'
import { networkInterfaces } from 'node:os'
import { spawn } from 'node:child_process'
import { setTimeout as delay } from 'node:timers/promises'

const candidates = Object.values(networkInterfaces())
  .flat()
  .filter(
    (a) =>
      a.family === 'IPv4' &&
      !a.internal &&
      /^(192\.168\.|10\.|172\.(1[6-9]|2\d|3[01])\.)/.test(a.address),
  )
const host =
  process.argv[2] || (candidates.length === 1 ? candidates[0].address : '')
if (!candidates.some((a) => a.address === host))
  throw Error('Choose an active private IPv4 interface as the first argument')
const port = 8175
const backend = 8176
const local = 'http://127.0.0.1:' + backend
const child = spawn('./blood_thing', ['127.0.0.1', String(backend)], {
  stdio: 'inherit',
  env: {},
})
const adapter = createServer((req, res) => {
  const reject = (code) => {
    res.writeHead(code)
    res.end()
  }
  if (req.headers.host !== host + ':' + port) return reject(403)
  if (req.method === 'POST') {
    if (
      !['/input', '/inbox'].includes(req.url) ||
      req.headers.origin !== 'http://' + req.headers.host
    )
      return reject(403)
  } else if (
    req.method !== 'GET' ||
    ![
      '/',
      '/boot',
      '/style.css',
      '/icons.js',
      '/renderer/wave.wasm',
      '/ui.js',
      '/device',
      '/views/companion.js',
    ].includes(req.url)
  )
    return reject(404)
  const upstream = request(
    {
      host: '127.0.0.1',
      port: backend,
      method: req.method,
      path: req.url,
      headers: {
        origin: local,
        'content-type': req.headers['content-type'] || '',
        'x-blood-thing': req.headers['x-blood-thing'] || '',
      },
    },
    (reply) => {
      res.writeHead(reply.statusCode, reply.headers)
      reply.pipe(res)
    },
  )
  upstream.on('error', () => (res.headersSent ? res.destroy() : reject(502)))
  req.pipe(upstream)
})
child.on('exit', (code) => {
  adapter.closeAllConnections()
  adapter.close()
  process.exit(code ?? 1)
})
process.on('exit', () => child.kill())
for (const signal of ['SIGINT', 'SIGTERM'])
  process.on(signal, () => process.exit(0))
for (let i = 0; i < 50; i++) {
  await delay(100)
  const boot = await fetch(local + '/boot')
    .then((r) => r.json())
    .catch(() => null)
  if (boot?.preview === true) break
  if (i === 49) throw Error('Native demo did not become ready')
}
adapter.listen(port, host, () =>
  console.log('Dash · http://' + host + ':' + port),
)
