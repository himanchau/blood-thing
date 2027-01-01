// Offline macOS companion integration test. The host and ADB below are fixtures.
import test from 'node:test'
import assert from 'node:assert/strict'
import { execFileSync, spawn } from 'node:child_process'
import { createServer } from 'node:http'
import { once } from 'node:events'
import { fileURLToPath } from 'node:url'
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'

const root = fileURLToPath(new URL('../../', import.meta.url))
test(
  'USB attach, catalog, agent, guarded answers and controls, reconnect and exit',
  { timeout: 18000, skip: process.platform !== 'darwin' },
  async (t) => {
    const tmp = mkdtempSync(join(tmpdir(), 'dash-session-'))
    t.after(() => rmSync(tmp, { recursive: true, force: true }))
    const exe = join(tmp, 'dash-session'),
      adb = join(tmp, 'adb'),
      log = join(tmp, 'records')
    execFileSync(
      'clang',
      [
        '-fobjc-arc',
        '-Wall',
        '-Wextra',
        '-Werror',
        '-O2',
        '-framework',
        'Foundation',
        '-framework',
        'ImageIO',
        '-framework',
        'CoreGraphics',
        'bridge/native/session.m',
        '-o',
        exe,
      ],
      { cwd: root },
    )
    writeFileSync(
      adb,
      `#!/bin/sh
[ "$1" = "-s" ] && [ "$2" = test ] && [ "$3" = shell ] || exit 2
case "$4" in *"exec ./blood-thing --attach --force-usb") ;; *) exit 3;; esac
if [ -e records ]; then
  printf 'READY\\nCOVER\\n'
  while read -r msg; do :; done
  exit
fi
printf 'READY\\r\\nOPEN\\trelay\\n'
while IFS= read -r msg; do
  printf '%s\\n' "$msg" >> records
  case "$msg" in
    'S	1') printf 'CAP\\tHINTS1\\nCAP\\tMEDIA1\\nCAP\\tGRID14\\nCAP\\tGRID72\\n' ;;
    'D	relay	0	'*)
      printf 'EVENT\\trelay\\t1\\t2\\t0\\tstale\\nEVENT\\trelay\\t2\\t1\\t1\\tjob\\n'
      printf 'ANSWER\\tticket\\t1\\nANSWER\\tticket\\t1\\n' ;;
    'D	relay	2	'*) printf 'OPEN\\tmac\\n' ;;
    'ART	icons-'*'	164160	'*) printf 'CLOSED\\n'; exit ;;
    PING) printf 'PONG\\n';;
  esac
done
`,
      { mode: 0o700 },
    )
    const commands = [],
      answers = []
    const http = createServer(async (req, res) => {
      let text = ''
      for await (const chunk of req) text += chunk
      const body = JSON.parse(text || '{}')
      res.setHeader('Content-Type', 'application/json')
      if (req.url === '/inbox') {
        assert.equal(req.headers['x-blood-thing'], 'display')
        assert.equal(req.headers.origin, undefined)
        if (body.action === 'answer') answers.push(body)
        res.end(
          JSON.stringify(
            answers.length
              ? { count: 0, status: 'answered' }
              : {
                  count: 1,
                  id: 'ticket',
                  source: 'Codex',
                  prompt: 'Test?',
                  choices: ['No', 'Yes'],
                },
          ),
        )
        return
      }
      assert.equal(req.url, '/input')
      assert.equal(req.headers['x-blood-thing'], 'dial')
      assert.equal(req.headers.origin, 'http://' + req.headers.host)
      if (body.action !== 'read') commands.push(body)
      const icons =
        body.app === 'mac' && body.grid14 && body.grid72 ? [...Array(13).fill(Buffer.alloc(10368, 1).toString('base64')), ''] : []
      res.end(
        JSON.stringify({
          app: body.app,
          live: true,
          count: 2,
          index: 0,
          icons,
          item: {
            id: 'job',
            label: 'Agent',
            title: 'Work\nitem',
            metrics: ['main', '5%', '123 tokens'],
          },
        }),
      )
    })
    http.listen(0, '127.0.0.1')
    await once(http, 'listening')
    t.after(() => http.close())
    const catalog = join(root, 'installer/bundle/catalog.tsv')
    const env = {
      ADB: adb,
      DASH_SERIAL: 'test',
      DASH_HOST_PORT: String(http.address().port),
      DASH_CATALOG: catalog,
    }
    const child = spawn(exe, ['--menu'], {
      cwd: tmp,
      env,
      stdio: ['pipe', 'pipe', 'inherit'],
    })
    t.after(() => child.kill())
    let messages = ''
    child.stdout.on('data', (bytes) => {
      messages += bytes
      if (messages.split('DASH\towned\tUSB\n').length === 3) child.stdin.end()
    })
    const [status, signal] = await once(child, 'close')
    assert.equal(signal, null)
    assert.equal(status, 0)
    assert.equal(
      messages,
      'DASH\towned\toffline\nDASH\towned\tUSB\nDASH\towned\toffline\nDASH\towned\tUSB\nDASH\towned\toffline\n',
    )
    const wire = readFileSync(log, 'utf8')
    assert.ok(wire.startsWith(readFileSync(catalog, 'utf8')))
    assert.ok(wire.includes('C\t1\tticket\tCodex\tTest?\tNo\tYes\t\t\n'))
    assert.ok(wire.includes('N\tAnswer sent\n'))
    assert.ok(
      wire.includes(
        'D\trelay\t2\t0\t2\t\t\t\tjob\tAgent\tWork item\t\t\t\t-1\t1\t0\t0\tmain\t5%\t123 tokens\n',
      ),
    )
    assert.equal(wire.split('ART\ticons-g-h-').length - 1, 96)
    assert.deepEqual(answers, [{ action: 'answer', id: 'ticket', index: 1 }])
    assert.deepEqual(commands, [
      { app: 'relay', action: 'turn', delta: 1, live: true, selected: 'job' },
    ])
  },
)

