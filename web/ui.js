import { marks } from './icons.js'
const $ = (q) => document.querySelector(q)
const screenEl = $('#screen'),
  dial = $('#dial'),
  menu = $('#menu'),
  help = $('dialog')
const canvas = $('canvas'),
  ctx = canvas.getContext('2d')
// The embedded Chromium predates replaceChildren and AbortSignal.timeout.
function replaceContent(el, ...nodes) {
  el.textContent = ''
  el.append(...nodes)
}
const deckVersion = $('meta[name="deck-version"]')
const device = location.pathname === '/device'
if (device) document.body.classList.add('device')
const pad = (n) => String(n).padStart(2, '0')
let apps = [],
  app,
  frame,
  angle = -28,
  menuIndex = 0,
  timer,
  version = 0,
  switchVersion = 0,
  refresh,
  idle,
  asleep,
  config = {},
  accent
const views = new Map()
let bindings = {}
let queue = Promise.resolve(),
  busy = 0
function toast(text, delay = 1850) {
  clearTimeout(timer)
  $('#note').textContent = text
  $('#note').hidden = !text
  if (text) timer = setTimeout(() => ($('#note').hidden = true), delay)
}
let hintTimer
function showHints() {
  clearTimeout(hintTimer)
  document.body.classList.remove('hints-off')
  hintTimer = setTimeout(() => document.body.classList.add('hints-off'), 3000)
}
function agentWorking(item) {
  return /^(Working|Active)\b/.test(item.status || '')
}
function bump(refreshHints = true) {
  if (refreshHints) showHints()
  clearTimeout(idle)
  if (
    !config.idleSeconds ||
    !apps.some((a) => a.id === 'companion') ||
    app === 'companion' ||
    app === 'inbox'
  )
    return
  idle = setTimeout(() => {
    if (
      !menu.hidden ||
      help.open ||
      busy ||
      camera.stream ||
      camera.pending ||
      camera.frozen
    )
      return bump(false)
    asleep = app
    openApp('companion', true)
  }, config.idleSeconds * 1000)
}
function wake() {
  if (!asleep) return false
  const previous = asleep
  asleep = null
  openApp(previous)
  return true
}
function openApp(id, sleep = false) {
  if (!id) return
  if (!sleep) asleep = null
  closeCamera()
  app = id
  screenEl.dataset.app = id
  frame = null
  version++
  queue = Promise.resolve()
  clearInterval(refresh)
  menu.hidden = true
  toast('')
  $('#appName').textContent = apps.find((a) => a.id === id).name
  $('#tip').textContent = ''
  $('#mode').textContent = '…'
  $('#view').style.visibility = 'hidden'
  $('#foot').style.visibility = 'hidden'
  $('#count').textContent = ''
  for (const el of $('nav').children)
    el.setAttribute('aria-pressed', String(el.dataset.app === app))
  $('#inbox').hidden = app !== 'inbox'
  ticket = null
  replaceContent(card)
  sendButton.hidden = true
  $('#feedback').textContent = ''
  if (app === 'inbox') {
    screenEl.className = ''
    $('#hint').textContent = 'Turn to choose · Press to send'
    pollInbox(preview ? 'demo' : 'read')
  } else send('read')
  bump()
}
function send(action, delta = 0) {
  const token = version
  if (action !== 'read') switchVersion++
  const revision = switchVersion
  // Keep media actions bound to the item visible when input arrived.
  const target =
    (app === 'video' || (app === 'spotify' && !(frame && frame.item.dial === 'browse' && action === 'turn')) ||
      (app === 'mac' && (action === 'focus' || action === 'press'))) && frame && action !== 'read'
      ? frame.item.id
      : null
  busy++
  queue = queue
    .then(async () => {
      if (token !== version || (!frame && action !== 'read')) return
      if (target && target !== frame.item.id) return
      const response = await fetch('/input', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-Blood-Thing': 'dial',
        },
        body: JSON.stringify({
          app,
          action,
          delta,
          live: frame ? frame.live : undefined,
          selected: frame ? frame.item.id : undefined,
          opening: (app === 'spotify' || app === 'mac') && !frame,
        }),
      })
      if (token !== version) return
      if (!response.ok) throw Error('Unavailable · Check host settings')
      const state = await response.json()
      if (token !== version) return
      if (
        state.item.status_hint &&
        (!frame ||
          !frame.item.status_hint ||
          frame.item.status !== state.item.status)
      )
        showHints()
      // Start a full standby interval when a live session stops working.
      // Idle polling must not keep the screen awake or bring back tips.
      if (
        app === 'relay' &&
        ((state.live && agentWorking(state.item)) ||
          (frame && frame.live && agentWorking(frame.item)))
      )
        bump(false)
      if (app === 'mac' && action === 'turn' && delta && state.live &&
          state.item.command && !state.detail && !state.note && state.item.id !== frame.item.id) {
        setTimeout(() => {
          if (revision === switchVersion && token === version && !busy &&
              menu.hidden && !document.hidden && frame === state) send('focus')
        }, 200)
      }
      frame = state
      if (!config.refreshMs) {
        config = state.config
        bump()
      }
      render()
      if (frame.note) toast(frame.note)
    })
    .catch((error) => {
      if (token !== version) return
      toast(error.message, 4000)
      if (!frame) {
        $('#mode').textContent = 'OFFLINE'
        $('#hint').textContent = 'Back to browse apps'
      }
    })
    .finally(() => {
      busy--
      if (token !== version) return
      clearInterval(refresh)
      refresh = setInterval(
        () => {
          if (!busy && menu.hidden && !document.hidden && app !== 'camera')
            send('read')
        },
        app === 'video' && frame
          ? 500
          : app === 'spotify'
            ? 1200
            : app === 'relay'
              ? 1000
              : config.refreshMs || 5000,
      )
    })
}
let coverImage, titleKey, titleStart
const spotifyCover = /^https:\/\/(?:(?:i\.scdn\.co|image-cdn-(?:ak|fa)\.spotifycdn\.com)\/image\/[0-9a-f]{40}|mosaic\.scdn\.co\/(?:300|640)\/(?:[0-9a-f]{160}|[0-9a-f]{40}(?:\/[0-9a-f]{40}){3}))$/
function songTitle(item) {
  const heading = $('h1'), label = document.createElement('span')
  label.textContent = item.title
  replaceContent(heading, label)
  const id = item.id + ':' + item.title + ':' + (item.dial === 'browse')
  if (titleKey !== id) {
    titleKey = id
    titleStart = performance.now()
  }
  const extra = label.scrollWidth - heading.clientWidth
  if (extra <= 0 || motion.matches || !heading.clientWidth) return
  const travel = extra * 1000 / Math.max(1, screenEl.clientWidth * 0.06)
  const duration = 2500 + travel
  const animation = label.animate([
    { transform: 'translateX(0)', offset: 0 },
    { transform: 'translateX(0)', offset: 1350 / duration },
    { transform: 'translateX(-' + extra + 'px)', offset: (1350 + travel) / duration },
    { transform: 'translateX(-' + extra + 'px)', offset: 1 },
  ], { duration, iterations: Infinity })
  animation.currentTime = performance.now() - titleStart
}
function spotifyShelf(sleeves, item) {
  screenEl.classList.add('shelf')
  $('#select').textContent = sleeves[0] === 'back' ? 'Back'
    : item.id.startsWith('section:') ? 'Open' : item.on ? 'Player' : 'Play'
  $('#previous').textContent = 'Previous'
  $('#next').textContent = 'Next'
  const tiles = [-1, 0, 1].map(delta => {
    const key = sleeves[delta < 0 ? 1 : delta * 2]
    const tile = document.createElement('button')
    tile.setAttribute('aria-label', delta ? delta < 0 ? 'Previous' : 'Next' : item.title)
    const label = { 'section:liked': '♥', 'section:recent': '↶', 'section:playlists': '☰', back: '←' }[key]
    if (label) {
      tile.dataset.design = key
      tile.textContent = label
    } else if (spotifyCover.test(key)) {
      const cover = new Image()
      cover.alt = ''
      cover.referrerPolicy = 'no-referrer'
      cover.onerror = () => cover.remove()
      cover.src = key
      tile.append(cover)
    }
    tile.onpointerup = e => e.stopPropagation()
    tile.onclick = () => {
      if (wake()) return
      bump()
      send(delta ? 'turn' : 'press', delta)
    }
    return tile
  })
  replaceContent($('#metrics'), ...tiles)
}
function render() {
  const { item, index, count, live, visual, detail, previous, next } = frame
  const level = Number.isInteger(item.level)
  $('#view').style.visibility = $('#foot').style.visibility = 'visible'
  screenEl.className = visual + (detail ? ' detail' : '')
  $('#mode').textContent = live ? 'LIVE' : 'LOCAL'
  $('#count').textContent =
    count === 1 ? '' : pad(index + 1) + ' / ' + pad(count)
  // Blood Web escapes text when building these fragments.
  const title = $('#view .name')
  title.nextElementSibling.remove()
  title.nextElementSibling.remove()
  title.outerHTML = frame.heading
  $('#metrics').innerHTML = frame.metrics_html
  $('#tip').textContent = item.status_hint ? item.status : ''
  if (item.status_hint) $('#status').textContent = ''
  $('#status').classList.toggle(
    'control-hint',
    !!item.status_hint && !(app === 'spotify' && item.transport),
  )
  $('#subtitle').classList.toggle(
    'control-hint',
    app === 'snake' ||
      app === 'orbit' ||
      app === 'bloom' ||
      (visual === 'presence' && !!(asleep || detail)),
  )
  $('#previous').textContent = item.transport
    ? 'Previous'
    : count === 1
      ? 'Apps'
      : previous
  $('#next').textContent = item.transport ? 'Next' : count === 1 ? 'Back' : next
  replaceContent($('#select'))
  if (item.transport) $('#select').textContent = item.on ? 'Pause' : 'Play'
  else if (level) $('#select').textContent = detail ? 'Done' : 'Adjust'
  else if (count > 1 && count <= 12)
    for (let i = 0; i < count; i++) {
      const el = document.createElement('em')
      if (index === i) el.className = 'active'
      $('#select').append(el)
    }
  else $('#select').textContent = detail ? 'Close' : 'Details'
  $('#hint').textContent = item.transport
    ? app === 'spotify' && item.dial
      ? 'Turn to scrub · Press to play or pause'
      : 'Turn for volume · Press to play or pause'
    : level
      ? detail
        ? 'Turn to adjust · Press to finish'
        : 'Press to adjust · Hold to toggle'
      : app === 'relay'
        ? 'Turn to browse · Press to focus · Hold for details'
        : 'Turn to browse · Press for details'
  if (app === 'spotify' && live) {
    if (item.dial === 'browse' || !spotifyCover.test(item.artwork || '')) coverImage = null
    else if (!coverImage || coverImage.src !== item.artwork) {
      coverImage = new Image()
      coverImage.referrerPolicy = 'no-referrer'
      coverImage.onload = requestDraw
      coverImage.src = item.artwork
    }
    $('#hint').textContent = item.status || item.subtitle
    if (item.command) $('#select').textContent = 'Start'
    if (item.dial === 'browse' && frame.sleeves?.length === 3) spotifyShelf(frame.sleeves, item)
    songTitle(item)
    const times =
      item.transport &&
      item.metrics &&
      /^(\d+):(\d\d) \/ (\d+):(\d\d)$/.exec(item.metrics[2])
    if (times && item.dial) {
      const elapsed = Number(times[1]) * 60 + Number(times[2])
      const duration = Number(times[3]) * 60 + Number(times[4])
      screenEl.classList.add('scrub')
      $('#count').textContent = ''
      $('#label').textContent = item.metrics[0]
      $('#status').textContent = item.metrics[1]
      $('#tip').textContent = item.status
      $('#metrics').style.setProperty(
        '--progress',
        Math.min(100, (elapsed * 100) / Math.max(1, duration)) + '%',
      )
      replaceContent(
        $('#metrics'),
        ...item.metrics[2].split(' / ').map((time) => {
          const span = document.createElement('span')
          span.textContent = time
          return span
        }),
      )
    }
  }
  if (app === 'relay' && live && !item.command) {
    $('#hint').textContent = 'Turn to browse · Press for usage details'
    $('#select').textContent = detail ? 'Close' : 'Details'
  }
  if (app === 'video' && live) {
    $('#hint').textContent = item.status
    if (item.dial === 'keys') $('#select').textContent = 'Play / Pause'
    screenEl.classList.add('video-keys')
    if (level) $('#metrics').style.setProperty('--progress', item.level + '%')
    else $('#metrics').style.removeProperty('--progress')
  }
  if (app === 'mac' && live) {
    $('#tip').textContent = !level
      ? 'Turn to switch · Hold for volume'
      : detail
        ? 'Turn for volume · Hold to mute'
        : 'Press to adjust · Hold to mute'
    $('#hint').textContent = ''
    $('#select').textContent = level ? (detail ? 'Done' : 'Adjust') : 'Switch'
    if (!detail && frame.icons?.length) {
      screenEl.classList.add('switcher')
      if (level)
        $('#subtitle').textContent = item.on ? item.level + '%' : 'Muted'
      replaceContent(
        $('#metrics'),
        ...frame.icons.map((data, i) => appIcon(data, i, index % 7)),
      )
    }
  }
  if (!live && ['video', 'mac', 'relay', 'spotify'].includes(app)) {
    $('#hint').textContent = preview
      ? 'Live controls require the local Blood host'
      : item.subtitle
    if (app === 'video') $('#select').textContent = 'Refresh'
  }
  if (visual === 'presence' && item.id === 'clock') {
    screenEl.classList.add('ambient')
    if (!loadingGrid) loadGrid()
    $('#label').textContent = new Date().toLocaleDateString(undefined, {
      weekday: 'short',
      month: 'short',
      day: 'numeric',
    })
    $('h1').textContent = new Date().toLocaleTimeString([], {
      hour: 'numeric',
      minute: '2-digit',
      hourCycle: 'h12',
    })
    $('#subtitle').textContent = asleep
      ? 'Turn to wake'
      : detail
        ? 'Hold Back to save a channel'
        : 'Quiet mode · No microphone'
    $('#select').textContent = asleep ? 'Wake' : 'Info'
    $('#hint').textContent = 'Hold Back to bookmark a channel · Turn to revisit'
  }
  if (visual === 'camera') cameraUI()
  else requestDraw()
}
function appIcon(data, index, selected) {
  const button = document.createElement('button')
  button.setAttribute('aria-current', String(index === selected))
  button.setAttribute('aria-label', 'Switch to item ' + (index + 1))
  button.onpointerup = (event) => event.stopPropagation()
  button.onclick = () => {
    if (wake()) return
    bump()
    send('press', index - selected)
  }
  if (!data) button.textContent = 'VOL'
  else {
    const image = document.createElement('canvas')
    image.width = image.height = 48
    const context = image.getContext('2d'),
      rgba = context.createImageData(48, 48)
    const raw = atob(data)
    for (let i = 0; i < 2304; i++) {
      const pixel = raw.charCodeAt(2 * i) | (raw.charCodeAt(2 * i + 1) << 8)
      rgba.data.set(
        [
          ((pixel >> 11) * 255) / 31,
          (((pixel >> 5) & 63) * 255) / 63,
          ((pixel & 31) * 255) / 31,
          255,
        ],
        i * 4,
      )
    }
    context.putImageData(rgba, 0, 0)
    button.append(image)
  }
  return button
}

