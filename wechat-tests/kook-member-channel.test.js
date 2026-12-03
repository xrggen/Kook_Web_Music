'use strict'

const test = require('node:test')
const assert = require('node:assert/strict')
const { watchMembers } = require('../wechat-miniapp/services/member-channel')
const config = require('../wechat-miniapp/config')
const target = { bot_id: 'bot-a', guild_id: 'guild', channel_id: 'channel' }
const tick = async () => { for (let i = 0; i < 20; i++) await Promise.resolve() }
function fixture(invitation = {}) {
  let reads = 0, subscriptions = 0, next = 0, bot = { ...target, service_generation: 'gen', connection_epoch: 'epoch' }
  const timers = new Map(), sockets = [], views = []
  const api = {
    botContext: () => bot,
    async discoverBots() { bot = { ...bot, service_generation: 'new-gen', connection_epoch: 'new-epoch' }; return { bots: [bot], selected: target.bot_id } },
    async subscribeMembers() { subscriptions++; return { protocol: 'kook-members-v1', path: '/client/v1/member-events', ticket: 'synthetic-one-use-ticket', ...invitation } },
    async members() { reads++; return { ...target, members: [{ id: '1', name: 'Member' }] } },
  }
  const wx = { connectSocket(options) {
    const handlers = {}, socket = { options, sent: [], closed: false,
      onOpen: fn => { handlers.open = fn }, onMessage: fn => { handlers.message = fn },
      onError: fn => { handlers.error = fn }, onClose: fn => { handlers.close = fn },
      send: value => socket.sent.push(JSON.parse(value.data)),
      close() { socket.closed = true; handlers.close?.() }, handlers }
    sockets.push(socket); return socket
  } }
  const stop = watchMembers(api, wx, target, patch => views.push(patch), {
    setTimeout(fn, ms) { const id = ++next; timers.set(id, { fn, ms }); return id },
    clearTimeout: id => timers.delete(id),
  })
  const frame = (socket, type, revision, extra = {}) => socket.handlers.message({ data: JSON.stringify({
    protocol: 'kook-members-v1', type, revision, ...target, service_generation: bot.service_generation, connection_epoch: bot.connection_epoch, ...extra,
  }) })
  const flush = async ms => { for (const [id, timer] of [...timers]) if (timer.ms === ms) { timers.delete(id); await timer.fn() }; await tick() }
  return { api, sockets, views, timers, frame, flush, stop, reads: () => reads, subscriptions: () => subscriptions }
}

test('member WSS uses a fixed same-origin path and snapshots only on ready or changed events', async () => {
  const f = fixture(); await tick()
  const socket = f.sockets[0]
  assert.equal(socket.options.url, config.apiBaseUrl.replace(/^https:/, 'wss:') + '/client/v1/member-events')
  assert.ok(!socket.options.url.includes('synthetic-one-use-ticket'))
  socket.handlers.open()
  assert.equal(socket.sent[0].type, 'subscribe')
  assert.equal(f.reads(), 0)
  f.frame(socket, 'ready', 1); await f.flush(100)
  assert.equal(f.reads(), 1)
  f.frame(socket, 'changed', 2); f.frame(socket, 'changed', 3); await f.flush(100)
  assert.equal(f.reads(), 2)
  f.frame(socket, 'changed', 2); f.frame(socket, 'changed', 4, { channel_id: 'other' }); await f.flush(100)
  assert.equal(f.reads(), 2)
  assert.equal(f.timers.size, 0, 'No member refresh timer remains after events settle')
  socket.handlers.close()
  assert.equal(f.views.at(-1).memberState, 'stale')
  await f.flush(1000)
  const second = f.sockets[1]; second.handlers.open(); f.frame(second, 'ready', 4); await f.flush(100)
  assert.equal(f.reads(), 3)
  f.stop(); assert.ok(second.closed); assert.equal(f.timers.size, 0)
  f.frame(second, 'changed', 5); await f.flush(100); assert.equal(f.reads(), 3)
})

test('a service generation change revalidates the granted Bot before resubscribing', async () => {
  const f = fixture(); await tick()
  const socket = f.sockets[0]; socket.handlers.open(); f.frame(socket, 'ready', 1); await f.flush(100)
  f.frame(socket, 'resync', 2, { service_generation: 'new-gen', connection_epoch: 'new-epoch' }); await tick()
  assert.ok(f.views.some(view => view.memberBot?.service_generation === 'new-gen'))
  await f.flush(1000)
  const second = f.sockets[1]; second.handlers.open(); f.frame(second, 'ready', 1); await f.flush(100)
  assert.equal(f.reads(), 2); f.stop()
})

test('foreign invitation paths and closing before a ticket arrives never open a socket', async () => {
  const foreign = fixture({ path: 'wss://foreign.invalid/member-events' }); await tick()
  assert.equal(foreign.sockets.length, 0); assert.equal(foreign.reads(), 0); assert.equal(foreign.timers.size, 0)
  assert.equal(foreign.views.at(-1).memberState, 'stale'); foreign.stop()
  const closed = fixture(); closed.stop(); await tick()
  assert.equal(closed.sockets.length, 0); assert.equal(closed.reads(), 0); assert.equal(closed.timers.size, 0)
})
