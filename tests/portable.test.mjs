import test from 'node:test'
import assert from 'node:assert/strict'
import { mkdtempSync, cpSync, appendFileSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, sep } from 'node:path'
import { bundledCatalog, checkedBundle } from '../installer/bundle.mjs'

test('portable catalog and ARM files work without a host compiler', () => {
  const snapshot = bundledCatalog('blood-thing.json')
  assert.equal(snapshot.ids.length, 9)
  assert.deepEqual(snapshot.ids, [
    'relay',
    'video',
    'mac',
    'spotify',
    'companion',
    'inbox',
    'snake',
    'orbit',
    'bloom',
  ])
  assert.doesNotMatch(
    snapshot.data,
    /Waveform Studio|Redshift|Moss Circuit|Building the dial simulator|Home Assistant|Preview/,
  )
  assert.ok(snapshot.data.endsWith('END\n'))
})
test('portable release refuses changed executable bytes', (t) => {
  const dir = mkdtempSync(join(tmpdir(), 'blood portable ')) + sep
  t.after(() => rmSync(dir, { recursive: true, force: true }))
  cpSync('installer/bundle', dir, { recursive: true })
  appendFileSync(join(dir, 'blood-thing'), 'extra')
  assert.throws(() => checkedBundle(dir), /Damaged bundle/)
})
