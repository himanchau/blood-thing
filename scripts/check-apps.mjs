import { execFileSync } from 'node:child_process'
import { readFileSync } from 'node:fs'
import { fileURLToPath, pathToFileURL } from 'node:url'
import { packCatalog } from '../bridge/native.mjs'

const visuals = ['signal', 'bars', 'sun', 'orb', 'record', 'presence', 'camera']
const bindings = ['left', 'right', 'press', 'hold', 'back', 'save', 'menu']
const slug = /^[a-z][a-z0-9-]{0,31}$/

function requireValue(valid, message) {
  if (!valid) throw Error(message)
}

function range(name, n, low, high) {
  requireValue(
    Number.isInteger(n) && n >= low && n <= high,
    `${name} must be an integer from ${low} to ${high}`,
  )
}

function field(name, text, max, required = false) {
  if (!required && text === undefined) return
  requireValue(
    typeof text === 'string' && (!required || text.trim()),
    `${name} must be ${required ? 'a nonempty string' : 'a string'}`,
  )
  requireValue(
    !/[\x00-\x1f\x7f]/.test(text),
    `${name} must be single-line text without control characters`,
  )
  const size = Buffer.byteLength(text)
  requireValue(
    size <= max,
    `${name} is ${size} UTF-8 bytes, shorten it to ${max} or fewer`,
  )
}

function validateConfig(cfg, ids) {
  requireValue(
    typeof cfg?.accent === 'string' && /^#[a-f0-9]{6}$/i.test(cfg.accent),
    'Set accent to a six-digit color such as #ff383d',
  )
  range('dragPixels', cfg.dragPixels, 3, 100)
  range('holdMs', cfg.holdMs, 200, 2000)
  range('refreshMs', cfg.refreshMs, 1000, 60000)
  range('idleSeconds', cfg.idleSeconds, 0, 86400)
  requireValue(
    Array.isArray(cfg.presets) &&
      cfg.presets.length === 4 &&
      new Set(cfg.presets).size === 4,
    'Set presets to four distinct app IDs',
  )
  requireValue(Array.isArray(cfg.disabled), 'Set disabled to a list of app IDs')
  for (const id of cfg.disabled)
    requireValue(ids.has(id), `Unknown disabled app ${id}`)
  for (const id of cfg.presets) {
    requireValue(
      ids.has(id),
      `Unknown preset ${id}. Register it in extensions.blood or replace it`,
    )
    requireValue(
      !cfg.disabled.includes(id),
      `Preset ${id} is disabled. Enable it or replace the preset`,
    )
  }
  for (const name of ['steps', 'keys']) {
    const value = cfg[name]
    requireValue(
      value && typeof value === 'object' && !Array.isArray(value),
      `Set ${name} to a JSON object`,
    )
  }
  for (const [id, step] of Object.entries(cfg.steps)) {
    requireValue(ids.has(id), `Unknown app in steps.${id}`)
    range(`steps.${id}`, step, 1, 100)
  }
  for (const [code, action] of Object.entries(cfg.keys)) {
    requireValue(
      code.trim() && (bindings.includes(action) || ids.has(action)),
      `keys.${code} must map to an app ID or one of ${bindings.join(', ')}`,
    )
  }
}

function validateChannels(id, app) {
  const { channels, index, menu, visual } = app
  field(`${id}.menu.name`, menu.name, 62, true)
  requireValue(
    visuals.includes(visual),
    `${id}.visual must be one of ${visuals.join(', ')}`,
  )
  requireValue(Array.isArray(channels), `${id}.channels must be a list`)
  range(`${id} channel count`, channels.length, 1, 1024)
  range(`${id}.index`, index, 0, channels.length - 1)
  const seen = new Set()
  for (const [i, row] of channels.entries()) {
    const path = `${id}.channels[${i}]`
    field(`${path}.id`, row?.id, 100, true)
    requireValue(
      !seen.has(row.id),
      `${path}.id duplicates "${row.id}". Give each channel a stable unique ID`,
    )
    seen.add(row.id)
    field(`${path}.title`, row.title, 240, true)
    for (const key of ['label', 'subtitle', 'description', 'status'])
      field(`${path}.${key}`, row[key], 240)
    if (row.level != null) range(`${path}.level`, row.level, 0, 100)
    if (row.step !== undefined) range(`${path}.step`, row.step, 1, 100)
    const metrics = row.metrics ?? []
    requireValue(
      Array.isArray(metrics) && metrics.length <= 3,
      `${path}.metrics accepts up to 3 strings`,
    )
    for (const [n, metric] of metrics.entries())
      field(`${path}.metrics[${n}]`, metric, 72)
  }
}

// The shell installs the whole catalog together. Even a targeted check must
// detect collisions with other apps and verify the four physical presets.
export function checkApps(apps, cfg, target, strands = 0) {
  requireValue(
    Array.isArray(apps),
    'Expected a Blood catalog. Rebuild with npm run build',
  )
  const ids = new Set()
  for (const [i, app] of apps.entries()) {
    const id = app?.menu?.id
    requireValue(
      typeof id === 'string' && slug.test(id),
      `apps[${i}].menu.id needs a stable lowercase ID of up to 32 letters, digits or hyphens starting with a letter`,
    )
    requireValue(
      !ids.has(id),
      `Duplicate app ID "${id}". Check catalog.blood and extensions.blood`,
    )
    ids.add(id)
  }
  validateConfig(cfg, ids)
  if (target !== undefined) {
    requireValue(
      ids.has(target),
      `Unknown app "${target}". Check extensions.blood and rebuild`,
    )
    requireValue(
      !cfg.disabled.includes(target),
      `Enable ${target} by removing it from disabled`,
    )
  }
  let enabled = 0,
    channels = 0
  for (const app of apps) {
    const id = app.menu.id
    validateChannels(id, app)
    if (cfg.disabled.includes(id)) continue
    enabled++
    channels += app.channels.length
    requireValue(
      enabled <= 64,
      `At ${id}, more than 64 apps are enabled. Disable an unused app`,
    )
    requireValue(
      channels <= 4096,
      `At ${id}, more than 4096 channels are enabled. Reduce the catalog`,
    )
  }
  packCatalog(apps, cfg, strands)
  return { enabled, channels }
}

if (
  process.argv[1] &&
  pathToFileURL(process.argv[1]).href === import.meta.url
) {
  try {
    const [, , target, extra] = process.argv
    requireValue(
      extra === undefined,
      'Usage: node scripts/check-apps.mjs [app-id]',
    )
    const root = fileURLToPath(new URL('../', import.meta.url))
    const config = process.env.BLOOD_THING_CONFIG || root + 'blood-thing.json'
    const cfg = JSON.parse(readFileSync(config, 'utf8'))
    let raw
    try {
      raw = execFileSync(root + 'blood_thing', ['catalog', '--raw'], {
        cwd: root,
        encoding: 'utf8',
        maxBuffer: 16 * 1024 * 1024,
      })
    } catch {
      throw Error('Cannot read the Blood catalog. Run npm run build and retry')
    }
    const apps = JSON.parse(raw)
    const strands = Number(process.env.BLOOD_THING_STRANDS || 0)
    const { enabled, channels } = checkApps(apps, cfg, target, strands)
    console.log(
      `${target || 'Catalog'} ready · ${enabled}/64 apps · ${channels}/4096 channels`,
    )
  } catch (error) {
    console.error('App check failed · ' + error.message)
    process.exitCode = 1
  }
}
