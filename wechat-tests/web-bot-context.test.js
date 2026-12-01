'use strict'

const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const vm = require('node:vm')
const { webcrypto } = require('node:crypto')
const { createRequire } = require('node:module')
const { createKookClient } = require('../wechat-miniapp/services/kook-api')

const ROOT = path.resolve(__dirname, '..')
const BOT_ROWS = [
  { bot_id: 'bot-a', name: 'A', role: 'manager', connected: true, service_ready: true,
    service_generation: 'generation-a', connection_epoch: 'epoch-a' },
  { bot_id: 'bot-b', name: 'B', role: 'operator', connected: true, service_ready: true,
    service_generation: 'generation-b', connection_epoch: 'epoch-b' },
]

async function browser(url = 'https://cloud.test/dashboard', rows = BOT_ROWS, storage = new Map(), document = null) {
  const calls = []
  const server = { rows, respond: null }
  const location = { href: url, origin: new URL(url).origin,
    replace(value) { location.href = new URL(value, location.href).href } }
  const context = {
    URL, Headers, Request, Response, AbortController, DOMException, crypto: webcrypto,
    location, console,
    document: document || { readyState: 'complete', cookie: 'kook_csrf=synthetic-csrf-value',
      querySelector(selector) { return selector === 'meta[name="kook-cloud-user"]' ? { content: '42' } : null },
      querySelectorAll() { return [] }, getElementById() { return null } },
    localStorage: { getItem: key => storage.get(key) ?? null,
      setItem: (key, value) => storage.set(key, value), removeItem: key => storage.delete(key) },
    XMLHttpRequest: function () {},
    async fetch(input, init = {}) {
      const target = new URL(input instanceof Request ? input.url : String(input), location.href)
      const headers = new Headers(init.headers || (input instanceof Request ? input.headers : undefined))
      const method = init.method || (input instanceof Request ? input.method : 'GET')
      calls.push({ url: target, headers, method, input, init })
      const override = server.respond?.(target, calls.at(-1))
      if (override) return override
      return new Response(JSON.stringify(target.pathname === '/api/bots'
        ? { success: true, bots: server.rows } : { success: true, pathname: target.pathname }), {
        status: 200, headers: { 'Content-Type': 'application/json' },
      })
    },
  }
  context.XMLHttpRequest.prototype.open = function () {}
  context.XMLHttpRequest.prototype.send = function () {}
  context.window = context
  const sandbox = vm.createContext(context)
  for (const file of ['auth-client.js', 'bot-context.js']) {
    vm.runInContext(fs.readFileSync(path.join(ROOT, 'windows/static/js', file), 'utf8'), sandbox, { filename: file })
  }
  await sandbox.KookBotContext.ready
  return { context: sandbox, calls, storage, server }
}

function menuDocument(enabled = true) {
  class Element {
    constructor() { this.children = []; this.dataset = {}; this.events = {}; this.attributes = {}; this.classes = new Set(); this.classList = {toggle: (name, value) => value ? this.classes.add(name) : this.classes.delete(name)} }
    append(...children) { this.children.push(...children) }
    prepend(...children) { this.children.unshift(...children) }
    replaceChildren(...children) { this.children = children }
    setAttribute(name, value) { this.attributes[name] = value }
    addEventListener(name, callback) { this.events[name] = callback }
    async fire(name) { await this.events[name]?.() }
  }
  const stage = new Element(), ids = new Map()
  if (enabled) for (const id of ['cloud-bot-selector', 'cloud-bot-name', 'cloud-bot-list', 'reload-bots-btn']) ids.set(id, new Element())
  const anchor = {href: 'https://cloud.test/library'}
  return {readyState: 'complete', cookie: 'kook_csrf=synthetic-csrf-value', stage, ids, anchor,
    querySelector(selector) { return selector === 'meta[name="kook-cloud-user"]' ? {content: '42'} : selector === '.app-stage' ? stage : null },
    querySelectorAll() { return [anchor] }, getElementById(id) { return ids.get(id) || null },
    createElement() { return new Element() },
  }
}

