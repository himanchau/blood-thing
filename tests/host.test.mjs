import assert from 'node:assert/strict'
import { spawnSync } from 'node:child_process'
import { mkdir, mkdtemp, readdir, readFile, rm, writeFile } from 'node:fs/promises'
import { fileURLToPath } from 'node:url'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { test } from 'node:test'
import { previewHost } from '../scripts/preview-host.mjs'

test('Blood honors preset order and excludes disabled apps from the menu and input', async (t) => {
  const dir = await mkdtemp(join(tmpdir(), 'dash-host-'))
  t.after(() => rm(dir, { recursive: true, force: true }))
  const config = join(dir, 'config.json')
  const settings = JSON.parse(await readFile('blood-thing.json', 'utf8'))
  settings.presets = ['companion', 'spotify', 'relay', 'mac']
  settings.disabled = ['video']
  await writeFile(config, JSON.stringify(settings))
  const { boot, input, stop } = await previewHost(config)
  t.after(stop)
  assert.equal(boot.first, 'companion')
  assert.equal(boot.apps[0].name, 'Stand-by')
  assert.deepEqual(
    boot.apps.slice(0, 4).map((a) => a.id),
    settings.presets,
  )
  assert.deepEqual(
    boot.apps.slice(0, 4).map((a) => a.preset),
    [1, 2, 3, 4],
  )
  assert.ok(!boot.apps.some((a) => a.id === 'video'))
  await assert.rejects(input({ app: 'video' }), /404/)
  settings.presets[0] = 'video'
  await writeFile(config, JSON.stringify(settings))
  assert.equal(
    spawnSync('./blood_thing', ['catalog'], {
      env: { BLOOD_THING_CONFIG: config },
    }).status,
    2,
  )
})

test('Blood handles concurrent inputs without losing per-app state', async (t) => {
  const { input, stop } = await previewHost()
  t.after(stop)
  const mac = await input({ app: 'mac' })
  assert.equal(mac.live, false)
  const press = { app: 'mac', action: 'press', selected: mac.item.id }
  const results = await Promise.all(
    Array.from({ length: 21 }, () => input(press)),
  )
  assert.equal(results.filter((r) => r.detail).length, 11)
  assert.equal((await input({ app: 'relay' })).detail, false)
  assert.equal((await input({ app: 'mac' })).detail, true)
  assert.match(
    (await input({ ...press, selected: 'obsolete' })).note,
    /changed/,
  )
  assert.equal((await input({ app: 'mac' })).detail, true)
})

test('Stand-by keeps the newest 48 moments and rejects stale saves', async (t) => {
  const { input, stop } = await previewHost()
  t.after(stop)
  const mac = await input({ app: 'mac' })
  const save = { app: 'mac', action: 'save', selected: mac.item.id }
  assert.match((await input({ ...save, live: true })).note, /changed/)
  assert.match((await input({ ...save, selected: 'obsolete' })).note, /changed/)
  for (let i = 0; i < 49; i++) await input(save)
  const clock = await input({ app: 'companion' })
  assert.equal(clock.item.label, 'Stand-by')
  assert.equal(clock.count, 49)
  const turn = {
    app: 'companion',
    action: 'turn',
    delta: 1,
    selected: clock.item.id,
  }
  const latest = await input(turn)
  assert.equal(latest.item.id, 'moment-49')
  assert.equal(latest.item.title, mac.item.title)
  assert.match((await input(turn)).note, /changed/)
  const oldest = await input({ ...turn, selected: latest.item.id, delta: -2 })
  assert.equal(oldest.item.id, 'moment-2')
})

test('Blood preview limits public assets and rejects foreign origins and live integrations', async (t) => {
  const { url, headers, stop } = await previewHost()
  t.after(stop)
  for (const path of ['/', '/device', '/views/companion.js']) {
    const response = await fetch(url + path)
    assert.equal(response.status, 200)
    assert.equal(response.headers.get('cache-control'), 'no-store')
    await response.body.cancel()
  }
  for (const path of [
    '/.local/custom.json',
    '/blood-thing.json',
    '/server.blood',
    '/apps/agents/telemetry.mjs',
    '/apps/standby/view.js',
  ])
    assert.equal((await fetch(url + path)).status, 404)
  const post = (path, headers, body = '{}') =>
    fetch(url + path, { method: 'POST', headers, body })
  assert.equal(
    (await post('/input', { ...headers, origin: 'https://example.org' }))
      .status,
    403,
  )
  assert.equal(
    (await post('/input', { ...headers, 'x-blood-thing': '' })).status,
    403,
  )
  assert.equal((await post('/input', headers, '{')).status, 400)
  assert.equal(
    (
      await post('/agent', {
        'content-type': 'application/json',
        'x-blood-thing': 'mcp',
      })
    ).status,
    403,
  )
  assert.equal((await post('/video', headers)).status, 404)
})

test('no extension, private media, icons or actions on the network preview', async (t) => {
  const { boot, input, stop } = await previewHost()
  t.after(stop)
  assert.deepEqual(
    boot.apps.slice(0, 3).map((a) => a.name),
    ['Agents', 'Video', 'Switcher'],
  )
  for (const app of ['video', 'mac']) {
    const frame = await input({ app })
    assert.equal(frame.live, false)
    assert.equal(frame.item.id, 'offline')
    assert.deepEqual(frame.icons, [])
    assert.doesNotMatch(frame.heading, /Chrome|extension|Pair a video/i)
    const press = await input({
      app,
      action: 'press',
      live: true,
      selected: 'media',
    })
    assert.equal(press.live, false)
    assert.match(press.note, /changed/)
  }
})

test('new-app creates one nested entry, preserves presets and refuses collisions', async (t) => {
  const cwd = await mkdtemp(join(tmpdir(), 'dash-scaffold-'))
  t.after(() => rm(cwd, { recursive: true, force: true }))
  const exe = fileURLToPath(new URL('../blood_thing', import.meta.url))
  const run = (slug) =>
    spawnSync(exe, ['new-app', slug], { cwd, encoding: 'utf8' })
  const registry = join(cwd, 'extensions.blood')
  const config = join(cwd, 'blood-thing.json')
  const original = await readFile('blood-thing.json', 'utf8')
  const initial = await readFile('extensions.blood', 'utf8')
  await mkdir(join(cwd, 'apps', 'taken'), { recursive: true })
  await writeFile(config, original)
  await writeFile(registry, initial)
  for (const slug of ['taken', '../escape', 'relay', 'spotify', 'two--dashes'])
    assert.equal(run(slug).status, 2)
  assert.equal(await readFile(registry, 'utf8'), initial)
  const first = run('desk-light')
  assert.equal(first.status, 0, first.stderr)
  const app = join(cwd, 'apps', 'desk-light', 'app.blood')
  const source = await readFile(app, 'utf8')
  assert.match(source, /pub fn app_desk_light\(\) -> App/)
  assert.match(source, /id: "desk-light"/)
  assert.equal(run('desk-light').status, 2)
  assert.equal(await readFile(app, 'utf8'), source)
  assert.equal(
    await readFile(registry, 'utf8'),
    initial.replace('// New apps', 'app_desk_light(),\n        // New apps'),
  )
  assert.equal(await readFile(config, 'utf8'), original)
  assert.deepEqual((await readdir(cwd)).sort(), [
    'apps',
    'blood-thing.json',
    'extensions.blood',
  ])
})
