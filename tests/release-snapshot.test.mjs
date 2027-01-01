import test from 'node:test'
import assert from 'node:assert/strict'
import { execFileSync, spawnSync } from 'node:child_process'
import {
  copyFileSync,
  mkdirSync,
  mkdtempSync,
  readFileSync,
  rmSync,
  writeFileSync,
} from 'node:fs'
import { devNull, tmpdir } from 'node:os'
import { dirname, join } from 'node:path'

function fixture(t) {
  const cwd = mkdtempSync(join(tmpdir(), 'dash snapshot '))
  t.after(() => rmSync(cwd, { recursive: true, force: true }))
  const env = { ...process.env }
  for (const key of Object.keys(env))
    if (key.startsWith('GIT_')) delete env[key]
  env.GIT_CONFIG_GLOBAL = devNull
  env.GIT_CONFIG_NOSYSTEM = '1'
  const git = (...args) =>
    execFileSync('git', args, { cwd, env, encoding: 'utf8' }).trim()
  const write = (name, data) => {
    const path = join(cwd, name)
    mkdirSync(dirname(path), { recursive: true })
    writeFileSync(path, data)
  }
  const save = () => {
    git('add', '-f', 'README.md', 'installer/release-files.txt', 'scripts')
    git('commit', '-qm', 'private message')
  }
  const file = 'scripts/release-snapshot.mjs'
  const run = () =>
    spawnSync(process.execPath, [file], {
      cwd,
      encoding: 'utf8',
      env: { ...process.env, GIT_AUTHOR_EMAIL: 'private@example.invalid' },
    })
  git('init', '-q', '-b', 'main', '--template=')
  git('config', 'user.name', 'Private Author')
  git('config', 'user.email', 'private@example.invalid')
  git('config', 'commit.gpgsign', 'false')
  write('README.md', 'public documentation')
  write(
    'installer/release-files.txt',
    'README.md\ninstaller/release-files.txt\n',
  )
  mkdirSync(join(cwd, 'scripts'))
  copyFileSync(new URL('../' + file, import.meta.url), join(cwd, file))
  return { cwd, git, write, save, run }
}

test('public bundle is repeatable and omits local files and all previous history', (t) => {
  const { cwd, git, write, save, run } = fixture(t)
  write('launch/source', 'private production assets')
  git('add', 'launch/source')
  save()
  const old = git('rev-parse', 'HEAD')
  git('tag', 'private-tag')
  git('rm', '-q', '--cached', 'launch/source')
  write('.local/radio.json', 'private pairing')
  save()
  const head = git('rev-parse', 'HEAD')
  const path = join(cwd, 'dist/blood-thing.bundle')
  const exportBundle = () => {
    const result = run()
    assert.equal(result.status, 0, result.stderr)
    return readFileSync(path)
  }
  assert.deepEqual(exportBundle(), exportBundle())
  git('clone', '-q', path, 'public')
  assert.equal(git('rev-parse', 'HEAD'), head)
  assert.equal(
    git('-C', 'public', 'rev-parse', 'HEAD^{tree}'),
    git('rev-parse', 'HEAD^{tree}'),
  )
  assert.equal(git('-C', 'public', 'rev-list', '--all', '--count'), '1')
  assert.equal(git('-C', 'public', 'tag'), '')
  assert.doesNotMatch(git('-C', 'public', 'log', '--format=fuller'), /private/i)
  assert.ok(
    !git('-C', 'public', 'rev-list', '--all', '--objects').includes(old),
  )
})

test('snapshot refuses unreviewed files, local sources and credentials even if listed', (t) => {
  const { git, write, save, run } = fixture(t)
  save()
  write('README.md', 'unsaved changes')
  assert.match(run().stderr, /tracked changes/)
  for (const name of [
    'unreviewed',
    'experiments/range/map.py',
    'launch/score.wav',
    'docs/dash.gif',
    'docs/dash-hero.jpg',
    'docs/shift-hero.jpg',
    'secret.key',
  ]) {
    write(name, 'private')
    if (name !== 'unreviewed')
      write(
        'installer/release-files.txt',
        'README.md\ninstaller/release-files.txt\n' + name + '\n',
      )
    git('add', '-f', name)
    save()
    assert.match(run().stderr, /Unreviewed or private snapshot path/)
    git('rm', '-q', name)
  }
  write('README.md', '-----BEGIN ' + 'OPENSSH PRIVATE KEY-----')
  save()
  assert.match(run().stderr, /credential check failed/)
})