test('dashboard menu shows safe Bot rows and changing target cancels an in-flight old response', async () => {
  const ui = menuDocument(), rows = BOT_ROWS.map(row => row.bot_id === 'bot-a' ? {...row, name: '<img src=x onerror=alert(1)>'} : row)
  const fixture = await browser('https://cloud.test/dashboard?bot=bot-a', rows, new Map(), ui)
  assert.equal(ui.stage.children.length, 0)
  assert.equal(ui.ids.get('cloud-bot-name').textContent, rows[0].name)
  const buttons = ui.ids.get('cloud-bot-list').children
  assert.equal(buttons.length, 2)
  assert.equal(buttons[0].attributes['aria-pressed'], 'true')
  let resolve
  fixture.server.respond = target => target.pathname.endsWith('/search') ? new Promise(done => {resolve = done}) : null
  const pending = fixture.context.fetch('/api/search?keyword=old')
  const outcome = assert.rejects(pending, {name: 'AbortError'})
  for (let n = 0; n < 20 && !resolve; n++) await Promise.resolve()
  const call = fixture.calls.at(-1)
  await buttons[1].fire('click')
  assert.equal(call.init.signal.aborted, true)
  assert.equal(new URL(fixture.context.location.href).searchParams.get('bot'), 'bot-b')
  assert.equal(fixture.storage.get('kook.cloud.42.bot'), 'bot-b')
  assert.equal((await fixture.context.fetch('/api/pause', {method: 'POST'})).status, 409)
  resolve(new Response(JSON.stringify({success: true})))
  await outcome
})

test('refreshing the menu clears a revoked target instead of selecting another Bot', async () => {
  const ui = menuDocument(), fixture = await browser('https://cloud.test/dashboard?bot=bot-a', BOT_ROWS, new Map(), ui)
  fixture.server.rows = [BOT_ROWS[1]]
  await ui.ids.get('reload-bots-btn').fire('click')
  assert.equal(new URL(fixture.context.location.href).searchParams.get('bot'), '')
  assert.equal(fixture.storage.get('kook.cloud.42.bot'), undefined)
  assert.equal((await fixture.context.fetch('/api/guilds')).status, 409)
})

test('other pages preserve the selected Bot in links and requests without injecting a selector bar', async () => {
  const ui = menuDocument(false), fixture = await browser('https://cloud.test/account?bot=bot-a', BOT_ROWS, new Map(), ui)
  assert.equal(ui.stage.children.length, 0)
  assert.equal(ui.anchor.href, '/library?bot=bot-a')
  await fixture.context.fetch('/api/account/status')
  assert.equal(fixture.calls.at(-1).url.pathname, '/api/bots/bot-a/account/status')
})

test('each browser tab prefers its explicit Bot query over another tab shared preference', async () => {
  const shared = new Map([['kook.cloud.42.bot', 'bot-b']])
  const first = await browser('https://cloud.test/dashboard?bot=bot-a', BOT_ROWS, shared)
  const second = await browser('https://cloud.test/dashboard?bot=bot-b', BOT_ROWS, shared)
  assert.equal(first.context.KookBotContext.botId, 'bot-a')
  assert.equal(second.context.KookBotContext.botId, 'bot-b')
  await first.context.fetch('/api/search?keyword=one')
  await second.context.fetch('/api/search?keyword=two')
  assert.equal(first.calls.at(-1).url.pathname, '/api/bots/bot-a/search')
  assert.equal(second.calls.at(-1).url.pathname, '/api/bots/bot-b/search')
  assert.equal(first.context.KookBotContext.storageKey('channel'), 'kook.cloud.42.bot.bot-a.channel')
})

test('multiple Bots require selection and an explicitly invalid query never falls back to storage', async () => {
  for (const fixture of [await browser(), await browser('https://cloud.test/dashboard?bot=unknown', BOT_ROWS,
    new Map([['kook.cloud.42.bot', 'bot-a']]))]) {
    const response = await fixture.context.fetch('/api/search?keyword=test')
    assert.equal(response.status, 409)
    assert.equal((await response.json()).code, 'BOT_SELECTION_REQUIRED')
    assert.equal(fixture.calls.length, 1)
  }
})

