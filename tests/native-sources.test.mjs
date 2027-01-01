import { test } from 'node:test'
import assert from 'node:assert/strict'
import { EventEmitter, once } from 'node:events'
import {
  mkdirSync,
  mkdtempSync,
  renameSync,
  rmSync,
  utimesSync,
  writeFileSync,
} from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
import { setTimeout as pause } from 'node:timers/promises'
import { nativeBuild, watchCatalog } from '../scripts/native-sources.mjs'

function fixture(t) {
  const root = mkdtempSync(join(tmpdir(), 'dash-watch-'))
  const path = (file) => join(root, file)
  function write(file, data = 'fixture') {
    mkdirSync(dirname(path(file)), { recursive: true })
    writeFileSync(path(file), data)
  }
  write('settings/custom.json')
  const events = new EventEmitter()
  const changes = []
  let close
  async function start(bundled = false) {
    close = watchCatalog(
      { root, config: path('settings/custom.json'), bundled },
      (source) => {
        changes.push(source)
        events.emit('change', source)
      },
    )
    // macOS may deliver events queued during fixture setup.
    await pause(120)
    changes.length = 0
    return close
  }
  t.after(() => {
    close?.()
    rmSync(root, { recursive: true, force: true })
  })
  async function expectChange(action, source = true) {
    const event = once(events, 'change', { signal: AbortSignal.timeout(3000) })
    action()
    try {
      assert.deepEqual(await event, [source])
    } catch (error) {
      throw new Error('Watcher failed after ' + action, { cause: error })
    }
  }
  return { root, path, write, start, changes, expectChange }
}

test('native catalog follows nested app writes, atomic saves and folder moves', async (t) => {
  const { path, write, start, expectChange } = fixture(t)
  await start()
  const app = 'apps/desk-light/app.blood'
  await expectChange(() => write(app))
  await expectChange(() => write(app, 'edited'))
  await expectChange(() => {
    write(app + '.tmp', 'replaced')
    renameSync(path(app + '.tmp'), path(app))
  })
  await expectChange(() => write('apps/desk-light/ui/detail.blood'))
  await expectChange(() =>
    renameSync(path('apps/desk-light'), path('apps/lamps')),
  )
  const detail = 'apps/lamps/ui/detail.blood'
  await expectChange(() => write(detail, 'still watched'))
  const moved = 'apps/lamps/ui/panel.blood'
  await expectChange(() => renameSync(path(detail), path(moved)))
  await expectChange(() => rmSync(path(moved)))
  await expectChange(() => rmSync(path('apps/lamps'), { recursive: true }))
  await expectChange(() => write('extensions.blood'))
})

test('renderer packages and assets do not trigger host builds', async (t) => {
  const { path, write, start, changes, expectChange } = fixture(t)
  const pkg = 'apps/orbit/renderer/package.blood'
  write('apps/orbit/app.blood')
  write(pkg)
  await start()
  write('apps/orbit/renderer/game.blood')
  write('apps/orbit/draw.h')
  write('apps/orbit/README.md')
  write('renderer/arcade/game.blood')
  write('package.blood')
  await pause(200)
  assert.deepEqual(changes, [])
  // A removed manifest makes the previously excluded sources visible.
  await expectChange(() => rmSync(path(pkg)))
  await expectChange(() => write(pkg))
})

for (const bundled of [true, false]) {
  test(`custom settings reload without compilation, bundled=${bundled}`, async (t) => {
    const { path, write, start, changes, expectChange } = fixture(t)
    const close = await start(bundled)
    if (bundled) {
      write('apps/agents/app.blood')
      write('catalog.blood')
    }
    await expectChange(() => {
      write('settings/new.json')
      renameSync(path('settings/new.json'), path('settings/custom.json'))
    }, false)
    await pause(100)
    assert.ok(changes.every((source) => !source))
    close()
    changes.length = 0
    write('settings/custom.json')
    write('catalog.blood')
    await pause(100)
    assert.deepEqual(changes, [])
  })
}

test('temporary shell rebuilds only the affected native layers', (t) => {
  const { root, path, write } = fixture(t)
  const build = () => nativeBuild(root, 'out')
  write('apps/agents/app.blood')
  assert.equal(build(), 'build-native')
  for (const name of ['blood_wave.h', 'libwave.so', 'blood-thing']) {
    write('out/' + name)
    utimesSync(path('out/' + name), 200, 200)
  }
  write('apps/agents/live.blood')
  write('apps/new-app/app.blood')
  write('extensions.blood')
  write('renderer/.blood/cache.blood')
  assert.equal(build(), undefined)
  for (const file of [
    'apps/agents/draw.h',
    'native/games.c',
    'scripts/build-shell.mjs',
    'out/blood_wave.h',
  ]) {
    write(file)
    assert.equal(build(), 'build-shell', file)
    utimesSync(path(file), 100, 100)
  }
  for (const file of [
    'renderer/arcade/games.blood',
    'renderer/package.blood',
    'apps/agents/renderer/tokens.blood',
    'apps/orbit/renderer/package.blood',
    'workspace.blood',
    'package.lock',
    'scripts/build-native-renderer.mjs',
  ]) {
    write(file)
    assert.equal(build(), 'build-native', file)
    utimesSync(path(file), 100, 100)
    assert.equal(build(), undefined, file)
  }
})
