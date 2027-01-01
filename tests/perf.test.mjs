import test from 'node:test'
import assert from 'node:assert/strict'
import { runInNewContext } from 'node:vm'
import {
  comparisonExpression,
  deckEndpoint,
} from '../scripts/bench-display.mjs'
import { sampleExpression, summarize } from '../scripts/perf.mjs'

test('20 vs 60 fps submissions on a 60 Hz clock', () => {
  const ticks = Array.from({ length: 61 }, (_, i) => (i * 1000) / 60)
  for (const fps of [20, 60]) {
    const clears = ticks.slice(1).map((_, i) => Number(i % (60 / fps) === 0))
    const result = summarize({ ticks, clears })
    assert.equal(result.rafFps, 60)
    assert.equal(result.fps, fps)
    assert.equal(result.missed, 60 - fps)
    assert.equal(result.gapSlots[fps === 20 ? 'three' : 'one'], fps - 1)
    assert.equal(result.gapsMs.p95, fps === 20 ? 50 : 16.667)
  }
})

test('stalls cost frames even when every tick draws', () => {
  const result = summarize({
    ticks: [10, 45, 110],
    clears: [2, 1],
    submitMs: [1, 1, 3],
    longTasks: [55],
  })
  assert.equal(result.rafFps, 20)
  assert.equal(result.fps, 20)
  assert.equal(result.missed, 4)
  assert.equal(result.emptyTicks, 0)
  assert.equal(result.duplicates, 1)
  assert.equal(result.gapSlots.fourOrMore, 1)
  assert.equal(result.longTaskCount, 1)
  assert.equal(result.longTaskMs.p95, 55)
  assert.equal(result.submitMs.p50, 1)
  assert.equal(result.submitMs.max, 3)
})

test('static canvases and unsupported long task counters stay distinguishable', () => {
  const result = summarize({ ticks: [100, 120], clears: [0] })
  assert.equal(result.fps, 0)
  assert.equal(result.emptyTicks, 1)
  assert.equal(result.gapsMs, null)
  assert.equal(result.submitMs, null)
  assert.equal(result.longTaskCount, null)
})

test('malformed samples cannot produce spurious fps', () => {
  assert.throws(() => summarize({ ticks: [0, 0], clears: [1] }))
  assert.throws(() => summarize({ ticks: [0, 16], clears: [1, 1] }))
  assert.throws(() => sampleExpression('1000'))
  assert.throws(() => sampleExpression(50, { height: 480 }))
})

function deck(PerformanceObserver) {
  let ms = 0
  let tick
  const ctx = Object.create({
    clearRect() {
      ms++
    },
  })
  const canvas = {
    width: 720,
    dataset: { renderer: 'blood', wave: 'ready' },
    height: 94,
    isConnected: true,
    getContext: () => ctx,
  }
  const gl = Object.create({
    drawArrays() {
      ms++
    },
    isContextLost() {
      return false
    },
  })
  const extra = {
    width: 720,
    height: 94,
    hidden: true,
    isConnected: true,
    getContext: (type) => (type === 'webgl' ? gl : null),
  }
  function select(mode) {
    canvas.dataset.renderer = mode
    canvas.hidden = mode === 'gl'
    extra.hidden = !canvas.hidden
  }
  const menu = { hidden: true }
  const nodes = {
    '#appName': { textContent: 'RELAY' },
    '#menu': menu,
    '#view canvas:not(#wave-gl)': canvas,
    '#wave-gl': extra,
  }
  const browser = {
    PerformanceObserver,
    document: { querySelector: (s) => nodes[s] },
    getComputedStyle: () => ({ visibility: 'visible' }),
    performance: { now: () => ms },
    requestAnimationFrame: (cb) => {
      tick = cb
    },
    cancelAnimationFrame() {},
    setTimeout,
    clearTimeout,
  }
  const sample = () => runInNewContext(sampleExpression(50), browser)
  return {
    browser,
    ctx,
    canvas,
    gl,
    select,
    menu,
    sample,
    tick: (t) => tick(t),
  }
}

test('serialized sampler forwards clears, ignores partial draws and restores the context', async () => {
  const d = deck()
  const result = d.sample()
  d.tick(0)
  d.ctx.clearRect(0, 0, 720, 94)
  d.ctx.clearRect(0, 0, 720, 94)
  await Promise.resolve()
  d.tick(20)
  d.ctx.clearRect(0, 0, 720, 50)
  d.tick(50)
  const raw = await result
  assert.deepEqual(Array.from(raw.clears), [2, 0])
  assert.deepEqual(Array.from(raw.submitMs), [2, 1])
  assert.equal(summarize(raw).fps, 20)
  assert.equal(Object.hasOwn(d.ctx, 'clearRect'), false)
})

test('wrong dimensions and interrupted runs reject without leaving a hook', async () => {
  const d = deck()
  d.canvas.height = 720
  await assert.rejects(d.sample(), /target canvas/)
  d.canvas.height = 94
  const original = (d.ctx.clearRect = () => {})
  const sample = d.sample()
  d.tick(0)
  d.menu.hidden = false
  d.tick(20)
  await assert.rejects(sample, /display changed/)
  assert.equal(d.ctx.clearRect, original)
})

test('simultaneous samples cannot leave a stale hook, and pending long tasks are included', async () => {
  let disconnected = false
  const d = deck(
    class {
      observe() {}
      takeRecords() {
        return [{ duration: 51 }]
      }
      disconnect() {
        disconnected = true
      }
    },
  )
  const first = d.sample()
  await assert.rejects(d.sample(), /already running/)
  d.tick(0)
  d.tick(50)
  const result = await first
  assert.equal(summarize(result).longTaskMs.max, 51)
  assert.equal(disconnected, true)
  assert.equal(Object.hasOwn(d.ctx, 'clearRect'), false)
})

