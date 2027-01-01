import test from 'node:test'
import assert from 'node:assert/strict'
import { createServer, request } from 'node:http'
import { once } from 'node:events'
import { devices, bridge, hasAmlogicBootDevice } from '../scripts/device.mjs'
import { spawnSync } from 'node:child_process'

test('Device discovery keeps separate device states and serials', () => {
  assert.deepEqual(
    devices(
      'List of devices attached\nabc device usb:2-1 product:superbird\ndef unauthorized\nxyz offline\n',
    ),
    [
      { id: 'abc', state: 'device', usb: true, thing: true },
      { id: 'def', state: 'unauthorized', usb: false, thing: false },
      { id: 'xyz', state: 'offline', usb: false, thing: false },
    ],
  )
})
test('USB bridge allows only inbox operations from its own screen', async (t) => {
  let hits = 0
  async function start(server) {
    server.listen(0, '127.0.0.1')
    await once(server, 'listening')
    t.after(() => server.close())
    return 'http://127.0.0.1:' + server.address().port
  }
  const target = await start(
    createServer((req, res) => {
      hits++
      assert.equal(req.url, '/inbox')
      assert.equal(req.headers.origin, target)
      assert.equal(req.headers['x-blood-thing'], 'dial')
      res.end('{}')
    }),
  )
  const local = await start(bridge(target))
  const post = (path, action, origin = 'http://127.0.0.1:8177') =>
    new Promise((ok, fail) => {
      request(
        local + path,
        {
          method: 'POST',
          headers: {
            host: '127.0.0.1:8177',
            origin,
            'x-blood-thing': 'dial',
            'content-type': 'application/json',
          },
        },
        (res) => {
          res.resume()
          ok(res.statusCode)
        },
      )
        .on('error', fail)
        .end(JSON.stringify({ action }))
    })
  assert.equal(await post('/agent', 'ask'), 404)
  assert.equal(await post('/input', 'press'), 404)
  assert.equal(await post('/inbox', 'answer', 'http://example.com'), 403)
  assert.equal(await post('/inbox', 'demo'), 400)
  assert.equal(await post('/inbox', 'read'), 200)
  assert.equal(await post('/inbox', 'answer'), 200)
  assert.equal(hits, 2)
})
test('Blood MCP advertises the four inbox tools without a running host', () => {
  const messages = [
    {
      id: 1,
      method: 'initialize',
      params: {
        protocolVersion: '2025-11-25',
        capabilities: {},
        clientInfo: { name: 'test', version: '1' },
      },
    },
    { method: 'notifications/initialized' },
    { id: 2, method: 'tools/list', params: {} },
  ]
  const result = spawnSync('./blood_thing', ['mcp', 'Test'], {
    input: messages
      .map((m) => JSON.stringify({ jsonrpc: '2.0', ...m }) + '\n')
      .join(''),
    encoding: 'utf8',
    timeout: 4000,
  })
  assert.equal(result.status, 0, result.stderr)
  const [init, tools] = result.stdout
    .trim()
    .split('\n')
    .map((line) => JSON.parse(line).result)
  assert.equal(init.serverInfo.name, 'blood-thing')
  assert.deepEqual(tools.tools.map((t) => t.name).sort(), [
    'ask',
    'cancel',
    'result',
    'show',
  ])
})

test('Recognize a nameless Amlogic boot device without mixing USB IDs across devices', () => {
  const vendor = '"idVendor" = ' + 0x1b8e
  const product = '"idProduct" = ' + 0xc003
  assert.equal(
    hasAmlogicBootDevice('+-o Device\n' + vendor + '\n' + product),
    true,
  )
  assert.equal(
    hasAmlogicBootDevice('+-o A\n' + vendor + '\n+-o B\n' + product),
    false,
  )
})

test('Only the full USB deck can load the Blood worker and Wasm', async (t) => {
  const start = async (enabled) => {
    const server = bridge(undefined, enabled)
    t.after(() => server.close())
    server.listen(0, '127.0.0.1')
    await once(server, 'listening')
    return (path) =>
      new Promise((resolve, reject) => {
        request(
          {
            hostname: '127.0.0.1',
            port: server.address().port,
            path,
            headers: { host: '127.0.0.1:8177' },
          },
          (res) => {
            const data = []
            res.on('data', (chunk) => data.push(chunk))
            res.on('end', () =>
              resolve({
                status: res.statusCode,
                csp: res.headers['content-security-policy'],
                type: res.headers['content-type'],
                bytes: Buffer.concat(data),
              }),
            )
          },
        )
          .on('error', reject)
          .end()
      })
  }
  const get = await start(true)
  const panel = await start(false)
  const page = await get('/device')
  assert.match(page.bytes.toString(), /data-wave="blood"/)
  assert.doesNotMatch(page.csp, /unsafe-eval/)
  const worker = await get('/renderer/wave.js')
  assert.equal(worker.type, 'text/javascript')
  assert.match(
    worker.csp,
    /default-src 'none'; script-src 'unsafe-eval'; connect-src 'self'/,
  )
  const binary = await get('/renderer/wave.wasm')
  assert.equal(binary.type, 'application/wasm')
  assert.ok(WebAssembly.validate(binary.bytes))
  assert.doesNotMatch(binary.csp, /unsafe-eval/)
  for (const path of [
    '/renderer/wave.blood',
    '/package.lock',
    '/workspace.blood',
    '/apps/agents/app.blood',
    '/renderer/.blood/raw.wasm',
  ]) {
    assert.equal((await get(path)).status, 404)
  }
  for (const path of ['/renderer/wave.js', '/renderer/wave.wasm']) {
    const result = await panel(path)
    assert.equal(result.status, 404)
    assert.doesNotMatch(result.csp, /unsafe-eval/)
  }
})
