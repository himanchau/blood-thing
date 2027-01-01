import { existsSync, mkdirSync, renameSync } from 'node:fs'
import { homedir } from 'node:os'
import { spawnSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'

const cwd = fileURLToPath(new URL('../renderer/', import.meta.url))
const installed = homedir() + '/.blood/bin/blood'
const blood =
  process.env.BLOOD_BIN || (existsSync(installed) ? installed : 'blood')
const localBin = fileURLToPath(new URL('../.local/bin/', import.meta.url))
const tool = (name) => (existsSync(localBin + name) ? localBin + name : name)
const wasmOpt = process.env.WASM_OPT || tool('wasm-opt')
const env = { ...process.env, BLOOD_CPU: '-mno-simd128' }

if (!env.BLOOD_WASM_LD && existsSync(localBin + 'wasm-ld'))
  env.BLOOD_WASM_LD = localBin + 'wasm-ld'

function run(program, args) {
  const result = spawnSync(program, args, { cwd, env, stdio: 'inherit' })
  if (result.error) throw result.error
  if (result.status !== 0) process.exit(result.status ?? 1)
}

mkdirSync(cwd + '.blood', { recursive: true })
run(blood, [
  'build',
  'relay',
  '--target',
  'wasm32-unknown-unknown',
  '--emit',
  'cdylib',
  '--frozen',
  '-o',
  '.blood/raw.wasm',
])
// Lower instructions unsupported by the Car Thing's Chromium. Validate again
// with only MVP features before replacing the currently served binary.
run(wasmOpt, [
  '.blood/raw.wasm',
  '--enable-bulk-memory',
  '--enable-sign-ext',
  '--enable-nontrapping-float-to-int',
  '--enable-mutable-globals',
  '--llvm-memory-copy-fill-lowering',
  '--llvm-nontrapping-fptoint-lowering',
  '--signext-lowering',
  '-o',
  '.blood/lowered.wasm',
])
run(wasmOpt, [
  '.blood/lowered.wasm',
  '--mvp-features',
  '--strip-target-features',
  '-o',
  '.blood/wave.wasm',
])
renameSync(cwd + '.blood/wave.wasm', cwd + 'wave.wasm')
