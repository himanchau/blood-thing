import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import { runInNewContext } from 'node:vm'

const worker = readFileSync(new URL('./wave.js', import.meta.url), 'utf8')
const createWave = runInNewContext(worker + '\ncreateWave')

const bytes = readFileSync(new URL('./wave.wasm', import.meta.url))
const compiled = new WebAssembly.Module(bytes)

// Reference the original Canvas geometry, including its half-pixel tie rule.
function reference(i, t, index) {
  const x = i / 89
  const envelope =
    0.16 +
    0.84 *
      Math.abs(
        Math.sin(x * 9.4 + index + t * 0.6) * Math.cos(x * 3.9 - t * 0.5),
      )
  const height =
    4 +
    Math.floor(
      80 * envelope * (0.55 + 0.45 * Math.sin(14 * x + t * 2 + i * 53)),
    )
  return [i * 8, Math.round((94 - height) / 2), 5, height]
}

test('retained UI emits all 90 Canvas bars on every frame and dial change', async () => {
  assert.deepEqual(WebAssembly.Module.imports(compiled), [])
  const wave = await createWave(compiled)
  try {
    for (let frame = 0; frame < 600; frame++) {
      const index = frame % 20
      const seconds = frame / 60
      let i = 0
      const ctx = {
        fillRect(...rect) {
          assert.deepEqual(rect, reference(i++, seconds, index))
        },
      }
      wave.draw(ctx, seconds, index)
      assert.equal(i, 90)
    }
  } finally {
    wave.dispose()
  }
})

test('raw bytes work, reduced motion resets time and disposal is idempotent', async () => {
  const wave = await createWave(bytes)
  const actual = []
  const ctx = {
    fillRect(...rect) {
      actual.push(rect)
    },
  }
  wave.draw(ctx, 7200, 1)
  wave.draw(ctx, 0, 1)
  wave.draw(ctx, 0, 2)
  assert.deepEqual(actual[0], reference(0, 7200, 1))
  assert.deepEqual(actual[90], reference(0, 0, 1))
  assert.deepEqual(actual[180], reference(0, 0, 2))
  wave.dispose()
  wave.dispose()
  assert.throws(() => wave.draw(ctx, 0, 1), /closed/)
})

test('GPU triangles match all 90 rectangles for 600 frames and changing channels', async () => {
  const wave = await createWave(compiled)
  const vertices = new Uint16Array(1080)
  try {
    const { vertex, fragment } = wave.shaders()
    assert.match(vertex, /attribute vec3 position/)
    assert.match(fragment, /uniform vec3 accent/)
    for (let frame = 0; frame < 600; frame++) {
      const seconds = frame / 60
      const index = frame % 20
      wave.triangles(vertices, seconds, index)
      for (let i = 0; i < 90; i++) {
        const [x, y, w, h] = reference(i, seconds, index)
        const r = x + w,
          b = y + h
        assert.deepEqual(
          [...vertices.subarray(i * 12, i * 12 + 12)],
          [x, y, x, b, r, b, x, y, r, b, r, y],
        )
      }
    }
  } finally {
    wave.dispose()
  }
})

test('ribbons preserve bounds, meet at the seams, and support live changes in complexity', async () => {
  const wave = await createWave(compiled)
  try {
    for (const strands of [16, 64, 128, 1]) {
      const stream = new Uint16Array(4320 * strands)
      wave.ribbon(stream, 1.5, 3, strands)
      for (let i = 0; i < stream.length; i += 18) {
        assert.ok(stream[i] < stream[i + 6] && stream[i + 6] <= 720 * 64)
        assert.ok(stream[i + 1] < stream[i + 4] && stream[i + 4] <= 94 * 64)
        assert.ok(stream[i + 2] > 0)
        if (i % 4320) assert.equal(stream[i + 1], stream[i - 2])
        const z = Math.floor(i / 4320) / strands
        const x = ((i % 4320) / 18 + 1) / 240
        const expected = 47 + Math.sin(x * Math.PI) * (
          23 * Math.sin(x * 11 + z * 3.3 - 1.5 * 1.6 + 2.1) +
          11 * Math.cos(x * 19 - 1.5 * 2.1 - z * 5 + 2.1) +
          9 * Math.sin(x * 6.28 + z * 2.2 + 1.5 * 0.8))
        assert.ok(Math.abs(stream[i + 16] - expected * 64) <= 1.001)
      }
    }
    assert.throws(() => wave.ribbon(new Uint16Array(1), 0, 0, 129))
    wave.triangles(new Uint16Array(1080), 0, 0)
  } finally {
    wave.dispose()
  }
})

