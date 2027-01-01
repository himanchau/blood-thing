// Optional full-screen UI for a trusted Car Thing. Only these assets are served.
// The 800 px device viewport lets us resolve container units once at startup.
import { existsSync, readFileSync, watch } from 'node:fs'

export function deckAssets() {
  const load = (name) =>
    readFileSync(new URL('../' + name, import.meta.url), 'utf8')
  const css = load('web/style.css').replace(
    /([\d.]+)cqw/g,
    (_, n) => (Number(n) * 8).toFixed(2) + 'px',
  )
  const assets = new Map([
    ['/device', ['text/html; charset=utf-8', load('web/index.html')]],
    ['/style.css', ['text/css', css + '\n' + load('web/embedded.css')]],
    ['/icons.js', ['text/javascript', load('web/icons.js')]],
    ['/ui.js', ['text/javascript', load('web/ui.js')]],
    ['/views/companion.js', ['text/javascript', load('apps/standby/view.js')]],
  ])
  const path = new URL('../renderer/wave.wasm', import.meta.url)
  if (existsSync(path)) {
    const binary = readFileSync(path)
    if (WebAssembly.validate(binary)) {
      assets.set('/renderer/deck.js', [
        'text/javascript',
        load('renderer/deck.js'),
      ])
      assets.set('/renderer/wave.js', [
        'text/javascript',
        load('renderer/wave.js'),
      ])
      assets.set('/renderer/wave.wasm', ['application/wasm', binary])
    }
  }
  return assets
}

// One event per batch of edits. No file reads or polling on idle frames.
export function watchDeck(server, reload) {
  let timer
  const watchers = ['web', 'apps/standby', 'renderer'].map((dir) =>
    watch(new URL('../' + dir + '/', import.meta.url), (_, file) => {
      if (
        ![
          'wave.js',
          'deck.js',
          'wave.wasm',
          'icons.js',
          'ui.js',
          'index.html',
          'style.css',
          'embedded.css',
          'view.js',
        ].includes(file)
      )
        return
      clearTimeout(timer)
      timer = setTimeout(() => {
        try {
          reload(deckAssets())
        } catch (e) {
          console.warn('Keeping previous screen ·', e.message)
        }
      }, 180)
    }),
  )
  server.once('close', () => {
    clearTimeout(timer)
    watchers.forEach((w) => w.close())
  })
}
