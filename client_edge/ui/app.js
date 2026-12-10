/* Native Cloud controller: all HTML stays local, all authority stays in Cloud. */
(() => {
  'use strict';
  const $=id=>document.getElementById(id),M=window.KookModel;
  const state={user:null,epoch:0,bot:'',bots:[],status:{},guild:'',channel:'',guilds:[],channels:[],queue:[],active:{},modes:{},
    page:'play',pageVersion:0,platform:'wy',libraryPlatform:'wy',songs:[],searchQuery:'',searchDone:false,online:false,theme:'light'};
  const titles={play:['播放控制','让音乐连接每个频道'],library:['我的曲库','从已连接的平台歌单中点播'],accounts:['平台状态','查看所选机器人连接的音乐平台'],settings:['应用设置','外观与 Cloud 账号'],diagnostics:['连接状态','Cloud 与机器人连接，一目了然']};
  let api,favorites,favoritesView=false,toastTimer,refreshing=false,memberSequence=0,searchSequence=0;
  let generation=0,pendingTransport=0,seekDragging=false,seekPreview=0,seekContext='',progressFrame=0,lastInputUpdate=0,nowFavoriteKey='';
  const clock=new window.KookPlaybackClock();
  function node(tag,cls,text){const el=document.createElement(tag);if(cls)el.className=cls;if(text!==undefined)el.textContent=text;return el;}
  function button(text,fn,cls=''){const el=node('button',cls,text);el.type='button';el.addEventListener('click',()=>perform(el,fn));return el;}
  function panel(title){const el=node('section','panel');if(title){const h=node('div','panel-heading');h.append(node('h2','',title));el.append(h);}return el;}
  function empty(root,text){const el=node('div','empty');el.append(node('span','empty-symbol','♪'),document.createTextNode(text));root.append(el);}
  function toast(text){$('toast').textContent=text;$('toast').hidden=false;clearTimeout(toastTimer);toastTimer=setTimeout(()=>$('toast').hidden=true,5000);}
  async function perform(el,fn){if(el.disabled)return;el.disabled=true;try{await fn();}catch(e){if(!e.stale)toast(e.message||'操作未完成');}finally{el.disabled=false;}}
  const context=()=>JSON.stringify([state.epoch,state.bot,state.guild,state.channel]);
  const stale=()=>Object.assign(new Error('选择已变化'),{stale:true});
  async function request(action,body={},query={},selection=null){
    const ctx=selection||{key:context(),bot:state.bot,status:{...state.status}};
    const result=await api.request(action,{bot_id:ctx.bot,json:body,query,context:ctx.status});
    if(ctx.key!==context())throw stale();
    return unwrap(result);
  }
  function unwrap(result){
    if(!result?.ok){
      if(result?.code==='SESSION_EXPIRED'){loggedOut();$('login-error').textContent=result.error;}
      else if(result?.code==='PASSWORD_CHANGE_REQUIRED'){state.user={...state.user,must_change_password:true};showPasswordChange();}
      else if(['CLOUD_UNREACHABLE','TLS_ERROR','TIMEOUT'].includes(result?.code))setOnline(false,result.error);
      throw new Error(result?.error||'操作未完成');
    }
    return result.data;
  }
  function setOnline(online,message='Cloud 连接暂不可用，请检查网络后重试'){
    state.online=online;$('service-dot').classList.toggle('online',online);$('service-state').textContent=online?'Cloud 已连接':'Cloud 暂不可用';
    $('service-banner').hidden=online;$('service-error').textContent=message;if(!online)clock.freeze();paintProgress();
  }
  function target(){if(!state.bot||!state.guild||!state.channel)throw new Error('请先选择机器人、服务器和语音频道');return {guild_id:state.guild,channel_id:state.channel};}
  const role=()=>state.bots.find(b=>b.bot_id===state.bot)?.role;
  const botReady=()=>state.status.connected&&state.status.service_ready&&state.status.bot_gateway_ready;
  async function command(action,body={}){
    const selected=target(),ctx={key:context(),bot:state.bot,status:{...state.status}};
    if(role()==='viewer')throw new Error('当前机器人只有查看权限');
    if(!botReady())throw new Error('机器人执行节点尚未就绪，请稍后重试');
    pendingTransport++;generation++;
    if(action==='playback.seek')clock.seek(body.position);else if(action.startsWith('playback.')&&action!=='playback.resume')clock.freeze();
    paintProgress();
    try{await request(action,{...selected,...body},{},ctx);}finally{pendingTransport--;}
    if(ctx.key===context())await refreshPlayback();
  }
  function watchMembers(channel,ctx,notify){
    const id='cloud-'+(++memberSequence);let stopped=false;
    const listener=e=>{if(!stopped&&e.detail?.watch_id===id)notify(e.detail);};
    window.addEventListener('kook-members-event',listener);
    api.members_watch(ctx.bot,ctx.guild,channel,id).then(r=>{if(!stopped&&!r?.ok)notify({type:'error'});}).catch(()=>{if(!stopped)notify({type:'error'});});
    return ()=>{stopped=true;window.removeEventListener('kook-members-event',listener);api.members_unwatch(id);};
  }
  const channelPicker=new window.KookChannelPicker($('channel'),{getContext:()=>({bot:state.bot,guild:state.guild,generation:state.status.service_generation||'',epoch:state.status.connection_epoch||''}),watchMembers,
    fetchMembers:(channel,ctx)=>request('channel.members',{}, {guild_id:ctx.guild,channel_id:channel})});
  const selectors=new Map();
  function enhance(select,label){const picker=new window.KookChannelPicker(select,{label,emptyText:'暂无可选项'});selectors.set(select,picker);return picker;}
  enhance($('bot'),'机器人');enhance($('guild'),'服务器');
  function closeMenus(){channelPicker.close();selectors.forEach(p=>p.close());}
  function options(select,rows,selected,placeholder){
    const signature=JSON.stringify(rows.map(r=>[String(r.id),r.name]));
    if(select.dataset.options!==signature){select.replaceChildren(new Option(placeholder,''));for(const row of rows)select.add(new Option(row.name||row.id,row.id));select.dataset.options=signature;}
    select.value=selected;(selectors.get(select)||(select===$('channel')?channelPicker:null))?.sync();
  }
  function clearTarget(){generation++;searchSequence++;state.queue=[];state.active={};state.modes={};clock.clear();seekDragging=false;nowFavoriteKey='';$('track-favorite').replaceChildren();renderPlayer();renderQueue();}
  async function loadBots(){
    const epoch=state.epoch,result=await api.request('bots.list',{});if(epoch!==state.epoch)throw stale();
    const data=unwrap(result);setOnline(true);state.bots=Array.isArray(data.bots)?data.bots:[];
    const prior=state.bot;if(!state.bots.some(b=>b.bot_id===prior))state.bot=state.bots.length===1?state.bots[0].bot_id:'';
    options($('bot'),state.bots.map(b=>({id:b.bot_id,name:(b.name||b.bot_name||b.bot_id)+' · '+(b.connected?'在线':'离线')})),state.bot,'请选择机器人');
    if(prior!==state.bot){closeMenus();state.guild='';state.channel='';clearTarget();await loadGuilds();}
    if(state.bot){await refreshStatus();if(!state.guilds.length)await loadGuilds();}
    else{$('bot-name').textContent=state.bots.length?'请选择机器人':'暂无授权机器人';$('bot-detail').textContent='请联系 Cloud 管理员授予机器人访问权限';state.status={};}
  }
  async function refreshStatus(){
    if(!state.bot)return;const before=state.status,d=await request('bot.status');state.status=d;setOnline(true);
    if(before.service_generation!==d.service_generation||before.connection_epoch!==d.connection_epoch){channelPicker.close();clock.freeze();}
    const row=state.bots.find(b=>b.bot_id===state.bot)||{};
    $('bot-name').textContent=row.name||row.bot_name||state.bot;
    $('bot-detail').textContent=({viewer:'只读',operator:'操作员',manager:'管理员'})[row.role]||'授权用户';
    $('cloud-detail').textContent=!d.connected?'机器人执行节点离线':!d.service_ready?'执行节点正在准备':!d.bot_gateway_ready?'等待 KOOK 网关连接':'机器人已就绪 · '+state.bot;
    $('join').disabled=$('leave').disabled=role()==='viewer'||!botReady();
  }
  async function loadGuilds(){
    state.guilds=[];state.channels=[];
    if(state.bot){try{const d=await request('guild.list');state.guilds=(d.guilds||[]).filter(r=>M.validId(r.id));}catch(e){if(e.stale)throw e;toast(e.message);}}
    if(!state.guilds.some(g=>String(g.id)===state.guild))state.guild=state.guilds.length===1?String(state.guilds[0].id):'';
    options($('guild'),state.guilds,state.guild,'请选择服务器');await loadChannels();
  }
  async function loadChannels(){
    channelPicker.close();state.channels=[];
    if(state.guild){const d=await request('channel.list',{}, {guild_id:state.guild});state.channels=(d.channels||[]).filter(r=>M.validId(r.id));}
    if(!state.channels.some(c=>String(c.id)===state.channel))state.channel='';
    options($('channel'),state.channels,state.channel,'请选择语音频道');await refreshPlayback();
  }
  async function refreshPlayback(){
    if(pendingTransport)return;
    const ctx=context(),stamp=++generation;
    if(!state.bot||!state.guild||!state.channel){state.queue=[];state.active={};state.modes={};clock.clear();seekDragging=false;renderPlayer();renderQueue();return;}
    const guild=state.guild,channel=state.channel;let sampledAt=performance.now();
    const [d,a]=await Promise.all([request('playlist.current',{}, {guild_id:guild,channel_id:channel}).then(d=>{sampledAt=performance.now();return d;}),request('channel.active',{}, {guild_id:guild})]);
    if(stamp!==generation||ctx!==context())return;
    state.queue=M.playlistRows(d.playlist);state.active=a.active||{};state.modes=d.playback_modes||{};
    const now=state.queue.find(r=>r.playing),key=now?JSON.stringify([ctx,now.source_id||now.name,now.artist,now.duration]):'';
    if(key!==clock.key)seekDragging=false;
    clock.sync({key,position:now?.position,duration:now?.duration,running:state.online&&state.active[channel]==='playing'},sampledAt);
    renderPlayer();renderQueue();
  }
  function paintProgress(force=false){
    const duration=clock.duration,value=seekDragging?Math.min(duration,Math.max(0,seekPreview)):clock.value(),input=$('seek');
    input.disabled=!duration||!state.online||pendingTransport>0||role()==='viewer';$('seek-control').dataset.disabled=String(input.disabled);
    input.max=String(duration||100);$('seek-control').style.setProperty('--progress',String(duration?value/duration:0));
    if(!seekDragging&&(force||performance.now()-lastInputUpdate>100)){input.value=String(value);lastInputUpdate=performance.now();}
    $('elapsed').textContent=M.duration(value);$('duration').textContent=M.duration(duration);input.setAttribute('aria-valuetext',M.duration(value)+' / '+M.duration(duration));
  }
  function frames(){if(progressFrame||document.hidden||!clock.running)return;progressFrame=requestAnimationFrame(()=>{progressFrame=0;paintProgress();if(clock.value()<clock.duration)frames();});}
  function renderPlayer(){
    const now=state.queue.find(r=>r.playing);$('track-name').textContent=now?.name||'还没有正在播放的音乐';$('track-artist').textContent=now?.artist||'选择 KOOK 频道后添加歌曲';
    const signature=JSON.stringify(now||null);if(signature!==nowFavoriteKey){nowFavoriteKey=signature;$('track-favorite').replaceChildren(...(now&&favorites?[favorites.button(now)]:[]));}
    icon($('play-pause'),state.active[state.channel]==='playing'?'pause':'play');
    for(const [id,key]of [['single-repeat','single_repeat'],['list-repeat','playlist_repeat']]){$(id).classList.toggle('active',!!state.modes[key]);$(id).setAttribute('aria-pressed',String(!!state.modes[key]));}
    for(const id of ['play-pause','skip','stop','single-repeat','list-repeat'])$(id).disabled=role()==='viewer'||!botReady()||!state.channel;
    $('channel-state').textContent=state.channel?({playing:'正在播放',paused:'已暂停',connected:'已连接'})[state.active[state.channel]]||'尚未加入此频道':'未选择频道';
    $('output-channel').textContent=state.channels.find(c=>String(c.id)===state.channel)?.name||'未选择频道';paintProgress(true);frames();
  }
  function tabs(selected,fn){const el=node('div','tabs');for(const p of M.PLATFORMS)el.append(button(p.name,()=>fn(p.id),selected===p.id?'active':''));return el;}
  function songRow(song,index,actions=[],playing=false){const el=node('div','row'+(playing?' now':'')),copy=node('div','row-text');el.append(node('span','number',playing?'♫':String(index+1).padStart(2,'0')));copy.append(node('strong','',song.name),node('small','',song.artist||''));el.append(copy,node('span','favorite-platform',M.PLATFORMS.find(p=>p.id===song.platform)?.name||''),...actions);if(favorites)el.append(favorites.button(song));return el;}
  async function add(song){await command('playlist.add',{song_id:song.source_id||song.id,song_name:song.name,artist_name:song.artist,platform:song.platform,page:song.page||1});toast('已添加到所选频道');}
  function renderQueue(){const root=$('queue-rows');if(!root)return;root.replaceChildren();$('queue-count').textContent=state.queue.length+' 首';if(!state.queue.length){empty(root,'队列还是空的，添加一首喜欢的歌吧');return;}state.queue.forEach((song,i)=>root.append(songRow(song,i,song.queueIndex!==null&&!song.playing&&role()!=='viewer'?[button('下一首',()=>command('playlist.promote',{index:song.queueIndex}),'subtle'),button('移除',()=>command('playlist.remove',{index:song.queueIndex}),'subtle')]:[],song.playing)));}
  function renderResults(){const root=$('search-results');if(!root)return;root.replaceChildren();if(state.searchDone&&!state.songs.length)empty(root,'没有找到相关歌曲');state.songs.forEach((song,i)=>root.append(songRow(song,i,role()==='viewer'?[]:[button('＋ 添加',()=>add(song),'subtle')])));}
  function renderPlay(root){
    const search=panel('发现音乐'),tab=tabs(favoritesView?'favorites':state.platform,id=>{favoritesView=false;state.platform=id;state.songs=[];state.searchDone=false;searchSequence++;renderPage();});tab.append(button('收藏夹',()=>{favoritesView=true;renderPage();},favoritesView?'active':''));search.append(tab);root.append(search);
    if(favoritesView){const view=node('div');search.append(view);favorites?.view(view);}
    else{const form=node('form','search-form'),input=node('input'),submit=node('button','primary','搜索');input.value=state.searchQuery;input.placeholder='搜索歌曲、歌手、BV 号或视频链接';input.maxLength=200;input.setAttribute('aria-label','搜索音乐');submit.type='submit';form.append(input,submit);
      form.addEventListener('submit',e=>{e.preventDefault();perform(submit,async()=>{const text=input.value.trim();if(!text)return;state.searchQuery=text;const platform=state.platform,sequence=++searchSequence,page=state.pageVersion;const data=await request('music.search',{}, {keyword:text,platform});if(sequence!==searchSequence||page!==state.pageVersion||favoritesView)return;state.songs=M.searchRows(data.songs,platform);state.searchDone=true;renderResults();});});
      const results=node('div');results.id='search-results';search.append(form,results);renderResults();}
    const queue=panel(),head=node('div','panel-heading'),title=node('h2','','播放队列'),count=node('span','count');count.id='queue-count';title.append(count);head.append(title,button('清空队列',async()=>{if(await ask('清空等待播放的歌曲？当前歌曲会继续播放。'))await command('playlist.clear');},'text-button'));const rows=node('div');rows.id='queue-rows';queue.append(head,rows);root.append(queue);renderQueue();
  }
  const prefix=id=>({wy:'netease',qq:'qq',bili:'bili'})[id]+'.account.';
  async function renderAccounts(root,version){
    root.append(node('p','form-note','音乐账号由机器人所在的 Edge 管理。此客户端只查看平台状态。'));
    for(const p of M.PLATFORMS){const card=panel(p.fullName),info=node('p','muted','正在读取…');card.append(info);root.append(card);try{const d=await request(prefix(p.id)+'status');if(version!==state.pageVersion)return;const view=M.platformView(p.id,d);info.textContent=view.connected?'已连接 · '+view.accountName:'尚未连接，请联系机器人维护者';}catch(e){if(version===state.pageVersion)info.textContent=e.message;}}
  }
  async function renderLibrary(root,version){
    root.append(tabs(state.libraryPlatform,id=>{state.libraryPlatform=id;renderPage();}));const p=state.libraryPlatform,form=node('form','import-form'),input=node('input'),submit=node('button','primary','导入到频道'),section=panel('通过歌单链接导入');input.placeholder='歌单／收藏夹链接或 ID';submit.type='submit';form.append(input,submit);form.addEventListener('submit',e=>{e.preventDefault();perform(submit,async()=>{const id=M.extractPlaylistId(input.value,p);if(!id)throw new Error('请输入有效的歌单链接或 ID');await command('playlist.import',{playlist_id:id,platform:p});toast('歌单已导入');});});section.append(form);root.append(section);
    const d=await request(prefix(p)+'status');if(version!==state.pageVersion)return;const account=M.platformView(p,d);if(!account.connected){empty(root,'此机器人尚未连接对应音乐平台');return;}
    const data=await request(prefix(p)+'playlists',{},p==='wy'?{uid:String(account.uid)}:{});if(version!==state.pageVersion)return;
    const grid=node('div','library-grid');root.append(grid);for(const row of M.libraryRows(p,data,account)){const card=panel(row.name);card.append(node('p','muted',row.count+' '+row.unit));if(role()!=='viewer')card.append(button('＋ 导入到频道',()=>command('playlist.import',{playlist_id:row.id,platform:p}),'primary'));grid.append(card);}
  }
  function field(root,label,type,value=''){const wrap=node('div','field'),caption=node('label','',label),input=node(type==='select'?'select':'input');input.id='field-'+Math.random().toString(36).slice(2);caption.htmlFor=input.id;if(type!=='select')input.type=type;input.value=value;wrap.append(caption,input);root.append(wrap);return input;}
  async function renderSettings(root,version){
    const appearance=panel('外观'),grid=node('div','form-grid'),theme=field(grid,'主题','select');for(const [v,t]of [['light','浅色'],['dark','深色'],['system','跟随系统']])theme.add(new Option(t,v));theme.value=state.theme;appearance.append(grid);root.append(appearance);enhance(theme,'主题');theme.addEventListener('change',async()=>{applyTheme(theme.value);await api.preferences({theme:theme.value});});
    const account=panel('Cloud 账号');account.append(node('p','form-note',state.user?.username+' · '+$('cloud-detail').textContent),button('修改密码',showPasswordChange),button('退出账号',logout,'subtle'),node('p','form-note','退出账号或关闭客户端不会停止机器人播放。'));root.append(account);
    const update=panel('应用更新'),row=node('div','status-row'),result=await api.updates('status');if(version!==state.pageVersion)return;
    row.append(node('span','','当前版本'),node('strong','',result?.data?.current_version||'0.1.0-alpha.2'));update.append(row,node('p','form-note','更新服务尚未接入，请使用绿色版手动升级。本客户端使用独立的软件标识与更新目录。'));
    const label=node('label','checkbox'),beta=node('input');beta.type='checkbox';beta.checked=result?.data?.prerelease_opt_in===true;label.append(beta,document.createTextNode('接收测试版更新'));beta.addEventListener('change',()=>perform(beta,async()=>{unwrap(await api.updates('subscription',{channel:beta.checked?'beta':'stable',opt_in:beta.checked}));}));update.append(label);root.append(update);
  }
  function renderDiagnostics(root){const el=panel('连接状态');for(const [k,v]of [['Cloud',state.online?'已连接':'连接异常'],['账号',state.user?.username||'未登录'],['机器人',state.bot||'未选择'],['执行节点',state.status.connected?'已连接':'离线'],['播放服务',state.status.service_ready?'就绪':'未就绪'],['KOOK 网关',state.status.bot_gateway_ready?'就绪':'未就绪']]){const row=node('div','status-row');row.append(node('span','',k),node('strong','',v));el.append(row);}el.append(node('p','form-note','本程序只发送控制命令，不托管机器人，不解码或输出音频，不监听本地服务端口。'));root.append(el);}
  function renderPage(){selectors.forEach((p,s)=>{if(!['bot','guild'].includes(s.id)){p.destroy();selectors.delete(s);}});state.pageVersion++;const version=state.pageVersion,root=$('page-content');root.replaceChildren();$('page-title').textContent=titles[state.page][0];$('page-eyebrow').textContent=titles[state.page][1];document.querySelectorAll('nav [data-page]').forEach(b=>b.classList.toggle('selected',b.dataset.page===state.page));Promise.resolve(({play:renderPlay,library:renderLibrary,accounts:renderAccounts,settings:renderSettings,diagnostics:renderDiagnostics})[state.page](root,version)).catch(e=>{if(version===state.pageVersion&&!e.stale)empty(root,e.message);});}
  function applyTheme(theme){state.theme=theme;document.documentElement.dataset.theme=theme==='system'?(matchMedia('(prefers-color-scheme: dark)').matches?'dark':'light'):theme;}
  async function ask(text){return new Promise(resolve=>{const dialog=node('dialog');dialog.append(node('h2','','请确认'),node('p','form-note',text));const actions=node('div','form-actions');function finish(v){dialog.close();dialog.remove();resolve(v);}actions.append(button('确认',()=>finish(true),'primary'),button('取消',()=>finish(false)));dialog.append(actions);dialog.addEventListener('cancel',e=>{e.preventDefault();finish(false);});document.body.append(dialog);dialog.showModal();});}
  function reset(){closeMenus();state.epoch++;generation++;searchSequence++;state.bot=state.guild=state.channel='';state.bots=state.guilds=state.channels=state.songs=[];state.status={};state.searchDone=false;state.searchQuery='';state.page='play';favoritesView=false;favorites=null;clearTarget();options($('bot'),[],'','请选择机器人');options($('guild'),[],'','请选择服务器');options($('channel'),[],'','请选择语音频道');$('page-content').replaceChildren();document.querySelectorAll('dialog').forEach(d=>{d.close();d.remove();});}
  function loggedOut(){reset();state.user=null;$('main-view').hidden=$('player').hidden=true;$('login-view').hidden=false;$('account-name').textContent='请登录 Cloud';$('password').value='';}
  async function signedIn(data){
    reset();state.user=data.user;$('origin').value=data.origin||$('origin').value;$('password').value='';$('login-error').textContent='';
    if(!state.user)return loggedOut();$('login-view').hidden=true;$('main-view').hidden=$('player').hidden=false;$('account-name').textContent=state.user.username;
    favorites=new window.KookFavorites({call:async(a,p)=>{const epoch=state.epoch,result=await api.favorites(a,p);if(epoch!==state.epoch)throw stale();unwrap(result);return result;},play:add,notify:toast,confirm:ask,files:false});
    renderPage();if(state.user.must_change_password){showPasswordChange();return;}await refreshAll();favorites.refresh().catch(e=>toast(e.message));if(data.notice)toast(data.notice);
  }
  async function logout(){const result=await api.auth('logout');loggedOut();if(!result?.ok)$('login-error').textContent=result?.error||'退出状态需要检查，请检查数据目录权限';else if(result?.data?.notice)$('login-error').textContent=result.data.notice;}
  function showPasswordChange(){
    if($('password-change'))return;const dialog=node('dialog');dialog.id='password-change';const form=node('form'),heading=node('h2','','修改 Cloud 密码');const old=field(form,'当前密码','password'),next=field(form,'新密码（至少 12 位）','password'),repeat=field(form,'确认新密码','password'),error=node('p','form-note');
    old.autocomplete='current-password';next.autocomplete=repeat.autocomplete='new-password';for(const input of [old,next,repeat]){input.required=true;input.maxLength=1024;}
    const submit=node('button','primary','保存密码');submit.type='submit';form.append(error,submit);dialog.append(heading,form,button('退出账号',logout,'text-button'));
    form.addEventListener('submit',e=>{e.preventDefault();perform(submit,async()=>{if(next.value!==repeat.value)throw new Error('两次新密码不一致');const result=await api.auth('change_password',{current_password:old.value,new_password:next.value,confirm_password:repeat.value});old.value=next.value=repeat.value='';if(!result?.ok){error.textContent=result?.error||'密码修改失败';return;}dialog.close();dialog.remove();await signedIn(result.data);});});
    dialog.addEventListener('cancel',e=>{if(state.user?.must_change_password)e.preventDefault();else dialog.remove();});document.body.append(dialog);dialog.showModal();
  }
  async function refreshAll(){if(refreshing||!state.user||state.user.must_change_password)return;refreshing=true;try{await loadBots();if(state.bot&&botReady())await refreshPlayback();renderPlayer();}catch(e){if(!e.stale)toast(e.message);}finally{refreshing=false;}}
  $('login-form').addEventListener('submit',e=>{e.preventDefault();perform($('login-submit'),async()=>{const password=$('password').value;$('password').value='';$('login-error').textContent='正在连接…';const result=await api.auth('login',{origin:$('origin').value.trim(),username:$('username').value.trim(),password,remember:$('remember').checked});if(!result?.ok){$('login-error').textContent=result?.error||'登录失败';return;}await signedIn(result.data);});});
  $('logout').addEventListener('click',()=>perform($('logout'),logout));
  $('bot').addEventListener('change',()=>perform($('bot'),async()=>{closeMenus();state.bot=$('bot').value;state.status={};state.guild=state.channel='';state.songs=[];state.searchDone=false;clearTarget();renderPage();if(state.bot){await refreshStatus();await loadGuilds();}else{await loadGuilds();$('bot-name').textContent='请选择机器人';$('bot-detail').textContent='';}}));
  $('guild').addEventListener('change',()=>perform($('guild'),async()=>{channelPicker.close();state.guild=$('guild').value;state.channel='';clearTarget();await loadChannels();}));
  $('channel').addEventListener('change',()=>perform($('channel'),async()=>{state.channel=$('channel').value;clearTarget();await refreshPlayback();}));
  for(const [id,action]of [['join','playback.join'],['leave','playback.leave'],['skip','playback.skip'],['stop','playback.stop'],['single-repeat','playlist.single_repeat'],['list-repeat','playlist.repeat']])$(id).addEventListener('click',()=>perform($(id),()=>command(action)));
  $('play-pause').addEventListener('click',()=>perform($('play-pause'),()=>command(state.active[state.channel]==='playing'?'playback.pause':'playback.resume')));
  function beginSeek(){if(!seekDragging)seekContext=clock.key;seekDragging=true;seekPreview=Number($('seek').value);}
  $('seek').addEventListener('pointerdown',beginSeek);$('seek').addEventListener('input',()=>{beginSeek();paintProgress();});$('seek').addEventListener('change',()=>{const key=seekContext,position=Number($('seek').value);seekDragging=false;if(key&&key===clock.key)perform($('seek'),()=>command('playback.seek',{position}));else paintProgress();});
  for(const event of ['pointercancel','blur'])$('seek').addEventListener(event,()=>{seekDragging=false;paintProgress();});
  document.querySelectorAll('[data-page]').forEach(b=>b.addEventListener('click',()=>{state.page=b.dataset.page;renderPage();}));
  $('refresh').addEventListener('click',()=>perform($('refresh'),refreshAll));$('retry').addEventListener('click',()=>perform($('retry'),refreshAll));
  document.querySelectorAll('[data-window]').forEach(b=>b.addEventListener('click',()=>api?.window_action(b.dataset.window)));document.querySelector('.title-drag').addEventListener('dblclick',()=>api?.window_action('maximize'));
  document.querySelectorAll('[data-resize]').forEach(edge=>{let gesture;function apply(g){if(!g.bounds)return;const b=g.bounds,d=g.direction,w=Math.max(1040,Math.min(16384,Math.round(b.width+(d.includes('right')?g.dx:d.includes('left')?-g.dx:0)))),h=Math.max(640,Math.min(16384,Math.round(b.height+(d.includes('bottom')?g.dy:d.includes('top')?-g.dy:0))));api.resize_window(d.includes('left')?b.x+b.width-w:b.x,d.includes('top')?b.y+b.height-h:b.y,w,h).catch(()=>{});}edge.addEventListener('pointerdown',async e=>{if(e.button!==0||!api||document.documentElement.dataset.windowMaximized==='true')return;e.preventDefault();edge.setPointerCapture(e.pointerId);const g=gesture={direction:edge.dataset.resize,sx:e.screenX,sy:e.screenY,dx:0,dy:0};g.bounds=await api.window_geometry();apply(g);});edge.addEventListener('pointermove',e=>{if(!gesture)return;gesture.dx=e.screenX-gesture.sx;gesture.dy=e.screenY-gesture.sy;if(!gesture.frame){const g=gesture;g.frame=requestAnimationFrame(()=>{g.frame=null;apply(g);});}});edge.addEventListener('pointerup',e=>{if(!gesture)return;const g=gesture;gesture=null;g.dx=e.screenX-g.sx;g.dy=e.screenY-g.sy;apply(g);});edge.addEventListener('pointercancel',()=>gesture=null);});
  document.addEventListener('visibilitychange',()=>{if(document.hidden){cancelAnimationFrame(progressFrame);progressFrame=0;channelPicker.close();}else{frames();if(state.user)refreshAll();}});
  document.addEventListener('click',e=>{if(e.target.closest('a'))e.preventDefault();});matchMedia('(prefers-color-scheme: dark)').addEventListener('change',()=>{if(state.theme==='system')applyTheme('system');});
  window.addEventListener('pywebviewready',async()=>{api=window.pywebview.api;applyTheme((await api.preferences()).theme);const result=await api.auth('restore');if(result?.data?.user)await signedIn(result.data);else{$('origin').value=result?.data?.origin||$('origin').value;if(!result?.ok)$('login-error').textContent=result.error;}setInterval(async()=>{if(document.hidden||!state.user||state.user.must_change_password||refreshing)return;refreshing=true;try{await refreshStatus();if(botReady())await refreshPlayback();}catch(e){if(!e.stale)toast(e.message);}finally{refreshing=false;}},5000);},{once:true});
})();
