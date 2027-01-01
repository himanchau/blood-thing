import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { runInNewContext } from 'node:vm'

const source = readFileSync(
  new URL('../apps/spotify/spotify.js', import.meta.url),
  'utf8',
)
function workspace() {
  const actions = []
  const editor = { processIdentifier: 7, bundleIdentifier: 'editor',
    activateWithOptions: () => { actions.push('restore'); desktop.frontmostApplication = editor; return true } }
  const spotify = { processIdentifier: 8, bundleIdentifier: 'com.spotify.client',
    get hide() { actions.push('hide'); return true } }
  const desktop = { frontmostApplication: editor }
  const env = {
    ObjC: { import: () => {}, unwrap: value => value },
    $: {
      NSWorkspace: { sharedWorkspace: desktop },
      NSRunningApplication: { runningApplicationsWithBundleIdentifier: () => ({count: 1, firstObject: spotify}) },
      NSDate: { dateWithTimeIntervalSinceNow: () => 0 },
      NSRunLoop: { currentRunLoop: { runUntilDate() {} } },
    },
  }
  return { actions, editor, spotify, desktop, env }
}
function player(title) {
  let volume = 95,
    position = 1,
    on = true,
    track = 1,
    running = true
  const app = {
    running: () => running,
    launch: () => {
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
            name: () => title || 'Track\t' + track,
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
    ...workspace().env,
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

test('Spotify opens only a selected library URI and can launch from cold', () => {
  const calls = []
  const app = {
    running: () => false,
    launch: () => calls.push('launch'),
    playTrack: (uri) => calls.push(uri),
  }
  const run = runInNewContext(source + '\nrun', { ...workspace().env, Application: () => app })
  for (const input of ['pick:spotify:track:bad', 'pick:https://example.test/', 'pick:spotify:artist:' + 'z'.repeat(22)]) {
    assert.throws(() => run(['pick', '0', input]), /Invalid Spotify item/)
  }
  assert.deepEqual(calls, [])
  for (const type of ['track', 'album', 'playlist']) {
    const uri = 'spotify:' + type + ':' + 'b'.repeat(22)
    assert.equal(JSON.parse(run(['pick', '0', 'pick:' + uri])).id, 'starting')
    assert.deepEqual(calls.splice(0), ['launch', uri])
  }
})

test('Spotify preserves long titles within the display byte budget', () => {
  const long = 'A'.repeat(119) + ' 🎧'.repeat(30)
  const title = player(long).read().title
  assert.equal(title, long.slice(0, 119) + ' 🎧'.repeat(24) + ' ')
  assert.equal(Buffer.byteLength(title), 240)
})

test('Spotify picks restore only a takeover by Spotify, preserving hidden and foreground states', () => {
  for (const state of ['visible', 'cold', 'hidden', 'unchanged', 'switched', 'front', 'quit']) {
    const { actions, editor, spotify, desktop, env } = workspace()
    spotify.isHidden = state === 'hidden'
    if (state === 'front') desktop.frontmostApplication = spotify
    const app = {
      running: () => state !== 'cold',
      launch: () => actions.push('launch'),
      playTrack() {
        if (state === 'quit') editor.isTerminated = true
        if (state !== 'unchanged') desktop.frontmostApplication = state === 'switched'
          ? {processIdentifier: 12, bundleIdentifier: 'other'} : spotify
      },
    }
    const run = runInNewContext(source + '\nrun', { ...env, Application: () => app })
    run(['pick', '0', 'pick:spotify:track:' + 'A'.repeat(22)])
    assert.deepEqual(actions, state === 'visible' ? ['restore'] : state === 'cold'
      ? ['launch','hide'] : state === 'hidden' ? ['hide'] : [], state)
  }
})