function showMenu() {
  switchVersion++
  if (wake()) return
  closeCamera()
  bump()
  if (!menu.hidden) {
    menu.hidden = true
    if (app === 'inbox')
      $('#hint').textContent = 'Turn to choose · Press to send'
    if (frame) render()
    return
  }
  menuIndex = Math.max(
    0,
    apps.findIndex((a) => a.id === app),
  )
  menu.hidden = false
  $('#hint').textContent = 'Turn to browse all apps · Press to open'
  paintMenu()
}
function paintMenu() {
  const title = document.createElement('strong')
  title.textContent = 'APPS'
  const tip = document.createElement('span')
  tip.className = 'control-hint'
  tip.textContent = 'Turn to browse · Press to open'
  const count = document.createElement('span')
  count.style.float = 'right'
  count.textContent = pad(menuIndex + 1) + ' / ' + pad(apps.length)
  title.append(tip, count)
  replaceContent(menu, title)
  const start = 9 * Math.floor(menuIndex / 9)
  apps.slice(start, start + 9).forEach((a, i) => {
    const b = document.createElement('button')
    b.setAttribute('aria-current', String(i + start === menuIndex))
    const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg')
    svg.setAttribute('viewBox', '0 0 24 24')
    svg.setAttribute('aria-hidden', 'true')
    svg.innerHTML = Object.prototype.hasOwnProperty.call(marks, a.id)
      ? marks[a.id]
      : marks.generic
    b.append(svg, document.createTextNode(a.name))
    b.onclick = () => openApp(a.id)
    menu.append(b)
  })
}
function turn(delta, held = false) {
  if (wake() || !delta) return
  bump()
  glance(delta)
  angle += delta * 18
  $('#dial span').style.transform = 'rotate(' + angle + 'deg)'
  if (!menu.hidden) {
    menuIndex = (menuIndex + (delta % apps.length) + apps.length) % apps.length
    paintMenu()
    return
  }
  if (app === 'inbox') return choose(choice + delta)
  if (app === 'camera') return changeCamera(delta)
  send(held ? 'hold_turn' : 'turn', delta)
}
function press(held = false) {
  if (wake()) return
  bump()
  if (!menu.hidden) return openApp(apps[menuIndex].id)
  if (app === 'video' && frame && !frame.live) return send('read')
  if (app === 'inbox') return reply()
  if (app === 'camera') return cameraPress()
  send(held ? 'hold' : 'press')
}
function back(save = false) {
  if (wake()) return
  bump()
  if (!menu.hidden) return showMenu()
  if (app === 'inbox') return showMenu()
  if (save && app !== 'companion' && app !== 'camera') return send('save')
  if (camera.stream || camera.pending || camera.frozen) {
    closeCamera()
    cameraUI()
    return
  }
  if (frame ? frame.detail : undefined) send('back')
  else showMenu()
}
function side(n) {
  if (wake() || !frame) return
  bump()
  if (app === 'camera') return n < 0 ? back() : changeCamera(1)
  if (frame.item.transport) return send(n < 0 ? 'previous' : 'next')
  if (frame.count === 1) return n < 0 ? showMenu() : back()
  turn(n)
}
$('#previous').onclick = () => side(-1)
$('#next').onclick = () => side(1)
$('#select').onclick = () => press()
$('#help').onclick = () => help.showModal()
function physical(el, fn, rotary = false) {
  let drag, timer
  const reset = () => {
    clearTimeout(timer)
    drag = null
  }
  el.onpointerdown = (e) => {
    if (e.button !== 0 || drag) return
    el.setPointerCapture(e.pointerId)
    drag = {
      id: e.pointerId,
      x: e.clientX - e.clientY,
      time: performance.now(),
      moved: false,
      fired: false,
    }
    timer = setTimeout(() => {
      if (!drag || drag.moved) return
      drag.fired = true
      fn(true)
    }, config.holdMs || 520)
    bump()
  }
  el.onpointermove = (e) => {
    if (!drag || e.pointerId !== drag.id || !rotary) return
    const step = config.dragPixels || 14
    const change = Math.trunc((e.clientX - e.clientY - drag.x) / step)
    if (change) {
      drag.x += change * step
      drag.moved = true
      turn(change, e.shiftKey || performance.now() - drag.time > config.holdMs)
    }
  }
  el.onpointercancel = el.onlostpointercapture = (e) => {
    if (drag && drag.id === e.pointerId) reset()
  }
  window.addEventListener('blur', reset)
  el.onpointerup = (e) => {
    if (!drag || drag.id !== e.pointerId) return
    if (!drag.moved && !drag.fired)
      fn(performance.now() - drag.time >= (config.holdMs || 520))
    reset()
  }
  el.onclick = (e) => {
    if (!e.detail) fn(false)
  }
}
physical(dial, press, true)
physical($('#back'), back)
$('.rig').addEventListener(
  'wheel',
  (e) => {
    e.preventDefault()
    turn(Math.sign(e.deltaY || e.deltaX), e.shiftKey)
  },
  { passive: false },
)
let tabMode = false
window.addEventListener('pointerdown', () => (tabMode = false))
let touchX
$('#view').onpointerdown = (e) => (touchX = e.clientX)
$('#view').onpointerup = (e) => {
  if (touchX === undefined) return
  const diff = touchX - e.clientX
  touchX = undefined
  if (Math.abs(diff) > 25) turn(Math.sign(diff))
  else press()
}
window.addEventListener('keydown', (e) => {
  if (help.open || e.ctrlKey || e.metaKey || e.altKey || !apps.length) return
  const binding = bindings[e.code]
  if (binding) {
    e.preventDefault()
    if (e.repeat && !['left', 'right'].includes(binding)) return
    if (binding === 'left' || binding === 'right')
      turn(binding === 'left' ? -1 : 1, e.shiftKey)
    else if (binding === 'press' || binding === 'hold')
      press(binding === 'hold')
    else if (binding === 'back' || binding === 'save') back(binding === 'save')
    else if (binding === 'menu') showMenu()
    else if (apps.some((a) => a.id === binding)) openApp(binding)
    return
  }
  if (e.repeat && !e.key.startsWith('Arrow')) return
  if (e.key === 'Tab') tabMode = true
  if (
    tabMode &&
    e.key === 'Enter' &&
    e.target.tagName === 'BUTTON' &&
    document.activeElement === e.target
  )
    return
  if (
    app === 'inbox' &&
    menu.hidden &&
    (e.key === 'ArrowUp' || e.key === 'ArrowDown')
  )
    turn(e.key === 'ArrowUp' ? -1 : 1)
  else if (e.key === 'ArrowRight' || e.key === 'ArrowLeft')
    turn(e.key === 'ArrowRight' ? 1 : -1, e.shiftKey)
  else if (e.key === 'Enter') press()
  else if (e.key === 'h') press(true)
  else if (e.key === 'Escape' || e.key === 'Backspace') back()
  else if (e.key === 'i' && hasInbox) openApp('inbox')
  else if (e.key === 'm' || e.key === 'M') showMenu()
  else if (e.key === '?') help.showModal()
  else if (e.key === 'b') back(true)
  else if (/^[1-4]$/.test(e.key)) openApp(apps[Number(e.key) - 1].id)
  else return
  e.preventDefault()
})
const camera = {
  stream: null,
  pending: false,
  frozen: false,
  devices: [],
  index: 0,
  epoch: 0,
}
const video = document.createElement('video'),
  photo = document.createElement('canvas')
