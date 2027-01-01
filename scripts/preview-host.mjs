import { spawn } from 'node:child_process'
import { once } from 'node:events'
import { createServer } from 'node:net'
import { setTimeout as sleep } from 'node:timers/promises'
import { fileURLToPath } from 'node:url'

// An explicit address selects Blood's preview mode, even on loopback.
// Tests and benchmarks never reuse the live bridge's host or adapter flags.
export async function previewHost(config) {
  const ip = '127.0.0.1'
  const socket = createServer().listen(0, ip)
  await once(socket, 'listening')
  const { port } = socket.address()
  await new Promise((resolve) => socket.close(resolve))
  const url = 'http://' + ip + ':' + port
  const child = spawn(
    fileURLToPath(new URL('../blood_thing', import.meta.url)),
    [ip, String(port)],
    {
      cwd: new URL('../', import.meta.url),
      env: config ? { BLOOD_THING_CONFIG: config } : {},
      stdio: 'ignore',
    },
  )
  const stop = () => child.kill()
  const headers = {
    origin: url,
    'content-type': 'application/json',
    'x-blood-thing': 'dial',
  }
  async function input(event) {
    const res = await fetch(url + '/input', {
      method: 'POST',
      headers,
      body: JSON.stringify(event),
    })
    if (!res.ok) throw Error('Blood /input returned ' + res.status)
    return res.json()
  }
  try {
    await once(child, 'spawn')
    for (let attempt = 0; attempt < 100; attempt++) {
      if (child.exitCode !== null || child.signalCode) break
      const response = await fetch(url + '/boot', {
        signal: AbortSignal.timeout(500),
      }).catch(() => null)
      if (response?.ok) {
        const boot = await response.json()
        if (!boot.native || !boot.preview)
          throw Error('Expected an isolated Blood preview')
        return { url, headers, boot, input, stop }
      }
      await sleep(20)
    }
    throw Error('Blood preview did not start')
  } catch (error) {
    stop()
    throw error
  }
}
