# Car Thing graphics benchmarks

One physical Car Thing running Thing Labs 8.9.2, connected over USB. Weston reported a 60 Hz display rotated into an 800 × 480 viewport. Chromium 69 exposed both WebGL 1 and WebGL 2 on the Mali-G31. The tests used WebGL 1. The native EGL context reported OpenGL ES 3.2. The benchmark uses the ES 2 subset.

**The old scheduler explains the 20 FPS baseline.** Its 40 ms gate usually let just one draw through every three refreshes. Removing that gate accounts for nearly all of the difference on the ordinary waveform.

## Direct display on the native desktop

One software reboot with the shader cache populated submitted the grid **1.951 s** after Linux started. The kernel logged panel enable at 1.951 s and backlight on at 2.153 s. This single run does not establish a boot speedup. There was no Weston process or Wayland session. In a separate 16-second measurement of the launcher without a mirror, total CPU use was 0.78%. The Dash UI accounted for 21.72 MiB PSS. The three Weston processes had previously accounted for 27.92 MiB PSS together. Shared pages are apportioned differently once Weston exits, so that figure is not a measurement of the memory reclaimed.

### Available memory across builds

[Linux `MemAvailable` on the same Car Thing](benchmarks/native-desktop.json) rose **91.85 MiB (27.3%)** between the earlier desktop and the later direct display build. Both reported 499,928 KiB total RAM.

| Display configuration | Available memory |
| --- | ---: |
| Earlier desktop with Chromium and Weston | 345,096 KiB (337.01 MiB) |
| Same desktop after stopping Chromium | 395,012 KiB (385.75 MiB) |
| Dash on direct KMS without Chromium or Weston | 439,152 KiB (428.86 MiB) |

Only the **48.75 MiB** first step isolates stopping Chromium. The next **43.11 MiB** includes other build and workload differences. The last reading is the median of 21 samples taken one second apart with Dash running and the test browser closed. The earlier readings were individual snapshots. Deltas use unrounded KiB values.

### Direct rendering

The new renderer submits the panel's rotated coordinates directly and waits for DRM page flips before reusing a buffer. Blood advances each ribbon by rotating a unit vector and generates triangle strips. At 128 strands that sends 61,950 vertices to the GPU, down from 184,320 for independent triangles, with the same 240 segments per strand. The original direct implementation ran at 30.77 FPS in a four-second stress trial.

Above 64 strands, a worker now runs the Blood geometry kernel for the next 60 Hz refresh while the render thread submits the current strip and waits for the display. The first frame, scene changes and timing errors of 12 ms or more use fresh synchronous geometry. Smaller scenes run without starting a worker.

| Direct scanout workload | FPS | p95 frame gap |
| --- | ---: | ---: |
| 90 bars | 60.12 | 17.32 ms |
| 16 strands | 60.12 | 16.84 ms |
| 64 strands | 60.09 | 17.31 ms |
| 128 strands, synchronous | 49.60 | 27.31 ms |
| 128 strands, worker, run 1 | **59.90** | **16.84 ms** |
| 128 strands, worker, run 2 | **59.90** | **16.80 ms** |

Each row covers seven seconds with Weston and the main app stopped. A five-second repeat of the synchronous build just before testing the worker measured 48.63 FPS and a 27.09 ms p95 gap. Both worker trials submitted 420 frames and each had a longest gap of about 27 ms. The same 61,950 vertices were drawn per frame.

The benchmark counts submitted swaps. The final flip can still be pending at the end of a trial. The panel refreshes at 60 Hz. These synthetic tests measure rendering throughput. They do not measure input latency or the frame rate of every app. The earlier Weston results below used different builds and background workloads.

## Mac bridge migration

The new Python helper used **57% less peak resident memory** on a synthetic agent refresh. Starting a fresh process cost an extra 14.7 ms. Dial turns use cached rows. The helper runs when refreshing agent data, outside the local turn handler.