video.autoplay = true
video.playsInline = true
video.muted = true
photo.width = 800
photo.height = 480
$('#view').append(video, photo)
function closeCamera() {
  $('#view').classList.remove('show-camera')
  camera.epoch++
  if (camera.stream) camera.stream.getTracks().forEach((track) => track.stop())
  video.srcObject = null
  camera.stream = null
  camera.pending = false
  camera.frozen = false
  photo.getContext('2d').clearRect(0, 0, 800, 480)
  video.hidden = photo.hidden = true
}
function cameraUI() {
  video.hidden = !camera.stream
  photo.hidden = !camera.frozen
  canvas.hidden = false
  $('#mode').textContent = camera.pending
    ? 'REQUEST'
    : camera.stream
      ? 'CAMERA ON'
      : camera.frozen
        ? 'FROZEN'
        : 'LOCAL'
  $('#previous').textContent = camera.stream
    ? 'Stop'
    : camera.frozen
      ? 'Discard'
      : 'Apps'
  $('#next').textContent = 'Source'
  $('#select').textContent = camera.stream
    ? 'Freeze'
    : camera.frozen
      ? 'Discard'
      : 'Enable'
  $('#hint').textContent = 'Local preview only · No audio · Back to stop'
  $('#subtitle').textContent =
    (camera.devices[camera.index]
      ? camera.devices[camera.index].label
      : undefined) || 'Press to enable a local camera'
  $('#view').classList.toggle('show-camera', !!camera.stream || camera.frozen)
  requestDraw()
}
async function cameraPress() {
  if (!frame || camera.pending) return
  if (
    !(navigator.mediaDevices ? navigator.mediaDevices.getUserMedia : undefined)
  )
    return toast('Camera needs localhost or HTTPS')
  if (camera.frozen) {
    closeCamera()
    cameraUI()
    return
  }
  if (camera.stream) {
    if (!video.videoWidth) return toast('Waiting for video')
    const context = photo.getContext('2d')
    const scale = Math.max(800 / video.videoWidth, 480 / video.videoHeight)
    const w = video.videoWidth * scale,
      h = video.videoHeight * scale
    context.drawImage(video, (800 - w) / 2, (480 - h) / 2, w, h)
    camera.stream.getTracks().forEach((t) => t.stop())
    video.srcObject = null
    camera.stream = null
    camera.frozen = true
    cameraUI()
    return
  }
  const token = ++camera.epoch
  camera.pending = true
  cameraUI()
  try {
    const id = camera.devices[camera.index]
      ? camera.devices[camera.index].deviceId
      : undefined
    const stream = await navigator.mediaDevices.getUserMedia({
      video: id ? { deviceId: { exact: id } } : true,
      audio: false,
    })
    if (camera.epoch !== token) {
      stream.getTracks().forEach((t) => t.stop())
      return
    }
    camera.stream = stream
    video.srcObject = stream
    const track = stream.getVideoTracks()[0]
    track.onended = () => {
      if (token === camera.epoch) {
        closeCamera()
        cameraUI()
      }
    }
    camera.devices = (await navigator.mediaDevices.enumerateDevices()).filter(
      (d) => d.kind === 'videoinput',
    )
    camera.index = Math.max(
      0,
      camera.devices.findIndex(
        (d) => d.deviceId === track.getSettings().deviceId,
      ),
    )
  } catch {
    if (token === camera.epoch) {
      closeCamera()
      cameraUI()
      toast('Camera unavailable · Check permission')
    }
  } finally {
    if (token === camera.epoch) {
      camera.pending = false
      cameraUI()
    }
  }
}
function changeCamera(n) {
  const count = camera.devices.length
  if (count < 2)
    return toast(
      count ? 'One camera detected' : 'Enable camera to discover sources',
    )
  const running = !!camera.stream
  closeCamera()
  camera.index = (camera.index + (n % count) + count) % count
  cameraUI()
  if (running) cameraPress()
}
document.addEventListener('visibilitychange', () => {
  if (document.hidden && app === 'camera') {
    closeCamera()
    cameraUI()
  }
  if (!document.hidden) requestDraw()
})
window.addEventListener('pagehide', closeCamera)
window.addEventListener('pageshow', requestDraw)
help.addEventListener('close', requestDraw)
closeCamera()
const motion = matchMedia('(prefers-reduced-motion: reduce)')
motion.addListener(requestDraw) // Also supported by the deck's older Chromium.
let eyeTimer
function glance(delta) {
  if (motion.matches) return
  clearTimeout(eyeTimer)
  document.body.style.setProperty('--look', delta > 0 ? '0.22em' : '-0.22em')
  eyeTimer = setTimeout(() => document.body.style.removeProperty('--look'), 210)
}

