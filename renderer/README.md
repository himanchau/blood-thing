# Blood rendering

[The Agents token grid](../apps/agents/renderer/tokens.blood) runs natively on ARM and in the simulator through the included `wave.wasm`. Blood returns one RGB value per square. The device submits the squares in the existing UI batch. The simulator paints them on Canvas and can fall back to JavaScript. The legacy USB browser uses the Canvas fallback for tokens.

## Waveform benchmark

The original bar and ribbon scenes remain available to the renderer comparison and apps using the signal visual. The clock, orb, record, camera, text and controls have separate presentation code.

`wave.blood` opens a retained Anomaly `ui.web.Surface`. On each step it lays out 90 solid rectangles on a 720 × 94 surface. It also supplies the vertex and fragment shaders and expands the rectangles into 540 unsigned-short XY vertices. Each frame uses one 2,160-byte vertex upload and one triangle draw. The browser and native builds use the same scene, shaders and geometry.

## USB deck

The default is `gl`. To select a different path when starting the bridge, run e.g. `BLOOD_THING_RENDERER=blood npm run deck -- SERIAL`.

| Mode | Geometry | Drawing |
| --- | --- | --- |
| `gl` | Blood UI compiled to Wasm | WebGL 1 on the embedded GPU |
| `blood` | Blood UI compiled to Wasm | Canvas 2D |
| `canvas` | JavaScript | Canvas 2D at the new refresh rate |

Chromium 69 needs permission to compile Wasm and cannot clone the compiled module across threads. On the legacy USB deck only the worker response allows that compilation. The main page keeps its normal script policy. The worker uses a single transferable buffer, with at most one frame being prepared. A dial change can paint immediately in JavaScript while new Blood geometry arrives. Missing GL support or context loss falls back to Blood and Canvas. A failed worker or missing binary falls back to JavaScript.

The scheduler follows animation frames, limits Stand-by to 30 FPS, and stops requesting frames for hidden pages, menus and static views. Reduced motion renders on updates. The CLI only counts actual draw calls, so a late worker response that leaves the previous frame on screen costs a frame.

For the optional stress animation set `BLOOD_THING_STRANDS=16` when starting the deck. The [ribbon mesh](ribbon.blood) uses 240 segments per strand. Its additive shader uses the third vertex component for intensity. The same vertex and fragment shader pair also handles the original two-component bars.

## Rebuild

Use Blood 0.0.28, LLVM's `wasm-ld` 22 and Binaryen's `wasm-opt` 134. Set `BLOOD_BIN`, `BLOOD_WASM_LD` and `WASM_OPT` to absolute executable paths as needed. The script also checks `.local/bin` for the two Wasm tools. Run from the project root.

```sh
blood pkg fetch && blood test && blood check && blood lint
npm run build:renderer
node --test renderer/wave.test.mjs
```

The build disables SIMD, lowers newer instructions and validates WebAssembly MVP before replacing the served file. The USB bridge watches the JS and Wasm files and reloads the active app. Changes here require no host restart. If upgrading Blood, verify the 80-byte QuadInst layout and the retained framebuffer API against the pinned lockfile.

See [device measurements and native build instructions](../docs/performance.md).
