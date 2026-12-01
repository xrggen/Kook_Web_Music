'use strict'
const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const vm = require('node:vm')
const path = require('node:path')
const BV = 'BV1ob411377C'
const SONGS = [{id: BV, name: 'Video', ar: [{name: 'Author'}]}]

function page(responses = [[], SONGS], platform = 'bili', keyword = BV) {
  const elements = new Map(), calls = [], errors = [], server = {respond: null}
  class Element {
    constructor() { this.children = []; this.dataset = {}; this.events = {}; this.style = {}; this.innerHTML = ''; this.value = ''; this.classList = {toggle() {}} }
    append(...children) { this.children.push(...children) }
    appendChild(child) { this.append(child) }
    replaceChildren(...children) { this.children = children }
    setAttribute(name, value) { this[name] = value }
    addEventListener(name, callback) { (this.events[name] ||= []).push(callback) }
    focus() {}
    async fire(name, values = {}) {
      const event = {target: this, currentTarget: this, defaultPrevented: false, preventDefault() { this.defaultPrevented = true }, ...values}
      await Promise.all((this.events[name] || []).map(callback => callback(event)))
      return event
    }
  }
  const element = id => { if (!elements.has(id)) elements.set(id, new Element()); return elements.get(id) }
  const context = {URL, URLSearchParams, Response, console,
    document: {addEventListener() {}, querySelectorAll: () => [], getElementById: element, createElement: () => new Element(), createTextNode: text => text},
    async fetch(url) {
      calls.push(new URL(url, 'https://cloud.test'))
      const override = server.respond?.(calls.at(-1))
      return override || new Response(JSON.stringify({success: true, songs: responses[Math.min(calls.length - 1, responses.length - 1)]}))
    },
  }
  context.window = context; vm.createContext(context)
  vm.runInContext(fs.readFileSync(path.join(__dirname, '../windows/static/js/dashboard.js'), 'utf8'), context)
  vm.runInContext(`currentGuildId='guild';currentChannelId='channel';currentChannels=[{id:'channel',name:'Voice'}];currentPlatform=${JSON.stringify(platform)};`, context)
  context.showError = message => errors.push(message)
  element('search-input').value = keyword
  context.bindEvents()
  const submit = () => element('music-search-form').fire('submit')
  return {element, calls, errors, server, submit,
    async enter(values = {}) {
      const event = await element('search-input').fire('keydown', {key: 'Enter', repeat: false, isComposing: false, ...values})
      if (!event.defaultPrevented) await submit()
    },
    async click() { if (!element('search-btn').disabled) await submit() },
  }
}

test('Enter and click share a BV submission and confirm an empty first read once', async () => {
  for (const method of ['enter', 'click']) {
    const ui = page(); await ui[method]()
    assert.deepEqual(ui.calls.map(url => [url.searchParams.get('keyword'), url.searchParams.get('platform')]), [[BV, 'bili'], [BV, 'bili']])
    assert.equal(ui.element('search-result-count').textContent, '1 首')
    assert.deepEqual(ui.errors, [])
  }
})

test('input method composition never submits a partially committed BV value', async () => {
  const ui = page(); ui.element('search-input').value = BV.slice(0, -1)
  await ui.element('search-input').fire('compositionstart')
  await ui.enter({isComposing: true}); assert.equal(ui.calls.length, 0)
  ui.element('search-input').value = BV
  await ui.element('search-input').fire('compositionend')
  await ui.enter(); assert.ok(ui.calls.every(url => url.searchParams.get('keyword') === BV))
})

test('busy submission and held Enter cannot issue overlapping or repeated searches', async () => {
  const ui = page([SONGS]); let finish
  ui.server.respond = () => new Promise(resolve => { finish = resolve })
  const pending = ui.enter()
  for (let i = 0; i < 20 && !finish; i++) await Promise.resolve()
  await ui.enter(); await ui.click(); await ui.submit()
  assert.equal(ui.calls.length, 1)
  finish(new Response(JSON.stringify({success: true, songs: SONGS}))); await pending
  await ui.enter({repeat: true}); assert.equal(ui.calls.length, 1)
})

test('BV confirmation is bounded and does not retry normal keywords or other platforms', async () => {
  const empty = page([[]]); await empty.enter(); assert.equal(empty.calls.length, 2)
  for (const [platform, keyword] of [['bili', 'music'], ['wy', BV], ['qq', BV]]) {
    const ui = page([[]], platform, keyword); await ui.enter(); assert.equal(ui.calls.length, 1)
  }
  const hit = page([SONGS]); await hit.click(); assert.equal(hit.calls.length, 1)
})

test('changing the keyword prevents a late empty response from triggering a BV retry', async () => {
  const ui = page(); let finish
  ui.server.respond = () => new Promise(resolve => {finish = resolve})
  const pending = ui.enter()
  for (let i = 0; i < 20 && !finish; i++) await Promise.resolve()
  ui.element('search-input').value = 'new query'; await ui.element('search-input').fire('input')
  finish(new Response(JSON.stringify({success: true, songs: []}))); await pending
  assert.equal(ui.calls.length, 1)
  assert.equal(ui.element('search-results').hidden, true)
})

test('HTTP failures do not trigger a confirmation retry', async () => {
  const ui = page(); ui.server.respond = () => new Response(JSON.stringify({success: false, error: 'Forbidden'}), {status: 403})
  await ui.enter(); assert.equal(ui.calls.length, 1); assert.deepEqual(ui.errors, ['Forbidden'])
})
