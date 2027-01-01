// Only decode the public cover identified by the current Spotify Desktop
// track. No redirects, cookies, audio endpoints or persistent image cache.
import { execFile } from 'node:child_process'
import { promisify } from 'node:util'
import { mkdtemp, readFile, rm, writeFile } from 'node:fs/promises'
import { join } from 'node:path'
import { tmpdir } from 'node:os'
const size = 144
const convert = promisify(execFile)
const valid = /^https:\/\/i\.scdn\.co\/image\/[0-9a-f]{40}$/
export function pixels(bmp) {
  const offset = bmp.readUInt32LE(10),
    height = bmp.readInt32LE(22),
    stride = bmp.readUInt16LE(28) / 8
  if (
    bmp.toString('ascii', 0, 2) !== 'BM' ||
    bmp.readInt32LE(18) !== size ||
    Math.abs(height) !== size ||
    ![3, 4].includes(stride) ||
    bmp.readUInt32LE(30) !== 0 ||
    offset < 54 ||
    offset + size * size * stride > bmp.length
  )
    throw Error('Invalid cover bitmap')
  const out = Buffer.alloc(size * size * 2)
  for (let y = 0; y < size; y++)
    for (let x = 0; x < size; x++) {
      const i = offset + ((height > 0 ? size - 1 - y : y) * size + x) * stride
      out.writeUInt16LE(
        ((bmp[i + 2] & 248) << 8) | ((bmp[i + 1] & 252) << 3) | (bmp[i] >> 3),
        2 * (y * size + x),
      )
    }
  return out
}
export async function cover(url, request = fetch) {
  if (typeof url !== 'string' || !valid.test(url))
    throw Error('Invalid cover URL')
  const response = await request(url, {
    redirect: 'error',
    signal: AbortSignal.timeout(5000),
  })
  if (
    !response.ok ||
    response.headers.get('content-type')?.split(';')[0] !== 'image/jpeg'
  )
    throw Error('Cover unavailable')
  const chunks = []
  let n = 0
  for await (const part of response.body) {
    n += part.length
    if (n > 2 * 1024 * 1024) throw Error('Oversized cover')
    chunks.push(part)
  }
  const jpg = Buffer.concat(chunks)
  if (jpg[0] !== 255 || jpg[1] !== 216) throw Error('Invalid cover')
  const dir = await mkdtemp(join(tmpdir(), 'deck-cover-'))
  try {
    const input = join(dir, 'art.jpg'),
      output = join(dir, 'art.bmp')
    await writeFile(input, jpg, { mode: 0o600 })
    await convert(
      '/usr/bin/sips',
      [
        '-s',
        'format',
        'bmp',
        '-z',
        String(size),
        String(size),
        input,
        '--out',
        output,
      ],
      { timeout: 2500 },
    )
    return pixels(await readFile(output))
  } finally {
    await rm(dir, { recursive: true, force: true })
  }
}