const url = 'http://127.0.0.1:8177/device#relay'

test('debugger address is bound to one exact USB deck and the forwarded port', () => {
  const page = {
    type: 'page',
    url,
    webSocketDebuggerUrl: 'ws://localhost:9222/devtools/page/ABC123',
  }
  const wrongPage = { ...page, url: 'http://127.0.0.1:8177/device-alt' }
  assert.equal(
    deckEndpoint([page, wrongPage], '3333'),
    'ws://127.0.0.1:3333/devtools/page/ABC123',
  )
  assert.throws(() => deckEndpoint([wrongPage], '3333'))
  assert.throws(() => deckEndpoint([page], '3333@example.invalid'))
  assert.throws(() => deckEndpoint([page, page], '3333'))
  assert.throws(() =>
    deckEndpoint(
      [
        {
          ...page,
          webSocketDebuggerUrl: 'ws://localhost:9222/devtools/browser/123',
        },
      ],
      '3333',
    ),
  )
})

function comparisonDeck() {
  const { ctx, canvas, browser, gl, select } = deck()
  let now = 0
  const changes = []
  Object.assign(browser, {
    location: { href: url },
    CustomEvent,
    window: {
      dispatchEvent(event) {
        assert.equal(event.type, 'blood-thing-renderer')
        changes.push(event.detail)
        select(event.detail)
      },
    },
    setTimeout: (fn, ms) =>
      ms === 500 ? queueMicrotask(fn) : setTimeout(fn, ms),
    requestAnimationFrame: (cb) =>
      queueMicrotask(() => {
        if (canvas.hidden) gl.drawArrays(4, 0, 6)
        else ctx.clearRect(0, 0, 720, 94)
        now += 25
        cb(now)
      }),
  })
  const run = (options) =>
    runInNewContext(comparisonExpression(50, options), browser)
  return { changes, browser, run, canvas, select }
}

test('2D-only runs skip GL and restore the original mode', async () => {
  const d = comparisonDeck()
  d.canvas.dataset.renderer = 'canvas'
  const result = await d.run({ gl: false })
  assert.deepEqual(d.changes, ['canvas', 'blood', 'canvas'])
  assert.equal(summarize(result.canvas).fps, 40)
  assert.equal(summarize(result.blood).fps, 40)
})

test('a changed page is left untouched and failed renderer activation requests restoration', async () => {
  const d = comparisonDeck()
  d.browser.location.href = 'http://127.0.0.1:8177/'
  await assert.rejects(d.run(), /page changed/)
  assert.deepEqual(d.changes, [])
  d.browser.location.href = url
  d.browser.window.dispatchEvent = (event) => d.changes.push(event.detail)
  await assert.rejects(d.run(), /activate renderer/)
  assert.deepEqual(d.changes, ['canvas', 'blood'])
})

test('three renderer comparison samples the active canvas and restores GL', async () => {
  const d = comparisonDeck()
  d.select('gl')
  const result = await d.run()
  assert.deepEqual(d.changes, ['canvas', 'blood', 'gl', 'gl'])
  assert.equal(d.canvas.hidden, true)
  for (const mode of ['canvas', 'blood', 'gl'])
    assert.equal(summarize(result[mode]).fps, 40)
})

test('GL marker excludes empty draws and ignores the hidden 2D canvas', async () => {
  const d = deck()
  d.select('gl')
  const result = d.sample()
  d.tick(0)
  d.gl.drawArrays(4, 0, 6)
  d.gl.drawArrays(4, 0, 6)
  await Promise.resolve()
  d.tick(25)
  d.gl.drawArrays(4, 0, 0)
  d.ctx.clearRect(0, 0, 720, 94)
  d.tick(50)
  const raw = await result
  assert.deepEqual(Array.from(raw.clears), [2, 0])
  assert.deepEqual(Array.from(raw.submitMs), [2, 1])
  assert.equal(summarize(raw).fps, 20)
  assert.equal(Object.hasOwn(d.gl, 'drawArrays'), false)
})

test('renderer fallback and WebGL context loss abort the run without leaving hooks', async () => {
  for (const fallback of [true, false]) {
    const d = deck()
    d.select('gl')
    const sample = d.sample()
    d.tick(0)
    if (fallback) d.select('blood')
    else d.gl.isContextLost = () => true
    d.tick(50)
    await assert.rejects(sample, /display changed/)
    assert.equal(Object.hasOwn(d.gl, 'drawArrays'), false)
  }
})

test('unavailable GL reports the 2D-only option and restores original mode', async () => {
  const d = comparisonDeck()
  d.canvas.dataset.gl = 'unavailable'
  await assert.rejects(d.run(), /--no-gl/)
  assert.deepEqual(d.changes, [])
  d.canvas.dataset.gl = 'ready'
  const dispatch = d.browser.window.dispatchEvent
  d.browser.window.dispatchEvent = (event) => {
    if (event.detail !== 'gl') dispatch(event)
  }
  d.select('canvas')
  await assert.rejects(d.run(), /--no-gl/)
  assert.equal(d.canvas.dataset.renderer, 'canvas')
})

test('stress runs verify geometry changes and restore the previous strand count', async () => {
  const d = comparisonDeck()
  d.canvas.dataset.strands = '8'
  const dispatch = d.browser.window.dispatchEvent
  d.browser.window.dispatchEvent = (event) => {
    if (event.type === 'blood-thing-strands') {
      d.canvas.dataset.drawnStrands = String(event.detail)
    } else dispatch(event)
  }
  const result = await d.run({ stress: true })
  assert.deepEqual(Object.keys(result), ['gl-0', 'gl-16', 'gl-64', 'gl-128'])
  assert.equal(d.canvas.dataset.drawnStrands, '8')
})
