// Export the reviewed tree as one root commit. All Git writes happen in a
// temporary bare repository. The working repository keeps its private history.
import { execFileSync, spawnSync } from 'node:child_process'
import { mkdirSync, mkdtempSync, renameSync, rmSync } from 'node:fs'
import { devNull } from 'node:os'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'

const root = fileURLToPath(new URL('../', import.meta.url))
const env = { ...process.env }
for (const key of Object.keys(env)) if (key.startsWith('GIT_')) delete env[key]
env.GIT_CONFIG_GLOBAL = devNull
env.GIT_CONFIG_NOSYSTEM = '1'
env.GIT_NO_REPLACE_OBJECTS = '1'

const run =
  (cwd, vars = {}) =>
  (...args) =>
    execFileSync('git', args, {
      cwd,
      env: { ...env, ...vars },
      encoding: 'utf8',
    }).trimEnd()

const git = run(root)
if (git('rev-parse', '--show-prefix'))
  throw Error('Export from the project Git root')
if (git('status', '--porcelain', '--untracked-files=no'))
  throw Error('Commit or restore tracked changes before exporting')
const head = git('rev-parse', 'HEAD')
const tree = git('rev-parse', head + '^{tree}')
const allowed = new Set([
  ...git('show', tree + ':installer/release-files.txt').split('\n'),
  '.github/workflows/preview.yml',
  'docs/blood-thing.mp4',
  'docs/preview.gif',
  'scripts/release-snapshot.mjs',
  'tests/release-snapshot.test.mjs',
])
const privatePath =
  /(^|\/)(launch|experiments|backups|blood-thing-backups|\.local|\.env[^/]*|adbkey[^/]*|radio\.json|paired-device)(\/|$)|\.(key|pem|img|dump|ext[24]|log|zip|bundle)$|^docs\/(dash(-options)?\.gif|mascots\.(gif|html|png)|(shift|dash)-hero\.jpg)$/i
for (const entry of git('ls-tree', '-rz', tree).split('\0').filter(Boolean)) {
  const path = entry.slice(entry.indexOf('\t') + 1)
  if (
    !/^100(644|755) blob /.test(entry) ||
    !allowed.has(path) ||
    privatePath.test(path)
  )
    throw Error('Unreviewed or private snapshot path ' + path)
}
// Print filenames only, never the matching credentials.
const secrets =
  '-----BEGIN ([A-Z0-9 ]+ )?PRIVATE KEY-----|github_pat_[[:alnum:]_]{30,}|gh[pousr]_[[:alnum:]]{36,}|sk-(ant-|proj-)?[[:alnum:]_-]{24,}|AKIA[A-Z0-9]{16}'
const scan = spawnSync('git', ['grep', '-lE', '-e', secrets, tree, '--'], {
  cwd: root,
  env,
  encoding: 'utf8',
})
if (scan.status !== 1)
  throw Error(
    'Snapshot credential check failed ' + (scan.stdout || scan.stderr || ''),
  )

const dist = join(root, 'dist')
mkdirSync(dist, { recursive: true })
const dir = mkdtempSync(join(dist, '.export-'))
try {
  const bare = join(dir, 'snapshot.git')
  const bundle = join(dir, 'blood-thing.bundle')
  const check = join(dir, 'check.git')
  const format = git('rev-parse', '--show-object-format')
  git(
    'init',
    '--bare',
    '-q',
    '-b',
    'main',
    '--template=',
    '--object-format=' + format,
    bare,
  )
  const date = git('show', '-s', '--format=%ct', head) + ' +0000'
  // Derive a public handle only from a GitHub no-reply address. Never
  // propagate local author names, real addresses or commit messages.
  const email = git('show', '-s', '--format=%ae', head)
  const handle = /^(?:[0-9]+\+)?([a-z0-9-]+)@users\.noreply\.github\.com$/i.exec(email)
  const snapshot = run(bare, {
    GIT_ALTERNATE_OBJECT_DIRECTORIES: git(
      'rev-parse',
      '--path-format=absolute',
      '--git-path',
      'objects',
    ),
    GIT_AUTHOR_DATE: date,
    GIT_COMMITTER_DATE: date,
  })
  const commit = snapshot(
    '-c',
    'user.name=' + (handle ? handle[1] : 'blood-thing contributors'),
    '-c',
    'user.email=' + (handle ? email : 'snapshot@example.invalid'),
    'commit-tree',
    tree,
    '-m',
    'blood-thing · Developer preview 0.1.0',
  )
  snapshot('update-ref', 'refs/heads/main', commit)
  snapshot('-c', 'pack.threads=1', 'bundle', 'create', bundle, 'main', 'HEAD')

  // Clone without the alternate object store to prove the bundle stands alone.
  git('clone', '--bare', '-q', '--template=', bundle, check)
  const verify = run(check)
  if (
    verify('rev-parse', 'main^{tree}') !== tree ||
    verify('rev-list', '--all', '--count') !== '1' ||
    verify('fsck', '--full', '--unreachable')
  )
    throw Error('Public bundle does not match the reviewed tree')
  renameSync(bundle, join(dist, 'blood-thing.bundle'))
  console.log(
    'Verified dist/blood-thing.bundle · main · one commit · ' + commit,
  )
} finally {
  rmSync(dir, { recursive: true, force: true })
}
