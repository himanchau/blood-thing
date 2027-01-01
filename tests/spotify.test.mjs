import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { runInNewContext } from 'node:vm'

const source = readFileSync(
  new URL('../apps/spotify/spotify.js', import.meta.url),
  'utf8',
)
function player() {
  let volume = 95,
    position = 1,
    on = true,
    track = 1,
    running = true
  const app = {
    running: () => running,
    activate: () => {
      running = true
    },
    play: () => {
      on = true
      if (!track) track = 1
    },
    currentTrack: () =>
      track === 0
        ? null
        : {
            name: () => 'Track\t' + track,
            artist: () => 'Artist',
            artworkUrl: () => 'https://i.scdn.co/image/' + 'a'.repeat(40),
            duration: () => 90000,
            id: () => 'song' + track,
          },
    playerState: () => (on ? 'playing' : 'paused'),
    playpause: () => {
      on = !on
    },
    nextTrack: () => track++,
    previousTrack: () => track--,
    get soundVolume() {
      return () => volume
    },
    set soundVolume(v) {
      volume = v
    },
    get playerPosition() {
      return () => position
    },
    set playerPosition(v) {
      position = v
    },
  }
  const run = runInNewContext(source + '\nrun', {
    Application: (id) => {
      assert.equal(id, 'com.spotify.client')
      return app
    },
  })
  return {
    stop: () => {
      running = false
    },
    idle: () => {
      track = 0
    },
    read: (action = 'read', amount = 0, id = 'song1') =>
      JSON.parse(run([action, String(amount), id])),
  }
}
test('Spotify restricts track actions to the selected track and bounds the dial', () => {
  const { read } = player()
  assert.equal(read().title, 'Track 1')
  const changed = read('volume', 8)
  assert.equal(changed.level, 100)
  assert.equal(changed.id, 'song1')
  assert.equal(changed.artwork, undefined)
  assert.equal(read('volume', -100).level, 0)
  assert.equal(read('seek', 100).metrics[2], '1:29 / 1:30')
  assert.equal(read('seek', -20).metrics[2], '0:00 / 1:30')
  assert.equal(read('toggle').on, false)
  assert.equal(read('next').id, 'song2')
  assert.throws(() => read('toggle'), /Track changed/)
  assert.equal(read('previous', 0, 'song2').id, 'song1')
  assert.throws(() => read('bogus'), /Unsupported/)
  assert.throws(() => read('volume', 101), /Invalid turn/)
})
test('Reading Spotify cannot launch it or generate a pretend track', () => {
  const p = player()
  p.stop()
  assert.equal(p.read().id, 'launch')
  assert.equal(p.read().id, 'launch')
  p.read('launch', 0, 'launch')
  assert.equal(p.read().id, 'song1')
  p.idle()
  assert.equal(p.read().id, 'idle')
  assert.equal(p.read().level, undefined)
  assert.equal(p.read().command, true)
  p.read('launch', 0, 'idle')
  assert.ok(p.read().on)
  assert.equal(p.read().artwork.length, 64)
})
