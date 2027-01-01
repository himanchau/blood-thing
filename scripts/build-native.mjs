import { execFileSync } from 'node:child_process'
import { existsSync } from 'node:fs'
import { fileURLToPath } from 'node:url'

const root = fileURLToPath(new URL('../', import.meta.url))
const local = root + '.local/bin/zig'
const zig = process.env.ZIG || (existsSync(local) ? local : 'zig')
const opts = { cwd: root, stdio: 'inherit', env: { ...process.env, ZIG: zig } }
execFileSync(process.execPath, ['scripts/build-native-renderer.mjs'], opts)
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
    '-I.local/native-build',
    'native/bench.c',
    'native/surface.c',
    'native/kms.c',
    '-L.local/native-build',
    '-lwave',
    '-ldl',
    '-lpthread',
    '-lm',
    '-o',
    '.local/native-build/gl-bench',
  ],
  opts,
)
execFileSync(process.execPath, ['scripts/build-shell.mjs'], opts)
