import { test } from 'node:test'
import assert from 'node:assert/strict'
import { mkdtempSync, rmSync } from 'node:fs'
import { join } from 'node:path'
import { tmpdir } from 'node:os'
import { acquire } from '../scripts/native-lease.mjs'

function home(t) {
  const dir = mkdtempSync(
    join(process.platform === 'darwin' ? '/tmp' : tmpdir(), 'bt-'),
  )
  t.after(() => rmSync(dir, { recursive: true, force: true }))
  return dir
}
test('manual USB launch waits for an automatic owner to exit, never evicts another manual session', async (t) => {
  const dir = home(t)
  const auto = await acquire('paired', true, dir)
  let stopped = false
  auto.stop = () => {
    stopped = true
    setImmediate(() => auto.release())
  }
  await assert.rejects(acquire('paired', true, dir), { code: 'SESSION_BUSY' })
  assert.equal(stopped, false)
  const manual = await acquire('paired', false, dir)
  try {
    assert.equal(stopped, true)
    await assert.rejects(acquire('paired', false, dir), {
      code: 'SESSION_BUSY',
    })
    await assert.rejects(acquire('paired', true, dir), { code: 'SESSION_BUSY' })
  } finally {
    manual.release()
  }
  const later = await acquire('paired', true, dir)
  later.release()
})
