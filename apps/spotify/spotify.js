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
  const idle = (id, title, subtitle) =>
    JSON.stringify({
      id,
      title,
      subtitle,
      label: 'Spotify Desktop',
      command: true,
    })
  const app = Application('com.spotify.client')
  if (!app.running()) {
    if (action !== 'launch' || selected !== 'launch')
      return idle('launch', 'Start Spotify', 'Resume your queue on the Mac')
    if (typeof app.launch === 'function') app.launch()
    else app.activate()
    app.play()
    return idle('launch', 'Starting Spotify', 'Resuming your queue')
  }

  // Releases have exposed this field in either seconds or milliseconds.
  const seconds = (n) => Math.floor(n >= 10000 ? n / 1000 : n)
  const track = app.currentTrack()
  if (!track) {
    if (action === 'launch' && selected === 'idle') {
      app.play()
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
    title: text(current.name(), 60) || 'Untitled',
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