// The simulator and native shell share Blood cell colors. Chromium 69
// restricts Wasm to a worker, so its compatibility deck uses the fallback.
let tokenCells,
  standbyScene,
  loadingGrid = false
async function loadGrid() {
  loadingGrid = true
  try {
    const response = await fetch('/renderer/wave.wasm')
    if (!response.ok) return
    const { instance } = await WebAssembly.instantiate(
      await response.arrayBuffer(),
      {},
    )
    const api = instance.exports
    if (!api.shell_tokens) return
    api.__wasm_call_ctors()
    const ptr = api.blood_alloc(288 * 4, 16)
    if (!ptr) return
    const cells = new Uint32Array(api.memory.buffer, ptr, 288)
    tokenCells = (pct, ms, accent) => {
      api.shell_tokens(pct, ms, accent, ptr, 288)
      return cells
    }
    if (api.shell_rain) {
      const capacity = 8 + 50 * 16 * 4
      const base = api.blood_alloc(capacity * 4, 16)
      if (base)
        standbyScene = (ms, color) => {
          const n = api.shell_rain(ms, color, base, capacity)
          return new Int32Array(api.memory.buffer, base, n)
        }
    }
    canvas.dataset.tokens = 'blood'
    requestDraw()
  } catch {
    // A missing or older module leaves the Canvas fallback usable.
  }
}
function tokenGrid(item, ms) {
  if (!loadingGrid && !deckVersion) loadGrid()
  const metric = (item.metrics || []).find((x) => /^\d{1,3}% context$/.test(x))
  const pct = metric ? Math.min(100, parseInt(metric, 10)) : -1
  const active = !motion.matches && agentWorking(item)
  const time = active ? Math.floor(ms % 3000) : -1
  const cells =
    tokenCells && tokenCells(pct, time, parseInt(accent.slice(1), 16))
  const filled = Math.round(pct * 2.88)
  const head = Math.floor((time / 3000) * (filled + 32))
  for (let i = 0; i < 288; i++) {
    if (cells) {
      ctx.fillStyle = '#' + cells[i].toString(16).padStart(6, '0')
    } else {
      ctx.fillStyle = i < filled ? accent : '#22242a'
      if (i < filled) {
        ctx.globalAlpha = 0.4 + ((i * 73 + i * i * 17) % 137) / 255
        if (active && i <= head && head - i < 4) {
          ctx.fillStyle = '#ffe6de'
          ctx.globalAlpha = 1
        }
      }
    }
    ctx.fillRect(2 + Math.floor(i / 6) * 15, 4 + (i % 6) * 15, 11, 11)
    if (!cells) ctx.globalAlpha = 1
  }
}
function showTokens() {
  return app === 'relay' && !canvas.dataset.waveBenchmark && !views.has(app)
}
let paintWave
if (deckVersion && deckVersion.dataset.wave === 'blood') {
  canvas.dataset.wave = 'loading'
  import('/renderer/deck.js')
    .then(({ createRenderer }) => {
      paintWave = createRenderer(
        canvas,
        requestDraw,
        deckVersion.dataset.renderer || 'gl',
      )
    })
    .catch((error) => {
      canvas.dataset.wave = 'fallback'
      console.warn('Using JavaScript for waveforms', error)
    })
}
function draw(ms) {
  const { item, index, visual } = frame
  if (screenEl.classList.contains('ambient')) {
    if (!standbyScene) return
    if (canvas.width !== 800) {
      canvas.width = 800
      canvas.height = 480
    }
    const data = standbyScene(
      motion.matches ? 0 : Math.floor(ms % 60000),
      parseInt(accent.slice(1), 16),
    )
    ctx.clearRect(0, 0, 800, 480)
    ctx.font = '16px monospace'
    for (let i = 8; i < data.length; i += 4) {
      ctx.fillStyle = '#' + data[i + 3].toString(16).padStart(6, '0')
      ctx.fillText(String.fromCharCode(data[i + 2]), data[i], data[i + 1])
    }
    ctx.fillStyle = accent
    for (let i = 0; i < 8; i += 4) {
      const [x, y, w, h] = data.subarray(i, i + 4)
      ctx.beginPath()
      ctx.moveTo(x + h / 2, y)
      ctx.lineTo(x + w + h / 2, y)
      ctx.lineTo(x + w, y + h)
      ctx.lineTo(x, y + h)
      ctx.fill()
    }
    return
  }
  if (canvas.width !== 720) canvas.width = 720
  const circle = visual === 'orb' || visual === 'record'
  const h = circle ? 720 : 94
  if (canvas.height !== h) canvas.height = h
  const t = motion.matches ? 0 : ms * 0.001
  if (
    paintWave &&
    paintWave(
      ctx,
      t,
      index,
      accent,
      !showTokens() &&
        !motion.matches &&
        !circle &&
        item.level == null &&
        visual !== 'camera' &&
        !views.has(app),
    )
  )
    return
  ctx.clearRect(0, 0, 720, h)
  if (showTokens()) return tokenGrid(item, ms)
  ctx.fillStyle = accent
  if (views.has(app)) {
    ctx.save()
    try {
      views.get(app)({
        ctx,
        accent,
        time: t,
        width: canvas.width,
        height: h,
        frame,
      })
    } catch {
      views.delete(app)
      toast('Custom renderer failed')
      requestDraw()
    } finally {
      ctx.restore()
    }
    return
  }
  if (visual === 'orb') {
    ctx.save()
    ctx.translate(360, 360)
    for (let i = 0; i < 48; i++) {
      ctx.beginPath()
      ctx.strokeStyle = accent
      ctx.globalAlpha = 0.27 + (0.4 * i) / 48
      ctx.lineWidth = 2.3
      const a = t * 0.52 + i * 0.066
      ctx.ellipse(
        0,
        0,
        280 - 62 * Math.cos(a * 2 + index),
        65 + 140 * Math.abs(Math.sin(a + index)),
        a * (index + 1) * 0.66,
        0,
        Math.PI * 2,
      )
      ctx.stroke()
    }
    ctx.restore()
  } else if (visual === 'record') {
    if (
      coverImage &&
      coverImage.naturalWidth &&
      item.artwork === coverImage.src
    ) {
      ctx.drawImage(coverImage, 0, 0, 720, 720)
      return
    }
    const placeholder = ctx.createLinearGradient(0, 0, 0, 720)
    placeholder.addColorStop(0, '#2a2b2e')
    placeholder.addColorStop(1, '#1e1f22')
    ctx.fillStyle = placeholder
    ctx.fillRect(0, 0, 720, 720)
  } else {
    const bars = 90
    for (let i = 0; i < bars; i++) {
      const x = i / (bars - 1)
      const envelope =
        0.16 +
        0.84 *
          Math.abs(
            Math.sin(x * 9.4 + index + t * 0.6) * Math.cos(x * 3.9 - t * 0.5),
          )
      const height =
        item.level == null
          ? 4 +
            Math.floor(
              80 * envelope * (0.55 + 0.45 * Math.sin(14 * x + t * 2 + i * 53)),
            )
          : 42
      ctx.fillStyle =
        item.level == null || 100 * x < item.level ? accent : '#3f4145'
      ctx.fillRect(i * 8, Math.round((94 - height) / 2), 5, height)
    }
  }
}
const ambientPeriod = 1000 / 20
let queued = false,
  nextAmbient = 0,
  staticImage = null
