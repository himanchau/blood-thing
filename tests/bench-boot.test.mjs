import assert from 'node:assert/strict'
import { test } from 'node:test'
import { bootReport } from '../scripts/bench-boot.mjs'

const baseline = `HZ 100
adbd 574
weston 581
supervisord 714
blood-thing 7139
[    6.349743] [drm] am_meson_crtc_enable: panel
[    6.577001] bl: aml_bl_on_function: bl_level=100, state=0xb
[   25.880000] bl: aml_bl_on_function: bl_level=42, state=0xb
/run/blood-thing.log
UI_START 8.25
PAINTED 11.45
FIRST_SWAP 8.420 grid
UI_START 71.39
PAINTED 9.96
FIRST_SWAP 71.514 grid`

test('boot report separates the first retained grid swap from running process restarts', () => {
  const sample = bootReport(baseline.replaceAll('\n', '\r\n'))
  assert.equal(sample.early, null)
  assert.deepEqual(sample.supervisor, {
    beforeForkSeconds: 8.25,
    firstGridSwapSeconds: 8.42,
    renderLoopMs: 11.45,
    laterLaunches: 1,
  })
  assert.equal(sample.runningProcessStartSeconds['blood-thing'], 71.39)
  assert.equal(sample.runningProcessStartSeconds.weston, 5.81)
  assert.equal(sample.firstDrmPanelEnableSeconds, 6.349743)
  assert.equal(sample.firstBacklightOnSeconds, 6.577001)
})

test('early and fallback launches stay separate, even if first launch is incomplete', () => {
  const early = '/run/shift-early.log\nUI_START 4.00\n'
  for (const first of ['', 'FIRST_SWAP 4.555 app\n']) {
    const report = bootReport(early + first + baseline)
    assert.equal(report.early.firstGridSwapSeconds, null)
    assert.equal(report.early.renderLoopMs, null)
    assert.equal(report.supervisor.firstGridSwapSeconds, 8.42)
  }
})

test('early-only launch uses device tick rate and leaves missing events unknown', () => {
  const report = bootReport(`HZ 250
blood-thing 1250
/run/shift-early.log
UI_START 5.00
FIRST_SWAP\t5.143\tgrid`)
  assert.equal(report.early.firstGridSwapSeconds, 5.143)
  assert.equal(report.runningProcessStartSeconds['blood-thing'], 5)
  assert.equal(report.supervisor, null)
  assert.equal(report.firstBacklightOnSeconds, null)
  assert.equal(report.firstDrmPanelEnableSeconds, null)
})

test('rejects missing markers, stale log fragments and invalid clocks', () => {
  assert.throws(
    () => bootReport('HZ 100\n/run/blood-thing.log\nFIRST_SWAP 8.42 grid'),
    /launch marker/,
  )
  assert.throws(
    () => bootReport('HZ 0\n/run/blood-thing.log\nUI_START 8.25'),
    /tick rate/,
  )
})
