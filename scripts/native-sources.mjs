// Watch only the host package and apps tree. A recursive watch on the project
// root would include firmware backups, compiler caches and the ARM renderer.
import { lstatSync, readdirSync, statSync, watch } from 'node:fs'
import { basename, dirname, join, resolve } from 'node:path'

export function watchCatalog({ root, config, bundled }, schedule) {
  const settings = watch(dirname(config), (_, file) => {
    if (file === basename(config)) schedule(false)
  })
  if (bundled) return () => settings.close()

  const dirs = new Map()
  let previous, timer, settled
  function refresh() {
    clearTimeout(timer)
    timer = setTimeout(scan, 25)
  }
  // A folder move can report only the directory name, even when a whole app
  // arrived or disappeared. Reconcile paths and inodes after each edit batch.
  function scan() {
    const seen = new Set()
    const sources = []
    function visit(dir) {
      const info = lstatSync(dir, { throwIfNoEntry: false })
      if (!info?.isDirectory()) return
      seen.add(dir)
      const current = dirs.get(dir)
      if (!current || current.ino !== info.ino || current.dev !== info.dev) {
        current?.watcher.close()
        const watcher = watch(dir, refresh)
        watcher.on('error', (error) => {
          // Deleting a watched directory on Windows reports EPERM.
          if (process.platform !== 'win32' || error.code !== 'EPERM') throw error
          if (dirs.get(dir)?.watcher === watcher) {
            dirs.delete(dir)
            refresh()
          }
        })
        dirs.set(dir, { ino: info.ino, dev: info.dev, watcher })
      }
      const entries = readdirSync(dir, { withFileTypes: true })
      // Blood stops at a nested package. Watch its manifest for removal.
      if (entries.some((e) => e.name === 'package.blood')) return
      for (const entry of entries) {
        if (entry.name.startsWith('.')) continue
        const path = join(dir, entry.name)
        if (entry.isDirectory()) visit(path)
        else if (entry.isFile() && entry.name.endsWith('.blood')) {
          const s = lstatSync(path, { throwIfNoEntry: false, bigint: true })
          if (s?.isFile())
            sources.push([path, s.ino, s.mtimeNs, s.ctimeNs, s.size].join(':'))
        }
      }
    }
    try {
      visit(join(root, 'apps'))
    } catch (error) {
      // An editor can replace a directory between stat and watch.
      if (error.code === 'ENOENT' || error.code === 'ENOTDIR') return refresh()
      throw error
    }
    for (const [dir, { watcher }] of dirs) {
      if (seen.has(dir)) continue
      watcher.close()
      dirs.delete(dir)
    }
    // A rapid edit after a folder is created or renamed can land before
    // macOS delivers events for its new watcher. Check once after changes
    // settle. No periodic scans while the catalog is idle.
    const next = JSON.stringify(sources.sort())
    if (previous !== next) {
      clearTimeout(settled)
      settled = setTimeout(scan, 160)
    }
    if (previous !== undefined && previous !== next) schedule(true)
    previous = next
  }

  const host = watch(root, (_, file) => {
    if (!file || file === 'apps') refresh()
    if (
      !file ||
      (file.endsWith('.blood') &&
        !file.startsWith('.') &&
        file !== 'package.blood')
    )
      schedule(true)
  })
  scan()
  return () => {
    clearTimeout(timer)
    clearTimeout(settled)
    host.close()
    settings.close()
    for (const { watcher } of dirs.values()) watcher.close()
    dirs.clear()
  }
}

// Only needed when launching a temporary ARM shell. App catalog edits stay on
// the host. Each app can also contribute renderer sources or native draw code.
export function nativeBuild(root, output) {
  const out = resolve(root, output)
  function inputs(dir, pattern) {
    if (!lstatSync(dir, { throwIfNoEntry: false })?.isDirectory()) return []
    const files = []
    for (const entry of readdirSync(dir, { withFileTypes: true })) {
      if (entry.name.startsWith('.')) continue
      const path = join(dir, entry.name)
      if (entry.isDirectory()) files.push(...inputs(path, pattern))
      else if (entry.isFile() && pattern.test(entry.name)) files.push(path)
    }
    return files
  }
  function stale(name, files) {
    const stat = (path) => statSync(path, { throwIfNoEntry: false })
    const built = stat(join(out, name))
    return !built || files.some((file) => stat(file)?.mtimeMs > built.mtimeMs)
  }
  const apps = join(root, 'apps')
  const folders = readdirSync(apps, { withFileTypes: true })
    .filter((entry) => entry.isDirectory() && !entry.name.startsWith('.'))
    .map((entry) => join(apps, entry.name))
  const renderer = (dir) => inputs(dir, /\.(blood|lock)$/)
  const header = join(out, 'blood_wave.h')
  if (
    !lstatSync(header, { throwIfNoEntry: false }) ||
    stale('libwave.so', [
      join(root, 'workspace.blood'),
      join(root, 'package.lock'),
      join(root, 'scripts/build-native-renderer.mjs'),
      ...renderer(join(root, 'renderer')),
      ...folders.flatMap((dir) => renderer(join(dir, 'renderer'))),
    ])
  )
    return 'build-native'
  if (
    stale('blood-thing', [
      header,
      join(root, 'scripts/build-shell.mjs'),
      ...inputs(join(root, 'native'), /\.(c|h)$/),
      ...folders.map((dir) => join(dir, 'draw.h')),
    ])
  )
    return 'build-shell'
}
