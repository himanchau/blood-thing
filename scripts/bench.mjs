import { previewHost } from './preview-host.mjs'
const { input, stop } = await previewHost()
try {
  // Exercise real channel changes on an eight-item Stand-by view.
  const mac = await input({ app: 'mac' })
  for (let i = 0; i < 7; i++)
    await input({ app: 'mac', action: 'save', selected: mac.item.id })
  let frame = await input({ app: 'companion' })
  const times = []
  for (let i = 0; i < 11000; i++) {
    const event = {
      app: 'companion',
      action: 'turn',
      selected: frame.item.id,
      delta: 1,
    }
    const start = performance.now()
    const result = await input(event)
    const elapsed = performance.now() - start
    if (result.index !== (frame.index + 1) % 8 || result.note)
      throw Error('Unexpected dial result')
    frame = result
    if (i >= 1000) times.push(elapsed)
  }
  times.sort((a, b) => a - b)
  console.log(
    '10,000 sequential dial events · Blood HTTP /input on loopback · ' +
      process.platform +
      ' ' +
      process.arch,
  )
  for (const p of [50, 95, 99])
    console.log(
      'p' + p,
      times[Math.ceil((p * times.length) / 100) - 1].toFixed(3) + ' ms',
    )
} finally {
  stop()
}