test(
  'paired radio handoff, heartbeat, return to USB and forced USB',
  { timeout: 18000, skip: process.platform !== 'darwin' },
  async (t) => {
    const tmp = mkdtempSync(join(tmpdir(), 'dash-handoff-'))
    t.after(() => rmSync(tmp, { recursive: true, force: true }))
    const exe = join(tmp, 'dash-session'),
      adb = join(tmp, 'adb'),
      radio = join(tmp, 'radio')
    execFileSync(
      'clang',
      [
        '-fobjc-arc',
        '-Wall',
        '-Wextra',
        '-Werror',
        '-O2',
        '-framework',
        'Foundation',
        '-framework',
        'ImageIO',
        '-framework',
        'CoreGraphics',
        'bridge/native/session.m',
        '-o',
        exe,
      ],
      { cwd: root },
    )
    writeFileSync(join(tmp, 'radio.json'), '{}', { mode: 0o600 })
    writeFileSync(
      adb,
      `#!/bin/sh
printf '%s\\n' "$4" >> attaches
printf 'READY\\nCOVER\\n'
while read -r msg; do
  if [ "$msg" = PING ]; then printf 'PONG\\n'; fi
done
`,
      { mode: 0o700 },
    )
    writeFileSync(
      radio,
      `#!/bin/sh
printf 'radio\\n' >> connects
sleep 1
printf 'READY\\nCOVER\\n'
while read -r msg; do
  if [ "$msg" = PING ]; then printf 'PONG\\nCLOSED\\n'; exit; fi
done
`,
      { mode: 0o700 },
    )
    const http = createServer((req, res) => res.end('{"count":0}'))
    http.listen(0, '127.0.0.1')
    await once(http, 'listening')
    t.after(() => http.close())
    const env = {
      ADB: adb,
      DASH_SERIAL: 'test',
      DASH_RADIO: radio,
      DASH_HOME: tmp,
      DASH_HOST_PORT: String(http.address().port),
      DASH_CATALOG: join(root, 'installer/bundle/catalog.tsv'),
    }
    for (const forced of [false, true]) {
      const child = spawn(exe, ['--menu'], {
        cwd: tmp,
        env: { ...env, BLOOD_THING_TRANSPORT: forced ? 'usb' : '' },
        stdio: ['pipe', 'pipe', 'inherit'],
      })
      t.after(() => child.kill())
      let messages = ''
      child.stdout.on('data', (bytes) => {
        messages += bytes
        if (messages.split('DASH\towned\tUSB\n').length === (forced ? 2 : 3))
          child.stdin.end()
      })
      const [status] = await once(child, 'close')
      assert.equal(status, 0)
      const modes = messages
        .trim()
        .split('\n')
        .map((line) => line.split('\t').at(-1))
      assert.deepEqual(
        modes,
        forced
          ? ['offline', 'USB', 'offline']
          : ['offline', 'USB', 'Bluetooth', 'offline', 'USB', 'offline'],
      )
    }
    assert.equal(readFileSync(join(tmp, 'connects'), 'utf8'), 'radio\n')
    const commands = readFileSync(join(tmp, 'attaches'), 'utf8')
      .trim()
      .split('\n')
    assert.deepEqual(
      commands.map((c) => c.endsWith('--force-usb')),
      [false, false, true],
    )
  },
)

