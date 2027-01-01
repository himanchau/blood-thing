// Opt-in, read-only agent adapters. Never return arbitrary event payloads,
// file paths, command arguments, first_user_message, or transcript titles.
import { createRequire } from 'node:module'
import { createHash } from 'node:crypto'
import { fileURLToPath } from 'node:url'
import { homedir } from 'node:os'
import { basename, join, isAbsolute } from 'node:path'
import {
  openSync,
  constants,
  fstatSync,
  closeSync,
  readSync,
  readdirSync,
  realpathSync,
} from 'node:fs'
import { execFileSync } from 'node:child_process'

function tail(path, limit, whole = false) {
  const fd = openSync(
    path,
    constants.O_RDONLY | constants.O_NOFOLLOW | constants.O_NONBLOCK,
  )
  try {
    const stat = fstatSync(fd)
    if (!stat.isFile() || (whole && stat.size > limit)) return ''
    const start = Math.max(0, stat.size - limit)
    const buf = Buffer.alloc(Math.min(stat.size, limit))
    const n = readSync(fd, buf, 0, buf.length, start)
    const first = start ? buf.indexOf(10) + 1 : 0
    return start && !first ? '' : buf.toString('utf8', first, n)
  } finally {
    closeSync(fd)
  }
}
function events(root, path, pattern, bytes) {
  if (
    !path.endsWith('.jsonl') ||
    !realpathSync(path).startsWith(realpathSync(root) + '/')
  )
    return []
  return tail(path, bytes)
    .split('\n')
    .reverse()
    .flatMap((line) => {
      if (pattern.test(line))
        try {
          return [JSON.parse(line)]
        } catch {}
      return []
    })
}
const count = (n) => (Number.isSafeInteger(n) && n >= 0 ? n : null)
const format = (n) =>
  n == null
    ? '—'
    : new Intl.NumberFormat('en', {
        notation: 'compact',
        maximumSignificantDigits: 4,
      }).format(n)
const safe = (str, n) =>
  typeof str !== 'string' || /https?:|Bearer |\bsk-|[\w-]{48}/i.test(str)
    ? ''
    : Array.from(
        str.replace(/[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]/g, ' ').trim(),
      )
        .slice(0, n)
        .join('')
