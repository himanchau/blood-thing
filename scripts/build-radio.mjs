import { execFileSync } from 'node:child_process'
import { existsSync, mkdirSync, renameSync } from 'node:fs'
import { fileURLToPath } from 'node:url'

const root = fileURLToPath(new URL('../', import.meta.url))
const local = root + '.local/bin/zig'
const zig = process.env.ZIG || (existsSync(local) ? local : 'zig')
const dir = root + '.local/native-build/'
mkdirSync(dir, { recursive: true })
const target = dir + 'blood-radio'
execFileSync(
  zig,
  [
    'cc',
    '-target',
    'arm-linux-gnueabihf.2.30',
    '-std=c11',
    '-O2',
    '-s',
    '-Wall',
    '-Wextra',
    '-Werror',
    'native/radio.c',
    '-ldl',
    '-o',
    target + '.tmp',
  ],
  { cwd: root, stdio: 'inherit' },
)
renameSync(target + '.tmp', target)
