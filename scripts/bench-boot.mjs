// Read-only snapshot of one Thing Labs boot. No flash, reboot or log reset.
// Run after boot, or start with --next before manually cycling USB power.
import { execFileSync } from 'node:child_process'
import { existsSync, readFileSync } from 'node:fs'
import { setTimeout as pause } from 'node:timers/promises'
import { fileURLToPath, pathToFileURL } from 'node:url'

// Filter on the device. Do not transfer whole kernel logs, process arguments,
// radio data or personal project names to the host.
const probe = String.raw`
set -e
python3 -I -B -c 'import os; print("HZ", os.sysconf("SC_CLK_TCK"))'
for name in adbd weston supervisord blood-thing; do
  for pid in $(pidof "$name" 2>/dev/null); do
    if [ "$name" = blood-thing ]; then
      tr '\000' '\n' < /proc/$pid/cmdline | grep -qx -e --standalone || continue
    fi
    awk -v n="$name" '$2 == "(" n ")" && $22 ~ /^[0-9]+$/ { print n, $22 }' /proc/$pid/stat || :
  done
done
dmesg 2>/dev/null | grep -E '^\[ *[0-9.]+\] (\[drm\] am_meson_crtc_enable: panel$|bl: aml_bl_on_function: bl_level=)' || :
for f in /run/shift-early.log /run/blood-thing.log; do
  [ -f "$f" ] || continue
  echo "$f"
  grep -E '^(UI_START[[:space:]]+[0-9.]+|PAINTED[[:space:]]+[0-9.]+|FIRST_SWAP[[:space:]]+[0-9.]+[[:space:]]+(grid|app))$' "$f" || :
done`

// Preserve the FIRST launch even if it failed. Later launches on the same
// boot are service restarts, and cannot replace a missing grid timestamp.
function firstLaunch(log) {
  const starts = log.split(/^UI_START\s+/m).slice(1)
  if (!starts.length) return null
  const first = starts[0]
  const swap = first.match(/^FIRST_SWAP\s+(\d+(?:\.\d+)?)\s+(grid|app)$/m)
  const paint = first.match(/^PAINTED\s+(\d+(?:\.\d+)?)$/m)
  return {
    beforeForkSeconds: Number.parseFloat(first),
    firstGridSwapSeconds: swap?.[2] === 'grid' ? Number(swap[1]) : null,
    renderLoopMs: paint ? Number(paint[1]) : null,
    laterLaunches: starts.length - 1,
  }
}

export function bootReport(input) {
  const data = input.replaceAll('\r', '')
  const hz = Number(data.match(/^HZ (\d+)$/m)?.[1])
  if (!Number.isSafeInteger(hz) || hz < 1)
    throw Error('Missing kernel tick rate')
  const starts = {}
  for (const [, name, ticks] of data.matchAll(
    /^(adbd|weston|supervisord|blood-thing) (\d+)$/gm,
  )) {
    starts[name] = Math.min(starts[name] ?? Infinity, Number(ticks) / hz)
  }
  const [prior, normal] = data.split('/run/blood-thing.log')
  const early = firstLaunch(prior)
  const supervisor = firstLaunch(normal || '')
  if (!early && !supervisor)
    throw Error('No native UI launch marker. Wait for the launcher and retry.')
  const panel = data.match(
    /^\[ *(\d+\.\d+)\] \[drm\] am_meson_crtc_enable: panel$/m,
  )
  const backlight = data.match(
    /^\[ *(\d+\.\d+)\] bl: aml_bl_on_function: bl_level=/m,
  )
  return {
    clockTicksPerSecond: hz,
    runningProcessStartSeconds: starts,
    firstDrmPanelEnableSeconds: panel ? Number(panel[1]) : null,
    firstBacklightOnSeconds: backlight ? Number(backlight[1]) : null,
    early,
    supervisor,
    notes: [
      'Times since Linux startup, excluding the bootloader. First retained markers only.',
      'Running processes may be restarts. UI_START precedes fork. FIRST_SWAP uses CLOCK_MONOTONIC.',
      'Driver events and swap completion cannot confirm visible pixels or physical input latency.',
    ],
  }
}

async function main() {
  const root = fileURLToPath(new URL('../', import.meta.url))
  const local = root + '.local/platform-tools/adb'
  const adb = process.env.ADB || (existsSync(local) ? local : 'adb')
  const pairing = root + '.local/paired-device'
  const args = process.argv.slice(2)
  const next = args[0] === '--next'
  if (next) args.shift()
  const serial =
    args[0] || (existsSync(pairing) && readFileSync(pairing, 'utf8').trim())
  if (!serial || serial.startsWith('-') || args.length > 1)
    throw Error('Usage: node scripts/bench-boot.mjs [--next] [SERIAL]')
  function read(command) {
    try {
      return execFileSync(adb, ['-s', serial, 'shell', command], {
        encoding: 'utf8',
        timeout: 10000,
        stdio: 'pipe',
      }).trim()
    } catch {
      throw Error('Unable to read the paired display over USB.')
    }
  }
  if (next) {
    const id = () => read('cat /proc/sys/kernel/random/boot_id')
    const old = id()
    if (!/^[0-9a-f-]{36}$/.test(old)) throw Error('No kernel boot ID')
    console.error('Waiting for a new boot. Cycle USB power when ready.')
    const deadline = Date.now() + 180000
    for (;;) {
      if (Date.now() > deadline)
        throw Error('No new boot detected in three minutes.')
      await pause(1500)
      let current
      try {
        current = id()
      } catch {
        continue
      }
      if (/^[0-9a-f-]{36}$/.test(current) && current !== old) break
    }
    // Keep the full probe out of the startup window.
    await pause(12000)
  }
  console.log(JSON.stringify(bootReport(read(probe)), null, 2))
}

if (process.argv[1] && pathToFileURL(process.argv[1]).href === import.meta.url)
  main().catch((error) => {
    console.error(error.message)
    process.exitCode = 1
  })
