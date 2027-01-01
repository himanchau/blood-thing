import { existsSync } from 'node:fs'
import { homedir } from 'node:os'
import { spawnSync } from 'node:child_process'
const local = homedir() + '/.blood/bin/blood'
const blood = process.env.BLOOD_BIN || (existsSync(local) ? local : 'blood')
for (const verb of process.argv.includes('--test')
  ? ['test', 'check', 'lint', 'build']
  : ['build']) {
  const result = spawnSync(blood, [verb], { stdio: 'inherit' })
  if (result.error) throw result.error
  if (result.status !== 0) process.exit(result.status ?? 1)
}
