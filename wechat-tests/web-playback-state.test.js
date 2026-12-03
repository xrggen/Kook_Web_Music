'use strict'
const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const vm = require('node:vm')
const path = require('node:path')

function dashboard() {
  const elements = new Map(), calls = [], errors = [], server = {respond: null}
  class Element {
    constructor() { this.children = []; this.dataset = {}; this.style = {}; this._text = ''; this.textWrites = 0; this.classList = {toggle() {}} }
    get textContent() { return this._text }
    set textContent(value) { this._text = value; this.textWrites++ }
    get options() { return this.children }
    append(...children) { this.children.push(...children) }
    appendChild(child) { this.append(child) }
    replaceChildren(...children) { this.children = children }
    addEventListener() {}
    setAttribute(name, value) { this[name] = value }
  }
  const element = id => { if (!elements.has(id)) elements.set(id, new Element()); return elements.get(id) }
  const option = new Element(); option.value = 'channel-a'; element('voice-channel-select').append(option)
  const context = {URL, URLSearchParams, Response, console,
    document: {addEventListener() {}, getElementById: element, createElement: () => new Element(), createTextNode: text => text},
    async fetch(url) {
      const target = new URL(url, 'https://cloud.test'); calls.push(target)
      const override = server.respond?.(target)
      if (override) return override
      if (!target.searchParams.get('guild_id')) return new Response(JSON.stringify({success: false, error: '必须指定服务器和频道'}), {status: 400})
      const body = target.pathname === '/api/playlist/current'
        ? {success: true, playlist: [{name: 'Actual song', artist: 'Artist', playing: true, position: 17, duration: 120}], playback_modes: {single_repeat: true}}
        : {success: true, active: {'channel-a': 'playing'}}
      return new Response(JSON.stringify(body))
    },
  }
  context.window = context
  vm.createContext(context)
  vm.runInContext(fs.readFileSync(path.join(__dirname, '../windows/static/js/dashboard.js'), 'utf8'), context)
  vm.runInContext("currentGuildId='guild-a';currentGuildName='Guild A';currentChannelId='channel-a';currentChannels=[{id:'channel-a',name:'Voice',active:false,playing:false}];", context)
  context.showError = message => errors.push(message)
  return {context, element, calls, errors, server}
}

test('selected guild/channel are sent together and the UI reflects actual playback after queue refresh', async () => {
  const page = dashboard()
  await page.context.loadPlaylist('channel-a')
  assert.deepEqual(page.errors, [])
  const read = page.calls.find(call => call.pathname === '/api/playlist/current')
  assert.equal(read.searchParams.get('guild_id'), 'guild-a')
  assert.equal(read.searchParams.get('channel_id'), 'channel-a')
  assert.equal(page.element('current-song').textContent, 'Actual song')
  assert.equal(page.element('current-time').textContent, '00:17')
  assert.equal(page.element('join-btn').disabled, true)
  assert.equal(page.element('leave-btn').disabled, false)
  assert.equal(page.element('voice-channel-select').options[0].dataset.playing, 'true')
})

test('late responses and errors from the previous guild cannot replace the current view', async () => {
  for (const fail of [false, true]) {
    const page = dashboard(); let finish
    page.server.respond = target => target.pathname === '/api/playlist/current' ? new Promise(resolve => {finish = resolve}) : null
    const pending = page.context.loadPlaylist('channel-a')
    vm.runInContext("currentGuildId='guild-b'", page.context)
    finish(new Response(JSON.stringify(fail ? {success: false, error: 'old failure'} : {success: true, playlist: []}), {status: fail ? 400 : 200}))
    await pending
    assert.deepEqual(page.errors, [])
    assert.equal(page.element('current-song').textContent, '')
  }
})

test('an incomplete target clears the player without issuing an invalid request', async () => {
  const page = dashboard()
  vm.runInContext('currentGuildId=null', page.context)
  await page.context.loadPlaylist('channel-a')
  assert.deepEqual(page.calls, [])
  assert.equal(page.element('current-song').textContent, '未播放')
})

test('unchanged playback polls do not rewrite channel option labels, while changed activity remains visible',async()=>{
  const page=dashboard(), option=page.element('voice-channel-select').options[0]
  await page.context.loadPlaylist('channel-a')
  const writes=option.textWrites
  await page.context.loadPlaylist('channel-a'); await page.context.loadPlaylist('channel-a')
  assert.equal(option.textWrites,writes)
  page.server.respond=target=>target.pathname==='/api/channels/active'
    ? new Response(JSON.stringify({success:true,active:{'channel-a':'paused'}})) : null
  await page.context.loadPlaylist('channel-a')
  assert.equal(option.textContent,'已连接 · Voice');assert.equal(option.textWrites,writes+1)
})