test('single Bot auto-selection still emits explicit target paths for runtime requests', async () => {
  const fixture = await browser('https://cloud.test/dashboard', [BOT_ROWS[0]])
  await fixture.context.fetch('/api/guilds')
  assert.equal(fixture.calls.at(-1).url.pathname, '/api/bots/bot-a/guilds')
})

test('runtime writes retain CSRF and request headers and attach selected service and connection generations', async () => {
  const fixture = await browser('https://cloud.test/dashboard?bot=bot-a')
  const body = JSON.stringify({ guild_id: 'guild', channel_id: 'channel' })
  await fixture.context.fetch('/api/pause', { method: 'POST', body,
    headers: { 'Content-Type': 'application/json', 'X-Test': 'synthetic', 'Idempotency-Key': 'synthetic-operation-0001' } })
  const call = fixture.calls.at(-1)
  assert.equal(call.url.pathname, '/api/bots/bot-a/pause')
  assert.equal(call.headers.get('X-CSRF-Token'), 'synthetic-csrf-value')
  assert.equal(call.headers.get('Idempotency-Key'), 'synthetic-operation-0001')
  assert.equal(call.headers.get('X-Kook-Service-Generation'), 'generation-a')
  assert.equal(call.headers.get('X-Kook-Connection-Epoch'), 'epoch-a')
  assert.equal(call.headers.get('X-Test'), 'synthetic')
  assert.equal(call.init.body, body)
})

test('Request object bodies and headers survive runtime rewrite', async () => {
  const fixture = await browser('https://cloud.test/dashboard?bot=bot-b')
  const request = new Request('https://cloud.test/api/playlist/single-repeat', { method: 'POST',
    body: JSON.stringify({ guild_id: 'guild', channel_id: 'channel' }),
    headers: { 'Content-Type': 'application/json', 'X-Test': 'request-object' } })
  await fixture.context.fetch(request)
  const call = fixture.calls.at(-1)
  assert.equal(call.url.pathname, '/api/bots/bot-b/playlist/single-repeat')
  assert.equal(call.method, 'POST')
  assert.equal(call.headers.get('X-CSRF-Token'), 'synthetic-csrf-value')
  assert.equal(call.headers.get('X-Kook-Connection-Epoch'), 'epoch-b')
  assert.equal(call.headers.get('X-Test'), 'request-object')
  assert.deepEqual(await call.input.clone().json(), { guild_id: 'guild', channel_id: 'channel' })
})

test('Cloud IAM, pairing, auth and cross-origin requests keep their original URLs', async () => {
  const fixture = await browser('https://cloud.test/dashboard?bot=bot-a')
  for (const target of ['/api/admin/users', '/api/admin/cloud/pairing-codes', '/api/auth/wechat/status',
    '/api/bots/bot-a/status', 'https://other.test/api/search']) {
    await fixture.context.fetch(target)
    assert.equal(fixture.calls.at(-1).url.href, new URL(target, 'https://cloud.test').href)
    assert.equal(fixture.calls.at(-1).headers.get('X-Kook-Connection-Epoch'), null)
  }
})

function nativeNetwork() {
  const pending = []
  const api = { request(options) {
    const task = { aborted: false, abort() { this.aborted = true; options.fail({}) } }
    pending.push({ options, task }); return task
  } }
  const complete = (entry, data, statusCode = 200, cookies = []) => entry.options.success({ data, statusCode, cookies, header: {} })
  return { api, pending, complete }
}

