// An attached deck owns its own renderer and controls. This computer may go
// away at any time. Every new transport gets a fresh, independent host session.
import { spawn } from 'node:child_process'
import { Duplex } from 'node:stream'
import { createHash } from 'node:crypto'
import { connect } from 'node:tls'
import { readFileSync, lstatSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { session } from './native.mjs'

const root = fileURLToPath(new URL('../', import.meta.url))
const cipher = 'PSK-AES256-GCM-SHA384'
const radioFile = root + '.local/radio.json'

export const fingerprint = (serial) =>
  createHash('sha256').update(serial).digest('hex')

export function installed(serial) {
  try {
    return (
      readFileSync(root + '.local/standalone', 'utf8').trim() ===
      fingerprint(serial)
    )
  } catch {
    return false
  }
}

export function credentials(serial, path = radioFile) {
  try {
    const info = lstatSync(path)
    if (
      !info.isFile() ||
      info.size > 4096 ||
      (process.platform !== 'win32' &&
        (info.uid !== process.getuid() || info.mode & 0o077))
    )
      throw Error('Unsafe Bluetooth credentials')
    const data = JSON.parse(readFileSync(path, 'utf8'))
    if (
      data.unit !== fingerprint(serial) ||
      !/^(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}$/.test(data.address) ||
      !/^[0-9a-f]{64}$/.test(data.key)
    )
      throw Error('Incorrect Bluetooth credentials')
    return { ...data, key: Buffer.from(data.key, 'hex') }
  } catch (err) {
    if (err.code !== 'ENOENT')
      throw Error('Check the Bluetooth pairing and private file permissions')
    return null
  }
}

function pipe(program, args, env) {
  const child = spawn(program, args, {
    cwd: root,
    env,
    stdio: ['pipe', 'pipe', 'ignore'],
    windowsHide: true,
  })
  const stream = Duplex.from({ readable: child.stdout, writable: child.stdin })
  child.on('error', () => stream.destroy())
  child.on('exit', () => stream.destroy())
  stream.on('close', () => {
    if (child.exitCode === null) child.kill()
  })
  stream.on('error', () => {})
  return stream
}

export function secure(stream, key) {
  if (!Buffer.isBuffer(key) || key.length !== 32) throw Error('Invalid pairing')
  const tls = connect({
    socket: stream,
    rejectUnauthorized: true,
    ciphers: cipher,
    minVersion: 'TLSv1.2',
    maxVersion: 'TLSv1.2',
    pskCallback: () => ({ psk: key, identity: 'blood-thing-v1' }),
    // The sole allowed suite uses a provisioned PSK instead of certificates.
    checkServerIdentity: () => undefined,
  })
  tls.once('secureConnect', () => {
    if (!tls.authorized || tls.getCipher()?.name !== cipher) tls.destroy()
  })
  tls.on('close', () => stream.destroy())
  return tls
}

export function wireless(config) {
  const mac = process.platform === 'darwin'
  const stream = pipe(
    mac ? root + '.local/rfcomm-mac' : config.python,
    mac ? [] : ['-I', '-B', root + 'bridge/rfcomm.py'],
    { ...process.env, BLOOD_THING_RADIO_ADDRESS: config.address },
  )
  return secure(stream, config.key)
}

export function wired(adb, serial, force = false) {
  const command =
    'cd /var/blood-thing/current && test -S /tmp/blood-thing.sock && stty raw -echo && export LD_LIBRARY_PATH=. && exec ./blood-thing --attach' +
    (force ? ' --force-usb' : '')
  return pipe(adb, ['-s', serial, 'shell', command], process.env)
}

export function connections({
  usb,
  bluetooth,
  catalog,
  monitor,
  request,
  log = console.log,
  onMode = () => {},
  clock = () => Date.now(),
  retryUSB = 3000,
  retryBT = 14000,
  handshake = 11000,
}) {
  const peers = new Map()
  const retry = { USB: 0, Bluetooth: 0 }
  let current = null,
    stopped = false,
    finish
  const done = new Promise((resolve) => {
    finish = resolve
  })
  function drop(peer, replacing = false) {
    if (!peer || peers.get(peer.kind) !== peer) return
    peers.delete(peer.kind)
    retry[peer.kind] = clock() + (peer.kind === 'USB' ? retryUSB : retryBT)
    if (current === peer) {
      current = null
      if (!replacing) onMode('offline')
      peer.unwatch?.()
      peer.link?.dispose()
      if (!stopped)
        log(peer.kind + ' disconnected · local controls remain available')
      if (peer.kind === 'Bluetooth') retry.USB = 0
    }
    peer.stream.destroy()
  }
  function stop() {
    stopped = true
    for (const peer of [...peers.values()]) drop(peer)
    finish()
  }
  function ready(peer) {
    if (current?.kind === 'Bluetooth' || current === peer) return drop(peer)
    if (current) drop(current, true)
    current = peer
    peer.last = peer.ping = clock()
    const send = (data) => {
      if (current !== peer || peer.stream.destroyed) return
      if (peer.stream.writableLength > 1024 * 1024) return drop(peer)
      peer.stream.write(data)
    }
    const snapshot = catalog()
    peer.link = session(snapshot, send, request, undefined, peer.kind)
    peer.link.reset(snapshot)
    peer.link.tick()
    peer.unwatch = monitor?.(peer.link)
    onMode(peer.kind)
    log(peer.kind + ' connected · standalone deck')
    if (peer.kind === 'Bluetooth') drop(peers.get('USB'))
  }
  function attempt(kind, open) {
    if (!open || peers.has(kind) || clock() < retry[kind]) return
    let stream
    try {
      stream = open()
    } catch {
      retry[kind] = clock() + (kind === 'USB' ? retryUSB : retryBT)
      return
    }
    const peer = { kind, stream, last: clock(), pending: '' }
    peers.set(kind, peer)
    stream.on('error', () => drop(peer))
    stream.once('close', () => drop(peer))
    stream.once('end', () => drop(peer))
    stream.setEncoding('utf8')
    stream.on('data', (data) => {
      if (peers.get(kind) !== peer) return
      peer.pending += data
      let i
      while ((i = peer.pending.indexOf('\n')) >= 0) {
        if (i > 4096) return drop(peer)
        const line = peer.pending.slice(0, i).replace(/\r$/, '')
        peer.pending = peer.pending.slice(i + 1)
        if (line === 'READY' && !peer.link) {
          try {
            ready(peer)
          } catch {
            drop(peer)
          }
        } else if (line === 'CLOSED' || line === 'BUSY') return drop(peer)
        else if (current === peer) {
          if (line === 'EXITING') return stop()
          if (line === 'PONG') peer.last = clock()
          if (
            line === 'COVER' ||
            /^(CAP|OPEN|EVENT|ANSWER|MIRROR)\t/.test(line)
          )
            peer.link.receive(line)
        }
        if (peers.get(kind) !== peer) return
      }
      if (peer.pending.length > 4096) drop(peer)
    })
  }
  function step() {
    if (stopped) return
    const now = clock()
    for (const peer of peers.values()) {
      if (now - peer.last > (current === peer ? 12500 : handshake)) drop(peer)
    }
    if (current) {
      if (now - current.ping >= 4000) {
        current.ping = now
        current.stream.write('PING\n')
      }
      current?.link.tick()
    }
    if (current?.kind !== 'Bluetooth') attempt('Bluetooth', bluetooth)
    if (!current) attempt('USB', usb)
  }
  return {
    step,
    stop,
    done,
    update: (next) => current?.link?.reset(next),
    mode: () => current?.kind ?? 'offline',
  }
}
