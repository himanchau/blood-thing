// node scripts/bench-display.mjs <forwarded-port> [milliseconds per renderer] [--no-gl | --stress]
// Open Agents first. Only the deck's own page is eligible, never another tab.
import { pathToFileURL } from 'node:url'
import { sampleExpression, summarize } from './perf.mjs'

const deck = 'http://127.0.0.1:8177/device'

// This whole comparison runs in the page, including cleanup if the CLI quits.
async function compare(url, includeGL, stress, measure) {
  if (location.href.split('#')[0] !== url) throw Error('The deck page changed')
  const canvas = document.querySelector('#view canvas:not(#wave-gl)')
  const title = document.querySelector('#appName')
  const menu = document.querySelector('#menu')
  const help = document.querySelector('dialog')
  function checkRelay() {
    const active =
      canvas && canvas.dataset.renderer === 'gl'
        ? document.querySelector('#wave-gl')
        : canvas
    if (
      !active ||
      active.hidden ||
      !active.isConnected ||
      active.width !== 720 ||
      active.height !== 94 ||
      !canvas.isConnected ||
      !title ||
      !['relay', 'agents'].includes(title.textContent.trim().toLowerCase()) ||
      !menu ||
      !menu.hidden ||
      (help && help.open) ||
      document.hidden ||
      getComputedStyle(active).visibility !== 'visible'
    )
      throw Error('Open Agents and leave the waveform visible')
  }
  checkRelay()
  if (canvas.dataset.wave !== 'ready')
    throw Error('Wait for a Blood-enabled deck to finish loading')
  if (includeGL && canvas.dataset.gl === 'unavailable')
    throw Error('WebGL unavailable. Retry with --no-gl for 2D only.')
  const original = canvas.dataset.renderer
  const modes = ['canvas', 'blood', 'gl']
  if (!modes.includes(original))
    throw Error('This deck does not report a waveform renderer')
  function select(mode) {
    window.dispatchEvent(
      new CustomEvent('blood-thing-renderer', { detail: mode }),
    )
  }
  const originalStrands = Number(canvas.dataset.strands || 0)
  function selectStrands(n) {
    window.dispatchEvent(new CustomEvent('blood-thing-strands', { detail: n }))
  }
  const samples = {}
  canvas.dataset.waveBenchmark = '1'
  try {
    const runs = stress
      ? [0, 16, 64, 128]
      : includeGL
        ? modes
        : modes.slice(0, 2)
    for (const run of runs) {
      const mode = stress ? 'gl' : run
      if (stress || originalStrands) selectStrands(stress ? run : 0)
      checkRelay()
      select(mode)
      // Give all paths the same warmup, outside the timed interval.
      await new Promise((resolve) => setTimeout(resolve, 500))
      checkRelay()
      if (canvas.dataset.renderer !== mode)
        throw Error(
          'Could not activate renderer: ' +
            mode +
            (mode === 'gl' ? '. Retry with --no-gl for 2D only.' : ''),
        )
      if (stress && Number(canvas.dataset.drawnStrands) !== run)
        throw Error('Wrong strand count for stress test')
      const sample = await measure()
      if (!sample.clears.some(Boolean))
        throw Error('No waveform draws for ' + mode)
      samples[stress ? 'gl-' + run : mode] = sample
    }
    return samples
  } finally {
    if (stress || originalStrands) selectStrands(originalStrands)
    delete canvas.dataset.waveBenchmark
    select(original)
  }
}

export function comparisonExpression(
  durationMs,
  { gl = true, stress = false } = {},
) {
  return (
    '(' +
    compare.toString() +
    ')(' +
    JSON.stringify(deck) +
    ',' +
    Boolean(gl) +
    ', ' +
    Boolean(stress) +
    ', () => ' +
    sampleExpression(durationMs) +
    ')'
  )
}

function validPort(port) {
  return /^[1-9]\d{0,4}$/.test(port) && Number(port) <= 65535
}

export function deckEndpoint(pages, port) {
  if (!validPort(port)) throw Error('Expected a local port number')
  const matches = pages.filter(
    (p) => p.type === 'page' && p.url?.split('#')[0] === deck,
  )
  if (matches.length !== 1)
    throw Error('Expected exactly one blood-thing USB deck')
  const path = new URL(matches[0].webSocketDebuggerUrl).pathname
  if (!/^\/devtools\/page\/[\w-]+$/.test(path))
    throw Error('Invalid deck debugger path')
  return 'ws://127.0.0.1:' + port + path
}

async function evaluate(endpoint, expression, timeout) {
  const ws = new WebSocket(endpoint)
  let timer
  try {
    return await new Promise((resolve, reject) => {
      timer = setTimeout(
        () => reject(Error('Display benchmark timed out')),
        timeout,
      )
      ws.onerror = () => reject(Error('Cannot connect to the deck debugger'))
      ws.onclose = () => reject(Error('Deck debugger disconnected'))
      ws.onopen = () =>
        ws.send(
          JSON.stringify({
            id: 1,
            method: 'Runtime.evaluate',
            params: { expression, awaitPromise: true, returnByValue: true },
          }),
        )
      ws.onmessage = (event) => {
        try {
          const message = JSON.parse(event.data)
          if (message.id !== 1) return
          if (message.error) throw Error(message.error.message)
          const { result, exceptionDetails } = message.result
          if (exceptionDetails)
            throw Error(
              exceptionDetails.exception?.description || exceptionDetails.text,
            )
          resolve(result.value)
        } catch (error) {
          reject(error)
        }
      }
    })
  } finally {
    clearTimeout(timer)
    ws.close()
  }
}

async function main(args) {
  const stress = args[args.length - 1] === '--stress'
  if (stress) args.pop()
  const gl = args[args.length - 1] !== '--no-gl'
  if (!gl) args.pop()
  const [port, duration = '7000', ...extra] = args
  if (
    (stress && !gl) ||
    !validPort(port) ||
    !/^\d+$/.test(duration) ||
    extra.length
  )
    throw Error(
      'Usage: node scripts/bench-display.mjs PORT [DURATION_MS] [--no-gl | --stress]',
    )
  const ms = Number(duration)
  const expression = comparisonExpression(ms, { gl, stress })
  const response = await fetch('http://127.0.0.1:' + port + '/json/list', {
    redirect: 'error',
    signal: AbortSignal.timeout(5000),
  })
  if (!response.ok) throw Error('Debugger discovery failed: ' + response.status)
  const endpoint = deckEndpoint(await response.json(), port)
  const samples = await evaluate(
    endpoint,
    expression,
    (stress ? 4 : gl ? 3 : 2) * ms + 15000,
  )
  const result = {}
  for (const [mode, raw] of Object.entries(samples))
    result[mode] = summarize(raw)
  console.log(JSON.stringify(result, null, 2))
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href)
  main(process.argv.slice(2)).catch((error) => {
    console.error(error.message)
    process.exitCode = 1
  })
