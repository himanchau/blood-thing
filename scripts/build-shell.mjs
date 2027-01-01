import { execFileSync } from 'node:child_process'
import { existsSync, renameSync } from 'node:fs'
import { fileURLToPath } from 'node:url'

const root = fileURLToPath(new URL('../', import.meta.url))
const local = root + '.local/bin/zig'
const zig = process.env.ZIG || (existsSync(local) ? local : 'zig')
const target = '.local/native-build/blood-thing'
execFileSync(
  zig,
  [
    'cc',
    '-target',
    'arm-linux-gnueabihf.2.30',
    '-O2',
    '-s',
    '-Wall',
    '-Wextra',
    '-Werror',
    '-I.local/native-build',
    ...['runtime', 'deck', 'games', 'input', 'frame', 'graphics', 'surface', 'kms'].map(
      (x) => 'native/' + x + '.c',
    ),
    '-L.local/native-build',
    '-lwave',
    '-ldl',
    '-lpthread',
    '-lm',
    '-o',
    target + '.tmp',
  ],
  { cwd: root, stdio: 'inherit' },
)
renameSync(root + target + '.tmp', root + target)