| Mac arm64 test | Previous release candidate | Python bridge build |
| --- | ---: | ---: |
| Telemetry helper peak RSS | 66.09 MiB | 28.47 MiB |
| Telemetry process wall time | 55.6 ms | 70.4 ms |
| Blood loopback dial request p50 | 0.079 ms | 0.079 ms |
| Blood loopback dial request p95 | 0.097 ms | 0.098 ms |
| Blood loopback dial request p99 | 0.146 ms | 0.153 ms |

The helper comparison used Node 26.15.1 and Python 3.14.7 on one Mac. Each invocation read eight synthetic Codex threads from a temporary SQLite database, with one token event per thread. Both returned eight rows. With only desktop telemetry enabled, we alternated the order of the two commands, discarded the first pair and took medians of 20 pairs. Wall time includes process startup. RSS comes from macOS `/usr/bin/time -l` and covers the helper alone. Each Blood host ran three trials of 10,000 sequential loopback HTTP inputs in preview mode. The table reports the median of each percentile. This measures neither the radio link nor the time to visible pixels.

### Physical renderer retest

The existing native benchmark ran at 800 × 480 with the standalone desktop and USB mirror running. Each row shows the median of three seven-second samples, reversing the order for the middle trial. CPU covers the whole device across each command including startup and cleanup. The p95 column is the median of three frame gap percentiles.

| Workload | FPS | p95 gap | CPU |
| --- | ---: | ---: | ---: |
| 90 bars | 60.00 | 17.37 ms | 22.11% |
| 16 strands | 59.99 | 17.75 ms | 25.19% |
| 64 strands | 59.99 | 17.49 ms | 30.19% |
| 128 strands | 57.03 | 22.02 ms | 38.43% |

In a separate 12-second sample before the benchmark, whole-device CPU averaged 20.94%, the UI used 36.66 MiB RSS, the radio used 3.41 MiB RSS and 386.38 MiB was available. The fullscreen benchmark uses the packaged renderer with synthetic graphics. These results do not measure the current Agents screen or establish a graphics speedup from removing Node. The firmware and startup path stayed unchanged. [Per-run measurements](benchmarks/python-bridge.json) include elapsed milliseconds, CPU percentages and memory in MiB.

## Launcher cold boot

**The launcher submitted its first grid frame 1.874 s after Linux started** on the median of three software reboots. The driver reported backlight on at 2.184 s. These are different milestones. Neither includes bootloader time or measures a visible, responsive display from power-on.

| Seconds after Linux start | Earlier Dash | Grid first | Early launcher and quiet boot |
| --- | ---: | ---: | ---: |
| ADB process | 5.78 | 5.74 | 2.18 |
| Weston | 8.80 | 5.81 | 1.62 |
| Supervisor | 10.11 | 7.14 | 3.34 |
| UI process | 11.10 | — | 1.59 |
| UI pre-fork log | — | 8.25 | — |
| First grid swap | — | 8.420 | 1.874 |
| Panel enable | — | 6.350 | 1.981 |
| Backlight on | — | 6.577 | 2.184 |

The first two columns each represent one USB cold boot. The last column uses the median of three software reboots on the same unit with a populated local shader cache. The comparison spans several builds and different restart methods. The earlier 11.10 s was one Dash process sampled twice on the same boot. [The original Spotify logs](stock-boot.md) use a different clock. The 8.25 s marker ran just before the fork. That build completed its first grid swap at 8.420 s, including 11.45 ms inside the rendering loop.

### What changed

- The USB script waits for endpoints instead of sleeping for three seconds. Bluetooth setup runs independently of the launcher.
- The early service starts the native shell alongside device discovery. Weston can start before USB finishes. Supervisor later adopts the existing UI and starts the radio. The regular path remains available if early launch fails.
- The Linux `quiet` argument reduced serial output. On one paired observation the kernel logged the serial console at 2.044 s before the change and 0.424 s afterward. The root mount moved from 4.547 s to 1.279 s. The measurements include normal timing variation.
- The launcher preloads fonts, draws the grid first and prepares the other app shaders afterward. It stores a private 3,092-byte program cache on this unit. The cache checks the shader sources, driver identity and data before use. A miss compiles from source. Ten offscreen outputs were byte-identical with and without the cache.

