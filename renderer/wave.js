// ui.engine.QuadInst stores a vec4 rect at the start of each 80-byte record.
// The handle lives in the first 16 bytes, keeping the records 16-byte aligned.
const bars = 90
const stride = 20
const bytes = 16 + bars * stride * 4

async function createWave(source) {
  if (typeof source === 'string') {
    const response = await fetch(source)
    if (!response.ok) throw new Error('Wave download failed ' + response.status)
    source = await response.arrayBuffer()
  }
  const result = await WebAssembly.instantiate(source, {})
  const api = (result.instance || result).exports
  api.__wasm_call_ctors()
  const handle = api.blood_alloc(bytes, 16)
  if (!handle) throw new Error('Wave allocation failed')
  api.wave_open(handle, 1)
  function shader(copy) {
    const n = copy(handle + 16, 512)
    if (!n || n > 512) throw Error('Invalid shader length')
    return String.fromCharCode(
      ...new Uint8Array(api.memory.buffer, handle + 16, n),
    )
  }
  let ribbonPtr = 0,
    capacity = 0
  let vertices,
    rects,
    disposed = false
  return {
    shaders() {
      return {
        vertex: shader(api.wave_vertex_shader),
        fragment: shader(api.wave_fragment_shader),
      }
    },
    ribbon(out, seconds, index, strands) {
      if (disposed) throw new Error('Wave is closed')
      if (strands < 1 || strands > 128 || out.length !== strands * 4320)
        throw Error('Invalid ribbon dimensions')
      if (capacity < out.byteLength) {
        if (ribbonPtr) api.blood_free(ribbonPtr, capacity)
        capacity = out.byteLength
        ribbonPtr = api.blood_alloc(capacity, 16)
        if (!ribbonPtr) throw Error('Ribbon allocation failed')
      }
      const n = api.wave_ribbon(seconds, index, strands, ribbonPtr, out.length)
      if (n * 3 !== out.length) throw Error('Invalid ribbon count')
      out.set(new Uint16Array(api.memory.buffer, ribbonPtr, out.length))
    },
    triangles(out, seconds, index) {
      if (disposed) throw new Error('Wave is closed')
      const n = api.wave_gpu_step(
        handle,
        1,
        seconds,
        index,
        handle + 16,
        out.length,
      )
      if (n !== bars * 6) throw Error('Unexpected vertex count ' + n)
      if (!vertices || vertices.buffer !== api.memory.buffer)
        vertices = new Uint16Array(api.memory.buffer, handle + 16, bars * 12)
      out.set(vertices)
    },
    // The caller clears the canvas and sets the accent once for the whole batch.
    draw(ctx, seconds, index) {
      if (disposed) throw new Error('Wave is closed')
      const count = api.wave_step(handle, 1, seconds, index, handle + 16, bars)
      if (count !== bars) throw new Error('Unexpected wave quad count ' + count)
      if (!rects || rects.buffer !== api.memory.buffer) {
        rects = new Float32Array(api.memory.buffer, handle + 16, bars * stride)
      }
      for (let i = 0; i < bars * stride; i += stride) {
        ctx.fillRect(rects[i], rects[i + 1], rects[i + 2], rects[i + 3])
      }
    },
    dispose() {
      if (disposed) return
      disposed = true
      if (ribbonPtr) api.blood_free(ribbonPtr, capacity)
      api.wave_close(handle, 1)
      api.blood_free(handle, bytes)
    },
  }
}

// A classic worker for Chromium 69. It cannot clone a WebAssembly.Module to
// the main thread. Keep the surface here and transfer just its packed geometry.
async function start() {
  const wave = await createWave('/renderer/wave.wasm')
  let rects, pos
  const batch = {
    fillRect(x, y, w, h) {
      rects[pos++] = x
      rects[pos++] = y
      rects[pos++] = w
      rects[pos++] = h
    },
  }
  self.onmessage = ({ data }) => {
    rects = data.vertices
    if (data.strands) wave.ribbon(rects, data.time, data.index, data.strands)
    else if (data.mode === 'gl') wave.triangles(rects, data.time, data.index)
    else {
      pos = 0
      wave.draw(batch, data.time, data.index)
    }
    self.postMessage(data, [rects.buffer])
  }
  self.postMessage({ ready: true, ...wave.shaders() })
}
if (typeof self !== 'undefined')
  start().catch((e) => self.postMessage(String(e)))
