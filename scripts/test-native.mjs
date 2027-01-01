// Host-side shell decisions and recorded input sequences. No USB required.
import { execFileSync } from 'node:child_process'
import { existsSync, mkdtempSync, rmSync } from 'node:fs'
import { homedir, tmpdir } from 'node:os'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'

const root = fileURLToPath(new URL('../', import.meta.url))
process.chdir(root)
const local = join(homedir(), '.blood/bin/blood')
const blood = process.env.BLOOD_BIN || (existsSync(local) ? local : 'blood')
for (const cmd of ['test', 'check', 'lint'])
  execFileSync(blood, [cmd], { cwd: root, stdio: 'inherit' })

const args = ['-std=c11', '-Wall', '-Wextra', '-Werror']
if (process.platform !== 'linux') {
  const localZig = '.local/bin/zig'
  const zig = process.env.ZIG || (existsSync(localZig) ? localZig : 'zig')
  const env = execFileSync(zig, ['env'], { encoding: 'utf8' })
  const lib = env.match(/\.lib_dir\s*=\s*"([^"]+)"/)?.[1]
  if (!lib) throw Error('Cannot locate Zig Linux headers')
  args.push('-idirafter', join(lib, 'libc/include/any-linux-any'))
}
const dir = mkdtempSync(join(tmpdir(), 'blood-input-'))
try {
  const bin = join(dir, 'input')
  execFileSync(process.env.CC || 'cc', [...args, 'tests/input.c', '-o', bin], {
    stdio: 'inherit',
  })
  execFileSync(bin, [], { stdio: 'inherit' })
  console.log('Input traces passed')
  if (process.platform === 'darwin' || process.platform === 'linux') {
    const lib = join(dir, 'libgames.so')
    execFileSync(
      blood,
      [
        'build',
        'relay',
        '--emit',
        'cdylib',
        '--emit-header',
        join(dir, 'blood_wave.h'),
        '-o',
        lib,
      ],
      { cwd: 'renderer', stdio: 'inherit' },
    )
    for (const test of ['games', 'ribbon']) {
      const bin = join(dir, test)
      execFileSync(
        process.env.CC || 'cc',
        [
          '-std=gnu11',
          '-I' + dir,
          'tests/' + test + '.c',
          lib,
          '-lm',
          '-pthread',
          '-Wl,-rpath,' + dir,
          '-o',
          bin,
        ],
        { stdio: 'inherit' },
      )
      execFileSync(bin, [], { stdio: 'inherit' })
    }
    console.log('Native game controls, draw bounds and ribbon worker passed')
  }
} finally {
  rmSync(dir, { recursive: true, force: true })
}
