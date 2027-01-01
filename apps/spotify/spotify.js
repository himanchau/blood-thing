// JXA adapter for Spotify Desktop. The Blood host supplies positional
// arguments only. This file never receives an executable script or a URL.
function run(argv) {
  const action = argv[0]
  const amount = Number(argv[1])
  const selected = argv[2]
  const text = (s, n) =>
    Array.from(String(s || '').replace(/[\x00-\x1f\x7f]/g, ' '))
      .slice(0, n)
      .join('')
  // Cut only at a Unicode scalar boundary within the 240-byte title field.
  function title(value) {
    let name = '', bytes = 0
    for (const ch of text(value, 240)) {
      const n = ch.codePointAt(0)
      bytes += n < 128 ? 1 : n < 2048 ? 2 : n < 65536 ? 3 : 4
      if (bytes > 240) break
      name += ch
    }
    return name
  }
  const idle = (id, title, subtitle) =>
    JSON.stringify({
      id,
      title,
      subtitle,
      label: 'Spotify Desktop',
      command: true,
    })
  const app = Application('com.spotify.client')
  if (action === 'pick') {
    if (!/^pick:spotify:(track|album|playlist):[a-zA-Z0-9]{22}$/.test(selected))
      throw Error('Invalid Spotify item')
    backgroundStart(app, () => app.playTrack(selected.slice(5)))
    return idle('starting', 'Starting playback', 'Waiting for Spotify')
  }
  if (!app.running()) {
    if (action !== 'launch' || selected !== 'launch')
      return idle('launch', 'Start Spotify', 'Resume your queue on the Mac')
    backgroundStart(app, () => app.play())
    return idle('launch', 'Starting Spotify', 'Resuming your queue')
  }

  // Releases have exposed this field in either seconds or milliseconds.
  const seconds = (n) => Math.floor(n >= 10000 ? n / 1000 : n)
  const track = app.currentTrack()
  if (!track) {
    if (action === 'launch' && selected === 'idle') {
      backgroundStart(app, () => app.play())
      return idle('idle', 'Starting playback', 'Sign in to Spotify if prompted')
    }
    return idle('idle', 'Ready to play', 'Resume your Spotify queue')
  }
  const id = text(track.id(), 90)
  if (!id) throw Error('No active track')
  const clamp = (v, max) => Math.max(0, Math.min(max, v))
  if (action !== 'read' && id !== selected) throw Error('Track changed')
  if (!Number.isInteger(amount) || Math.abs(amount) > 100)
    throw Error('Invalid turn')
  switch (action) {
    case 'read':
      break
    case 'toggle':
      app.playpause()
      break
    case 'previous':
      app.previousTrack()
      break
    case 'next':
      app.nextTrack()
      break
    case 'volume':
      if (amount) app.soundVolume = clamp(app.soundVolume() + amount * 2, 100)
      // Only the level changes. The regular read refreshes the clock and cover.
      return JSON.stringify({ id, title: '', level: app.soundVolume() })
    case 'seek':
      const duration = seconds(track.duration())
      if (!(duration > 1)) throw Error('Track cannot be scrubbed')
      if (amount)
        app.playerPosition = clamp(
          app.playerPosition() + amount * 5,
          duration - 1,
        )
      break
    default:
      throw Error('Unsupported control')
  }
  const current = app.currentTrack()
  if (!current)
    return idle('idle', 'Ready to play', 'Resume your Spotify queue')
  const clock = (n) =>
    Math.floor(n / 60) + ':' + ('0' + Math.floor(n % 60)).slice(-2)
  const on = app.playerState() === 'playing'
  const volume = app.soundVolume()
  const elapsed = Math.max(0, Math.floor(app.playerPosition()))
  const length = seconds(current.duration())
  let artwork = ''
  try {
    const url = current.artworkUrl()
    if (/^https:\/\/i\.scdn\.co\/image\/[0-9a-f]{40}$/.test(url)) artwork = url
  } catch (_) {}
  return JSON.stringify({
    id: text(current.id(), 90),
    title: title(current.name()) || 'Untitled',
    subtitle: text(current.artist(), 60),
    label: 'Now playing',
    artwork,
    level: volume,
    step: 2,
    transport: true,
    on,
    metrics: [
      on ? 'Playing' : 'Paused',
      volume + '% vol',
      clock(elapsed) + ' / ' + clock(length),
    ],
  })
}

// Spotify can activate itself as a side effect of playTrack. Watch only
// this command, never regular polling, and respect a user's own app switch.
function backgroundStart(app, start) {
  ObjC.import('AppKit')
  const workspace = $.NSWorkspace.sharedWorkspace
  const spotify = 'com.spotify.client'
  const previous = workspace.frontmostApplication
  const pid = previous.processIdentifier
  const cold = !app.running()
  const clients = $.NSRunningApplication.runningApplicationsWithBundleIdentifier(spotify)
  const hidden = cold || (clients.count > 0 && clients.firstObject.isHidden)
  try {
    if (cold) app.launch()
    start()
  } finally {
    if (pid && ObjC.unwrap(previous.bundleIdentifier) !== spotify) {
      // LaunchServices may deliver the activation just after the Apple Event.
      // Pump AppKit's run loop so frontmostApplication is not a stale snapshot.
      for (let i = 0; i < (cold ? 50 : 24); i++) {
        $.NSRunLoop.currentRunLoop.runUntilDate($.NSDate.dateWithTimeIntervalSinceNow(0.008))
        const current = workspace.frontmostApplication
        if (current.processIdentifier === pid) continue
        if (ObjC.unwrap(current.bundleIdentifier) !== spotify || previous.isTerminated) break
        if (hidden || !previous.activateWithOptions(0)) current.hide
        else {
          // Cooperative activation can succeed without changing focus.
          $.NSRunLoop.currentRunLoop.runUntilDate($.NSDate.dateWithTimeIntervalSinceNow(0.045))
          if (workspace.frontmostApplication.processIdentifier === current.processIdentifier &&
              !previous.isTerminated) current.hide
        }
        break
      }
    }
  }
}
