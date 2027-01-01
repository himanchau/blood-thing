// A local per-user rendezvous. Only an automatic owner can be asked to
// release its own controls. Never signal a PID discovered outside this client.
import { createConnection, createServer } from 'node:net'
import { createHash } from 'node:crypto'
import { homedir } from 'node:os'
import { join } from 'node:path'
import { mkdirSync, lstatSync, unlinkSync } from 'node:fs'

export function deviceKey(serial) {
  return createHash('sha256').update(serial).digest('hex').slice(0, 16)
}

function address(serial, home) {
  const key = deviceKey(serial)
  if (process.platform === 'win32')
    return '\\\\.\\pipe\\blood-thing-' + deviceKey(home) + '-' + key
  const dir = join(home, '.blood-thing')
  mkdirSync(dir, { recursive: true, mode: 0o700 })
  const info = lstatSync(dir)
  if (!info.isDirectory() || info.uid !== process.getuid() || info.mode & 0o022)
    throw Error('Unsafe native session directory')
  const socket = join(dir, key + '.sock')
  if (Buffer.byteLength(socket) >= 104)
    throw Error('Path to native session directory is too long')
  return socket
}
const busy = () =>
  Object.assign(Error('A native session already owns this Car Thing'), {
    code: 'SESSION_BUSY',
  })

function handover(path, manual) {
  return new Promise((resolve, reject) => {
    const socket = createConnection(path)
    socket.setTimeout(8000, () => socket.destroy(busy()))
    socket.once('connect', () => socket.write(manual ? 'manual' : 'probe'))
    socket.once('data', (data) => {
      socket.destroy()
      if (data.toString() === 'released') resolve()
      else reject(busy())
    })
    socket.once('end', () => reject(busy()))
    socket.once('error', (err) => {
      if (err.code === 'ECONNREFUSED' && process.platform !== 'win32') {
        try {
          const stat = lstatSync(path)
          if (stat.isSocket() && stat.uid === process.getuid()) unlinkSync(path)
          else throw busy()
        } catch (e) {
          if (e.code !== 'ENOENT') return reject(e)
        }
        resolve()
      } else if (err.code === 'ENOENT') resolve()
      else reject(err)
    })
  })
}

// A menu launched after the CLI or login item can follow that owner
// without taking the controls. Only the transport name crosses this socket.
const modes = new Set(['offline', 'USB', 'Bluetooth'])
export function watchMode(serial, onMode, home = homedir()) {
  const socket = createConnection(address(serial, home))
  let buffer = ''
  socket.setEncoding('utf8')
  socket.setTimeout(5000, () => socket.destroy())
  socket.once('connect', () => socket.write('watch'))
  socket.on('data', (chunk) => {
    buffer += chunk
    let end
    while ((end = buffer.indexOf('\n')) >= 0) {
      const mode = buffer.slice(0, end)
      if (!modes.has(mode)) return socket.destroy()
      socket.setTimeout(0)
      onMode(mode)
      buffer = buffer.slice(end + 1)
    }
    if (buffer.length > 9) socket.destroy()
  })
  return socket
}

export async function acquire(serial, automatic = false, home = homedir()) {
  const path = address(serial, home)
  const watchers = new Set()
  let pending,
    mode = 'offline'
  const lease = {
    publish(next) {
      if (!modes.has(next) || mode === next) return
      mode = next
      for (const client of watchers)
        if (!client.write(mode + '\n')) client.destroy()
    },
    stop: null,
    get handedOver() {
      return !!pending
    },
    release() {
      for (const client of watchers) client.end()
      server.close()
      pending?.end('released')
    },
  }
  const server = createServer((socket) => {
    socket.on('error', () => {})
    socket.setTimeout(9000, () => socket.destroy())
    socket.once('data', (data) => {
      if (data.toString() === 'watch' && watchers.size < 8) {
        socket.setTimeout(0)
        watchers.add(socket)
        socket.once('close', () => watchers.delete(socket))
        socket.once('data', () => socket.destroy())
        socket.write(mode + '\n')
        return
      }
      if (!automatic || pending || !lease.stop || data.toString() !== 'manual')
        return socket.end('busy')
      pending = socket
      lease.stop()
    })
  })
  const listen = () =>
    new Promise((resolve, reject) => {
      server.once('error', reject)
      server.listen(path, () => {
        server.off('error', reject)
        resolve()
      })
    })
  try {
    await listen()
  } catch (error) {
    if (error.code !== 'EADDRINUSE') throw error
    await handover(path, !automatic)
    await listen()
  }
  return lease
}