test(
  'Cast only after a live wheel request. Private URL and local IVF fixture, no outbound request',
  { timeout: 18000, skip: process.platform !== 'darwin' },
  async (t) => {
    const tmp = mkdtempSync(join(tmpdir(), 'dash-clip-'))
    t.after(() => rmSync(tmp, { recursive: true, force: true }))
    const exe = join(tmp, 'dash-session'),
      adb = join(tmp, 'adb'),
      encoder = join(tmp, 'encoder')
    const queue = join(tmp, 'cast.url'),
      curl = join(tmp, 'fake-curl')
    execFileSync(
      'clang',
      [
        '-fobjc-arc',
        '-Wall',
        '-Wextra',
        '-Werror',
        '-O2',
        '-DDASH_CLIP_FIXTURE',
        '-framework',
        'Foundation',
        '-framework',
        'ImageIO',
        '-framework',
        'CoreGraphics',
        'bridge/native/session.m',
        '-o',
        exe,
      ],
      { cwd: root },
    )
    writeFileSync(
      adb,
      `#!/bin/sh
printf 'READY\\nOPEN\\trelay\\nCAST\\tSTART\\n'
while IFS= read -r msg; do
  printf '%s\\n' "$msg" >> "$SCENARIO"
  case "$msg" in
    'D	relay	'*) printf 'CAST\\tSTART\\nOPEN\\tvideo\\n';;
    'D	video	'*) if [ -z "$sent" ]; then sent=1; printf 'CAST\\tSTART\\n'; fi;;
    'V	'*) printf 'MIRROR\\tACK\\n';;
    VEOF|VEND*) printf 'CLOSED\\n'; exit;;
  esac
done
`,
      { mode: 0o700 },
    )
    writeFileSync(
      curl,
      `#!/bin/sh
printf '%s\\n' "$@" >> args
while [ $# -gt 1 ]; do
  if [ "$1" = --output ]; then dest=$2; fi
  shift
done
IFS= read -r url
[ "$url" = 'url = "https://example.invalid/signed.mp4"' ] || exit 2
printf 'clip' > "$dest"
`,
      { mode: 0o700 },
    )
    writeFileSync(
      encoder,
      `#!/bin/sh
exec /bin/cat fixture.ivf
`,
      { mode: 0o700 },
    )
    const header = Buffer.alloc(32)
    header.write('DKIF')
    header.write('VP80', 8)
    const frame = Buffer.alloc(12 + 8)
    frame.writeUInt32LE(8)
    writeFileSync(
      join(tmp, 'fixture.ivf'),
      Buffer.concat([header, ...Array(12).fill(frame)]),
    )
    const http = createServer(async (req, res) => {
      let text = ''
      for await (const chunk of req) text += chunk
      const { app } = JSON.parse(text)
      res.end(
        JSON.stringify(
          app
            ? { app, live: true, count: 1, index: 0, item: { id: 'media' } }
            : { count: 0 },
        ),
      )
    })
    http.listen(0, '127.0.0.1')
    await once(http, 'listening')
    t.after(() => http.close())
    for (const [scenario, url, mode] of [
      ['unsafe', 'https://example.invalid/signed.mp4', 0o644],
      ['http', 'http://example.invalid/signed.mp4', 0o600],
      ['credentials', 'https://name@example.invalid/signed.mp4', 0o600],
      ['valid', 'https://example.invalid/signed.mp4', 0o600],
    ]) {
      rmSync(queue, { force: true })
      writeFileSync(queue, url, { mode })
      const env = {
        ADB: adb,
        DASH_SERIAL: 'test',
        DASH_HOME: tmp,
        DASH_HOST_PORT: String(http.address().port),
        DASH_CATALOG: join(root, 'installer/bundle/catalog.tsv'),
        FIXTURE_CURL: curl,
        DASH_FFMPEG: encoder,
        SCENARIO: scenario,
      }
      const child = spawn(exe, ['--menu'], {
        cwd: tmp,
        env,
        stdio: ['pipe', 'pipe', 'inherit'],
      })
      t.after(() => child.kill())
      let messages = ''
      child.stdout.on('data', (bytes) => {
        messages += bytes
        if (messages.endsWith('USB\nDASH\towned\toffline\n')) child.stdin.end()
      })
      const [status] = await once(child, 'close')
      assert.equal(status, 0)
      const wire = readFileSync(join(tmp, scenario), 'utf8')
      assert.ok(!wire.includes('signed.mp4'))
      assert.ok(wire.indexOf('D\tvideo\t') > 0)
      if (scenario === 'valid') {
        assert.ok(wire.includes('VSTART\t24\n'))
        assert.equal(wire.split('V\t0\t12\tAAAAAAAAAAA=\n').length - 1, 12)
        assert.ok(wire.endsWith('VEOF\n'))
        const args = readFileSync(join(tmp, 'args'), 'utf8')
        assert.ok(
          !args.includes('signed.mp4') && args.includes('--proto\n=https\n'),
        )
      } else {
        assert.ok(wire.includes('VEND\tNo queued video\n'))
        assert.throws(() => readFileSync(join(tmp, 'args')), { code: 'ENOENT' })
      }
    }
  },
)

