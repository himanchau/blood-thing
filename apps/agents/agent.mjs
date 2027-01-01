// Run from the project to register. Never store prompts, arguments or transcripts.
import { mkdirSync, writeFileSync, rmSync } from 'node:fs'
import { execFileSync, spawn } from 'node:child_process'
import { basename } from 'node:path'
const [command, ...args] = process.argv.slice(2)
if (
  !['codex', 'opencode', 'claude'].includes(command) ||
  process.env.TERM_PROGRAM !== 'Apple_Terminal'
) {
  console.error(
    'From Apple Terminal, use agent.mjs codex | claude | opencode [args]',
  )
  process.exit(1)
}
const tty = execFileSync('/usr/bin/tty', [], {
  stdio: ['inherit', 'pipe', 'inherit'],
  encoding: 'utf8',
}).trim()
const dir = new URL('../../.local/sessions/', import.meta.url)
mkdirSync(dir, { recursive: true, mode: 0o700 })
const child = spawn(command, args, { stdio: 'inherit' })
const record = new URL(process.pid + '.json', dir)
child.on('error', (err) => {
  console.error(err.message)
  process.exitCode = 1
})
child.on('spawn', () =>
  writeFileSync(
    record,
    JSON.stringify({
      command,
      tty,
      pid: child.pid,
      project: basename(process.env.INIT_CWD || process.cwd()),
    }),
    { mode: 0o600 },
  ),
)
process.on('exit', () => rmSync(record, { force: true }))
// Foreground terminal signals reach the CLI as well. Keep the registration
// until the CLI actually exits, even if Ctrl+C only cancels a prompt.
process.on('SIGINT', () => {})
child.on('exit', (code) => {
  process.exitCode = code ?? 1
})
