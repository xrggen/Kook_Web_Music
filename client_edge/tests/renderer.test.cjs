const {test}=require('node:test');
const assert=require('node:assert/strict');
const vm=require('node:vm');
const fs=require('node:fs');
const PlaybackClock=require('../../desktop/ui/playback-clock.js');
const model=require('../../wechat-miniapp/utils/mobile-model.js');

async function renderer({viewer=false,noBots=false,mustChange=false}={}){
  const elements=new Map(),events={},intervals=[],calls=[],frames=new Map(),pickers=[];let time=0,sequence=0,delay=null,statusGeneration='s1',authResult=null;
  class Element{
    constructor(){this.children=[];this.events={};this.attrs={};this.dataset={};this.classList={toggle(){},add(){}};this.style={setProperty:(k,v)=>this.style[k]=v};this.value='';this.hidden=false;this.disabled=false;this.textContent='';}
    set id(v){this.name=v;elements.set(v,this);}get id(){return this.name;}
    append(...v){this.children.push(...v);}replaceChildren(...v){this.children=v;}add(v){this.append(v);}
    setAttribute(k,v){this.attrs[k]=v;}getAttribute(k){return this.attrs[k]||null;}
    addEventListener(n,fn){(this.events[n]||=[]).push(fn);}async fire(n){for(const fn of this.events[n]||[])await fn({target:this,preventDefault(){}});await flush();}
    showModal(){this.open=true;}close(){this.open=false;}remove(){elements.delete(this.id);}
  }
  const el=id=>{if(!elements.has(id)){const node=new Element();node.id=id;}return elements.get(id);};
  const nav=['play','library','accounts','settings','diagnostics'].map(page=>{const e=new Element();e.dataset.page=page;return e;});
  const user={id:1,username:'Synthetic user',role:'user',must_change_password:mustChange};
  class Picker{constructor(select,options){this.select=select;this.options=options;this.closes=0;pickers.push(this);}close(){this.closes++;}sync(){}destroy(){}}
  class Favorites{constructor(options){Object.assign(this,options);}button(song){const e=new Element();e.song=song;return e;}async refresh(){}view(root){root.append(new Element());}}
  const bridge={preferences:async()=>({theme:'light'}),updates:async()=>({ok:true,data:{current_version:'0.1.0-alpha.1'}}),
    auth:async(action,payload)=>{calls.push({action:'auth.'+action,payload});if(action==='restore')return {ok:true,data:{user,origin:'https://cloud.test'}};if(action==='login')return authResult||{ok:true,data:{user,origin:'https://cloud.test'}};return {ok:true,data:{}};},
    favorites:async(action,payload)=>{calls.push({action:'favorites.'+action,payload});return {ok:true,data:{items:[],keys:{},total:0}};},
    request:async(action,payload)=>{
      calls.push({action,payload});if(delay&&action===delay.action)await delay.promise;
      let data={};
      if(action==='bots.list')data={bots:noBots?[]:[{bot_id:'bot1',name:'Bot One',role:viewer?'viewer':'operator',connected:true},{bot_id:'bot2',name:'Bot Two',role:'operator',connected:true}]};
      if(action==='bot.status')data={connected:true,service_ready:true,bot_gateway_ready:true,service_generation:statusGeneration,connection_epoch:'e1'};
      if(action==='guild.list')data={guilds:[{id:'111',name:'Server'}]};
      if(action==='channel.list')data={channels:[{id:'222',name:'Channel'}]};
      if(action==='channel.active')data={active:{'222':'playing'}};
      if(action==='playlist.current')data={playlist:[{name:payload.bot_id+' song',artist:'QA',platform:'bili',song_id:'BV1ob411377C',page:2,playing:true,duration:180,position:12}]};
      if(action==='music.search')data={songs:[{id:'BV1ob411377C',name:'QA Bili',artist:'QA'}]};
      return {ok:true,data};
    },members_watch:async()=>({ok:true}),members_unwatch:async()=>{},
  };
  const window={KookModel:model,KookPlaybackClock:class extends PlaybackClock{constructor(){super(()=>time);}},KookChannelPicker:Picker,KookFavorites:Favorites,pywebview:{api:bridge},addEventListener:(n,fn)=>events[n]=fn};
  const sandbox={window,document:{hidden:false,documentElement:new Element(),body:new Element(),getElementById:id=>id==='password-change'?elements.get(id):el(id),createElement:()=>new Element(),createTextNode:t=>t,querySelectorAll:q=>q.includes('data-page')?nav:[],querySelector:()=>new Element(),addEventListener(){}},
    performance:{now:()=>time},requestAnimationFrame:fn=>{frames.set(++sequence,fn);return sequence;},cancelAnimationFrame:id=>frames.delete(id),
    setInterval:fn=>intervals.push(fn),setTimeout:()=>1,clearTimeout(){},matchMedia:()=>({matches:false,addEventListener(){}}),
    Option:function(text,value){this.text=text;this.value=value;}};
  vm.runInNewContext(fs.readFileSync(require.resolve('../ui/icons.js'),'utf8'),sandbox);
  vm.runInNewContext(fs.readFileSync(require.resolve('../ui/app.js'),'utf8'),sandbox);
  await events.pywebviewready();await flush();
  async function selectBot(bot='bot1'){el('bot').value=bot;await el('bot').fire('change');}
  async function selectChannel(){el('channel').value='222';await el('channel').fire('change');}
  const descendants=root=>[root,...(root.children||[]).filter(r=>typeof r==='object').flatMap(descendants)];
  return {el,calls,bridge,nav,pickers,intervals,selectBot,selectChannel,descendants,
    advance(ms){time+=ms;for(const [id,fn]of [...frames]){frames.delete(id);fn();}},
    delay(action){let done;const promise=new Promise(resolve=>done=resolve);delay={action,promise};return ()=>{delay=null;done();};},
    generation(v){statusGeneration=v;}};
}
async function flush(){for(let i=0;i<25;i++)await Promise.resolve();}