test(
  'PiP needs a live request, keeps audio on the Mac and stops with the panel',
  { timeout: 15000, skip: process.platform !== 'darwin' },
  async (t) => {
    const tmp = mkdtempSync(join(tmpdir(), 'dash-pip-'))
    t.after(() => rmSync(tmp, { recursive: true, force: true }))
    const bin = join(tmp, 'session')
    execFileSync('clang', [
      '-fobjc-arc', '-Wall', '-Wextra', '-Werror', '-O2', '-framework', 'Foundation',
      '-framework', 'ImageIO', '-framework', 'CoreGraphics', 'bridge/native/session.m', '-o', bin,
    ], { cwd: root })
    function script(name, text) {
      const path = join(tmp, name)
      writeFileSync(path, '#!/bin/sh\nset -eu\n' + text, { mode: 0o700 })
      return path
    }
    const adb = script('adb', `printf 'READY\\nOPEN\\tvideo\\n'
while IFS= read -r msg; do
  echo "$msg" >> wire
  case "$msg" in
    'S	1') printf 'CAP\\tSTREAM2\\n';;
    'D	video	'*) if [ -z "\${started:-}" ]; then started=1; printf 'CAST\\tSTART\\n'; fi;;
    'V	0	'*)
       printf 'MIRROR\\tACK\\n'
       if [ -z "\${acted:-}" ]; then
          acted=1
          printf 'CAST\\tSEEK\\t5\\nCAST\\tTOGGLE\\nCAST\\tSEEK\\t99999\\n'
       fi;;
    VEND*) printf 'CLOSED\\n'; exit;;
    PING) printf 'PONG\\n';;
  esac
done`)
    const capture = script('capture', `test "$1" = USB
read -r first; test "$first" = active
echo PICK >&2
echo READY >&2
/bin/dd if=/dev/zero bs=921600 count=1 2>/dev/null
while IFS= read -r msg; do
  echo "$msg" >> controls
  if [ "$msg" = toggle ]; then echo ENDED >&2; exit 0; fi
done`)
    const header = Buffer.alloc(32)
    header.write('DKIF')
    header.write('VP80', 8)
    const frame = Buffer.alloc(20)
    frame.writeUInt32LE(8)
    writeFileSync(join(tmp, 'fixture.ivf'), Buffer.concat([header, frame]))
    const fake = script('fake-encoder', `printf '%s\\n' "$@" > arguments
/bin/dd bs=1024 count=900 of=/dev/null 2>/dev/null
/bin/cat fixture.ivf
/bin/cat >/dev/null`)
    const host = createServer(async (req, res) => {
      let text = ''
      for await (const chunk of req) text += chunk
      const { app } = JSON.parse(text)
      res.end(JSON.stringify(app
        ? { app, live: true, count: 1, index: 0, item: { id: 'media' } }
        : { count: 0 }))
    })
    host.listen(0, '127.0.0.1')
    await once(host, 'listening')
    t.after(() => host.close())
    const child = spawn(bin, ['--menu'], {
      cwd: tmp,
      env: {
        DASH_HOME: tmp, DASH_HOST_PORT: String(host.address().port), DASH_SERIAL: 'TEST',
        DASH_CATALOG: join(root, 'installer/bundle/catalog.tsv'), ADB: adb,
        DASH_PIP: capture, DASH_FFMPEG: process.env.TEST_DASH_ENCODER || fake,
      },
      stdio: ['pipe', 'pipe', 'inherit'],
    })
    t.after(() => child.kill())
    let log = ''
    child.stdout.on('data', (data) => {
      log += data
      if (log.endsWith('USB\nDASH\towned\toffline\n')) child.stdin.end()
    })
    const [code] = await once(child, 'close')
    assert.equal(code, 0)
    const wire = readFileSync(join(tmp, 'wire'), 'utf8')
    assert.ok(wire.includes('VSTART\t24\tLIVE\nV\t0\t'))
    assert.ok(wire.includes('VEND\tPiP ended'))
    assert.equal(readFileSync(join(tmp, 'controls'), 'utf8'), 'seek 5\ntoggle\n')
    if (!process.env.TEST_DASH_ENCODER) {
      const args = readFileSync(join(tmp, 'arguments'), 'utf8').split('\n')
      assert.ok(args.includes('rawvideo') && args.includes('-an') && !args.includes('-t'))
    }
  },
)

