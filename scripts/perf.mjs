// Run the expression in the displayed deck with awaitPromise and returnByValue.
// This counts canvas submissions per animation tick. It cannot measure panel scanout.
export function sampleExpression(durationMs = 7000, { height = 94 } = {}) {
  if (!Number.isFinite(durationMs) || durationMs < 1 || durationMs > 120000)
    throw RangeError('Choose a sample duration between 1 and 120000 ms')
  if (![94, 720].includes(height))
    throw RangeError('Expected a 94 or 720 px canvas')
  return '(' + sample.toString() + ')(' + durationMs + ',' + height + ')'
}

// Serialized into Chromium 69. Keep the function self-contained and ES2018.
async function sample(durationMs, height) {
  const primary = document.querySelector('#view canvas:not(#wave-gl)')
  const title = document.querySelector('#appName')
  const menu = document.querySelector('#menu')
  const help = document.querySelector('dialog')
  if (!primary || !title || !menu) throw Error('Expected the blood-thing deck')
  const app = title.textContent
  const renderer = primary.dataset.renderer
  const gl = renderer === 'gl'
  const canvas = gl ? document.querySelector('#wave-gl') : primary
  function valid() {
    return (
      !document.hidden &&
      menu.hidden &&
      !(help && help.open) &&
      canvas &&
      !canvas.hidden &&
      primary.isConnected &&
      (!gl || primary.hidden) &&
      canvas.isConnected &&
      title.textContent === app &&
      primary.dataset.renderer === renderer &&
      canvas.width === 720 &&
      canvas.height === height
    )
  }
  if (!valid() || getComputedStyle(canvas).visibility !== 'visible')
    throw Error(
      'Open the target canvas and wait for it to settle before sampling',
    )

  const ctx = canvas.getContext(gl ? 'webgl' : '2d')
  if (!ctx) throw Error('Cannot access the active rendering context')
  const method = gl ? 'drawArrays' : 'clearRect'
  const original = ctx[method]
  const active = Symbol.for('blood-thing.perf')
  if (original[active]) throw Error('A sample is already running')
  const own = Object.getOwnPropertyDescriptor(ctx, method)
  const ticks = []
  // Keep the existing raw sample format. In GL mode each drawArrays replaces
  // the 2D full-canvas clear as the marker for a waveform submission.
  const clears = []
  const submitMs = []
  const tasks = []
  let count = 0
  let observer, timer, raf
  function collect(entries) {
    for (const entry of entries) tasks.push(entry.duration)
  }
  function instrument(x, y, w, h) {
    const draws = gl ? w > 0 : x === 0 && y === 0 && w === 720 && h === height
    if (ticks.length && draws) {
      count++
      const t = performance.now()
      // Time from the marker to the next microtask excludes earlier setup,
      // worker tasks and asynchronous GPU execution.
      Promise.resolve().then(() => submitMs.push(performance.now() - t))
    }
    return original.apply(this, arguments)
  }
  try {
    if (
      typeof PerformanceObserver !== 'undefined' &&
      (!PerformanceObserver.supportedEntryTypes ||
        PerformanceObserver.supportedEntryTypes.includes('longtask'))
    ) {
      try {
        observer = new PerformanceObserver((list) => collect(list.getEntries()))
        observer.observe({ entryTypes: ['longtask'] })
      } catch (err) {
        observer = null
      }
    }
    instrument[active] = true
    ctx[method] = instrument
    if (ctx[method] !== instrument)
      throw Error('Could not instrument the canvas')
    await new Promise((resolve, reject) => {
      timer = setTimeout(
        () => reject(Error('Animation sampling timed out')),
        durationMs + 3000,
      )
      function tick(t) {
        if (!valid() || (gl && ctx.isContextLost()))
          return reject(Error('The active display changed while sampling'))
        if (ticks.length) clears.push(count)
        ticks.push(t)
        count = 0
        if (t - ticks[0] >= durationMs) resolve()
        else raf = requestAnimationFrame(tick)
      }
      raf = requestAnimationFrame(tick)
    })
    if (observer && observer.takeRecords) collect(observer.takeRecords())
    return {
      app,
      height,
      ticks,
      clears,
      submitMs,
      longTasks: observer ? tasks : null,
    }
  } finally {
    clearTimeout(timer)
    cancelAnimationFrame(raf)
    if (observer) observer.disconnect()
    if (ctx[method] === instrument) {
      if (own) Object.defineProperty(ctx, method, own)
      else delete ctx[method]
    }
  }
}

function distribution(values) {
  if (!values.length) return null
  const sorted = [...values].sort((a, b) => a - b)
  const pct = (p) => round(sorted[Math.ceil(sorted.length * p) - 1])
  return { p50: pct(0.5), p95: pct(0.95), p99: pct(0.99), max: pct(1) }
}
const round = (value) => Math.round(value * 1000) / 1000

export function summarize(
  { app, height, ticks, clears, submitMs = [], longTasks = null },
  targetHz = 60,
) {
  if (!Number.isFinite(targetHz) || targetHz <= 0)
    throw RangeError('Invalid target Hz')
  if (
    !clears.length ||
    ticks.length !== clears.length + 1 ||
    !ticks.every((t, i) => Number.isFinite(t) && (!i || t > ticks[i - 1])) ||
    !clears.every((n) => Number.isSafeInteger(n) && n >= 0)
  )
    throw Error('Invalid animation sample')
  const duration = ticks[ticks.length - 1] - ticks[0]
  const gaps = []
  const gapSlots = { one: 0, two: 0, three: 0, fourOrMore: 0 }
  let frames = 0,
    duplicates = 0,
    last
  for (let i = 0; i < clears.length; i++) {
    if (!clears[i]) continue
    frames++
    duplicates += clears[i] - 1
    const time = ticks[i + 1]
    if (last != null) {
      const gap = time - last
      gaps.push(gap)
      const slots = Math.round((gap * targetHz) / 1000)
      if (slots <= 1) gapSlots.one++
      else if (slots === 2) gapSlots.two++
      else if (slots === 3) gapSlots.three++
      else gapSlots.fourOrMore++
    }
    last = time
  }
  // Include start/end stalls in the overall budget even when no draws occurred.
  const expected = Math.round((duration * targetHz) / 1000)
  return {
    app,
    height,
    targetHz,
    durationMs: round(duration),
    fps: round((frames * 1000) / duration),
    rafFps: round((clears.length * 1000) / duration),
    frames,
    duplicates,
    missed: Math.max(0, expected - frames),
    emptyTicks: clears.length - frames,
    gapsMs: distribution(gaps),
    gapSlots,
    submitMs: distribution(submitMs),
    longTaskCount: longTasks ? longTasks.length : null,
    longTaskMs: longTasks ? distribution(longTasks) : null,
  }
}
