import { test } from 'node:test'
import { execFileSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'

test('Agents reads synthetic sessions, meters and focus targets without a JS runtime', () => {
  execFileSync(
    process.env.DASH_PYTHON || (process.platform === 'win32' ? 'python' : 'python3'),
    ['-I', '-B', fileURLToPath(new URL('test_agents.py', import.meta.url))],
    { stdio: 'inherit' },
  )
})
