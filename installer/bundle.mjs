// The portable build includes only ARM binaries and the public sample catalog.
// Never package .local, an ADB key, a host executable or a firmware image.
import { createHash } from 'node:crypto'
import { execFileSync } from 'node:child_process'
import { readFileSync, writeFileSync, mkdirSync, copyFileSync } from 'node:fs'
import { fileURLToPath, pathToFileURL } from 'node:url'
import { packCatalog } from '../bridge/native.mjs'
import { checkApps } from '../scripts/check-apps.mjs'

const root = fileURLToPath(new URL('../', import.meta.url))
const bundle = root + 'installer/bundle/'
const binaries = ['blood-thing', 'libwave.so', 'blood-radio']
const names = [...binaries, 'apps.json', 'catalog.tsv']
const digest = (bytes) => createHash('sha256').update(bytes).digest('hex')

export function checkedBundle(dir = bundle) {
  const manifest = JSON.parse(readFileSync(dir + 'manifest.json', 'utf8'))
  if (manifest.target !== 'thinglabs-8.9.2-armhf' || manifest.version !== 1)
    throw Error('Unsupported device bundle')
  const files = {}
  for (const name of names) {
    const bytes = readFileSync(dir + name)
    if (digest(bytes) !== manifest.sha256[name])
      throw Error('Damaged bundle · ' + name + '. Extract a fresh release.')
    if (
      binaries.includes(name) &&
      (bytes.toString('hex', 0, 6) !== '7f454c460101' ||
        bytes.readUInt16LE(18) !== 40)
    )
      throw Error('Expected a 32-bit ARM Linux executable')
    files[name] = bytes
  }
  return files
}

export function bundledCatalog(config, dir = bundle) {
  const apps = JSON.parse(checkedBundle(dir)['apps.json'])
  const cfg = JSON.parse(readFileSync(config, 'utf8'))
  const strands = Number(process.env.BLOOD_THING_STRANDS || 16)
  checkApps(apps, cfg, undefined, strands)
  return packCatalog(apps, cfg, strands)
}

if (
  process.argv[1] &&
  pathToFileURL(process.argv[1]).href === import.meta.url
) {
  process.chdir(root)
  if (process.argv[2] === '--build') {
    if (process.env.BLOOD_THING_CONFIG)
      throw Error('Use only the default public configuration')
    const apps = execFileSync('./blood_thing', ['catalog'])
    const cfg = JSON.parse(readFileSync('blood-thing.json'))
    checkApps(JSON.parse(apps), cfg)
    mkdirSync(bundle, { recursive: true })
    for (const name of binaries)
      copyFileSync('.local/native-build/' + name, bundle + name)
    writeFileSync(bundle + 'apps.json', apps)
    writeFileSync(
      bundle + 'catalog.tsv',
      packCatalog(JSON.parse(apps), cfg, 16).data,
    )
    const sha256 = Object.fromEntries(
      names.map((n) => [n, digest(readFileSync(bundle + n))]),
    )
    writeFileSync(
      bundle + 'manifest.json',
      JSON.stringify(
        { version: 1, target: 'thinglabs-8.9.2-armhf', sha256 },
        null,
        2,
      ) + '\n',
    )
  }
  console.log(
    'Portable ARM bundle verified · ' +
      bundledCatalog('blood-thing.json').ids.length +
      ' apps',
  )
}