async function nativeClient() {
  const fixture = nativeNetwork(), client = createKookClient(fixture.api)
  const csrf = 'c'.repeat(43), session = 's'.repeat(43)
  const login = client.login('synthetic-user', 'synthetic-password')
  fixture.complete(fixture.pending.at(-1), { success: true, clientProtocol: 'kook-wechat-v1', csrfToken: csrf,
    user: { id: 42, username: 'synthetic-user', role: 'user', must_change_password: false } }, 200,
  [`kook_session=${session}; Path=/`, `kook_csrf=${csrf}; Path=/`])
  await login
  const discovery = client.discoverBots()
  fixture.complete(fixture.pending.at(-1), { success: true, bots: BOT_ROWS })
  await discovery
  return { fixture, client, csrf }
}

test('native client routes writes with explicit selected Bot and current generations', async () => {
  const { fixture, client, csrf } = await nativeClient()
  client.selectBot('bot-b')
  const operation = client.command('pause', { bot_id: 'bot-b', guild_id: 'guild', channel_id: 'channel' })
  const entry = fixture.pending.at(-1)
  assert.equal(new URL(entry.options.url).pathname, '/api/bots/bot-b/pause')
  assert.equal(entry.options.header['X-Kook-Service-Generation'], 'generation-b')
  assert.equal(entry.options.header['X-Kook-Connection-Epoch'], 'epoch-b')
  assert.equal(entry.options.header['X-CSRF-Token'], csrf)
  assert.match(entry.options.header['Idempotency-Key'], /^[A-Za-z0-9_-]{16,128}$/)
  assert.deepEqual(entry.options.data, { guild_id: 'guild', channel_id: 'channel' })
  fixture.complete(entry, { success: true }); await operation
})

test('native client cancels the old target on switching and preserves selected Bot after rediscovery', async () => {
  const { fixture, client } = await nativeClient()
  await assert.rejects(client.search('test', 'wy'), { code: 'BOT_SELECTION_REQUIRED' })
  client.selectBot('bot-a')
  const operation = client.search('test', 'wy')
  const outcome = assert.rejects(operation, { code: 'CANCELLED' })
  const old = fixture.pending.at(-1)
  client.selectBot('bot-b')
  assert.equal(old.task.aborted, true); await outcome
  const discovery = client.discoverBots()
  fixture.complete(fixture.pending.at(-1), { success: true, bots: BOT_ROWS })
  const result = await discovery
  assert.equal(result.selected, 'bot-b')
  await assert.rejects(client.command('pause', { bot_id: 'bot-a', guild_id: 'guild', channel_id: 'channel' }), { code: 'CONTEXT_REQUIRED' })
})

test('an observed multi-Bot backend cannot downgrade native routing to legacy after discovery returns 404', async () => {
  const { fixture, client } = await nativeClient()
  client.selectBot('bot-a')
  const discovery = client.discoverBots()
  fixture.complete(fixture.pending.at(-1), { success: false, error: 'Old backend' }, 404)
  await assert.rejects(discovery, { code: 'BACKEND_UPDATE_REQUIRED' })
  assert.equal(client.botMode(), true)
  const search = client.search('test', 'wy')
  const entry = fixture.pending.at(-1)
  assert.equal(new URL(entry.options.url).pathname, '/api/bots/bot-a/search')
  fixture.complete(entry, { success: true, songs: [] }); await search
})

