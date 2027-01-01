import { test } from 'node:test'
import assert from 'node:assert/strict'
import { EventEmitter } from 'node:events'
import { PassThrough } from 'node:stream'
import { setImmediate as settle } from 'node:timers/promises'
import { execFileSync, spawnSync } from 'node:child_process'
import { packets, playerPid, startMirror } from '../apps/video/mirror.mjs'
import { session, snapshotRecords } from '../bridge/native.mjs'

test('only auto-select a video PID, never audio, text or a missing process', () => {
  const mediaType = 'kMRMediaRemoteNowPlayingInfoTypeVideo'
  assert.equal(playerPid({ mediaType, processIdentifier: 51 }), 51)
  assert.equal(playerPid({ mediaType, processIdentifier: '51' }), 0)
  assert.equal(
    playerPid({
      mediaType: 'kMRMediaRemoteNowPlayingInfoTypeAudio',
      processIdentifier: 51,
    }),
    0,
  )
  assert.equal(playerPid(null), 0)
  assert.equal(packets('a'.repeat(90000)), '')
  assert.equal(packets('VEND\t42!'), '')
  const lines = packets('a'.repeat(3076)).trim().split('\n')
  assert.equal(lines.length, 2)
  assert.equal(lines[1], 'V\t3072\t3076\taaaa')
})
test('video backpressure keeps the newest sample and stops capture on exit', async () => {
  const pipe = new EventEmitter()
  pipe.stdout = new PassThrough()
  let killed = false
  pipe.kill = () => {
    killed = true
  }
  const sent = []
  const m = startMirror(
    (s) => sent.push(s),
    'USB',
    async () => 51,
    () => pipe,
  )
  await settle()
  pipe.stdout.write('AAAA\nBBBB\nCCCC\n')
  assert.equal(sent.length, 1)
  m.ack()
  assert.equal(sent[1], 'V\t0\t4\tCCCC\n')
  m.stop()
  pipe.stdout.end('DDDD\n')
  assert.ok(killed)
  assert.equal(sent.length, 2)
})
test('a physical request only starts on the live Video screen, leaving closes it', async () => {
  let count = 0
  const link = session(
    { ids: ['video'], cfg: { steps: {}, refreshMs: 5000 } },
    () => {},
    async (path) =>
      path === '/boot'
        ? {}
        : {
            live: true,
            app: 'video',
            item: { id: 'media' },
            index: 0,
            count: 1,
          },
    undefined,
    'Bluetooth',
    () => {
      count++
      return {
        stop() {
          count--
        },
      }
    },
  )
  link.tick()
  await settle()
  link.receive('MIRROR\tSTART')
  assert.equal(count, 0)
  link.receive('OPEN\tvideo')
  await settle()
  link.receive('MIRROR\tSTART')
  assert.equal(count, 1)
  link.receive('COVER')
  assert.equal(count, 0)
  link.dispose()
})
test('a Switcher page fits one cover and moving selection preserves its identity', async () => {
  const icons = [Buffer.alloc(4608, 15).toString('base64'), '']
  const page = async (i) =>
    snapshotRecords({ ids: ['mac'], cfg: { steps: {} } }, 'mac', async () => ({
      live: true,
      app: 'mac',
      item: { id: 'row' + i },
      icons,
      index: i,
      count: 2,
    }))
  const a = (await page(0)).trim().split('\n'),
    b = (await page(1)).trim().split('\n')
  assert.equal(a.length, 25)
  assert.deepEqual(a.slice(1), b.slice(1))
  assert.match(a[1], /^ART\ticons-/)
  icons[0] = 'bad'
  await assert.rejects(page(1), /icon/)
})
test(
  'macOS constructs paired media events without posting keys',
  { skip: process.platform !== 'darwin' },
  () => {
    const env = { ...process.env, BLOOD_THING_MAC: '1' }
    for (const [name, key] of [
      ['previous', 20],
      ['play', 16],
      ['next', 19],
    ]) {
      const values = execFileSync(
        '/bin/sh',
        ['scripts/mac.sh', 'check', name],
        { env, encoding: 'utf8' },
      )
      assert.deepEqual(values.trim().split('\n').map(Number), [
        key * 65536 + 2560,
        key * 65536 + 2816,
      ])
    }
    assert.notEqual(
      spawnSync('/bin/sh', ['scripts/mac.sh', 'check', 'invalid'], { env })
        .status,
      0,
    )
  },
)
