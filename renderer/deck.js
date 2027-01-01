// Chromium owns the WebGL context. Blood supplies both shaders and the packed
// triangle stream. Set up one program and one VBO for the life of the page.
function createGL(canvas, shaders, lost) {
  const view = document.createElement('canvas')
  view.id = 'wave-gl'
  view.width = 720
  view.height = 94
  view.hidden = true
  const gl = view.getContext('webgl', {
    alpha: false,
    antialias: false,
    depth: false,
    stencil: false,
  })
  if (!gl) throw Error('WebGL unavailable')
  const program = gl.createProgram()
  function attach(kind, source) {
    const shader = gl.createShader(kind)
    gl.shaderSource(shader, source)
    gl.compileShader(shader)
    if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS))
      throw Error(gl.getShaderInfoLog(shader))
    gl.attachShader(program, shader)
    gl.deleteShader(shader)
  }
  attach(gl.VERTEX_SHADER, shaders.vertex)
  attach(gl.FRAGMENT_SHADER, shaders.fragment)
  gl.linkProgram(program)
  if (!gl.getProgramParameter(program, gl.LINK_STATUS))
    throw Error(gl.getProgramInfoLog(program))
  gl.useProgram(program)
  const position = gl.getAttribLocation(program, 'position')
  const color = gl.getUniformLocation(program, 'accent')
  if (position < 0 || color === null) throw Error('Incompatible wave shaders')
  gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer())
  gl.bufferData(
    gl.ARRAY_BUFFER,
    1080 * Uint16Array.BYTES_PER_ELEMENT,
    gl.DYNAMIC_DRAW,
  )
  gl.vertexAttribPointer(position, 2, gl.UNSIGNED_SHORT, false, 0, 0)
  gl.enableVertexAttribArray(position)
  gl.clearColor(11 / 255, 12 / 255, 14 / 255, 1)
  gl.viewport(0, 0, view.width, view.height)
  if (gl.getError() !== gl.NO_ERROR)
    throw Error('Could not initialize wave buffer')
  view.addEventListener('webglcontextlost', () => {
    view.remove()
    lost()
  })
  canvas.after(view)
  let last,
    layers = 0
  return {
    view,
    draw(vertices, accent, strands) {
      if (layers !== strands) {
        layers = strands
        gl.bufferData(gl.ARRAY_BUFFER, vertices.byteLength, gl.DYNAMIC_DRAW)
        gl.vertexAttribPointer(
          position,
          layers ? 3 : 2,
          gl.UNSIGNED_SHORT,
          false,
          0,
          0,
        )
        if (layers) {
          gl.enable(gl.BLEND)
          gl.blendFunc(gl.ONE, gl.ONE)
        } else gl.disable(gl.BLEND)
      }
      if (accent !== last) {
        const rgb = parseInt(accent.slice(1), 16)
        gl.uniform3f(
          color,
          (rgb >> 16) / 255,
          ((rgb >> 8) & 255) / 255,
          (rgb & 255) / 255,
        )
        last = accent
      }
      gl.clear(gl.COLOR_BUFFER_BIT)
      gl.bufferSubData(gl.ARRAY_BUFFER, 0, vertices)
      gl.drawArrays(gl.TRIANGLES, 0, layers ? layers * 1440 : 540)
    },
  }
}

export function createRenderer(canvas, requestDraw, preferred) {
  const worker = new Worker('/renderer/wave.js')
  let batch, gpu, lastIndex, sentAt
  let strands = 0
  function selectStrands(value) {
    if (!Number.isInteger(value) || value < 0 || value > 128) return
    strands = value
    canvas.dataset.strands = String(value)
    requestDraw()
  }
  selectStrands(
    Number(
      document.querySelector('meta[name="deck-version"]').dataset.strands || 0,
    ),
  )
  window.addEventListener('blood-thing-strands', ({ detail }) =>
    selectStrands(detail),
  )
  function show(mode) {
    if (canvas.dataset.renderer === mode) return
    canvas.dataset.renderer = mode
    canvas.hidden = mode === 'gl'
    if (gpu) gpu.view.hidden = mode !== 'gl'
  }
  const timer = setTimeout(() => fail('Worker timed out'), 15000)
  function fail(error) {
    clearTimeout(timer)
    console.warn('Blood UI waveform unavailable', error)
    worker.terminate()
    batch = null
    canvas.dataset.wave = 'fallback'
    show('canvas')
    requestDraw()
  }
  function lost() {
    gpu = null
    canvas.dataset.gl = 'unavailable'
    show('canvas')
    requestDraw()
  }
  worker.onmessage = ({ data }) => {
    if (typeof data === 'string') return fail(data)
    if (data.ready) {
      clearTimeout(timer)
      try {
        gpu = createGL(canvas, data, lost)
        canvas.dataset.gl = 'ready'
      } catch (error) {
        console.warn('Using Canvas for Blood UI', error)
        lost()
      }
      batch = { time: -1, index: -1, vertices: new Uint16Array(1080) }
      canvas.dataset.wave = 'ready'
      requestDraw()
    } else batch = data
  }
  worker.onerror = (event) => fail(event.message)
  worker.onmessageerror = () => fail('Wave transfer failed')
  window.addEventListener('blood-thing-renderer', ({ detail }) => {
    if (!['canvas', 'blood', 'gl'].includes(detail)) return
    preferred = detail
    requestDraw()
  })

  // One reusable batch, at most one request in flight. While Chromium
  // composites this frame, Blood prepares the following refresh. A dial
  // change always gets an immediate frame, even with stale worker data.
  return function paint(ctx, time, index, accent, active) {
    const mode = preferred === 'gl' && !gpu ? 'blood' : preferred
    const same = canvas.dataset.renderer === mode && lastIndex === index
    if (!active || mode === 'canvas' || !batch) {
      // Don't switch canvases when the worker misses a refresh. Retain
      // the previous frame, unless input changed or the worker stalled.
      if (active && mode !== 'canvas' && same && time - sentAt < 0.25)
        return true
      show('canvas')
      return false
    }
    const layers = mode === 'gl' ? strands : 0
    const length = layers ? layers * 4320 : 1080
    if (batch.vertices.length !== length)
      batch.vertices = new Uint16Array(length)
    const { vertices } = batch
    const fresh =
      batch.index === index &&
      batch.mode === mode &&
      batch.strands === layers &&
      Math.abs(time - batch.time) < 0.08
    try {
      if (fresh && mode === 'gl') {
        gpu.draw(vertices, accent, layers)
        if (canvas.dataset.drawnStrands !== String(layers))
          canvas.dataset.drawnStrands = String(layers)
      }
      if (fresh && mode === 'blood') {
        ctx.clearRect(0, 0, 720, 94)
        ctx.fillStyle = accent
        for (let i = 0; i < 360; i += 4)
          ctx.fillRect(
            vertices[i],
            vertices[i + 1],
            vertices[i + 2],
            vertices[i + 3],
          )
      }
      batch.mode = mode
      batch.strands = layers
      batch.time = time + 1 / 60
      batch.index = index
      worker.postMessage(batch, [vertices.buffer])
      sentAt = time
      batch = null
      if (fresh) lastIndex = index
      show(fresh || same ? mode : 'canvas')
      return fresh || same
    } catch (error) {
      fail(error)
      return false
    }
  }
}