function requestDraw() {
  // Input and view changes always reach the next display frame.
  nextAmbient = 0
  queueDraw()
}
function queueDraw() {
  if (queued || !frame || document.hidden) return
  queued = true
  requestAnimationFrame(animate)
}
function animate(now) {
  queued = false
  if (
    !frame ||
    document.hidden ||
    !menu.hidden ||
    help.open ||
    camera.stream ||
    camera.frozen
  )
    return
  const { visual, item } = frame
  if (
    screenEl.classList.contains('shelf') ||
    screenEl.classList.contains('switcher') ||
    screenEl.classList.contains('video-keys')
  )
    return
  // Static covers and built-in meters can survive a host refresh.
  let key = null
  if (!views.has(app) && visual !== 'orb') {
    if (visual === 'record') {
      if (
        coverImage &&
        coverImage.naturalWidth &&
        item.artwork === coverImage.src
      )
        key = item.artwork
      else key = 'sleeve'
    } else if (item.level != null) key = 'level:' + item.level
  }
  if (key !== null && key === staticImage) return
  staticImage = key
  if (showTokens() && !agentWorking(item)) return draw(now)
  if (key !== null || motion.matches) return draw(now)
  if (app === 'companion') {
    // Keep a phase across refreshes so fractional timestamps don't cost a vsync.
    if (now + 0.5 < nextAmbient) return queueDraw()
    if (!nextAmbient || now - nextAmbient >= ambientPeriod) nextAmbient = now
    nextAmbient += ambientPeriod
  }
  draw(now)
  queueDraw()
}
let hasInbox,
  preview,
  ticket,
  checking = 0,
  requestSerial = 0,
  sending = false,
  choice = 0,
  ready = 0
