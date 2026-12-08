const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const PlaybackClock = require('../ui/playback-clock.js');
const model = require('../../wechat-miniapp/utils/mobile-model.js');

async function renderer({serviceOffline = false, updateFailure = false, noBot = false} = {}) {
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
  const settingsNav = new Element(); settingsNav.dataset.page = 'settings';
  const updateCalls = [], calls = []; let betaOptIn = false, localRunning = true, volume = 50, muted = false, delayRemote = null;
  const bridge = {
    preferences: async () => ({theme: 'light'}),
    updates: async (action, payload) => {
      updateCalls.push(action);
      if (updateFailure) throw new Error('synthetic internal transport details');
      if (action === 'subscription') betaOptIn = payload.opt_in;
      return {ok: action === 'status', code: 'OTA_NOT_CONFIGURED', data: {
        state: 'unconfigured', current_version: '9.8.7-beta.1',
        can_check: false, can_download: false, can_install: false,
        prerelease_opt_in: betaOptIn,
      }};
    },
    request: async (action, payload) => {
      calls.push({action,payload});
      if (serviceOffline) return {ok: false, code: 'SERVICE_UNAVAILABLE', error: 'QA service offline'};
      let data = {};
      if (action === 'runtime.identity') data = {verified: !noBot, bot_id: noBot?'':'qa-bot'};
      if (action === 'guild.list') data = {guilds: noBot?[]:[{id: 'qa-guild', name: 'QA'}]};
      if (action === 'channel.list') data = {channels: [{id: 'qa-channel', name: 'Audio'}]};
      if (action === 'channel.active') data = {active: {'qa-channel': running ? 'playing' : 'paused'}};
      if (action === 'cloud.status') data = {edge: {state: 'disabled'}};
      if (action === 'playlist.current') { if(delayRemote)await delayRemote;data = {playlist: [{name: 'Song A', artist: 'QA', playing: true, duration: 180, position: Math.floor(position())}]}; }
      if (action === 'local.audio.devices') data = {devices:[{id:-1,name:'Default audio'}]};
      if (action === 'local.playlist.current') data = {playlist:[{id:'local-song',name:'Local song',artist:'Local artist',playing:true,duration:180,position:20}],status:localRunning?'playing':'paused',volume,muted,device:-1};
      if (action === 'local.playback.pause') localRunning=false;
      if (action === 'local.playback.resume') localRunning=true;
      if (action === 'local.audio.volume') volume=payload.json.volume;
      if (action === 'local.audio.mute') muted=payload.json.muted;
      if (action === 'music.search') data={songs:[{id:'123',name:'Search song'}]};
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
    getElementById: element,
    querySelectorAll: query => ['[data-page]', 'nav [data-page]'].includes(query) ? [settingsNav] : [],
    querySelector: () => new Element(),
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
  function descendants(node) { return typeof node === 'string' ? [] : [node, ...(node.children || []).flatMap(descendants)]; }
  return {element, frames, updateCalls, calls,
    deferRemote(){let release;delayRemote=new Promise(resolve=>{release=resolve;});return ()=>{delayRemote=null;release();};},
    async settings() { await settingsNav.fire('click'); await new Promise(setImmediate); },
    text: () => descendants(element('page-content')).map(node => node.textContent).join(' '),
    findButton: text => descendants(element('page-content')).find(node => node.textContent === text),
    sectionTitles: () => element('page-content').children.map(section => section.children[0]?.children[0]?.textContent),
    findAttribute: (name, value) => descendants(element('page-content')).find(node => node.attrs?.[name] === value),
    advance(ms) { time += ms; const pending = [...frames.values()]; frames.clear(); pending.forEach(fn => fn(time)); },
    poll: () => intervals[0](), seeks: () => seeks,
    progress: () => Number(element('seek-control').style['--progress']) * 180};
}

test('local playback works without a Bot or channel and transport never writes to KOOK', async () => {
  const ui=await renderer({noBot:true});
  ui.element('playback-output').value='local';await ui.element('playback-output').fire('change');
  assert.equal(ui.element('track-name').textContent,'Local song');
  assert.equal(ui.element('kook-context').hidden,true);
  const before=ui.calls.length;await ui.element('play-pause').fire('click');
  assert.equal(ui.calls[before].action,'local.playback.pause');
  assert.equal(Object.keys(ui.calls[before].payload.json).length,0);
  await ui.element('single-repeat').fire('click');
  assert.ok(ui.calls.some(call=>call.action==='local.playlist.single_repeat'));
  assert.ok(!ui.calls.slice(before).some(call=>call.action==='playback.pause'||call.payload.json.guild_id||call.payload.json.channel_id));
});

test('a late channel playback response cannot replace the local queue after changing output', async () => {
  const ui=await renderer(),release=ui.deferRemote();
  const old=ui.element('channel').fire('change');
  await Promise.resolve();
  ui.element('playback-output').value='local';await ui.element('playback-output').fire('change');
  release();await old;
  assert.equal(ui.element('track-name').textContent,'Local song');
  assert.equal(ui.element('output-label').textContent,'本机音频输出');
});

test('local volume and mute use independent actions and switching back restores channel state', async () => {
  const ui=await renderer();ui.element('playback-output').value='local';await ui.element('playback-output').fire('change');
  ui.element('local-volume').value='23';await ui.element('local-volume').fire('change');
  assert.equal(ui.element('volume-value').textContent,'23%');
  await ui.element('local-mute').fire('click');
  assert.equal(ui.element('local-mute').getAttribute('aria-pressed'),'true');
  ui.element('playback-output').value='kook';await ui.element('playback-output').fire('change');
  assert.equal(ui.element('track-name').textContent,'Song A');
  assert.ok(!ui.calls.some(call=>call.action==='local.playback.stop'||call.action==='playback.stop'));
});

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

test('updates remain truthful and usable when the playback service is offline', async () => {
  const ui = await renderer({serviceOffline: true});
  await ui.settings();
  assert.match(ui.text(), /应用更新/);
  assert.match(ui.text(), /v9\.8\.7-beta\.1/);
  assert.match(ui.text(), /更新服务尚未接入/);
  await ui.findButton('检查更新').fire('click');
  assert.deepEqual(ui.updateCalls, ['status', 'check']);
  assert.match(ui.text(), /更新服务尚未接入/);
  assert.doesNotMatch(ui.text(), /已是最新版|更新成功|立即安装/);
});

test('updater failure never advertises latest or leaks raw exception details', async () => {
  const ui = await renderer({updateFailure: true});
  await ui.settings();
  assert.match(ui.text(), /更新功能暂不可用/);
  assert.equal(ui.findButton('检查更新').disabled, true);
  assert.doesNotMatch(ui.text(), /已是最新版|synthetic internal/);
});

test('OTA is the last settings section even when Service is offline', async () => {
  const ui = await renderer({serviceOffline: true});
  await ui.settings();
  assert.deepEqual(ui.sectionTitles(), ['外观', '机器人与播放', '云端连接', '登录信息导入 / 导出', '应用更新']);
});

test('login transfer defaults to no selected credentials and validates before native calls',async()=>{
  const ui=await renderer({serviceOffline:true});await ui.settings();
  for(const label of ['Bot Token','网易云登录信息','QQ 音乐登录信息','Bilibili 登录信息','Cloud 连接信息'])assert.notEqual(ui.findAttribute('aria-label',label).checked,true);
  await ui.findButton('导出登录信息').fire('click');
  assert.match(ui.element('toast').textContent,/至少选择/);
});

test('beta preference uses the restricted intent and survives another check', async () => {
  const ui = await renderer();
  await ui.settings();
  const beta = ui.findAttribute('aria-label', '接收测试版更新');
  beta.checked = true; await beta.fire('change');
  await ui.findButton('检查更新').fire('click');
  assert.equal(beta.checked, true);
  assert.deepEqual(ui.updateCalls, ['status', 'subscription', 'check']);
  assert.equal(ui.findButton('下载更新').hidden, true);
  assert.equal(ui.findButton('安装并重启').hidden, true);
});
