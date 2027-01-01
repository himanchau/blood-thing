import { test } from 'node:test'
import assert from 'node:assert/strict'
import { cover, pixels } from '../apps/spotify/artwork.mjs'

test('cover requests reject other origins and decode only bounded RGB565', async () => {
  await assert.rejects(
    cover('https://example.com/image/' + '0'.repeat(40)),
    /Invalid cover URL/,
  )
  const b = Buffer.alloc(54 + 144 * 144 * 3)
  b.write('BM')
  b.writeUInt32LE(54, 10)
  b.writeInt32LE(144, 18)
  b.writeInt32LE(144, 22)
  b.writeUInt16LE(24, 28)
  b[54 + 143 * 144 * 3 + 2] = 255
  assert.equal(pixels(b).readUInt16LE(0), 0xf800)
  assert.throws(() => pixels(b.subarray(0, 60)))
})
