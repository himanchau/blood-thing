// A local MCP client for exercising a real ticket with no model or account.
import { spawn } from 'node:child_process'
import { createInterface } from 'node:readline'
const [message, ...options] = process.argv.slice(2)
if (options.length === 1 || options.length > 4)
  throw Error('Use a message alone, or give two to four choices.')
const child = spawn(
  './blood_thing',
  ['mcp', message ? 'Dash' : 'Dial check'],
  {
    stdio: ['pipe', 'pipe', 'inherit'],
  },
)
const lines = createInterface({ input: child.stdout })[Symbol.asyncIterator]()
let sequence = 0
async function rpc(method, params, notify = false) {
  const id = notify ? undefined : ++sequence
  child.stdin.write(
    JSON.stringify({ jsonrpc: '2.0', id, method, params }) + '\n',
  )
  if (notify) return
  const response = JSON.parse((await lines.next()).value)
  if (response.error) throw Error(response.error.message)
  return response.result
}
async function tool(name, args) {
  const result = await rpc('tools/call', { name, arguments: args })
  if (result.isError) throw Error(result.content[0].text)
  return JSON.parse(result.content[0].text)
}
try {
  await rpc('initialize', {
    protocolVersion: '2025-11-25',
    clientInfo: { name: 'dial-check', version: '1' },
    capabilities: {},
  })
  await rpc('notifications/initialized', {}, true)
  if (message && !options.length) {
    const status = await tool('show', { prompt: message })
    console.log('Card sent ·', status.status)
  } else {
    let ticket = await tool(
      'ask',
      message
        ? { prompt: message, choices: options }
        : {
            prompt: 'Which control should we tune first?',
            choices: [
              'Wheel sensitivity',
              'Dial press',
              'Preset buttons',
              'Back button',
            ],
          },
    )
    console.log(
      'Turn and press on the display or visit http://127.0.0.1:8174/device#inbox',
    )
    for (let i = 0; i < 6 && ticket.status === 'pending'; i++)
      ticket = await tool('result', { id: ticket.id, wait_seconds: 20 })
    if (ticket.status === 'pending')
      ticket = await tool('cancel', { id: ticket.id })
    console.log('Dial check ·', ticket.answer || ticket.status)
  }
} finally {
  child.stdin.end()
}