test('separate login product has no hosted/local actions and supports no authorized Bot',async()=>{
  const p=await renderer({noBots:true});assert.equal(p.el('bot-name').textContent,'暂无授权机器人');
  assert.equal(p.calls.filter(r=>r.action.startsWith('local.')||r.action.startsWith('runtime.')||r.action==='cloud.pair').length,0);
  assert.equal(p.el('main-view').hidden,false);
});
test('content view identity does not become a clickable navigation target',async()=>{
  const p=await renderer();const root=p.el('page-content');
  assert.equal(root.dataset.view,'play');assert.equal(root.dataset.page,undefined);
  await p.nav.find(e=>e.dataset.page==='settings').fire('click');
  assert.equal(root.dataset.view,'settings');assert.equal(root.dataset.page,undefined);
  await p.nav.find(e=>e.dataset.page==='play').fire('click');
  assert.equal(root.dataset.view,'play');assert.equal(root.dataset.page,undefined);
});
test('write captures explicit Bot/guild/channel and server generation',async()=>{
  const p=await renderer();await p.selectBot();await p.selectChannel();await p.el('play-pause').fire('click');
  const call=p.calls.find(r=>r.action==='playback.pause');assert.equal(call.payload.bot_id,'bot1');
  assert.deepEqual({...call.payload.json},{guild_id:'111',channel_id:'222'});assert.equal(call.payload.context.service_generation,'s1');
});
test('viewer can browse but cannot send playback mutations',async()=>{
  const p=await renderer({viewer:true});await p.selectBot();await p.selectChannel();assert.equal(p.el('play-pause').disabled,true);await p.el('play-pause').fire('click');
  assert.ok(!p.calls.some(r=>r.action==='playback.pause'));
});
test('normal status polling leaves channel menu open and never polls member lists',async()=>{
  const p=await renderer();await p.selectBot();await p.selectChannel();const picker=p.pickers.find(r=>r.select.id==='channel'),before=picker.closes;
  for(let i=0;i<3;i++)await p.intervals[0]();assert.equal(picker.closes,before);assert.ok(!p.calls.some(r=>r.action==='channel.members'));
  p.generation('s2');await p.intervals[0]();assert.ok(picker.closes>before);
});
test('late old-Bot playlist response cannot overwrite the new Bot view',async()=>{
  const p=await renderer();await p.selectBot();await p.selectChannel();const release=p.delay('playlist.current');
  const pending=p.intervals[0]();await flush();await p.selectBot('bot2');release();await pending;await p.selectChannel();
  assert.equal(p.el('track-name').textContent,'bot2 song');
});
test('BV search uses one form submit path and preserves source platform on add',async()=>{
  const p=await renderer();await p.selectBot();await p.selectChannel();
  const tabs=p.descendants(p.el('page-content')).filter(e=>e.textContent==='Bilibili');await tabs[0].fire('click');
  const form=p.descendants(p.el('page-content')).find(e=>e.events.submit);form.children[0].value='BV1ob411377C';await form.fire('submit');
  assert.equal(p.calls.filter(r=>r.action==='music.search').length,1);assert.equal(p.calls.find(r=>r.action==='music.search').payload.query.platform,'bili');
  const add=p.descendants(p.el('search-results')).find(e=>e.textContent==='＋ 添加');await add.fire('click');
  const call=p.calls.find(r=>r.action==='playlist.add');assert.equal(call.payload.json.platform,'bili');assert.equal(call.payload.json.song_id,'BV1ob411377C');
});
test('progress interpolates locally between Cloud snapshots',async()=>{
  const p=await renderer();await p.selectBot();await p.selectChannel();const start=Number(p.el('seek').value);p.advance(450);assert.ok(Number(p.el('seek').value)>start+0.4);
});
test('status polling before channel selection cannot discard a pending search',async()=>{
  const p=await renderer();await p.selectBot();const release=p.delay('music.search');
  const form=p.descendants(p.el('page-content')).find(e=>e.events.submit);form.children[0].value='a song';await form.fire('submit');
  await p.intervals[0]();release();await flush();
  assert.ok(p.descendants(p.el('search-results')).some(e=>e.textContent==='QA Bili'));
});
test('logout only revokes account and does not stop or clear remote playback',async()=>{
  const p=await renderer();await p.selectBot();await p.selectChannel();const before=p.calls.length;await p.el('logout').fire('click');
  assert.ok(p.calls.slice(before).some(r=>r.action==='auth.logout'));assert.ok(!p.calls.slice(before).some(r=>r.action==='playback.stop'||r.action==='playlist.clear'));
  assert.equal(p.el('main-view').hidden,true);assert.equal(p.el('track-name').textContent,'还没有正在播放的音乐');
});
test('forced password change blocks Bot API loading until complete',async()=>{
  const p=await renderer({mustChange:true});assert.equal(p.el('password-change').open,true);assert.ok(!p.calls.some(r=>r.action==='bots.list'));
});
test('login sends only account credentials and cannot choose a Cloud target',async()=>{
  const p=await renderer();p.el('username').value='Synthetic user';p.el('password').value='synthetic-password';
  await p.el('login-form').fire('submit');
  const call=p.calls.find(r=>r.action==='auth.login');
  assert.deepEqual(Object.keys(call.payload).sort(),['password','remember','username']);
  assert.equal(call.payload.username,'Synthetic user');assert.equal(p.el('password').value,'');
});