| Consecutive software reboots | Run 1 | Run 2 | Run 3 | Median |
| --- | ---: | ---: | ---: | ---: |
| First grid, previous build without shader cache | 1.999 | 1.931 | 1.930 | 1.931 |
| First grid, populated cache | 1.874 | 1.850 | 1.878 | 1.874 |
| Panel enable, populated cache | 1.981 | 1.941 | 1.996 | 1.981 |
| Backlight on, populated cache | 2.184 | 2.145 | 2.204 | 2.184 |

One earlier reboot selected the fallback system after seven unconfirmed boots. It produced no Dash grid. After [adding boot confirmation](standalone.md#confirm-a-working-startup), the six runs above all returned to Dash and verified the boot record. See the [per-run data](benchmarks/early-boot.json).

### Reproduce

Follow [the startup guide](standalone.md#early-launcher) and [quiet boot instructions](standalone.md#quiet-boot). With USB attached, run `node scripts/bench-boot.mjs --next` before a normal power cycle, or omit `--next` for the current boot. Collect readings before restarting any services. The script reads process start ticks from field 22 of `/proc/PID/stat`, the first monotonic `FIRST_SWAP` in the startup logs and kernel display driver events. Use a camera and a visible power-on reference to measure the physical experience. The separate 60 FPS Relay benchmark below measures sustained rendering after startup.

## Earlier native desktop baseline

The native desktop starts the ARM shell under Weston. The Spotify phone client, Chromium and the vendor updater are disabled at startup. A legacy Mac browser watcher restarted Chromium on USB reconnect during this measurement. Stopping it uncovered the working native display. The browser launcher now checks the native startup marker and running shell before making a USB tunnel or mounting its page.

| Measurement on one Car Thing | Result |
| --- | --- |
| Boot | Weston started 8.80 s and the UI and radio processes started 11.10 s after Linux boot. Native mode skips the previous five-second wait for the browser. |
| First swap | 6.90 ms from entering the render loop to completing the first swap on this boot. The startup mark appears before the main app. Graphics setup and bootloader time are outside this interval. |
| Memory available | 345,096 to 395,012 KiB when Chromium stopped, a gain of 48.75 MiB. Earlier, stopping Chromium and the updater together freed about 52 MiB. These readings overlap. |
| Resident memory | 29.0–29.9 MiB for the full UI during a 45.63 s sample. The Bluetooth worker used another 2.84 MiB RSS. Shared pages may appear in both. |
| Whole-device CPU | About 15.0% during a 12.16 s active interval and 1.14% during a quieter 24.34 s interval. A separate 45.63 s window with mostly static content averaged 3.02%. These are overlapping observations, not a controlled comparison of identical scenes. |
| Storage | The current release occupied 872 KiB on disk. The full installation used 13.95 MiB with seven releases, settings and an 8 MiB rollback copy of the logo partition. About 157.4 MiB of disabled browser and Spotify files remain available for recovery. |

The process start times come from Linux process start ticks at 100 Hz. No stopwatch measurement from applying power to a usable screen was taken. Memory availability comes from `MemAvailable`, and CPU from differences in `/proc/stat` across four cores. The [sample windows](benchmarks/native-desktop.json) include elapsed times and per-process readings. No power draw measurement was taken.

## Native shell with controls and text

The [full native Relay screen](native.md) with the earlier ribbon animation submitted 5,998 frames in 99.993 seconds across active one-second sample windows on the device, about **60 FPS** with the 16-strand ribbon at 800 × 480. The native process used about 30 MiB resident memory. Chromium stayed open behind it. Two catalog rebuilds and USB sends took 196 and 214 ms after a 250 ms debounce. That time ends when the host writes the update.

These samples measure completed swap calls. They cannot establish physical scanout, input latency or power use. Static screens intentionally skip frames. The comparisons below used a separate standalone native benchmark.

## Original Relay animation

![Original 90 red bars captured on the device](benchmarks/ribbon-0.png)

Seven-second samples, with the same 90 bars and 720 × 94 drawing area. The Chromium rows include Relay's surrounding interface. The standalone native benchmark draws the animation on a matching dark background. It doesn't implement the deck's controls, text or agent inbox.

| Path | Frames per second | 95th percentile gap |
| --- | ---: | ---: |
| Original Chromium, JavaScript and Canvas 2D | 20.14 | 50.7 ms |
| Refresh-synced JavaScript and Canvas 2D | 59.58 | 16.7 ms |
| Blood UI Wasm and Canvas 2D | 59.01 | 16.7 ms |
| Blood UI Wasm and WebGL | 59.72 | 16.7 ms |
| Native ARM Blood and OpenGL ES | 59.72 | 17.3 ms |

The two GL paths ran for another 45 seconds each. These longer runs used the original bar shader before adding the optional ribbon mode.

| Path | Frames | FPS | Whole-device CPU busy |
| --- | ---: | ---: | ---: |
| Chromium with Blood and WebGL | 2,678 | 59.49 | 45.0% |
| Native Blood with EGL and GLES | 2,693 | 59.82 | 22.4% |

CPU is aggregate busy time across cores from the change in `/proc/stat`, counting idle and I/O wait as idle. Chromium remained running behind the native window. These measurements include other processes, browser instrumentation and compositing. The native window has less UI to draw. The native desktop observations above include a full UI under different conditions.

## Ribbon stress test

[Blood generates](../renderer/ribbon.blood) a changing mesh with 240 segments per strand. Each vertex contains position and brightness. Both paths reuse the same Blood source, additive blending, GPU shaders and one triangle draw. Seven seconds per row after a half-second warmup.

| Scene | Vertices per frame | Wasm + WebGL FPS | Native GLES FPS |
| --- | ---: | ---: | ---: |
| Bars | 540 | 59.72 | 59.72 |
| 16 strands | 23,040 | 59.15 | 59.99 |
| 64 strands | 92,160 | 52.88 | 59.99 |
| 128 strands | 184,320 | 28.36 | 37.71 |

![16 strands](benchmarks/ribbon-16.png)
![64 strands](benchmarks/ribbon-64.png)
![128 strands](benchmarks/ribbon-128.png)

At 64 strands the browser had 37 animation ticks without a fresh draw. At 128 strands it had 203. Each 128-strand frame transfers 1,105,920 bytes of vertices from the worker, then uploads them to GL. Native avoids the worker handoff, but also missed its 16.7 ms budget at this load. An indexed mesh or triangle strips would reduce the vertex traffic. These tests don't isolate the cost of Chromium from Wasm, buffer transfers, the driver or other UI work.

**What FPS measures.** The original sample counted full Canvas clears by wall clock. The new browser sampler counts animation intervals containing a full Canvas clear or a WebGL draw. Native measures completed EGL swap calls using the monotonic clock. The measurements track application throughput. They cannot prove which frames reached the LCD. Browser `submitMs` starts at the instrumented call and excludes prior setup, worker work and GPU execution. Native `submitP95` includes geometry, upload, and any blocking inside the driver before swapping. Avoid comparing these two timing fields directly. The original gate is intentionally absent from the new CLI.

[Saved measurement summaries](benchmarks/car-thing.json) include frame counts, timing distributions and missed-frame estimates. These are runs on one device. Small differences near 60 FPS vary between runs.

## Reproduce on the USB deck

Run the [full USB deck](hardware.md#full-deck-on-thing-labs-892), then open Agents. The app now shows context blocks. The comparison temporarily replaces the grid with the original bar workload and restores it afterwards. The optional stress comparison also exercises the 16, 64 and 128 strand ribbons using GL. These historical measurements do not measure the token grid.

For a trusted development device with Chromium's debugger already listening on device loopback port 2222, run the following on the Mac from the project root. Replace SERIAL with the authorized serial. Use a current Node 22 or later with WebSocket support. The debugging port grants control of the browser. Keep the forward local and remove it afterwards. Leave Relay open and avoid using the wheel during a run.

```sh
(
  set -e
  ADB=${ADB:-adb}
  PORT=$("$ADB" -s SERIAL forward tcp:0 tcp:2222)
  trap '"$ADB" -s SERIAL forward --remove "tcp:$PORT"' EXIT
  npm run bench:display -- "$PORT" 7000
  npm run bench:display -- "$PORT" 7000 --stress
)
```

The CLI selects the exact USB deck, checks each renderer and restores the prior mode. Use `--no-gl` for the two Canvas modes. See [Wasm build instructions](../renderer/README.md).

## Native experiment

Blood 0.0.28 has no official ARM32 Linux target. The Car Thing has a 64-bit kernel and a 32-bit hard-float userspace. [The experimental build](../scripts/build-native-renderer.mjs) takes Blood's 32-bit LLVM IR, adapts allocator and alignment assumptions for glibc, and compiles ARM machine code with Clang. The resulting ELF library has no Wasm runtime. Blood owns the scene, geometry and GLSL sources. [A C adapter](../native/bench.c) binds the GLES functions and [opens a Wayland surface through EGL](../native/surface.c).

The tested Mac toolchain used Blood 0.0.28, Apple Clang 21 and Zig 0.17.1 with LLD 22. Set `ZIG` and `BLOOD_CC` to absolute executable paths if needed. Fetch the renderer dependencies first. Run the checks from the project root.

```sh
blood pkg fetch && blood test && blood check && blood lint
npm run build:native
npm run bench:native -- SERIAL 0
npm run bench:native -- SERIAL 7000
for strands in 16 64 128; do
  npm run bench:native -- SERIAL 7000 "$strands"
done
```

Duration 0 verifies an offscreen render. A positive duration opens a temporary fullscreen window. The app checks pixels before timing. For bars it checks all 67,680 pixels against the submitted triangles with RGB565 tolerance. For ribbons it checks that a nonempty image was drawn. The bridge uploads two files to a unique temporary directory and removes them after the benchmark. No service or boot changes are made. The normal deck remains behind the window. Tap the deck to return focus if the wheel stops responding.

## Anomaly graphics libraries checked

- [Blood UI](https://github.com/anomalyco/blood/blob/c3b7430d145ebedb7248e0b92a86780d14c8c211/pkg/ui/web/surface.blood) supplies the retained surface and geometry in both builds. Its [pinned Linux window renderer](https://github.com/anomalyco/blood/blob/c3b7430d145ebedb7248e0b92a86780d14c8c211/pkg/ui/linux/wgpu_linux.c) selects Vulkan. This image exposes Mali EGL and GLES libraries and had no Vulkan loader in /usr/lib.
- [Blood Web's GPU command buffer](https://github.com/anomalyco/blood-web/blob/ed824e83162527ee0a8d67f98d2cce4370c803e1/pkg/web/gpu.blood) has a WebGL2 browser runtime. The device successfully created a WebGL2 context. The [pinned runner](https://github.com/anomalyco/blood-web/blob/ed824e83162527ee0a8d67f98d2cce4370c803e1/js/blood-gpu.js#L405) uses newer JavaScript syntax and float attributes. It would need transpiling for Chromium 69 and a change to the vertex format. The custom WebGL 1 binding shares packed unsigned shorts with native GLES, halving vertex traffic compared with float32. The BWGL runner itself was not benchmarked.
- [Rune](https://github.com/anomalyco/rune) provides a GPU-rendered Rust UI framework. Its [architecture](https://github.com/anomalyco/rune/blob/dev/ARCHITECTURE.md) includes native hosts, layout and text. Adopting it would introduce a separate runtime and Rust integration. [Bloodshot](https://github.com/anomalyco/bloodshot) targets film rendering and has a Linux x86-64 toolchain. Neither provides a ready-to-use Blood UI bridge for this ARM32 GLES device.
