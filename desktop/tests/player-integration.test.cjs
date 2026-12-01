const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const PlaybackClock = require('../ui/playback-clock.js');
const model = require('../../wechat-miniapp/utils/mobile-model.js');

async function renderer() {
  let time = 0, sequence = 0, anchor = 10, anchorTime = 0, running = true, seeks = 0;
  const elements = new Map(), frames = new Map(), intervals = [], windowEvents = {};
  const position = () => anchor + (running ? (time - anchorTime) / 1000 : 0);
  class Element {
    constructor() {
      this.children = []; this.events = {}; this.attrs = {}; this.dataset = {};
      this.style = {setProperty: (key, value) => { this.style[key] = value; }};
      this.classList = {toggle() {}, add() {}};
      this.disabled = false; this.value = ''; this.textContent = '';
    }
    set id(value) { elements.set(value, this); }
    append(...children) { this.children.push(...children); }
    replaceChildren(...children) { this.children = children; }
    add(child) { this.append(child); }
    setAttribute(key, value) { this.attrs[key] = value; }
    getAttribute(key) { return this.attrs[key] ?? null; }
    addEventListener(name, callback) { (this.events[name] ||= []).push(callback); }
    async fire(name) { await Promise.all((this.events[name] || []).map(fn => fn({target: this, preventDefault() {}}))); }
  }
  const element = id => { if (!elements.has(id)) elements.set(id, new Element()); return elements.get(id); };
  const bridge = {
    preferences: async () => ({theme: 'light'}),
    request: async (action, payload) => {
      let data = {};
      if (action === 'runtime.identity') data = {verified: true, bot_id: 'qa-bot'};
      if (action === 'guild.list') data = {guilds: [{id: 'qa-guild', name: 'QA'}]};
      if (action === 'channel.list') data = {channels: [{id: 'qa-channel', name: 'Audio'}]};
      if (action === 'channel.active') data = {active: {'qa-channel': running ? 'playing' : 'paused'}};
      if (action === 'cloud.status') data = {edge: {state: 'disabled'}};
      if (action === 'playlist.current') data = {playlist: [{name: 'Song A', artist: 'QA', playing: true, duration: 180, position: Math.floor(position())}]};
      if (action === 'playback.pause') { anchor = position(); anchorTime = time; running = false; }
      if (action === 'playback.resume') { anchorTime = time; running = true; }
      if (action === 'playback.seek') { anchor = payload.json.position; anchorTime = time; seeks++; }
      return {ok: true, data};
    },
  };
  const window = {
    KookModel: model,
    KookPlaybackClock: class extends PlaybackClock { constructor() { super(() => time); } },
    pywebview: {api: bridge}, addEventListener: (name, callback) => { windowEvents[name] = callback; },
  };
  const sandbox = {window, document: {
    hidden: false, documentElement: new Element(), body: new Element(),
    getElementById: element, querySelectorAll: () => [], querySelector: () => new Element(),
    createElement: () => new Element(), createTextNode: text => text, addEventListener() {},
  }, performance: {now: () => time},
  requestAnimationFrame: callback => { frames.set(++sequence, callback); return sequence; },
  cancelAnimationFrame: id => frames.delete(id),
  setInterval: callback => intervals.push(callback), setTimeout: () => 1, clearTimeout() {},
  matchMedia: () => ({matches: false, addEventListener() {}}),
  Option: function(text, value) { this.text = text; this.value = value; }};
  vm.runInNewContext(fs.readFileSync(require.resolve('../ui/app.js'), 'utf8'), sandbox);
  await windowEvents.pywebviewready();
  element('channel').value = 'qa-channel';
  await element('channel').fire('change');
  return {element, frames,
    advance(ms) { time += ms; const pending = [...frames.values()]; frames.clear(); pending.forEach(fn => fn(time)); },
    poll: () => intervals[0](), seeks: () => seeks,
    progress: () => Number(element('seek-control').style['--progress']) * 180};
}

test('the actual renderer advances every frame and keeps rounded polls continuous', async () => {
  const ui = await renderer();
  assert.equal(ui.progress(), 10);
  ui.advance(16); assert.ok(ui.progress() > 10 && ui.progress() < 10.02);
  ui.advance(5317);
  const before = ui.progress();
  await ui.poll();
  assert.equal(ui.progress(), before);
});

test('polling cannot overwrite a drag preview and release sends exactly one seek', async () => {
  const ui = await renderer(), input = ui.element('seek');
  await input.fire('pointerdown');
  input.value = '80.25'; await input.fire('input');
  ui.advance(5000); await ui.poll();
  assert.equal(input.value, '80.25');
  assert.equal(ui.progress(), 80.25);
  assert.equal(ui.seeks(), 0);
  await input.fire('change');
  assert.equal(ui.seeks(), 1);
  assert.equal(ui.progress(), 80.25);
  ui.advance(16); assert.ok(ui.progress() > 80.25);
});

test('pause stops both playhead movement and frame scheduling; resume restarts', async () => {
  const ui = await renderer();
  ui.advance(3000);
  await ui.element('play-pause').fire('click');
  const paused = ui.progress();
  ui.advance(5000); assert.equal(ui.progress(), paused);
  assert.equal(ui.frames.size, 0);
  await ui.element('play-pause').fire('click');
  ui.advance(1000); assert.ok(ui.progress() > paused);
});
