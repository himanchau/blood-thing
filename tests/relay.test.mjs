import { test } from 'node:test'
import assert from 'node:assert/strict'
import {
  mkdtempSync,
  mkdirSync,
  writeFileSync,
  rmSync,
  readFileSync,
  statSync,
} from 'node:fs'
import { join } from 'node:path'
import { tmpdir } from 'node:os'
import { channels, focus, meter, usage, scripts } from '../apps/agents/relay.mjs'

function fixture(t) {
  const base = mkdtempSync(join(tmpdir(), 'blood-relay-'))
  t.after(() => rmSync(base, { recursive: true, force: true }))
  const calls = []
  const state = {
    base,
    enabled: true,
    now: 550000,
    self: 125,
    panes:
      'A-1\t100\t/dev/ttys010\t/repo/mine\nB-2\t200\t/dev/ttys020\t/repo/mine\n',
    ps: '100 1 ttys010 /bin/zsh\n 110 100 ttys010 /usr/bin/claude\n 125 110 ttys010 node\n200 1 ttys020 codex',
    exec: (cmd, args) => {
      calls.push([cmd, ...args])
      if (cmd === '/usr/bin/osascript') {
        if (args[1] === scripts.list) return state.panes
        if (args[1] === scripts.ghostty)
          return state.panes?.includes(args[2] + '\t' + args[3] + '\t')
            ? ''
            : null
        if (args[1] === scripts.terminal) return ''
      }
      if (cmd === '/bin/ps') return args[0] === '-p' ? 'ttys010' : state.ps
      if (cmd === '/usr/bin/git') return 'feat/relay'
      throw Error('Unexpected executable')
    },
    calls,
  }
  return state
}

test('Relay discovers real metadata, keeps project paths local and focuses by ID plus PID', (t) => {
  const f = fixture(t)
  const rows = channels(f)
  assert.equal(rows.length, 2)
  assert.deepEqual(
    rows.map((r) => r.label),
    ['Claude Code', 'Codex'],
  )
  assert.equal(rows[0].title, 'mine')
  assert.equal(rows[0].subtitle, 'Branch · feat/relay')
  assert.equal(f.calls.filter((c) => c[0] === '/usr/bin/git').length, 1)
  assert(!JSON.stringify(rows).includes('/repo'))
  assert.deepEqual(rows[0].metrics, ['ttys010'])
  assert.ok(focus(rows[0].id, f))
  assert.deepEqual(f.calls.at(-1).slice(-2), ['A-1', '100'])
  f.panes = f.panes.replace('A-1\t100', 'A-1\t777')
  assert(!focus(rows[0].id, f))
  assert(!focus('g:bad path:100', f))
  f.panes = null
  assert.equal(channels(f)[0].command, false)
  assert.match(channels(f)[0].title, /unavailable/)
})

test('Relay requires opt-in, bounds names and ignores invalid identities', (t) => {
  const f = fixture(t)
  f.enabled = false
  assert(!focus('g:A-1:100', f))
  assert.equal(channels(f)[0].command, false)
  assert.equal(f.calls.length, 0)
  f.enabled = true
  f.panes =
    'A-1\t100\t/dev/ttys010\t/repo/' +
    '🍎'.repeat(140) +
    '\n' +
    f.panes +
    'bad\t-1\t/device\t/\n'
  const list = channels(f)
  assert.equal(list.length, 2)
  assert.ok(Buffer.byteLength(list[0].title) <= 240)
  assert.ok(list[0].title.endsWith('…'))
})

test('Terminal registrations expire when the foreground child leaves the tty', (t) => {
  const f = fixture(t)
  f.enabled = false
  const folder = join(f.base, 'sessions')
  mkdirSync(folder, { mode: 0o700 })
  writeFileSync(
    join(folder, '99.json'),
    JSON.stringify({
      tty: '/dev/ttys020',
      pid: 200,
      command: 'codex',
      project: 'demo',
    }),
    { mode: 0o600 },
  )
  const [row] = channels(f)
  assert.equal(row.label, 'Codex')
  assert.ok(focus(row.id, f))
  f.ps = ''
  assert.equal(channels(f)[0].command, false)
  assert(!focus(row.id, f))
})

test('Provider counters use published fields and omit unknown values', () => {
  assert.deepEqual(
    usage('codex', {
      params: {
        tokenUsage: {
          last: { totalTokens: 500 },
          total: { totalTokens: 10000 },
          modelContextWindow: 2500,
        },
      },
    }),
    { tokens: 10000, context: 20 },
  )
  assert.deepEqual(
    usage('opencode', {
      type: 'message.updated',
      properties: {
        info: {
          role: 'assistant',
          tokens: {
            input: 10,
            output: 4,
            reasoning: 3,
            cache: { read: 9, write: 7 },
          },
        },
      },
    }),
    { tokens: 33, context: null },
  )
  assert.deepEqual(
    usage('claude', { context_window: { used_percentage: 0 } }),
    { tokens: null, context: 0 },
  )
  assert.equal(
    usage('opencode', { properties: { info: { role: 'user' } } }),
    null,
  )
  assert.equal(
    usage('claude', { context_window: { used_percentage: 111 } }),
    null,
  )
  assert.equal(
    usage('codex', { tokenUsage: { total: { totalTokens: -1 } } }),
    null,
  )
})

test('The meter binds to a parent on this tty, strips private text and expires stale data', (t) => {
  const f = fixture(t)
  const event = {
    context_window: {
      used_percentage: 21.5,
      total_input_tokens: 1234,
      total_output_tokens: 5,
    },
    session_id: 'private',
    prompt: 'secret',
  }
  assert.equal(
    meter('codex', { tokenUsage: { total: { totalTokens: 8 } } }, f),
    false,
  )
  assert.ok(meter('claude', event, f))
  const file = join(f.base, 'relay', 'ttys010.json')
  assert.equal(statSync(file).mode & 0o777, 0o600)
  assert.deepEqual(JSON.parse(readFileSync(file)), {
    pid: 110,
    provider: 'claude',
    at: f.now,
    tokens: 1239,
    context: 22,
  })
  assert.deepEqual(channels(f)[0].metrics, [
    'ttys010',
    '22% context',
    '1,239 tokens',
  ])
  f.now += 300001
  assert.deepEqual(channels(f)[0].metrics, ['ttys010'])
  f.now -= 300001
  f.ps = f.ps.replace('110 100', '117 100')
  assert.deepEqual(channels(f)[0].metrics, ['ttys010'])
})

test('Relay identifies a detached checkout and avoids the Ghostty tab class', (t) => {
  const f = fixture(t)
  const exec = f.exec
  f.exec = (cmd, args) =>
    cmd === '/usr/bin/git'
      ? args.includes('rev-parse')
        ? '55abcde'
        : null
      : exec(cmd, args)
  assert.equal(channels(f)[0].subtitle, 'Detached · 55abcde')
  assert.doesNotMatch(scripts.list, /& tab &/)
  assert.match(scripts.list, /ASCII character 9/)
})