const mail = $('#mail'),
  card = $('#card'),
  sendButton = $('#reply')
mail.onclick = () => openApp('inbox')
$('#leave').onclick = showMenu
sendButton.onclick = reply
function choose(index) {
  const buttons = card.querySelectorAll('.choices button')
  if (!buttons.length || sending) return
  showHints()
  choice = ((index % buttons.length) + buttons.length) % buttons.length
  buttons.forEach((b, i) =>
    b.setAttribute('aria-pressed', String(i === choice)),
  )
}
function reply() {
  if (
    sending ||
    app !== 'inbox' ||
    !menu.hidden ||
    !ticket ||
    performance.now() < ready
  )
    return
  if (!ticket.id && !preview) return
  pollInbox(ticket.id ? 'answer' : 'demo')
}
async function pollInbox(action) {
  const token = ++requestSerial
  checking = token
  const epoch = version
  const answer = action === 'answer'
  if (answer) sending = true
  const controller = new AbortController()
  const timeout = setTimeout(() => controller.abort(), 2500)
  try {
    const response = await fetch('/inbox', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Blood-Thing': 'dial' },
      body: JSON.stringify(
        answer ? { action, id: ticket.id, index: choice } : { action },
      ),
      signal: controller.signal,
    })
    if (!response.ok) throw Error('Offline')
    const latest = response.headers.get('X-Screen-Version')
    if (
      deckVersion &&
      latest &&
      latest !== deckVersion.content &&
      !sending &&
      !busy
    ) {
      sessionStorage.setItem('resume', app)
      location.reload()
      return
    }
    const next = await response.json()
    if (epoch !== version || token !== checking) return
    mail.hidden = !next.count || app === 'inbox'
    mail.textContent = 'INBOX ' + next.count
    if (app !== 'inbox' || action === 'count') return
    if ((ticket ? ticket.id : undefined) !== next.id) {
      if (next.id) showHints()
      choice = 0
      ready = performance.now() + 350
    }
    if ((ticket ? ticket.html : undefined) !== next.html) {
      // Markup is built by blood-web. Only escaped text comes from agents.
      card.innerHTML = next.html
      card.classList.toggle('long', next.prompt.length > 58)
      card.querySelectorAll('.choices button').forEach((button, i) => {
        button.classList.toggle('long', button.textContent.length > 30)
        button.onclick = () => choose(i)
      })
    }
    ticket = next
    sendButton.hidden = !next.id && !preview
    sendButton.textContent = !next.id
      ? 'Try demo ↵'
      : next.choices.length === 1
        ? 'Dismiss ↵'
        : 'Send ↵'
    $('#feedback').classList.toggle('control-hint', !!next.id && !answer)
    $('#feedback').textContent = next.id ? '←  Turn to choose  →' : ''
    if (answer) {
      $('#feedback').textContent =
        next.status === 'stale'
          ? 'Card changed · No reply sent'
          : next.status === 'answered'
            ? 'Reply sent ✓'
            : 'Dismissed'
    }
  } catch {
    if (epoch === version && token === checking && app === 'inbox') {
      ticket = null
      card.textContent = 'Connecting to Dash…'
      sendButton.hidden = true
      $('#feedback').classList.remove('control-hint')
      $('#feedback').textContent = answer ? 'Could not confirm reply' : ''
    }
  } finally {
    clearTimeout(timeout)
    if (answer) sending = false
    if (token === checking) checking = 0
    if (epoch === version && app === 'inbox') choose(choice)
  }
}
async function boot() {
  const data = await (await fetch('/boot')).json()
  apps = data.apps
  accent = data.accent
  bindings = data.keys
  document.documentElement.style.setProperty('--red', accent)
  for (const app of apps.filter((a) => a.preset)) {
    const button = document.createElement('button')
    const num = document.createElement('small')
    num.textContent = pad(app.preset)
    button.dataset.app = app.id
    button.append(num, app.name)
    button.onclick = () => openApp(app.id)
    $('nav').append(button)
  }
  const more = document.createElement('button')
  more.textContent = '•••'
  more.setAttribute('aria-label', 'Stand-by')
  more.onclick = () => {
    if (wake()) return
    if (app === 'companion' || !apps.some((a) => a.id === 'companion'))
      return showMenu()
    asleep = app
    openApp('companion', true)
  }
  $('nav').append(more)
  $('#dial span').style.transform = 'rotate(' + angle + 'deg)'
  for (const a of apps.filter((a) => a.view)) {
    import('/views/' + a.id + '.js')
      .then((mod) => {
        views.set(a.id, mod.draw)
        if (a.id === app) requestDraw()
      })
      .catch(() => toast('Could not load ' + a.name + ' view'))
  }
  hasInbox = data.native && apps.some((a) => a.id === 'inbox')
  preview = data.preview
  if (hasInbox)
    setInterval(() => {
      if (!document.hidden && !checking)
        pollInbox(app === 'inbox' ? 'read' : 'count')
    }, 750)
  const resume = deckVersion && sessionStorage.getItem('resume')
  if (resume) sessionStorage.removeItem('resume')
  openApp(
    resume && apps.some((a) => a.id === resume)
      ? resume
      : hasInbox && location.hash === '#inbox'
        ? 'inbox'
        : data.first,
  )
}
boot().catch(() => toast('Host offline · Restart Dash'))
