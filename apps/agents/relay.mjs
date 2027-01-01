import { channelId, desktopChannels } from './telemetry.mjs'
// Relay's local macOS boundary. Read only terminal metadata, never titles,
// prompts, process arguments, scrollback, transcripts or agent credentials.
import { spawnSync } from 'node:child_process'
import {
  readFileSync,
  readdirSync,
  mkdirSync,
  lstatSync,
  writeFileSync,
  renameSync,
  rmSync,
} from 'node:fs'
import { basename, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const root = fileURLToPath(new URL('../../.local/', import.meta.url))
const labels = new Map([
  ['claude', 'Claude Code'],
  ['codex', 'Codex'],
  ['opencode', 'OpenCode'],
])
const ttyPattern = /^\/dev\/ttys[0-9]{1,6}$/
const validPid = (n) => Number.isSafeInteger(n) && n > 0 && n <= 2147483647
const bounded = (s, max = 52) => {
  const safe = String(s || '')
    .replace(/[\x00-\x1f\x7f]/g, ' ')
    .trim()
  return [...safe].length <= max
    ? safe
    : [...safe].slice(0, max - 1).join('') + '…'
}
const run = (cmd, args, timeout = 600) => {
  const r = spawnSync(cmd, args, {
    encoding: 'utf8',
    maxBuffer: 256 * 1024,
    timeout,
    stdio: ['ignore', 'pipe', 'ignore'],
  })
  return r.status === 0 ? r.stdout.trimEnd() : null
}

// Keep all paths out of executable script text. A closing split is skipped
// on enumeration and fails closed on focus. A tty alone can be recycled.
export const scripts = {
  // Ghostty defines a class named “tab”. Capture the separator before tell.
  list: `set separatorChar to ASCII character 9
if application "Ghostty" is not running then return ""
tell application "Ghostty"
  set resultText to ""
  repeat with pane in terminals
    try
      set sid to id of pane as text
      set processID to pid of pane as text
      set ttyName to tty of pane as text
      set cwd to working directory of pane as text
      if cwd contains linefeed or cwd contains return or cwd contains tab then set cwd to ""
      set resultText to resultText & sid & separatorChar & processID & separatorChar & ttyName & separatorChar & cwd & linefeed
    end try
  end repeat
  return resultText
end tell`,
  ghostty: `on run argv
  set targetID to item 1 of argv
  set expectedPID to item 2 of argv
  if application "Ghostty" is not running then error "Session closed"
  tell application "Ghostty"
    set targetPane to terminal id targetID
    if (id of targetPane as text) is not targetID then error "Session closed"
    if (pid of targetPane as text) is not expectedPID then error "Session changed"
    focus targetPane
    activate
  end tell
end run`,
  terminal: `on run argv
  set targetTTY to item 1 of argv
  if application "Terminal" is not running then error "Session closed"
  tell application "Terminal"
    repeat with win in windows
      repeat with pane in tabs of win
        if tty of pane is targetTTY then
          set selected tab of win to pane
          set miniaturized of win to false
          set index of win to 1
          activate
          return
        end if
      end repeat
    end repeat
  end tell
  error "Session closed"
end run`,
}

function record(file) {
  try {
    const info = lstatSync(file)
    if (
      !info.isFile() ||
      info.size > 4096 ||
      info.uid !== process.getuid() ||
      info.mode & 0o077
    )
      return
    return JSON.parse(readFileSync(file, 'utf8'))
  } catch {
    return
  }
}

function terminals(base, enabled, exec) {
  const rows = []
  let failed = false
  if (enabled) {
    const list = exec('/usr/bin/osascript', ['-e', scripts.list], 1000)
    failed = list === null
    for (const line of (list || '').split('\n')) {
      const [sid, raw, tty, cwd = ''] = line.split('\t')
      const pid = Number(raw)
      if (
        !/^[a-zA-Z0-9_-]{1,75}$/.test(sid) ||
        !validPid(pid) ||
        !ttyPattern.test(tty)
      )
        continue
      rows.push({
        id: 'g:' + sid + ':' + pid,
        pid,
        tty,
        cwd,
        project: basename(cwd),
        host: 'Ghostty',
      })
      if (rows.length === 64) break
    }
  }
  const dir = join(base, 'sessions')
  let files = []
  try {
    files = readdirSync(dir)
  } catch {}
  for (const name of files) {
    if (rows.length === 64) break
    if (!/^\d+\.json$/.test(name)) continue
    const entry = record(join(dir, name))
    if (
      !labels.has(entry?.command) ||
      !validPid(entry.pid) ||
      !ttyPattern.test(entry.tty)
    )
      continue
    rows.push({
      ...entry,
      cwd: '',
      id: 't:' + basename(entry.tty) + ':' + entry.pid,
      host: 'Terminal',
    })
  }
  return { rows, failed }
}

// Restrict ps to candidate terminals and executable names. Some agent
// launchers are Node parents with a native child on the same tty.
function processes(ttys, exec) {
  const rows = new Map()
  if (!ttys.length) return rows
  const output = exec('/bin/ps', [
    '-t',
    ttys.map((t) => basename(t)).join(','),
    '-o',
    'pid=,ppid=,tty=,comm=',
  ])
  for (const line of (output || '').split('\n')) {
    const [, p, parent, tty, command] =
      line.match(/^\s*(\d+)\s+(\d+)\s+(ttys\d+)\s+(.+)$/) || []
    if (p)
      rows.set(+p, {
        pid: +p,
        parent: +parent,
        tty: '/dev/' + tty,
        name: basename(command).toLowerCase(),
      })
  }
  return rows
}

function agentFor(session, table) {
  for (const p of table.values()) {
    if (p.tty !== session.tty || !labels.has(p.name)) continue
    let ancestor = p
    for (let i = 0; i < 12 && ancestor?.tty === session.tty; i++) {
      if (ancestor.pid === session.pid) return p
      ancestor = table.get(ancestor.parent)
    }
  }
}

const count = (x) => (Number.isSafeInteger(x) && x >= 0 ? x : null)
const pct = (x) =>
  Number.isFinite(x) && x >= 0 && x <= 100 ? Math.round(x) : null
const plus = (xs) =>
  xs.every((x) => count(x) !== null)
    ? count(xs.reduce((a, b) => a + b, 0))
    : null

// Accept only a provider's published counters. Never infer a missing limit
// from the model name or sum cached tokens twice.
export function usage(provider, event) {
  let tokens = null,
    context = null
  if (provider === 'claude') {
    const c = event?.context_window
    tokens = plus([c?.total_input_tokens, c?.total_output_tokens])
    context = pct(c?.used_percentage)
  } else if (provider === 'codex') {
    const t = (event?.params ?? event)?.tokenUsage
    tokens = count(t?.total?.totalTokens)
    const last = count(t?.last?.totalTokens)
    const limit = count(t?.modelContextWindow)
    if (limit && last !== null) context = pct((100 * last) / limit)
  } else if (provider === 'opencode') {
    const info = event?.properties?.info
    if (event?.type !== 'message.updated' || info?.role !== 'assistant')
      return null
    const t = info.tokens
    tokens =
      count(t?.total) ??
      plus([t?.input, t?.output, t?.reasoning, t?.cache?.read, t?.cache?.write])
  }
  return tokens === null && context === null ? null : { tokens, context }
}

function gaugeName(base, tty) {
  return join(base, 'relay', basename(tty) + '.json')
}

export function meter(
  provider,
  event,
  { base = root, exec = run, now = Date.now(), self = process.pid } = {},
) {
  const data = usage(provider, event)
  if (!data) return false
  const tty =
    '/dev/' + (exec('/bin/ps', ['-p', String(self), '-o', 'tty=']) || '').trim()
  if (!ttyPattern.test(tty)) return false
  const table = processes([tty], exec)
  let parent = table.get(self)
  for (let i = 0; i < 12 && parent?.tty === tty; i++) {
    if (parent.name === provider) {
      const path = gaugeName(base, tty)
      mkdirSync(join(base, 'relay'), { recursive: true, mode: 0o700 })
      const tmp = path + '.' + process.pid
      writeFileSync(
        tmp,
        JSON.stringify({ ...data, at: now, pid: parent.pid, provider }),
        { mode: 0o600, flag: 'wx' },
      )
      renameSync(tmp, path)
      return data
    }
    parent = table.get(parent.parent)
  }
  return false
}

function readings(session, agent, base, now) {
  const gauge = record(gaugeName(base, session.tty))
  if (
    !agent ||
    gauge?.pid !== agent.pid ||
    gauge.provider !== agent.name ||
    !Number.isSafeInteger(gauge.at) ||
    gauge.at > now ||
    now - gauge.at > 300000
  )
    return []
  const stats = []
  if (pct(gauge.context) !== null) stats.push(gauge.context + '% context')
  if (count(gauge.tokens) !== null)
    stats.push(gauge.tokens.toLocaleString('en-US') + ' tokens')
  return stats
}

export function channels({
  base = root,
  exec = run,
  enabled = false,
  now = Date.now(),
} = {}) {
  const { rows, failed } = terminals(base, enabled, exec)
  const table = processes(
    rows.map((r) => r.tty),
    exec,
  )
  const branches = new Map(),
    seen = new Set(),
    items = []
  const stop = Date.now() + 400
  for (const s of rows) {
    if (seen.has(s.id)) continue
    // Terminal registrations disappear on child exit. Validate PID and tty
    // even if a hard shutdown left a registration on disk.
    if (s.host === 'Terminal' && table.get(s.pid)?.tty !== s.tty) continue
    seen.add(s.id)
    const agent = agentFor(s, table)
    const label = labels.get(agent?.name ?? s.command) ?? s.host
    const path = s.cwd
    if (path.startsWith('/') && !branches.has(path) && Date.now() < stop) {
      const name = exec(
        '/usr/bin/git',
        [
          '--no-optional-locks',
          '-C',
          path,
          'symbolic-ref',
          '--quiet',
          '--short',
          'HEAD',
        ],
        120,
      )
      const commit =
        !name && Date.now() < stop
          ? exec(
              '/usr/bin/git',
              [
                '--no-optional-locks',
                '-C',
                path,
                'rev-parse',
                '--verify',
                '--short',
                'HEAD',
              ],
              120,
            )
          : null
      branches.set(
        path,
        name
          ? 'Branch · ' + bounded(name, 36)
          : /^[a-f0-9]{4,64}$/.test(commit || '')
            ? 'Detached · ' + commit
            : '',
      )
    }
    const branch = branches.get(path)
    const terminal = basename(s.tty)
    const stats = readings(s, agent, base, now)
    items.push({
      id: s.id,
      label,
      title: bounded(s.project, 38) || s.host,
      subtitle: branch || s.host + ' · ' + terminal,
      status: s.host,
      command: true,
      description: s.host + ' · ' + terminal + ' · PID ' + s.pid,
      metrics: [terminal, ...stats],
    })
  }
  return items.length
    ? items
    : [
        {
          id: 'empty',
          label: 'Agent sessions',
          title: failed ? 'Ghostty unavailable' : 'No sessions',
          subtitle: failed
            ? 'Check macOS Automation permissions'
            : 'Open a terminal to begin',
          description: 'See docs/relay.md on your Mac',
          command: false,
          metrics: [],
        },
      ]
}

export function focus(id, { exec = run, enabled = false } = {}) {
  const [kind, target, raw, ...extra] = String(id).split(':')
  if (extra.length || !validPid(Number(raw)) || String(Number(raw)) !== raw)
    return false
  if (kind === 'g' && enabled && /^[a-zA-Z0-9_-]{1,75}$/.test(target))
    return (
      exec('/usr/bin/osascript', ['-e', scripts.ghostty, target, raw]) !== null
    )
  if (kind !== 't' || !ttyPattern.test('/dev/' + target)) return false
  const tty = '/dev/' + target
  if (processes([tty], exec).get(+raw)?.tty !== tty) return false
  return exec('/usr/bin/osascript', ['-e', scripts.terminal, tty]) !== null
}

export function main() {
  const [action, arg] = process.argv.slice(2)
  const enabled = process.env.BLOOD_THING_GHOSTTY === '1'
  const projectFile = (id) => join(root, 'projects', id.slice(6) + '.json')
  const projects = () =>
    desktopChannels({
      projectLabel: (id) => record(projectFile(id))?.label,
    })
  if (action === 'project') {
    const thread = process.env.CODEX_THREAD_ID
    if (!thread || !arg?.trim() || [...arg].length > 18)
      throw Error(
        'Run in a Codex thread with a project name (1–18 characters) or --clear',
      )
    const file = projectFile(channelId('Codex', thread))
    if (arg === '--clear') rmSync(file, { force: true })
    else {
      mkdirSync(join(root, 'projects'), { recursive: true, mode: 0o700 })
      const tmp = file + '.' + process.pid
      writeFileSync(tmp, JSON.stringify({ label: arg }), {
        mode: 0o600,
        flag: 'wx',
      })
      renameSync(tmp, file)
    }
  } else if (action === 'agents') {
    console.log(
      JSON.stringify(process.env.BLOOD_THING_AGENTS === '1' ? projects() : []),
    )
  } else if (action === 'list') {
    const desktop = process.env.BLOOD_THING_AGENTS === '1' ? projects() : []
    const rows = channels({ enabled }).filter(
      (row) => row.id !== 'empty' || !desktop.length,
    )
    console.log(JSON.stringify([...desktop, ...rows].slice(0, 64)))
  } else if (action === 'focus')
    process.exitCode = focus(arg, { enabled }) ? 0 : 1
  else if (action === 'meter' && labels.has(arg)) {
    try {
      const data = meter(arg, JSON.parse(readFileSync(0, 'utf8')))
      if (!data) process.exitCode = 1
      else if (arg === 'claude')
        console.log(
          [
            data.context === null ? '' : data.context + '% context',
            data.tokens === null ? '' : data.tokens + ' tokens',
          ]
            .filter(Boolean)
            .join(' · '),
        )
    } catch {
      process.exitCode = 1
    }
  } else process.exitCode = 2
}

if (
  process.argv[1] &&
  resolve(process.argv[1]) === fileURLToPath(import.meta.url)
) {
  main()
}