test('Relay token field uses context for fill and a clock only for highlights', () => {
  const api = new WebAssembly.Instance(compiled).exports
  api.__wasm_call_ctors()
  const ptr = api.blood_alloc(288 * 4, 16)
  try {
    const grid = (pct, ms) => {
      assert.equal(api.shell_tokens(pct, ms, 0xff383d, ptr, 288), 288)
      return [...new Uint32Array(api.memory.buffer, ptr, 288)]
    }
    const idle = grid(42, -1)
    const moving = grid(42, 250)
    assert.notDeepEqual(idle, moving)
    assert.deepEqual(idle.slice(121), moving.slice(121))
    assert.equal(moving.filter((c) => c !== 0x22242a).length, 121)
    assert.ok(grid(-1, -1).every((c) => c === 0x22242a))
    assert.deepEqual(grid(42, 3250), moving)
  } finally {
    api.blood_free(ptr, 288 * 4)
  }
})

test('Stand-by rain streams down and leaves the clock readable', () => {
  const api = new WebAssembly.Instance(compiled).exports
  api.__wasm_call_ctors()
  const capacity = 8 + 50 * 16 * 4
  const ptr = api.blood_alloc(capacity * 4, 16)
  try {
    const heads = (ms) => {
      const n = api.shell_rain(ms, 0xff383d, ptr, capacity)
      const words = new Int32Array(api.memory.buffer, ptr, n)
      const columns = new Map()
      for (let i = 8; i < n; i += 4) {
        const [x, y, code, rgb] = words.subarray(i, i + 4)
        assert.ok(Math.abs(x + 5 - 400) > 185 || Math.abs(y - 245) > 62)
        assert.match(String.fromCharCode(code), /^[0-9A-Z<>/+=*#]$/)
        assert.ok((rgb >> 16) > (rgb & 255))
        if (!columns.has(x)) columns.set(x, y)
      }
      return columns
    }
    const first = heads(0)
    const next = heads(100)
    assert.deepEqual(heads(60000), first)
    const deltas = [...first].filter(([x, y]) => x < 100 && y < 450)
      .map(([x, y]) => next.get(x) - y)
    assert.ok(deltas.length > 1 && deltas.every((dy) => dy > 0))
  } finally {
    api.blood_free(ptr, capacity * 4)
  }
})

test('Bloom writes one intensity per native pixel and refuses a short frame', () => {
  const api = new WebAssembly.Instance(compiled).exports
  api.__wasm_call_ctors()
  const n = 800 * 480
  const state = api.blood_alloc(484 * 4, 16)
  const ptr = api.blood_alloc(n + 1, 16)
  try {
    new Int32Array(api.memory.buffer, state, 484).fill(0)
    const data = new Uint8Array(api.memory.buffer, ptr, n + 1)
    data.fill(99)
    assert.equal(api.game_step(3, 2, 0, 0, state, 484), 1)
    assert.equal(api.bloom_frame(state, 484, ptr, n - 1), 0)
    assert.ok(data.every((value) => value === 99))
    assert.equal(api.bloom_frame(state, 484, ptr, n), n)
    assert.equal(data[n], 99)
    assert.notEqual(data[n - 1], 99)
    const first = data.slice()
    api.game_step(3, 1, 2, 0, state, 484)
    api.game_step(3, 0, 0, 140, state, 484)
    assert.equal(api.bloom_frame(state, 484, ptr, n), n)
    assert.notDeepEqual(data, first)
  } finally {
    api.blood_free(ptr, n + 1)
    api.blood_free(state, 484 * 4)
  }
})
