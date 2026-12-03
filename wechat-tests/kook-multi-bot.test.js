'use strict'
const test = require('node:test')
const assert = require('node:assert/strict')
const { createKookClient } = require('../wechat-miniapp/services/kook-api')
const config = require('../wechat-miniapp/config')
function fixture() {
  const pending = []
  const client = createKookClient({ request(options) { const task = { abort() { options.fail() } }; pending.push({ options, task }); return task } })
  const complete = (body, statusCode = 200) => pending.at(-1).options.success({ data: body, statusCode, header: {} })
  return { client, pending, complete }
}
const bots = [
  { bot_id: '1001', name: 'A', role: 'operator', service_generation: 'service-A', connection_epoch: 'epoch-A' },
  { bot_id: '1002', name: 'B', role: 'operator', service_generation: 'service-B', connection_epoch: 'epoch-B' },
]
async function discover(f) { const reading = f.client.discoverBots(); f.complete({ success: true, bots }); await reading }
test('multiple robots require selection and route the same guild/channel to separate robots', async () => {
  const f = fixture(); await discover(f)
  await assert.rejects(f.client.guilds(), { code: 'BOT_SELECTION_REQUIRED' })
  f.client.selectBot('1001')
  const reading = f.client.guilds(); assert.equal(f.pending.at(-1).options.url, config.apiBaseUrl + '/api/bots/1001/guilds')
  f.complete({ success: true, guilds: [] }); await reading
  const writing = f.client.command('pause', { bot_id: '1001', guild_id: 'guild', channel_id: 'channel' })
  const request = f.pending.at(-1).options
  assert.equal(request.url, config.apiBaseUrl + '/api/bots/1001/pause')
  assert.equal(request.header['X-Kook-Service-Generation'], 'service-A')
  assert.equal(request.header['X-Kook-Connection-Epoch'], 'epoch-A')
  assert.ok(request.header['Idempotency-Key'])
  f.complete({ success: true }); await writing
  f.client.selectBot('1002')
  await assert.rejects(f.client.command('pause', { bot_id: '1001', guild_id: 'guild', channel_id: 'channel' }), { code: 'CONTEXT_REQUIRED' })
  const next = f.client.command('pause', { bot_id: '1002', guild_id: 'guild', channel_id: 'channel' })
  assert.equal(f.pending.at(-1).options.url, config.apiBaseUrl + '/api/bots/1002/pause')
  f.complete({ success: true }); await next
})
test('switching robot cancels outstanding account reads and cannot select an unlisted bot', async () => {
  const f = fixture(); await discover(f); f.client.selectBot('1001')
  const reading = f.client.platformStatus('qq'), request = f.pending.at(-1)
  const rejected = assert.rejects(reading, { code: 'CANCELLED' })
  f.client.selectBot('1002'); await rejected
  request.options.success({ data: { code: 200, success: true, nickname: 'old-profile' }, statusCode: 200, header: {} })
  assert.throws(() => f.client.selectBot('unlisted'), { code: 'FORBIDDEN' })
})
test('discovery authorization failures never fall back to legacy default routing', async () => {
  const f = fixture(), reading = f.client.discoverBots()
  f.complete({ success: false, error: 'denied' }, 403)
  await assert.rejects(reading, { code: 'FORBIDDEN' })
})
