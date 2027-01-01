// Developer-only local clip runner. No device discovery until the caller
// explicitly selects --usb, an ADB binary and a paired serial.
import { execFileSync } from 'node:child_process'
import { createHash } from 'node:crypto'
import { lstatSync, readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const here = fileURLToPath(new URL('.', import.meta.url))
const usage = 'node play.mjs --usb [--display] <local.ivf|local.webm>'
const maxBytes = 8 * 1024 * 1024
const digest = data => createHash('sha256').update(data).digest('hex')

function invoke(binary, args, playing) {
  try {
    return execFileSync(binary, args, {
      encoding: 'utf8',
      stdio: ['ignore', 'pipe', 'pipe'],
      timeout: playing ? 0 : 30000,
    }).trim()
  } catch {
    throw Error('ADB command failed. Check the USB connection and device state.')
  }
}

function readLocal(path) {
  try {
    const file = lstatSync(path)
    if (!file.isFile() || !file.size || file.size > maxBytes) throw Error()
    return readFileSync(path)
  } catch {
    throw Error('Expected a regular local file of at most 8 MiB and a complete build.')
  }
}

export function play(args, env = process.env, run = invoke, root = here) {
  const display = args[1] === '--display'
  const path = args[display ? 2 : 1]
  if (args[0] !== '--usb' || args.length !== (display ? 3 : 2) ||
      !path || path.startsWith('-') || /^[a-z]+:/i.test(path)) throw Error(usage)
  const { ADB, DASH_SERIAL: serial } = env
  if (!ADB || !serial || !/^[a-zA-Z0-9_.-]{1,95}$/.test(serial))
    throw Error('Set ADB and DASH_SERIAL explicitly before using --usb.')
  const files = {
    clip: resolve(path),
    player: resolve(root, '.local/player'),
    'libplayer.so': resolve(root, '.local/libplayer.so'),
    'guard.sh': resolve(root, 'guard.sh'),
  }
  const clip = readLocal(files.clip)
  const magic = clip.toString('hex', 0, 4)
  if (magic !== '444b4946' && magic !== '1a45dfa3')
    throw Error('Expected VP8 in IVF or VP9 in WebM. See README.md for conversion.')
  const hashes = Object.fromEntries(Object.entries(files).map(([name, file]) =>
    [name, digest(name === 'clip' ? clip : readLocal(file))]))
  const rows = run(ADB, ['devices', '-l']).split(/\r?\n/).filter(row => row.split(/\s/)[0] === serial)
  if (rows.length !== 1 || !/^\S+\s+device\s/.test(rows[0]) ||
      !/\busb:/.test(rows[0]) || !/\b(product:spotify-car-thing|model:Car_Thing)\b/i.test(rows[0]))
    throw Error('Expected a paired USB Car Thing matching DASH_SERIAL.')
  const device = (args, playing = false) => run(ADB, ['-s', serial, ...args], playing)
  const dir = device(['shell', 'umask 077 && mktemp -d /tmp/dash-player-XXXXXX'])
  if (!/^\/tmp\/dash-player-[A-Za-z0-9]{6}$/.test(dir)) throw Error('Invalid staging directory.')
  try {
    for (const [name, local] of Object.entries(files)) {
      const target = dir + '/' + name
      device(['push', local, target])
      if (device(['shell', 'sha256sum ' + target]).split(/\s/)[0] !== hashes[name])
        throw Error('Staged file checksum mismatch.')
    }
    // Neither the user's file name nor the serial enters the remote shell.
    const mode = display ? 'screen' : 'offscreen'
    const report = device(['shell', 'cd ' + dir +
      ' && chmod 700 player && sh guard.sh ' + mode + '; echo EXIT=$?'], true)
    const summary = report.split(/\r?\n/).find(row =>
      /^Played \d+ frames, [0-9.]+ fps, max lateness [0-9.]+ ms$/.test(row))
    if (!summary || !/(^|\n)EXIT=0$/.test(report))
      throw Error('Playback failed. Check clip format, build mode and Dash service status.')
    return summary
  } finally {
    const clean = device(['shell', 'cd ' + dir +
      ' && for f in clip player libplayer.so guard.sh; do if test -e "$f"; then rm "$f"; fi; done' +
      ' && cd /tmp && rmdir ' + dir + ' && test ! -e ' + dir + ' && echo clean'])
    if (clean !== 'clean') throw Error('Temporary device directory cleanup unverified.')
  }
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  try {
    if (process.argv.length === 2 || process.argv[2] === '--help') console.log(usage)
    else console.log(play(process.argv.slice(2)))
  } catch (error) {
    console.error(error.message)
    process.exitCode = 1
  }
}
