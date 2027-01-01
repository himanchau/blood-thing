import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { marks } from '../web/icons.js'

test('app SVGs match the web atlas and native icon slots', () => {
  execFileSync(process.execPath, ['scripts/icons.mjs', '--check'], {
    env: { ...process.env, PATH: '' },
  })
  const header = readFileSync('native/icons.h', 'utf8')
  const slots = header.match(/mark_ids\[\] = \{([^}]+)\}/)[1]
  assert.deepEqual(Object.keys(marks), JSON.parse('[' + slots + ']'))
})
