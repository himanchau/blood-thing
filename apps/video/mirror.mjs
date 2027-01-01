// Only the attached display can start a capture. Keep one compressed
// frame in flight and drop intermediate samples when the radio falls behind.
import { spawn, execFile } from 'node:child_process'
import { createInterface } from 'node:readline'
import { promisify } from 'node:util'
import { fileURLToPath } from 'node:url'

const run = promisify(execFile)
const root = fileURLToPath(new URL('../../', import.meta.url))

export function playerPid(info) {
  const pid = info?.processIdentifier
  return info?.mediaType === 'kMRMediaRemoteNowPlayingInfoTypeVideo' &&
    Number.isSafeInteger(pid) &&
    pid > 0 &&
    pid < 2147483647
    ? pid
    : 0
}
async function videoPlayer() {
  try {
    const { stdout } = await run(
      'media-control',
      ['get', '--no-artwork', '--allow-missing-title'],
      {
        timeout: 1500,
        maxBuffer: 65536,
      },
    )
    return playerPid(JSON.parse(stdout))
  } catch {
    return 0
  }
}
export function packets(frame) {
  if (
    !frame ||
    frame.length > 87384 ||
    frame.length % 4 ||
    !/^[A-Za-z0-9+/]+={0,2}$/.test(frame)
  )
    return ''
  let data = ''
  for (let i = 0; i < frame.length; i += 3072)
    data +=
      'V\t' + i + '\t' + frame.length + '\t' + frame.slice(i, i + 3072) + '\n'
  return data
}
export function startMirror(send, kind, resolve = videoPlayer, launch = spawn) {
  let child,
    stopped = false,
    pending = false,
    latest = '',
    timeout
  function stop() {
    stopped = true
    latest = ''
    clearTimeout(timeout)
    child?.kill()
  }
  function finish(reason) {
    if (stopped) return
    stop()
    send('VEND\t' + reason + '\n')
  }
  function flush() {
    if (pending || stopped || !latest) return
    const packet = packets(latest)
    latest = ''
    if (!packet) return finish('Invalid video frame')
    pending = true
    clearTimeout(timeout)
    timeout = setTimeout(() => finish('Video connection stalled'), 5000)
    send(packet)
  }
  timeout = setTimeout(() => finish('Video capture timed out'), 60000)
  void resolve()
    .then((pid) => {
      if (stopped) return
      child = launch('/bin/sh', ['apps/video/mirror.sh', kind, String(pid)], {
        cwd: root,
        stdio: ['ignore', 'pipe', 'ignore'],
      })
      child.on('error', () => finish('Video capture unavailable'))
      child.on('exit', (code) =>
        finish(
          code === 0
            ? 'Sharing ended'
            : code === 42
              ? 'Run brew install webp on your Mac'
              : 'Check screen sharing on Mac',
        ),
      )
      createInterface({ input: child.stdout }).on('line', (frame) => {
        if (stopped) return
        if (frame === 'PICK') return send('N\tChoose one window on your Mac\n')
        latest = frame
        flush()
      })
    })
    .catch(() => finish('Video capture unavailable'))
  return {
    stop,
    ack() {
      if (!pending) return
      clearTimeout(timeout)
      pending = false
      flush()
    },
  }
}
