'use strict';
(() => {
  const $ = id => document.getElementById(id), M = window.KookModel;
  const icons = {music:'<path d="M9 18V5l12-2v13M9 8l12-2"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="16" r="3"/>',library:'<path d="M4 4v16M9 4v16M14 4l5 16M3 4h3M8 4h3"/>',account:'<circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0116 0"/>',settings:'<path d="M12 3l2 3 4-.2.2 4 3 2-3 2-.2 4-4-.2-2 3-2-3-4 .2-.2-4-3-2 3-2 .2-4 4 .2z"/><circle cx="12" cy="12" r="3"/>',activity:'<path d="M2 12h5l3-8 4 16 3-8h5"/>',refresh:'<path d="M20 8a8 8 0 10.5 7M20 3v5h-5"/>',bot:'<rect x="4" y="7" width="16" height="13" rx="4"/><path d="M12 3v4M8 12v2M16 12v2M9 17h6M1 11v5M23 11v5"/>',play:'<path d="M8 5l11 7-11 7z"/>',pause:'<path d="M8 5v14M16 5v14"/>',skip:'<path d="M5 5l11 7-11 7zM19 5v14"/>',stop:'<rect x="6" y="6" width="12" height="12" rx="2"/>',repeat:'<path d="M4 8h14l-3-3M20 16H6l3 3M20 8v3M4 16v-3"/>','repeat-one':'<path d="M4 8h14l-3-3M20 16H6l3 3M20 8v3M4 16v-3M11 10l2-1v6"/>',speaker:'<path d="M4 9h4l5-4v14l-5-4H4zM17 8a6 6 0 010 8M20 5a10 10 0 010 14"/>'};
  icons['speaker-muted']='<path d="M4 9h4l5-4v14l-5-4H4zM17 9l6 6m0-6-6 6"/>';
  function icon(node, name) { node.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true">'+(icons[name] || icons.music)+'</svg>'; }
  document.querySelectorAll('[data-icon]').forEach(node => icon(node,node.dataset.icon));
  const state = {page:'play',output:'kook',platform:'wy',libraryPlatform:'wy',guild:'',channel:'',guilds:[],channels:[],queue:[],modes:{},active:{},songs:[],searchDone:false,searchQuery:'',identity:null,online:false,refreshing:false,pageVersion:0,qrVersion:0,localVolume:50,localMuted:false,localDevice:-1};
  const titles = {play:['播放控制','让音乐连接每个频道'],library:['我的曲库','收藏的旋律，在这里相遇'],accounts:['平台账号','连接你的音乐世界'],settings:['应用设置','把工作台调整成你习惯的样子'],diagnostics:['运行状态','播放、连接与服务，一目了然']};
  let api, toastTimer, qrTimer;
  const playbackClock = new window.KookPlaybackClock();
  let playbackGeneration = 0, pendingTransport = 0, seekDragging = false, seekPreview = 0, seekContext = '', progressFrame = 0, lastInputUpdate = 0;
  function node(tag, cls, text) { const el=document.createElement(tag); if(cls)el.className=cls; if(text!==undefined)el.textContent=text; return el; }
  function button(text, fn, cls='') { const el=node('button',cls,text);el.type='button';el.addEventListener('click',()=>perform(el,fn));return el; }
  function panel(title) { const el=node('section','panel');if(title){const head=node('div','panel-heading');head.append(node('h2','',title));el.append(head);}return el; }
  function empty(root,text,symbol='♪') { const el=node('div','empty');el.append(node('span','empty-symbol',symbol),document.createTextNode(text));root.append(el); }
  function toast(text) { $('toast').textContent=text;$('toast').hidden=false;clearTimeout(toastTimer);toastTimer=setTimeout(()=>$('toast').hidden=true,4500); }
  const favorites=window.KookFavorites?new window.KookFavorites({
    call:(action,payload)=>api.favorites(action,payload),files:true,confirm:ask,notify:toast,
    play:async song=>{await command('playlist.add',{song_id:song.source_id,song_name:song.name,artist_name:song.artist,platform:song.platform,page:song.page});toast('已添加到播放队列');}
  }):null;
  let favoritesView=false,nowFavoriteKey='';
  async function perform(el,fn) { if(el.disabled)return;el.disabled=true;try{await fn();}catch(e){toast(e.message||'操作未完成，请重试');}finally{el.disabled=false;} }
  async function request(action,body={},query={}) { if(!api)throw new Error('客户端正在初始化');const result=await api.request(action,{json:body,query});if(!result?.ok){if(result?.code==='SERVICE_UNAVAILABLE')setOnline(false,result.error);throw new Error(result?.error||'操作未完成');}return result.data; }
  function setOnline(online,message='播放服务暂时不可用，你仍可切换功能和调整外观。') { state.online=online;if(!online)playbackClock.freeze();$('service-state').textContent=online?'播放服务已连接':'播放服务离线';$('service-dot').classList.toggle('online',online);$('service-banner').hidden=online;$('service-error').textContent=message; }
  function target() { if(!state.guild||!state.channel)throw new Error('请先在右侧选择服务器和语音频道');return {guild_id:state.guild,channel_id:state.channel}; }
  async function command(action,body={}) {
    const local=state.output==='local',selected=local?{}:target(), transport=['playback.seek','playback.pause','playback.resume','playback.stop','playback.skip','playback.join','playback.leave'].includes(action);
    if(transport){pendingTransport++;playbackGeneration++;if(action==='playback.seek')playbackClock.seek(body.position);else if(action!=='playback.resume'&&action!=='playback.join')playbackClock.freeze();paintProgress(true);startProgressFrames();}
    try { await request((local?'local.':'')+action,{...selected,...body}); }
    finally { if(transport)pendingTransport--; }
    await refreshPlayback();
  }
  let memberWatchSequence=0;
  function watchMembers(channel,context,notify){
    const id='members-'+(++memberWatchSequence);let stopped=false;
    const listener=event=>{if(!stopped&&event.detail?.watch_id===id)notify(event.detail);};
    window.addEventListener('kook-members-event',listener);
    api.members_watch(context.guild,channel,id).then(result=>{if(!stopped&&!result?.ok)notify({type:'error'});}).catch(()=>{if(!stopped)notify({type:'error'});});
    return ()=>{stopped=true;window.removeEventListener('kook-members-event',listener);api.members_unwatch(id);};
  }
  const channelPicker = window.KookChannelPicker ? new window.KookChannelPicker($('channel'), {getContext:()=>({guild:state.guild,bot:state.identity?.bot_id||'',generation:state.identity?.service_generation||''}),watchMembers,fetchMembers:(channel,context)=>request('channel.members',{}, {guild_id:context.guild,channel_id:channel})}) : null;
  const selectPickers = new Map(), pageSelects = new Set();
  function enhanceSelect(select,label,emptyText,pageScoped=false,getContext) {
    if(!window.KookChannelPicker)return null;
    const picker=new window.KookChannelPicker(select,{label,emptyText,getContext});
    selectPickers.set(select,picker);if(pageScoped)pageSelects.add(select);return picker;
  }
  function syncSelect(select) { selectPickers.get(select)?.sync(); }
  function closeSelects() {
    channelPicker?.close();selectPickers.forEach(picker=>picker.close());
    pageSelects.forEach(select=>{selectPickers.get(select)?.destroy();selectPickers.delete(select);});pageSelects.clear();
  }
  enhanceSelect($('playback-output'),'播放方式','没有可用的播放方式');
  enhanceSelect($('guild'),'服务器','没有可用的服务器',false,()=>({bot:state.identity?.bot_id||'',generation:state.identity?.service_generation||''}));
  enhanceSelect($('audio-device'),'本机音频输出设备','没有可用的音频设备');
  function options(select,rows,selected,placeholder) { select.replaceChildren(new Option(placeholder,''));for(const row of rows)select.add(new Option(M.text(row.name)||M.text(row.id),M.text(row.id)));select.value=selected;syncSelect(select); }
  async function loadGuilds() { const d=await request('guild.list');state.guilds=(d.guilds||[]).filter(r=>M.validId(r.id));if(!state.guilds.some(g=>String(g.id)===state.guild))state.guild=state.guilds.length===1?String(state.guilds[0].id):'';options($('guild'),state.guilds,state.guild,'请选择服务器');await loadChannels(); }
  async function loadChannels() { channelPicker?.close();const guild=state.guild;state.channels=[];if(guild){const d=await request('channel.list',{}, {guild_id:guild});if(guild!==state.guild)return;state.channels=(d.channels||[]).filter(r=>M.validId(r.id));}if(!state.channels.some(c=>String(c.id)===state.channel))state.channel='';options($('channel'),state.channels,state.channel,'请选择语音频道');await refreshPlayback(); }
  async function refreshIdentity() { const d=await request('runtime.identity');state.identity=d;$('bot-name').textContent=d.verified?(M.text(d.name)||'KOOK Bot'):'尚未配置机器人';$('bot-detail').textContent=d.verified?'ID · '+M.text(d.bot_id):'在应用设置中填写 Bot Token'; }
  async function refreshCloud() { try { const d=await request('cloud.status'),e=d.edge||{};const names={connected:'云端已连接',connecting:'正在连接',disabled:'尚未启用',disconnected:'连接已断开',configuration_error:'配置需要检查',local_runtime_unavailable:'等待本地服务',starting:'正在启动'};$('cloud-state').textContent=names[e.state]||'等待连接';$('cloud-dot').classList.toggle('online',e.state==='connected');$('cloud-detail').textContent=e.state==='connected'?'远程控制通道正常'+(e.latency_ms!=null?' · '+Number(e.latency_ms)+' ms':''):(e.last_error_code==='TLS_CERTIFICATE_ERROR'?'云端证书校验失败，请检查远端证书。':e.last_error_code==='PROTOCOL_MISMATCH'?'Cloud 协议版本不兼容，请升级云端。':'在应用设置中检查云端配对和连接配置。');}catch{$('cloud-state').textContent='暂时不可用';$('cloud-dot').classList.remove('online');} }
  async function refreshPlayback() {
    if(pendingTransport)return;
    const guild=state.guild,channel=state.channel,output=state.output,generation=++playbackGeneration;
    if(output==='local'){
      const d=await request('local.playlist.current'),sampledAt=performance.now();
      if(generation!==playbackGeneration||state.output!==output)return;
      state.queue=M.playlistRows(d.playlist);state.modes=d.playback_modes||{};state.active={local:d.status};
      const now=d.playlist?.find(row=>row.playing),key=now?'local:'+now.id:'';
      if(key!==playbackClock.key)seekDragging=false;
      playbackClock.sync({key,position:now?.position,duration:now?.duration,running:state.online&&d.status==='playing'},sampledAt);
      state.localVolume=d.volume;state.localMuted=d.muted;state.localDevice=d.device;
      if(document.activeElement!==$('local-volume'))$('local-volume').value=String(d.volume);
      $('volume-value').textContent=d.volume+'%';$('local-mute').classList.toggle('active',d.muted);$('local-mute').setAttribute('aria-pressed',String(d.muted));
      icon($('local-mute'),d.muted?'speaker-muted':'speaker');$('local-mute').setAttribute('aria-label',d.muted?'取消本机静音':'本机静音');$('audio-device').value=String(d.device);syncSelect($('audio-device'));
      $('local-playback-state').textContent=({loading:'正在准备音频…',playing:'正在本机播放',paused:'已暂停',stopped:'已停止，点击播放重新开始',idle:'等待添加歌曲',error:'本机播放未完成'})[d.status]||'等待播放';
      $('local-playback-error').hidden=!d.error;$('local-playback-error').textContent=d.error||'';
      renderPlayer();if(state.page==='play')renderQueue();return;
    }
    if(!guild||!channel){state.queue=[];state.modes={};state.active={};playbackClock.clear();seekDragging=false;renderPlayer();if(state.page==='play')renderQueue();return;}
    let sampledAt=performance.now();
    const [d,a]=await Promise.all([request('playlist.current',{}, {guild_id:guild,channel_id:channel}).then(data=>{sampledAt=performance.now();return data;}),request('channel.active',{}, {guild_id:guild})]);
    if(generation!==playbackGeneration||channel!==state.channel||guild!==state.guild||state.output!==output)return;
    state.queue=M.playlistRows(d.playlist);state.modes=d.playback_modes||{};state.active=a.active||{};
    const now=state.queue.find(row=>row.playing),key=now?JSON.stringify([guild,channel,now.name,now.artist,now.duration]):'';
    if(key!==playbackClock.key)seekDragging=false;
    playbackClock.sync({key,position:now?.position,duration:now?.duration,running:state.online&&state.active[channel]==='playing'},sampledAt);
    renderPlayer();if(state.page==='play')renderQueue();
  }
  function paintProgress(forceInput=false) {
    const input=$('seek'),duration=playbackClock.duration,value=seekDragging?Math.min(duration,Math.max(0,seekPreview)):playbackClock.value();
    const control=$('seek-control'),disabled=!duration||!state.online||pendingTransport>0;
    input.disabled=disabled;control.dataset.disabled=String(disabled);
    const max=String(duration||100);if(input.max!==max)input.max=max;
    control.style.setProperty('--progress',String(duration?value/duration:0));
    if(!seekDragging&&(forceInput||performance.now()-lastInputUpdate>=100)){input.value=String(value);lastInputUpdate=performance.now();}
    const elapsed=M.duration(value),total=M.duration(duration),description=elapsed+' / '+total;
    if($('elapsed').textContent!==elapsed)$('elapsed').textContent=elapsed;
    if($('duration').textContent!==total)$('duration').textContent=total;
    if(input.getAttribute('aria-valuetext')!==description)input.setAttribute('aria-valuetext',description);
  }
  function startProgressFrames() {
    if(progressFrame||document.hidden||!playbackClock.running)return;
    function frame(){progressFrame=0;if(document.hidden)return;paintProgress();if(playbackClock.running&&playbackClock.value()<playbackClock.duration)progressFrame=requestAnimationFrame(frame);}
    progressFrame=requestAnimationFrame(frame);
  }
  function playbackStatus(){return state.active[state.output==='local'?'local':state.channel];}
  function renderPlayer() {
    const local=state.output==='local',now=state.queue.find(r=>r.playing),status=playbackStatus();
    if(favorites){const signature=JSON.stringify(now?[now.platform,now.source_id,now.page,now.name,now.artist]:null);if(signature!==nowFavoriteKey){nowFavoriteKey=signature;$('track-favorite').replaceChildren(...(now?[favorites.button(now)]:[]));}}
    $('track-name').textContent=now?.name||'还没有正在播放的音乐';$('track-artist').textContent=now?.artist||(local?'搜索歌曲，添加到本机队列':'搜索歌曲，添加到频道队列');
    paintProgress(true);startProgressFrames();icon($('play-pause'),status==='playing'?'pause':'play');
    for(const [id,key] of [['single-repeat','single_repeat'],['list-repeat','playlist_repeat']]){$(id).classList.toggle('active',!!state.modes[key]);$(id).setAttribute('aria-pressed',String(!!state.modes[key]));}
    const names={playing:'正在播放',paused:'已暂停',connected:'已连接',idle:'空闲'};
    $('channel-state').textContent=state.channel?(names[state.active[state.channel]]||'尚未加入此频道'):'未选择频道';
    $('output-label').textContent=local?'本机音频输出':'KOOK 语音输出';
    $('output-channel').textContent=local?($('audio-device').selectedOptions?.[0]?.text||'Windows 音频设备'):(state.channels.find(c=>String(c.id)===state.channel)?.name||'未连接频道');
  }

  async function refreshDevices(){const d=await request('local.audio.devices');options($('audio-device'),d.devices.map(row=>({id:String(row.id),name:row.name})),String(state.localDevice),'请选择输出设备');}
  async function changeOutput(){
    const output=$('playback-output').value;if(!['local','kook'].includes(output)||output===state.output)return;
    channelPicker?.close();state.output=output;clearPlaybackTarget();
    $('kook-context').hidden=output==='local';$('local-context').hidden=output!=='local';$('cloud-context').hidden=output==='local';
    $('page-eyebrow').textContent=state.page==='play'&&output==='local'?'在这台电脑聆听你的音乐':titles[state.page][1];
    if(state.page==='library'||state.page==='play')renderPage();
    if(output==='local')await refreshDevices();await refreshPlayback();
  }
  function tabs(selected,fn) { const el=node('div','tabs');for(const p of M.PLATFORMS)el.append(button(p.name,()=>fn(p.id),p.id===selected?'active':''));return el; }
  function songRow(song,index,actions,playing=false) { const row=node('div','row'+(playing?' now':'')),copy=node('div','row-text');row.append(node('span','number',playing?'♫':String(index+1).padStart(2,'0')));copy.append(node('strong','',song.name),node('small','',song.artist||song.album||''));row.append(copy);if(song.platform)row.append(node('span','favorite-platform',M.PLATFORMS.find(p=>p.id===song.platform)?.name||song.platform));row.append(...actions);if(favorites)row.append(favorites.button(song));return row; }
  function renderQueue() { const root=$('queue-rows');if(!root)return;root.replaceChildren();$('queue-count').textContent=state.queue.length+' 首';if(!state.queue.length){empty(root,'队列还是空的，添加一首你喜欢的歌吧');return;}state.queue.forEach((song,i)=>{const actions=[];if(song.queueIndex!==null&&!song.playing){actions.push(button('下一首',()=>command('playlist.promote',{index:song.queueIndex}),'subtle'),button('移除',()=>command('playlist.remove',{index:song.queueIndex}),'subtle'));}root.append(songRow(song,i,actions,song.playing));}); }
  function renderSearchResults() { const root=$('search-results');if(!root)return;root.replaceChildren();if(state.searchDone&&!state.songs.length)empty(root,'没有找到匹配的歌曲，换个关键词试试','⌕');for(const [i,song] of state.songs.entries())root.append(songRow(song,i,[button('＋ 添加',async()=>{await command('playlist.add',{song_id:song.id,song_name:song.name,artist_name:song.artist,platform:song.platform,page:song.page||1});toast('已添加到播放队列');},'subtle')])); }
  function renderPlay(root) {
    const search=panel('发现音乐'),platformTabs=tabs(favoritesView?'favorites':state.platform,id=>{favoritesView=false;state.platform=id;state.songs=[];state.searchDone=false;renderPage();});
    if(favorites)platformTabs.append(button('收藏夹',()=>{favoritesView=true;renderPage();},favoritesView?'active':''));search.append(platformTabs);
    if(favoritesView&&favorites){const view=node('div');search.append(view);root.append(search);favorites.view(view);}
    else {const form=node('form','search-form'),input=node('input');input.placeholder='搜索歌曲、歌手或视频';input.value=state.searchQuery;input.maxLength=200;input.setAttribute('aria-label','搜索音乐');const submit=node('button','primary','搜索');submit.type='submit';form.append(input,submit);form.addEventListener('submit',e=>{e.preventDefault();perform(submit,async()=>{state.searchQuery=input.value.trim();if(!state.searchQuery)return;const platform=state.platform;const d=await request('music.search',{}, {keyword:state.searchQuery,platform});if(platform!==state.platform||favoritesView)return;state.songs=M.searchRows(d.songs,platform);state.searchDone=true;renderSearchResults();});});const results=node('div','search-results');results.id='search-results';search.append(form,results);root.append(search);}
    const queue=panel(),head=node('div','panel-heading'),title=node('h2','','播放队列'),count=node('span','count');count.id='queue-count';title.append(count);head.append(title,button('清空队列',async()=>{if(!state.queue.length)return;if(await ask('清空等待播放的歌曲？当前歌曲会继续播放。'))await command('playlist.clear');},'text-button'));const rows=node('div');rows.id='queue-rows';queue.append(head,rows);root.append(queue);renderSearchResults();renderQueue(); }
  async function ask(text) { return new Promise(resolve=>{const dialog=node('dialog');dialog.append(node('h2','','请确认'),node('p','form-note',text));const controls=node('div','form-actions');function finish(v){dialog.close();dialog.remove();resolve(v);}controls.append(button('确认',()=>finish(true),'primary'),button('取消',()=>finish(false)));dialog.append(controls);dialog.addEventListener('cancel',e=>{e.preventDefault();finish(false);});document.body.append(dialog);dialog.showModal();}); }
  function renderPage() { closeSelects();const root=$('page-content');root.dataset.view=state.page;state.pageVersion++;const version=state.pageVersion;root.replaceChildren();root.className='page-enter';$('page-title').textContent=titles[state.page][0];$('page-eyebrow').textContent=state.page==='play'&&state.output==='local'?'在这台电脑聆听你的音乐':titles[state.page][1];document.querySelectorAll('nav [data-page]').forEach(b=>b.classList.toggle('selected',b.dataset.page===state.page));const loader={play:renderPlay,library:renderLibrary,accounts:renderAccounts,settings:renderSettings,diagnostics:renderDiagnostics}[state.page];Promise.resolve(loader(root,version)).catch(e=>{if(version!==state.pageVersion)return;empty(root,e.message,'!');}); }
  function navigate(page) { if(!titles[page])return;state.page=page;renderPage(); }
  const prefix=id=>({wy:'netease',qq:'qq',bili:'bili'})[id]+'.account.';
  async function renderAccounts(root,version) { const list=node('div','account-grid');root.append(list);await Promise.all(M.PLATFORMS.map(async p=>{const card=panel(),info=node('div','account-info');card.classList.add('account-card');info.append(node('h3','',p.fullName),node('p','muted','正在读取账号状态…'));card.append(node('div','platform-icon',p.symbol),info);list.append(card);try{const data=await request(prefix(p.id)+'status');if(version!==state.pageVersion)return;const view=M.platformView(p.id,data);info.lastChild.textContent=view.connected?view.accountName+' · 已连接':'尚未连接';card.append(button(view.connected?'重新扫码':'扫码连接',()=>showQR(p.id),'primary'));if(view.connected)card.append(button('退出',async()=>{if(await ask('退出'+p.fullName+'账号？')){await request(prefix(p.id)+'logout');renderPage();}},'subtle'));}catch{info.lastChild.textContent='平台服务暂不可用';card.append(button('重试',()=>renderPage(),'subtle'));}})); }
  async function renderLibrary(root,version) { root.append(tabs(state.libraryPlatform,id=>{state.libraryPlatform=id;renderPage();}));const p=state.libraryPlatform,importer=panel('通过链接导入'),form=node('form','import-form'),input=node('input');input.placeholder='粘贴歌单／收藏夹链接或 ID';input.setAttribute('aria-label','歌单链接或 ID');const submit=node('button','primary',state.output==='local'?'导入到本机':'导入到频道');submit.type='submit';form.append(input,submit);form.addEventListener('submit',e=>{e.preventDefault();perform(submit,async()=>{const id=M.extractPlaylistId(input.value,p);if(!id)throw new Error('请填写有效的歌单链接或 ID');await command('playlist.import',{playlist_id:id,platform:p});toast('歌单已导入');});});importer.append(form);root.append(importer);const grid=node('div','library-grid');root.append(grid);const d=await request(prefix(p)+'status');if(version!==state.pageVersion)return;const account=M.platformView(p,d);if(!account.connected){empty(grid,'连接平台账号后，在这里查看你的歌单');grid.append(button('连接平台账号',()=>navigate('accounts'),'primary'));return;}const data=await request(prefix(p)+'playlists',{},p==='wy'?{uid:account.uid}:{});if(version!==state.pageVersion)return;const rows=M.libraryRows(p,data,account);if(!rows.length)empty(grid,'此账号还没有可显示的歌单');for(const row of rows){const card=node('section','panel library-card');if(row.cover){const img=node('img');img.src=row.cover;img.alt='';img.referrerPolicy='no-referrer';card.append(img);}card.append(node('h3','',row.name),node('p','',row.count+' '+row.unit+' · '+row.platformName),button(state.output==='local'?'＋ 导入到本机':'＋ 导入到频道',async()=>{await command('playlist.import',{playlist_id:row.id,platform:p});toast('歌单已导入');}));grid.append(card);} }
  function field(root,label,type='text',value='',full=false) { const wrap=node('div','field'+(full?' full':'')),caption=node('label','',label),input=node(type==='select'?'select':'input');input.id='field-'+Math.random().toString(36).slice(2);caption.htmlFor=input.id;if(type!=='select')input.type=type;input.value=value||'';wrap.append(caption,input);root.append(wrap);return input; }
  function renderLoginTransfer(root) {
    const section=panel('登录信息导入 / 导出'),choices=node('div','login-transfer-choices'),selected={};
    const labels={bot:'Bot Token',wy:'网易云登录信息',qq:'QQ 音乐登录信息',bili:'Bilibili 登录信息',cloud:'Cloud 连接信息'};
    for(const [key,label]of Object.entries(labels)){const wrap=node('label','checkbox'),input=node('input');input.type='checkbox';input.setAttribute('aria-label',label);wrap.append(input,document.createTextNode(label));choices.append(wrap);selected[key]=input;}
    const fields=node('div','form-grid'),password=field(fields,'备份密码（至少 12 个字符）','password'),repeat=field(fields,'重复密码（导出时填写）','password');password.autocomplete=repeat.autocomplete='new-password';password.maxLength=repeat.maxLength=256;
    const actions=node('div','form-actions'),note=node('p','form-note','按需勾选类别，默认不选择。登录备份使用密码加密，请妥善保管密码与文件。导入将覆盖所选登录信息、重启播放服务并清空内存队列。迁移 Cloud 连接前，请先关闭原客户端；云端可能需要重新批准绑定。');
    async function call(action,payload={}){const result=await api.login_transfer(action,payload);if(!result?.ok)throw new Error(result?.error||'登录信息操作未完成');return result.data;}
    function groups(){const result=Object.keys(selected).filter(key=>selected[key].checked);if(!result.length)throw new Error('请至少选择一种登录信息');return result;}
    const exportButton=button('导出登录信息',async()=>{const categories=groups();if(password.value!==repeat.value)throw new Error('两次输入的导出密码不一致');const secret=password.value;password.value=repeat.value='';importButton.disabled=true;try{const result=await call('export',{categories,password:secret});if(!result.cancelled)toast('已导出加密登录备份');}finally{importButton.disabled=false;}},'subtle');
    const importButton=button('导入登录信息',async()=>{const categories=groups(),secret=password.value,pageVersion=state.pageVersion;password.value=repeat.value='';exportButton.disabled=true;let prepared;try{prepared=await call('import.prepare',{password:secret});if(prepared.cancelled||pageVersion!==state.pageVersion)return;const missing=categories.filter(key=>!prepared.categories.includes(key));if(missing.length)throw new Error('备份中没有：'+missing.map(key=>labels[key]).join('、'));const target=prepared.source_bot_id?'来源机器人 ID：'+prepared.source_bot_id+'。\n':'';if(!await ask(target+'将覆盖：'+categories.map(key=>labels[key]).join('、')+'。\n这会重启播放服务并清空内存队列。导入 Cloud 连接前请停止原客户端。是否继续？')||pageVersion!==state.pageVersion)return;const result=await call('import.apply',{handle:prepared.handle,categories,confirmed:true});toast('登录信息已导入，播放服务已重新启动');await refreshAll();}finally{exportButton.disabled=false;if(prepared?.handle)await call('cancel').catch(()=>{});}},'primary');
    actions.append(exportButton,importButton);section.append(choices,fields,note,actions);root.append(section);
  }
  async function renderUpdates(root,version) {
    const section=panel('应用更新'),row=node('div','status-row'),current=node('strong','','正在读取…'),message=node('p','form-note','正在读取更新状态…'),notes=node('p','form-note'),actions=node('div','form-actions'),choice=node('label','checkbox'),beta=node('input'),progress=node('progress');
    beta.type='checkbox';beta.setAttribute('aria-label','接收测试版更新');choice.append(beta,document.createTextNode('接收测试版更新'));progress.max=1;progress.value=0;progress.hidden=true;progress.setAttribute('aria-label','更新包下载进度');
    row.append(node('span','','当前版本'),current);section.append(row,message,notes,progress,choice,actions);root.append(section);
    let last=null,pending=0,pollTimer=0;
    const labels={'unconfigured':'更新服务尚未接入，当前请使用绿色版手动升级。',idle:'可以检查应用更新。',checking:'正在检查更新…',available:'发现可用更新。',downloading:'正在下载更新包…',ready:'更新包已校验，安装前会再次检查并请求确认。',rechecking:'正在复核安装资格…',installing:'正在安装，请勿关闭程序。','awaiting-restart':'等待新版本启动并确认结果。',confirmed:'新版本已确认。','up-to-date':'当前已是符合更新策略的最新版本。','no-compatible-release':'暂无适合当前客户端的更新。','manual-upgrade-required':'当前版本需要手动升级。','recovery-required':'上次更新未确认，请检查恢复状态。',error:'更新未完成，请稍后重试。'};
    async function run(action,payload){if(pending&&action!=='cancel')return;pending++;if(last)show(last);try{const result=await api.updates(action,payload);if(version===state.pageVersion)show(result);}catch{if(version===state.pageVersion){message.textContent='更新功能暂不可用，请稍后重试。';}}finally{pending--;if(version===state.pageVersion&&last)controls(last.data);}}
    const check=button('检查更新',()=>run('check')),download=button('下载更新',()=>run('download',{handle:last?.data?.candidate_handle}),'primary'),install=button('安装并重启',async()=>{if(await ask('安装更新将关闭客户端并中断播放，是否继续？'))await run('install',{handle:last?.data?.candidate_handle,confirmed:true});},'primary'),cancel=button('取消下载',()=>run('cancel'));
    function controls(d){check.disabled=!!pending||!d||(!d.can_check&&d.state!=='unconfigured');download.hidden=!d?.can_download;install.hidden=!d?.can_install;cancel.hidden=!d?.can_cancel;download.disabled=install.disabled=!!pending;beta.disabled=!!pending||!d||['checking','downloading','rechecking','installing','awaiting-restart','recovery-required'].includes(d.state);}
    function show(result){last=result;const d=result?.data;current.textContent=d?.current_version?'v'+d.current_version:'暂不可用';message.textContent=labels[d?.state]||'更新功能暂不可用，请稍后重试。';notes.textContent=[d?.available_version?'新版本 · '+d.available_version:'',d?.notes||''].filter(Boolean).join(' · ');beta.checked=d?.prerelease_opt_in===true;progress.hidden=d?.state!=='downloading';progress.max=Math.max(1,Number(d?.total_bytes)||1);progress.value=Math.max(0,Math.min(progress.max,Number(d?.downloaded_bytes)||0));controls(d);if(['checking','downloading','rechecking','installing','awaiting-restart'].includes(d?.state)&&!pollTimer)pollTimer=setTimeout(async()=>{pollTimer=0;if(version!==state.pageVersion)return;try{const result=await api.updates('status');if(version===state.pageVersion)show(result);}catch{message.textContent='更新状态暂不可用，请稍后重试。';}},750);}
    actions.append(check,download,install,cancel);controls(null);beta.addEventListener('change',()=>run('subscription',{channel:beta.checked?'beta':'stable',opt_in:beta.checked}));
    try{const result=await api.updates('status');if(version===state.pageVersion)show(result);}catch{if(version!==state.pageVersion)return;current.textContent='暂不可用';message.textContent='更新功能暂不可用，请使用绿色版手动升级。';}
  }
  async function renderSettings(root,version) { const appearance=panel('外观'),grid=node('div','form-grid'),theme=field(grid,'主题','select');theme.add(new Option('浅色','light'));theme.add(new Option('深色','dark'));theme.add(new Option('跟随系统','system'));appearance.append(grid,node('p','form-note','外观设置立即生效。窗口支持拖动、边角缩放和最大化。'));root.append(appearance);enhanceSelect(theme,'主题','没有可用的主题',true);theme.value=(await api.preferences()).theme;if(version!==state.pageVersion)return;syncSelect(theme);theme.addEventListener('change',async()=>{applyTheme(theme.value);await api.preferences({theme:theme.value});});
    if(version!==state.pageVersion)return;
    const cfg=panel('机器人与播放'),fields=node('div','form-grid'),token=field(fields,'Bot Token','password','',true);token.autocomplete='off';token.placeholder='留空保留现有配置';const ids={};for(const [key,label] of [['ALLOWGROUP','允许的服务器 ID'],['ALLOWCHANNEL','允许的频道 ID'],['ALLOWUSER','允许的用户 ID']])ids[key]=field(fields,label);const check=node('label','checkbox'),unrestricted=node('input');unrestricted.type='checkbox';check.append(unrestricted,document.createTextNode('允许所有 KOOK 用户执行指令'));const note=node('p','form-note','正在读取配置…'),actions=node('div','form-actions');cfg.append(fields,check,node('p','form-note','FFmpeg / FFprobe 已内置，无需配置路径。'),note,actions);root.append(cfg);
    const cloud=panel('云端连接'),cg=node('div','form-grid'),url=field(cg,'Cloud HTTPS 地址','url','',true),code=field(cg,'一次性配对码','password','',true),ca=node('div','form-actions');code.autocomplete='off';cloud.append(cg,node('p','form-note','在 Cloud 创建配对码，将此客户端绑定到对应机器人。'),ca);root.append(cloud);ca.append(button('配对云端',async()=>{const result=await request('cloud.pair',{cloud_url:url.value.trim(),code:code.value.trim()});code.value='';toast(result.approved?'已配对，正在连接云端':'配对完成，等待云端批准');await refreshCloud();},'primary'),button('重新连接',async()=>{await request('cloud.reconnect');toast('正在重新连接');await refreshCloud();}));
    if(version!==state.pageVersion)return;renderLoginTransfer(root);await renderUpdates(root,version);if(version!==state.pageVersion)return;
    const [local,remote]=await Promise.allSettled([request('settings.get'),request('cloud.config')]);if(version!==state.pageVersion)return;if(remote.status==='fulfilled')url.value=remote.value.config?.cloud_origin||'';if(local.status!=='fulfilled'){note.textContent='无法读取机器人配置，播放服务恢复后可重试。';return;}const d=local.value;for(const key of Object.keys(ids))ids[key].value=d.settings?.[key]||'';unrestricted.checked=d.settings?.BOT_ALLOW_UNRESTRICTED===true;note.textContent=(d.bot_token_configured?'Bot Token 已配置，原值不会回显。':'尚未配置 Bot Token。')+' ID 使用逗号分隔。保存后重启服务生效，重启会清空内存队列。';
    actions.append(button('保存配置',async()=>{const payload={BOT_ALLOW_UNRESTRICTED:unrestricted.checked};for(const key of Object.keys(ids))payload[key]=ids[key].value.trim();if(token.value.trim())payload.bot_token=token.value.trim();await request('settings.save',payload);token.value='';toast('配置已保存，请重启服务后生效');},'primary'),button('重启播放服务',restartService)); }
  function applyTheme(theme) { document.documentElement.dataset.theme=theme==='system'?(matchMedia('(prefers-color-scheme: dark)').matches?'dark':'light'):theme;state.theme=theme; }
  async function renderDiagnostics(root,version) { const shell=panel('客户端'),status=node('div','status-row');status.append(node('span','','窗口与操作'),node('strong','','独立运行'));shell.append(status,node('p','form-note','服务不可用时，窗口和导航持续可用，可在这里重新连接或重启播放服务。'));const actions=node('div','form-actions');actions.append(button('重新连接',refreshAll,'primary'),button('重启播放服务',restartService));shell.append(actions);root.append(shell);const service=panel('播放服务');root.append(service);try{const [identity,stats]=await Promise.all([request('runtime.identity'),request('runtime.stats')]);if(version!==state.pageVersion)return;const values=[['连接状态','已连接'],['机器人',identity.verified?(M.text(identity.name)||M.text(identity.bot_id)):'待配置'],['活跃频道',String(stats.stats?.active_guilds??'—')],['版本','v3.0.0-alpha1.16']];for(const [label,value] of values){const row=node('div','status-row');row.append(node('span','',label),node('strong','',value));service.append(row);}}catch{empty(service,'播放服务离线，请检查配置后重试。','!');} }
  async function restartService() { if(!await ask('重启播放服务会断开语音连接并清空内存播放队列，是否继续？'))return;setOnline(false,'正在重启播放服务，请稍候…');const result=await api.restart_service();if(!result?.ok)throw new Error(result?.error||'重启失败');await refreshAll();renderPage();toast('播放服务已重新启动'); }
  async function refreshAll() { if(state.refreshing)return;state.refreshing=true;try { await refreshIdentity();setOnline(true);await Promise.allSettled([loadGuilds(),refreshCloud(),...(state.output==='local'?[refreshDevices(),refreshPlayback()]:[])]); }catch(e){setOnline(false,e.message);}finally{state.refreshing=false;} }
  async function showQR(platform) { closeQR();const version=++state.qrVersion;$('qr-title').textContent=M.PLATFORMS.find(p=>p.id===platform).fullName+' · 扫码连接';$('qr-box').textContent='正在生成二维码…';$('qr-state').textContent='请使用对应平台手机应用扫码';$('qr-dialog').showModal();const d=await api.qr_create(platform);if(version!==state.qrVersion)return;if(!d?.ok){$('qr-box').textContent=d?.error||'二维码获取失败';return;}const src=d.data?.image;if(typeof src!=='string'||!/^data:image\/(png|jpeg|webp);base64,[A-Za-z0-9+/=]+$/.test(src)){$('qr-box').textContent='二维码格式不受支持，请重试';return;}const img=node('img');img.src=src;img.alt='平台登录二维码';$('qr-box').replaceChildren(img);async function poll(){if(version!==state.qrVersion)return;const result=await api.qr_poll(platform);if(version!==state.qrVersion)return;if(!result?.ok){$('qr-state').textContent=result?.error||'状态查询失败，请重新扫码';return;}const status=result.data?.status;$('qr-state').textContent={waiting:'等待扫码',scanned:'已扫码，请在手机上确认',success:'连接成功',expired:'二维码已过期，请关闭后重新生成'}[status]||'等待扫码';if(status==='success'){closeQR();toast('平台账号已连接');if(state.page==='accounts'||state.page==='library')renderPage();}else if(status!=='expired')qrTimer=setTimeout(poll,2000);}qrTimer=setTimeout(poll,1800); }
  function closeQR() { state.qrVersion++;clearTimeout(qrTimer);if($('qr-dialog').open)$('qr-dialog').close();api?.qr_cancel(); }
  document.querySelectorAll('[data-page]').forEach(b=>b.addEventListener('click',()=>navigate(b.dataset.page)));
  document.querySelectorAll('[data-window]').forEach(b=>b.addEventListener('click',()=>api?.window_action(b.dataset.window)));
  document.querySelector('.title-drag').addEventListener('dblclick',()=>api?.window_action('maximize'));
  // Capture pointer movement immediately; apply a single native bounds update.
  // Keeping the last delta also handles a quick drag ending before IPC returns.
  document.querySelectorAll('[data-resize]').forEach(edge=>{
    let gesture;
    function apply(g){if(!g.bounds)return;const b=g.bounds,d=g.direction;let w=b.width+(d.includes('right')?g.dx:d.includes('left')?-g.dx:0),h=b.height+(d.includes('bottom')?g.dy:d.includes('top')?-g.dy:0);w=Math.max(1040,Math.min(16384,Math.round(w)));h=Math.max(640,Math.min(16384,Math.round(h)));const x=d.includes('left')?b.x+b.width-w:b.x,y=d.includes('top')?b.y+b.height-h:b.y;api.resize_window(x,y,w,h).catch(()=>toast('窗口缩放暂时不可用'));}
    edge.addEventListener('pointerdown',async e=>{if(e.button!==0||!api||document.documentElement.dataset.windowMaximized==='true')return;e.preventDefault();edge.setPointerCapture(e.pointerId);const g=gesture={direction:edge.dataset.resize,sx:e.screenX,sy:e.screenY,dx:0,dy:0};try{g.bounds=await api.window_geometry();apply(g);}catch{toast('窗口尺寸读取失败');}});
    edge.addEventListener('pointermove',e=>{if(!gesture)return;gesture.dx=e.screenX-gesture.sx;gesture.dy=e.screenY-gesture.sy;if(!gesture.frame){const g=gesture;g.frame=requestAnimationFrame(()=>{g.frame=null;apply(g);});}});
    edge.addEventListener('pointerup',e=>{if(!gesture)return;const g=gesture;g.dx=e.screenX-g.sx;g.dy=e.screenY-g.sy;gesture=null;apply(g);if(edge.hasPointerCapture(e.pointerId))edge.releasePointerCapture(e.pointerId);});
    edge.addEventListener('pointercancel',()=>{gesture=null;});
  });
  function clearPlaybackTarget(){playbackGeneration++;state.queue=[];state.modes={};state.active={};playbackClock.clear();seekDragging=false;renderPlayer();if(state.page==='play')renderQueue();}
  $('playback-output').addEventListener('change',()=>perform($('playback-output'),changeOutput));
  $('refresh-devices').addEventListener('click',()=>perform($('refresh-devices'),refreshDevices));
  $('audio-device').addEventListener('change',()=>perform($('audio-device'),async()=>{if($('audio-device').value==='')return;await request('local.audio.device',{device:Number($('audio-device').value)});if(state.output==='local')await refreshPlayback();}));
  $('local-volume').addEventListener('input',()=>{$('volume-value').textContent=$('local-volume').value+'%';});
  $('local-volume').addEventListener('change',()=>perform($('local-volume'),async()=>{await request('local.audio.volume',{volume:Number($('local-volume').value)});if(state.output==='local')await refreshPlayback();}));
  $('local-mute').addEventListener('click',()=>perform($('local-mute'),async()=>{await request('local.audio.mute',{muted:!state.localMuted});if(state.output==='local')await refreshPlayback();}));
  $('guild').addEventListener('change',()=>perform($('guild'),async()=>{state.guild=$('guild').value;state.channel='';clearPlaybackTarget();await loadChannels();}));
  $('channel').addEventListener('change',()=>perform($('channel'),async()=>{state.channel=$('channel').value;clearPlaybackTarget();await refreshPlayback();}));
  $('join').addEventListener('click',()=>perform($('join'),()=>command('playback.join')));$('leave').addEventListener('click',()=>perform($('leave'),()=>command('playback.leave')));
  $('play-pause').addEventListener('click',()=>perform($('play-pause'),()=>command(playbackStatus()==='playing'?'playback.pause':'playback.resume')));
  for(const [id,action] of [['skip','playback.skip'],['stop','playback.stop'],['single-repeat','playlist.single_repeat'],['list-repeat','playlist.repeat']])$(id).addEventListener('click',()=>perform($(id),()=>command(action)));
  function beginSeek(){if(!seekDragging)seekContext=playbackClock.key;seekDragging=true;seekPreview=Number($('seek').value);}
  $('seek').addEventListener('pointerdown',beginSeek);
  $('seek').addEventListener('input',()=>{beginSeek();paintProgress();});
  $('seek').addEventListener('change',()=>{const position=Number($('seek').value),context=seekContext;seekDragging=false;if(!context||context!==playbackClock.key){paintProgress();return;}perform($('seek'),()=>command('playback.seek',{position}));});
  $('seek').addEventListener('pointerup',()=>setTimeout(()=>{if(seekDragging){seekDragging=false;paintProgress();}},0));
  $('seek').addEventListener('pointercancel',()=>{seekDragging=false;seekContext='';paintProgress();});
  $('seek').addEventListener('blur',()=>{seekDragging=false;paintProgress();});
  document.addEventListener('visibilitychange',()=>{if(document.hidden){cancelAnimationFrame(progressFrame);progressFrame=0;}else{startProgressFrames();if(api&&state.online)refreshPlayback().catch(e=>setOnline(false,e.message));}});
  startProgressFrames();
  $('retry').addEventListener('click',()=>perform($('retry'),refreshAll));$('refresh').addEventListener('click',()=>perform($('refresh'),async()=>{await refreshAll();if(state.page!=='play')renderPage();}));$('qr-close').addEventListener('click',closeQR);$('qr-dialog').addEventListener('cancel',e=>{e.preventDefault();closeQR();});
  document.addEventListener('click',e=>{if(e.target.closest('a'))e.preventDefault();});
  matchMedia('(prefers-color-scheme: dark)').addEventListener('change',()=>{if(state.theme==='system')applyTheme('system');});
  renderPlay($('page-content'));
  window.addEventListener('pywebviewready',async()=>{api=window.pywebview.api;if(favorites)favorites.refresh().catch(e=>toast(e.message));applyTheme((await api.preferences()).theme);await refreshAll();setInterval(async()=>{if(document.hidden||state.refreshing)return;try{if(!state.online){await refreshAll();return;}if(state.output!=='local')await refreshPlayback();await refreshCloud();}catch(e){setOnline(false,e.message);}},5000);setInterval(async()=>{if(document.hidden||state.output!=='local'||state.refreshing||!state.online)return;try{await refreshPlayback();}catch(e){setOnline(false,e.message);}},1000);},{once:true});
})();