test('a URL receiver gets only ID, clock and play state, never a picker or a full URL',
  { timeout: 14000, skip: process.platform !== 'darwin' }, async (t) => {
    const tmp = mkdtempSync(join(tmpdir(), 'dash-receiver-'))
    t.after(() => rmSync(tmp, { recursive: true, force: true }))
    const bin = join(tmp, 'session')
    execFileSync('clang', [
      '-fobjc-arc', '-Wall', '-Wextra', '-Werror', '-O2', '-framework', 'Foundation',
      '-framework', 'ImageIO', '-framework', 'CoreGraphics', 'bridge/native/session.m', '-o', bin,
    ], { cwd: root })
    const script = (name, text) => {
      const path = join(tmp, name)
      writeFileSync(path, '#!/bin/sh\nset -eu\n' + text, { mode: 0o700 })
      return path
    }
    const adb = script('adb', `printf 'READY\\nOPEN\\tspotify\\n'
while IFS= read -r msg; do
  printf '%s\\n' "$msg" >> wire
  case "$msg" in
    'S	1') printf 'CAP\\tSHELF1\\nCAP\\tSHELF2\\nCAP\\tMEDIA1\\nCAP\\tYOUTUBE1\\n';;
    'D	spotify	0	'*) printf 'EVENT\\tspotify\\t1\\t2\\t0\\ttrack\\n';;
    'D	spotify	1	'*) printf 'OPEN\\tvideo\\n';;
    'D	video	'*) if [ -z "\${started:-}" ]; then started=1; printf 'CAST\\tSTART\\n'; fi;;
    YOUTUBE*|VEND*) printf 'CLOSED\\n'; exit;;
    PING) printf 'PONG\\n';;
  esac
done`)
    const handoff = script('handoff', `echo '{"id":"A0-b_CdEF91","position":7.125,"playing":true}'`)
    const host = createServer(async (req, res) => {
      let text = ''
      for await (const chunk of req) text += chunk
      const { app, action } = JSON.parse(text)
      const base = 'https://i.scdn.co/image/ab67616d'
      const small = base + '00001e02' + 'a'.repeat(24)
      const big = base + '0000b273' + 'a'.repeat(24)
      const payload = app === 'spotify' ? action === 'read'
        ? { item: { id: 'track', dial: 'browse', artwork: small },
            sleeves: [small, 'back', 'section:recent'], nearby: [big, 'sleeve'] }
        : { item: { id: 'music', transport: true, dial: 'seek', artwork: big,
                    metrics: ['Playing', '50% vol', '0:03 / 1:30'] } }
        : { item: { id: 'media' } }
      res.end(JSON.stringify(app ? { app, live: true, count: 1, index: 0, ...payload } : { count: 0 }))
    })
    host.listen(0, '127.0.0.1')
    await once(host, 'listening')
    t.after(() => host.close())
    const child = spawn(bin, ['--menu'], {
      cwd: tmp,
      env: { DASH_HOME: tmp, DASH_HOST_PORT: String(host.address().port), DASH_SERIAL: 'TEST',
        DASH_CATALOG: join(root, 'installer/bundle/catalog.tsv'), ADB: adb, DASH_HANDOFF: handoff },
      stdio: ['pipe','pipe','inherit'],
    })
    t.after(() => child.kill())
    let log = ''
    child.stdout.on('data', (data) => {
      log += data
      if (log.endsWith('USB\nDASH\towned\toffline\n')) child.stdin.end()
    })
    const [code] = await once(child, 'close')
    assert.equal(code, 0)
    const wire = readFileSync(join(tmp, 'wire'), 'utf8')
    const rows = wire.split('\n').filter(x => x.startsWith('D\tspotify\t')).map(x => x.split('\t'))
    assert.match(rows[0][18], /^lp-[0-9a-f]{24}$/)
    assert.equal(rows[0][6], rows[0][18])
    assert.equal(rows[0][18], rows[1][18])
    assert.equal(rows[1][20], '0:03 / 1:30')
    assert.ok(!wire.includes('https://'))
    assert.ok(wire.includes('YOUTUBE\tA0-b_CdEF91\t7125\t1\n'))
  })