test('foreground discovery of another Bot never restores the old Bot channel or playback state', async () => {
  const filename = path.join(ROOT, 'wechat-miniapp/pages/console/console.js')
  let definition
  const wxApi = { getStorageSync() {}, setNavigationBarColor() {} }
  vm.runInNewContext(fs.readFileSync(filename, 'utf8'), { Page: value => { definition = value }, wx: wxApi,
    require: createRequire(filename), setTimeout: () => 1, clearTimeout() {} }, { filename })
  const page = { ...definition, data: JSON.parse(JSON.stringify(definition.data)), setData(values) { Object.assign(this.data, values) } }
  page.onLoad()
  const user = { id: 42, username: 'synthetic-user', role: 'user', must_change_password: false }
  page.setData({ user, phase: 'console', botMode: true, botsLoaded: true, botId: 'bot-a', botName: 'A',
    guilds: [{ id: '' }, { id: 'guild', name: 'same guild' }], guildIndex: 1,
    channels: [{ id: '' }, { id: 'channel', name: 'same channel' }], channelIndex: 1,
    currentSong: 'private A song', songs: [{ id: 'private-a-result' }] })
  let channelReads = 0, writes = 0
  page.api = { hasSession: () => true, session: async () => user,
    discoverBots: async () => ({ enabled: true, bots: [BOT_ROWS[1]], selected: 'bot-b' }),
    guilds: async () => ({ success: true, guilds: [{ id: 'guild', name: 'same guild' }] }),
    channels: async () => { channelReads++; return { success: true, channels: [{ id: 'channel', name: 'same channel' }] } },
    command() { writes++ }, abortAll() {}, cancelPlatformQr() {} }
  await page.onShow()
  assert.equal(page.data.botId, 'bot-b')
  assert.equal(page.context(), null)
  assert.equal(page.data.currentSong, '未播放')
  assert.equal(page.data.songs.length, 0)
  assert.equal(channelReads, 0)
  assert.equal(writes, 0)
  page.onUnload()
})

test('a stale Web write refreshes Bot context without replaying the write', async () => {
  const fixture = await browser('https://cloud.test/dashboard?bot=bot-a')
  fixture.server.rows = BOT_ROWS.map(row => row.bot_id === 'bot-a'
    ? { ...row, service_generation: 'generation-new', connection_epoch: 'epoch-new' } : row)
  let writes = 0
  fixture.server.respond = target => {
    if (target.pathname !== '/api/bots/bot-a/pause') return null
    writes++
    return writes === 1 ? new Response(JSON.stringify({ success: false, code: 'BOT_CONTEXT_CHANGED', error: 'Refresh' }), {
      status: 409, headers: { 'Content-Type': 'application/json' },
    }) : null
  }
  const options = { method: 'POST', body: JSON.stringify({ guild_id: 'guild', channel_id: 'channel' }) }
  const response = await fixture.context.fetch('/api/pause', options)
  assert.equal(response.status, 409)
  assert.equal(writes, 1)
  assert.equal(fixture.context.KookBotContext.bots.find(row => row.bot_id === 'bot-a').connection_epoch, 'epoch-new')
  await fixture.context.fetch('/api/pause', options)
  assert.equal(writes, 2)
  assert.equal(fixture.calls.at(-1).headers.get('X-Kook-Service-Generation'), 'generation-new')
  assert.equal(fixture.calls.at(-1).headers.get('X-Kook-Connection-Epoch'), 'epoch-new')
})

test('a stale native write refreshes Bot context but leaves the original operation unconfirmed', async () => {
  const { fixture, client } = await nativeClient()
  client.selectBot('bot-a')
  const ctx = { bot_id: 'bot-a', guild_id: 'guild', channel_id: 'channel' }
  const operation = client.command('pause', ctx)
  const outcome = assert.rejects(operation, { code: 'BOT_CONTEXT_CHANGED' })
  fixture.complete(fixture.pending.at(-1), { success: false, code: 'BOT_CONTEXT_CHANGED', error: 'Refresh' }, 409)
  for (let n = 0; n < 20; n++) await Promise.resolve()
  const refresh = fixture.pending.at(-1)
  assert.equal(new URL(refresh.options.url).pathname, '/api/bots')
  fixture.complete(refresh, { success: true, bots: BOT_ROWS.map(row => row.bot_id === 'bot-a'
    ? { ...row, service_generation: 'generation-new', connection_epoch: 'epoch-new' } : row) })
  await outcome
  assert.equal(fixture.pending.filter(entry => new URL(entry.options.url).pathname.endsWith('/pause')).length, 1)
  const next = client.command('pause', ctx)
  const entry = fixture.pending.at(-1)
  assert.equal(entry.options.header['X-Kook-Service-Generation'], 'generation-new')
  assert.equal(entry.options.header['X-Kook-Connection-Epoch'], 'epoch-new')
  fixture.complete(entry, { success: true }); await next
})