// Only these fixed activity labels can leave the Mac, never tool input.
const activities = new Map([
  ['Read', 'Reading files'],
  ['Edit', 'Editing files'],
  ['Write', 'Writing files'],
  ['Bash', 'Running a command'],
  ['Grep', 'Searching code'],
  ['Glob', 'Finding files'],
  ['WebSearch', 'Searching the web'],
  ['Agent', 'Delegating work'],
  ['apply_patch', 'Editing files'],
  ['exec_command', 'Running a command'],
  ['exec', 'Using tools'],
  ['spawn_agent', 'Delegating work'],
])
function codex(home, now) {
  const dbFile = join(home, '.codex', 'state_5.sqlite')
  const { DatabaseSync } = createRequire(import.meta.url)('node:sqlite')
  const db = new DatabaseSync(dbFile, { readOnly: true })
  try {
    const rows = db
      .prepare(
        "SELECT id,name,cwd,rollout_path,updated_at,tokens_used,git_branch FROM threads WHERE archived=0 AND source IN ('vscode','cli','app-server') AND updated_at>=? ORDER BY updated_at DESC LIMIT 8",
      )
      .all(Math.floor(now / 1000) - 86400)
    return rows.map((r) => {
      let log = []
      try {
        log = events(
          join(home, '.codex', 'sessions'),
          r.rollout_path,
          /"type"\s*:\s*"(token_count|task_started|task_complete|turn_aborted|function_call|custom_tool_call)"/,
          512 * 1024,
        ).flatMap((e) => {
          if (e.type === 'event_msg' && e.payload) return [e.payload]
          if (
            e.type === 'response_item' &&
            ['function_call', 'custom_tool_call'].includes(e.payload?.type)
          )
            return [
              { type: 'activity', action: activities.get(e.payload.name) },
            ]
          return []
        })
      } catch {}
      const info = log.find((e) => e.type === 'token_count' && e.info)?.info
      const state = log.find((e) =>
        ['task_started', 'task_complete', 'turn_aborted'].includes(e.type),
      )?.type
      const at = r.updated_at * 1000
      const status =
        state === 'task_complete'
          ? 'Complete'
          : state === 'turn_aborted'
            ? 'Stopped'
            : state === 'task_started'
              ? 'Working'
              : now - at < 120000
                ? 'Active'
                : 'Recent'
      const last = log.find(
        (e) => e.type === 'activity' || e.type === 'task_started',
      )
      const activity =
        status === 'Active' || status === 'Working' ? last?.action : null
      return {
        agent: 'Codex',
        status,
        activity,
        at,
        id: r.id,
        cwd: r.cwd,
        name: r.name,
        branch: r.git_branch,
        ctx: count(info?.last_token_usage?.total_tokens),
        limit: count(info?.model_context_window),
        total:
          count(info?.total_token_usage?.total_tokens) ?? count(r.tokens_used),
        output: count(info?.last_token_usage?.output_tokens),
      }
    })
  } finally {
    db.close()
  }
}
const sum = (o, keys) => keys.reduce((n, k) => n + (count(o?.[k]) ?? 0), 0)
function liveClaude(pid, start) {
  process.kill(pid, 0)
  if (!start) return true
  const actual = execFileSync('/bin/ps', ['-p', String(pid), '-o', 'lstart='], {
    encoding: 'utf8',
    env: { TZ: 'UTC', LC_ALL: 'C' },
    timeout: 100,
    stdio: ['ignore', 'pipe', 'ignore'],
  }).trim()
  return actual === start || Date.parse(actual + ' UTC') === Date.parse(start)
}
function claude(home, alive) {
  const base = join(home, '.claude')
  const sessions = []
  for (const f of readdirSync(join(base, 'sessions')).slice(0, 256))
    try {
      if (!f.endsWith('.json')) continue
      const s = JSON.parse(tail(join(base, 'sessions', f), 32768, true))
      if (
        !Number.isSafeInteger(s.pid) ||
        s.pid <= 0 ||
        !alive(s.pid, s.procStart) ||
        !isAbsolute(s.cwd) ||
        !/^[\da-f-]{36}$/i.test(s.sessionId)
      )
        continue
      const status = {
        idle: 'Idle',
        busy: 'Working',
        working: 'Working',
        running: 'Working',
        waiting: 'Waiting',
        blocked: 'Waiting',
        waiting_for_input: 'Waiting',
      }[s.status]
      sessions.push({
        agent: 'Claude Code',
        status: typeof status === 'string' ? status : 'Open',
        id: s.sessionId,
        cwd: s.cwd,
        name: s.name,
        at: count(s.updatedAt) ?? 0,
      })
    } catch {}
  const projects = join(base, 'projects')
  return sessions
    .sort((a, b) => b.at - a.at)
    .slice(0, 12)
    .map((s) => {
      try {
        const path = join(
          projects,
          s.cwd.replace(/[^a-zA-Z0-9]/g, '-'),
          s.id + '.jsonl',
        )
        const log = events(
          projects,
          path,
          /"type"\s*:\s*"(assistant|cost-state)"/,
          512 * 1024,
        )
        const last = log.find((e) => e.type === 'assistant' && e.message?.usage)
        const usage = last?.message.usage
        if (usage) {
          s.ctx = sum(usage, [
            'input_tokens',
            'cache_creation_input_tokens',
            'cache_read_input_tokens',
          ])
          s.output = count(usage.output_tokens)
          s.branch = last.gitBranch
          if (s.status === 'Working' && Array.isArray(last.message.content))
            s.activity = activities.get(
              last.message.content.findLast((c) => c?.type === 'tool_use')
                ?.name,
            )
        }
        // Only use a cumulative snapshot if it follows the latest response.
        const snapshot = log.find((e) => e.type === 'cost-state' || e === last)
        if (snapshot?.type === 'cost-state' && snapshot.modelUsage)
          s.total =
            Object.values(snapshot.modelUsage).reduce(
              (n, o) =>
                n +
                sum(o, [
                  'inputTokens',
                  'outputTokens',
                  'cacheReadInputTokens',
                  'cacheCreationInputTokens',
                ]),
              0,
            ) || null
      } catch {}
      return s
    })
}
function gitBranch(cwd) {
  if (typeof cwd !== 'string' || !isAbsolute(cwd)) return ''
  const git = (...args) =>
    execFileSync('/usr/bin/git', ['--no-optional-locks', '-C', cwd, ...args], {
      encoding: 'utf8',
      timeout: 100,
      stdio: ['ignore', 'pipe', 'ignore'],
    }).trim()
  try {
    return git('symbolic-ref', '--short', '-q', 'HEAD')
  } catch (e) {
    if (e.status === 1)
      try {
        return 'Detached ' + git('rev-parse', '--short', 'HEAD')
      } catch {}
    return ''
  }
}
export function channelId(agent, id) {
  const digest = createHash('sha256')
    .update(agent + id)
    .digest('hex')
  return 'agent:' + digest.slice(0, 24)
}

export function desktopChannels({
  projectLabel = () => '',
  home = homedir(),
  now = Date.now(),
  alive = liveClaude,
  branch = gitBranch,
} = {}) {
  const sessions = [],
    branches = new Map(),
    seen = new Set()
  try {
    sessions.push(...codex(home, now))
  } catch {}
  try {
    sessions.push(...claude(home, alive))
  } catch {}
  return sessions
    .sort((a, b) => b.at - a.at)
    .flatMap((s) => {
      const id = channelId(s.agent, s.id)
      if (seen.has(id)) return []
      seen.add(id)
      // A parent-folder thread can opt into this checkout. Never take a
      // filesystem path or a branch name from the display label.
      const label = safe(projectLabel(id), 18)
      const cwd = label ? fileURLToPath(new URL('../../', import.meta.url)) : s.cwd
      if (!branches.has(cwd)) branches.set(cwd, branch(cwd))
      const repo = label || safe(basename(cwd || ''), 18)
      const ref = safe(branches.get(cwd), 36)
      const recorded = label ? '' : safe(s.branch, 32)
      const subtitle = ref
        ? 'Branch · ' + ref
        : recorded
          ? 'Last branch · ' + recorded
          : 'No Git branch'
      const ctx =
        s.ctx != null && s.limit
          ? Math.round((100 * s.ctx) / s.limit) + '% context'
          : format(s.ctx) + ' ctx'
      return [
        {
          id,
          label: s.agent,
          title: safe(s.name, 48) || repo || s.agent,
          subtitle,
          command: false,
          status: [s.status, s.activity, repo].filter(Boolean).join('   ·   '),
          description:
            s.total != null
              ? s.total.toLocaleString('en-US') + ' tokens total'
              : s.ctx != null
                ? s.ctx.toLocaleString('en-US') + ' input tokens incl. cache'
                : 'Usage pending',
          metrics: [
            ctx,
            s.total != null
              ? format(s.total) + ' tokens'
              : format(
                  s.ctx == null || s.output == null ? null : s.ctx + s.output,
                ) + ' last turn',
            s.limit
              ? format(s.ctx) + ' / ' + format(s.limit)
              : format(s.output) + ' output',
          ],
        },
      ]
    })
}
