// Experimental ARMv7 Linux backend for Blood 0.0.28. The compiler only offers
// one 32-bit pointer profile, so capture LLVM IR before instruction selection.
// Clang emits ARM hard-float machine code. No Wasm runtime ships to the device.
import { execFile } from 'node:child_process'
import {
  existsSync,
  mkdirSync,
  mkdtempSync,
  readFileSync,
  readdirSync,
  renameSync,
  rmSync,
  writeFileSync,
} from 'node:fs'
import { availableParallelism, homedir } from 'node:os'
import { promisify } from 'node:util'
import { fileURLToPath } from 'node:url'

const run = promisify(execFile)
const root = fileURLToPath(new URL('../', import.meta.url))
const out = root + '.local/native-build/'
const installed = homedir() + '/.blood/bin/blood'
const blood =
  process.env.BLOOD_BIN || (existsSync(installed) ? installed : 'blood')
const zig = process.env.ZIG || 'zig'
const clang = process.env.BLOOD_CC || 'clang'
const read = (path) => readFileSync(path, 'utf8')

function replaceSection(text, start, end, replacement) {
  const from = text.indexOf(start)
  const to = text.indexOf(end, from)
  if (from < 0 || to < from)
    throw Error('Unexpected Blood runtime near ' + start)
  return text.slice(0, from) + replacement + text.slice(to)
}

// Use glibc instead of a linear-memory allocator. Remove the freestanding
// memory wrappers too, since ARM would lower their intrinsics to self-calls.
function adaptRuntime(ir) {
  ir = replaceSection(
    ir,
    'define private i32 @__blood_wasm_bin',
    'define hidden i128 @__multi3',
    `
declare ptr @memalign(i32, i32)
declare noalias ptr @malloc(i32)
declare void @free(ptr)
declare ptr @calloc(i32, i32)
declare ptr @realloc(ptr, i32)
declare i32 @posix_memalign(ptr, i32, i32)
define ptr @blood_alloc(i32 %size, i32 %align) {
  %p = call ptr @memalign(i32 %align, i32 %size)
  ret ptr %p
}
define void @blood_free(ptr %p, i32 %size) {
  call void @free(ptr %p)
  ret void
}
define ptr @__blood_last_trap_ptr() {
  ret ptr @__blood_last_trap
}
`,
  )
  return replaceSection(
    ir,
    'define hidden ptr @memcpy',
    'define hidden i32 @strlen',
    `
declare ptr @memcpy(ptr, ptr, i32)
declare ptr @memmove(ptr, ptr, i32)
declare ptr @memset(ptr, i32, i32)
`,
  )
}

async function build(tmp) {
  const { stdout } = await run(blood, ['-V'])
  if (!/^blood 0\.0\.28\b/.test(stdout))
    throw Error('This ARMv7 runtime adapter requires Blood 0.0.28')
  // --emit ir requires an executable entry and drops the exported API.
  // Retain the cdylib shards and header, disabling Blood's object cache so
  // every shard passes through our compiler wrapper even on a warm build.
  writeFileSync(
    tmp + '/capture-clang',
    `#!/bin/sh
set -eu
for arg in "$@"; do
  case "$arg" in *.ll) cp "$arg" "$(dirname "$0")/" ;; esac
done
exec "$NATIVE_CLANG" "$@"
`,
    { mode: 0o700 },
  )
  writeFileSync(
    tmp + '/wasm-ld',
    '#!/bin/sh\nexec "$NATIVE_ZIG" wasm-ld "$@"\n',
    { mode: 0o700 },
  )
  const env = {
    ...process.env,
    BLOOD_CC: tmp + '/capture-clang',
    BLOOD_OBJ_CACHE: '0',
    BLOOD_CPU: '-mno-simd128',
    BLOOD_WASM_LD: tmp + '/wasm-ld',
    NATIVE_CLANG: clang,
    NATIVE_ZIG: zig,
  }
  await run(
    blood,
    [
      'build',
      'relay',
      '--db',
      tmp + '/db',
      '--target',
      'wasm32-unknown-unknown',
      '--emit',
      'cdylib',
      '--emit-header',
      tmp + '/wave.h',
      '--frozen',
      '-o',
      tmp + '/stage.wasm',
    ],
    { cwd: root + 'renderer', env },
  )

  const files = readdirSync(tmp)
    .filter((file) => file.endsWith('.ll'))
    .sort()
  const objects = files.map((file) => tmp + '/' + file + '.o')
  let next = 0,
    runtimes = 0
  async function compile() {
    while (next < files.length) {
      const i = next++
      const path = tmp + '/' + files[i]
      // AAPCS32 permits 8-byte alignment. Stronger assumptions cause
      // unaligned NEON loads on real armhf heaps, resulting in SIGBUS.
      let ir = read(path)
        .replace(/ "(wasm-export-name|target-features)"="[^"]*"/g, '')
        .replace(/align (16|32|64|128)\b/g, 'align 8')
      if (ir.includes('@llvm.wasm.memory')) {
        ir = adaptRuntime(ir)
        runtimes++
      }
      writeFileSync(path, ir)
      await run(clang, [
        '--target=armv7-unknown-linux-gnueabihf',
        '-mcpu=cortex-a53',
        '-mfloat-abi=hard',
        '-O2',
        '-fPIC',
        '-ffp-contract=off',
        '-fdata-sections',
        '-ffunction-sections',
        '-Wno-override-module',
        '-c',
        path,
        '-o',
        objects[i],
      ])
    }
  }
  const results = await Promise.allSettled(
    Array.from({ length: Math.min(availableParallelism(), 8) }, compile),
  )
  for (const result of results)
    if (result.status === 'rejected') throw result.reason
  if (runtimes !== 1) throw Error('Expected exactly one Blood runtime')
  await run(zig, [
    'cc',
    '-target',
    'arm-linux-gnueabihf.2.30',
    '-shared',
    '-s',
    '-o',
    tmp + '/libwave.so',
    ...objects,
    '-Wl,--gc-sections',
    '-Wl,--no-undefined',
    '-lm',
  ])
  const elf = readFileSync(tmp + '/libwave.so')
  if (
    elf.toString('hex', 0, 6) !== '7f454c460101' ||
    elf.readUInt16LE(18) !== 40 ||
    !(elf.readUInt32LE(36) & 0x400)
  )
    throw Error('Expected a little-endian ELF32 ARM hard-float library')
  // Only expose GPU and shell functions. QuadInst uses a different vector ABI on ARM.
  const api = read(tmp + '/wave.h')
    .split('\n')
    .filter((line) =>
      /^extern \w+ (wave_(open|close|gpu_step|ribbon|strip|vertex_shader|fragment_shader)|shell_(input|layout|tokens|rain|dash)|game_step|bloom_frame)\(/.test(
        line,
      ),
    )
  if (api.length !== 14) throw Error('Incomplete wave API in generated header')
  writeFileSync(
    tmp + '/blood_wave.h',
    '#pragma once\n#include <stdbool.h>\n#include <stddef.h>\n#include <stdint.h>\n' +
      api.join('\n') +
      '\n',
  )
  for (const file of ['blood_wave.h', 'libwave.so'])
    renameSync(tmp + '/' + file, out + file)
  console.log(
    'Built .local/native-build/libwave.so and blood_wave.h for ARM Linux hard float',
  )
}

mkdirSync(out, { recursive: true })
const tmp = mkdtempSync(out + 'compile-')
try {
  await build(tmp)
} finally {
  rmSync(tmp, { recursive: true, force: true })
}
