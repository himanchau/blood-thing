import { test } from 'node:test'
import assert from 'node:assert/strict'
import { mkdtempSync, mkdirSync, writeFileSync, rmSync } from 'node:fs'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { tmpdir } from 'node:os'
import { desktopChannels } from '../apps/agents/telemetry.mjs'
import { cover, pixels } from '../apps/spotify/artwork.mjs'

test('Claude reports the latest cached input separately from output and ignores stale processes', (t) => {
  const home = mkdtempSync(join(tmpdir(), 'relay-'))
  t.after(() => rmSync(home, { recursive: true, force: true }))
  const id = 'a'.repeat(36)
  const dir = join(home, '.claude')
  mkdirSync(join(dir, 'sessions'), { recursive: true })
  mkdirSync(join(dir, 'projects', '-repo'), { recursive: true })
  writeFileSync(
    join(dir, 'sessions', '22.json'),
    JSON.stringify({
      pid: 22,
      sessionId: id,
      cwd: '/repo',
      status: 'busy',
      name: 'Render optimization',
      prompt: 'secret',
    }),
  )
  const usage = {
    input_tokens: 500,
    cache_creation_input_tokens: 300,
    cache_read_input_tokens: 200,
    output_tokens: 75,
  }
  writeFileSync(
    join(dir, 'projects', '-repo', id + '.jsonl'),
    JSON.stringify({
      type: 'assistant',
      message: { usage, content: 'secret' },
    }) + '\n{"type":',
  )
  const opts = { home, alive: (n) => n === 22, branch: () => 'main' }
  const [row] = desktopChannels(opts)
  assert.equal(row.subtitle, 'Branch · main')
  assert.equal(row.title, 'Render optimization')
  assert.deepEqual(row.metrics, ['1K ctx', '1.075K last turn', '75 output'])
  assert.equal(JSON.stringify(row).includes('secret'), false)
  assert.deepEqual(desktopChannels({ ...opts, alive: () => false }), [])
})
test('Codex reads the most recent event without exposing prompts, args or paths', async (t) => {
  const sqlite = await import('node:sqlite').catch(() => null)
  if (!sqlite) return t.skip('node:sqlite unavailable')
  const home = mkdtempSync(join(tmpdir(), 'relay-'))
  t.after(() => rmSync(home, { recursive: true, force: true }))
  const dir = join(home, '.codex')
  mkdirSync(join(dir, 'sessions'), { recursive: true })
  const log = join(dir, 'sessions', 'private.jsonl')
  const db = new sqlite.DatabaseSync(join(dir, 'state_5.sqlite'))
  db.exec(
    'CREATE TABLE threads (id,name,cwd,rollout_path,updated_at,tokens_used,git_branch,archived,source,title)',
  )
  db.prepare('INSERT INTO threads VALUES(?,?,?,?,?,?,?,?,?,?)').run(
    'private',
    'GPU',
    '/repo',
    log,
    1000000,
    10,
    'main',
    0,
    'vscode',
    'secret',
  )
  db.close()
  const info = {
    model_context_window: 200000,
    last_token_usage: { total_tokens: 50000 },
    total_token_usage: { total_tokens: 1500000 },
  }
  writeFileSync(
    log,
    [
      { type: 'task_started', text: 'secret' },
      { type: 'token_count', info },
    ]
      .map((payload) => JSON.stringify({ type: 'event_msg', payload }))
      .join('\n'),
  )
  const [row] = desktopChannels({ home, now: 1000000000, branch: () => '' })
  assert.deepEqual(row.metrics, ['25% context', '1.5M tokens', '50K / 200K'])
  assert.equal(row.subtitle, 'Last branch · main')
  assert.match(row.status, /Working/)
  const long = desktopChannels({ home, now: 1000600000, branch: () => '' })
  assert.match(long[0].status, /^Working/)
  const pinned = {
    home,
    now: 1000000000,
    projectLabel: (id) => (id === row.id ? 'Dash' : ''),
    branch: (cwd) =>
      cwd === fileURLToPath(new URL('../', import.meta.url)) ? 'feature' : '',
  }
  const [project] = desktopChannels(pinned)
  assert.match(project.status, /Dash$/)
  assert.equal(project.subtitle, 'Branch · feature')
  const [missing] = desktopChannels({ ...pinned, branch: () => '' })
  assert.equal(missing.subtitle, 'No Git branch')
  writeFileSync(
    log,
    JSON.stringify({ type: 'event_msg', payload: { type: 'task_complete' } }),
  )
  assert.match(desktopChannels(pinned)[0].status, /^Complete/)
  assert.doesNotMatch(JSON.stringify(row), /private|secret/)
})
test('cover requests reject other origins and decode only bounded RGB565', async () => {
  await assert.rejects(
    cover('https://example.com/image/' + '0'.repeat(40)),
    /Invalid cover URL/,
  )
  const b = Buffer.alloc(54 + 144 * 144 * 3)
  b.write('BM')
  b.writeUInt32LE(54, 10)
  b.writeInt32LE(144, 18)
  b.writeInt32LE(144, 22)
  b.writeUInt16LE(24, 28)
  b[54 + 143 * 144 * 3 + 2] = 255
  assert.equal(pixels(b).readUInt16LE(0), 0xf800)
  assert.throws(() => pixels(b.subarray(0, 60)))
})
