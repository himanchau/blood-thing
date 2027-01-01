import test from 'node:test'
import assert from 'node:assert/strict'
import { checkApps } from '../scripts/check-apps.mjs'

function fixture(n = 4, rows = 1) {
  const apps = Array.from({ length: n }, (_, i) => ({
    menu: { id: 'a' + i, name: 'App ' + i },
    index: 0,
    visual: 'bars',
    channels: Array.from({ length: rows }, (_, j) => ({
      id: 'light-' + j,
      title: 'Desk',
      level: 50,
      on: true,
      step: 2,
    })),
  }))
  const cfg = {
    presets: ['a0', 'a1', 'a2', 'a3'],
    accent: '#ff383d',
    disabled: [],
    steps: { a0: 5 },
    keys: { F17: 'a0' },
    dragPixels: 14,
    holdMs: 520,
    refreshMs: 5000,
    idleSeconds: 90,
  }
  return { apps, cfg }
}

test('the entire catalog must fit even when checking a single app', () => {
  const { apps, cfg } = fixture(65, 64)
  assert.throws(() => checkApps(apps, cfg, 'a0'), /64 apps/)
  cfg.disabled.push('a64')
  assert.deepEqual(checkApps(apps, cfg, 'a0'), { enabled: 64, channels: 4096 })
  assert.throws(() => checkApps(apps, cfg, 'a64'), /disabled/)
  assert.throws(() => checkApps(apps, cfg, 'missing'), /extensions.blood/)
  apps[63].channels.push({ id: 'extra', title: 'Extra' })
  assert.throws(() => checkApps(apps, cfg), /4096 channels/)
})

test('reject invalid and duplicate identifiers and out-of-range cursor', () => {
  for (const [change, message] of [
    [
      (a) => {
        a.menu.id = 'Desk!'
      },
      /menu.id/,
    ],
    [
      (a) => {
        a.menu.id = 'a1'
      },
      /Duplicate app ID/,
    ],
    [
      (a) => {
        a.channels[0].id = ''
      },
      /channels\[0\].id/,
    ],
    [
      (a) => {
        a.channels[0].id = 'x\ty'
      },
      /control characters/,
    ],
    [
      (a) => {
        a.channels.push(a.channels[0])
      },
      /stable unique ID/,
    ],
    [
      (a) => {
        a.index = 1
      },
      /index/,
    ],
    [
      (a) => {
        a.channels = []
      },
      /channel count/,
    ],
    [
      (a) => {
        a.channels = Array(1025).fill(a.channels[0])
      },
      /1024/,
    ],
  ]) {
    const { apps, cfg } = fixture()
    change(apps[0])
    assert.throws(() => checkApps(apps, cfg), message)
  }
})

test('UTF-8 field limits and metric count match the shell wire format', () => {
  const { apps, cfg } = fixture()
  const row = apps[0].channels[0]
  row.metrics = ['']
  for (const [obj, key, max] of [
    [apps[0].menu, 'name', 62],
    [row, 'id', 100],
    [row, 'title', 240],
    [row, 'label', 240],
    [row, 'subtitle', 240],
    [row, 'description', 240],
    [row, 'status', 240],
    [row.metrics, 0, 72],
  ]) {
    obj[key] = 'é'.repeat(max / 2)
    checkApps(apps, cfg)
    obj[key] += 'x'
    assert.throws(() => checkApps(apps, cfg), new RegExp('UTF-8 bytes.*' + max))
    obj[key] = 'ok'
  }
  row.metrics = ['1', '2', '3', '4']
  assert.throws(() => checkApps(apps, cfg), /up to 3/)
})

test('configuration and app errors name the field to fix', () => {
  const { apps, cfg } = fixture()
  for (const [key, value] of Object.entries({
    accent: 'red',
    presets: ['a0', 'a1', 'a2', 'a0'],
    disabled: ['a1'],
    steps: { a2: 101 },
    keys: { F15: 'missing' },
    dragPixels: 2,
    holdMs: 100,
    idleSeconds: -1,
    refreshMs: 500.5,
  })) {
    assert.throws(
      () => checkApps(apps, { ...cfg, [key]: value }),
      new RegExp(key),
    )
  }
  assert.throws(() => checkApps(apps, cfg, 'a0', 129), /STRANDS/)
  apps[0].channels[0].level = 101
  assert.throws(() => checkApps(apps, cfg), /level/)
  apps[0].visual = 'custom'
  assert.throws(() => checkApps(apps, cfg), /visual/)
})
