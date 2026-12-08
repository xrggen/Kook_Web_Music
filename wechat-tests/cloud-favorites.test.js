const {test}=require('node:test');
const assert=require('node:assert/strict');
const vm=require('node:vm');
const fs=require('node:fs');
function cloud(){
  const calls=[],visibility={},played=[],events={},hosts=new Map();let updates=0;
  class Controller{constructor(options){Object.assign(this,options);}view(root){this.root=root;}async refresh(){}button(song){return {song};}}
  const window={KookFavorites:Controller,confirm:()=>false};
  const document={createElement:()=>({}),addEventListener:(name,fn)=>events[name]=fn,getElementById:id=>{if(!hosts.has(id))hosts.set(id,{replaceChildren(...children){this.children=children;}});return hosts.get(id);}};
  const sandbox={window,document,URLSearchParams,showSuccess:()=>{},requestJSON:async(url,options)=>{calls.push({url,options});return {success:true};},addSongToPlaylist:async song=>played.push(song),setVisible:(id,value)=>visibility[id]=value,updateTargetUI:()=>updates++};
  vm.runInNewContext(fs.readFileSync(require.resolve('../windows/static/js/cloud-favorites.js'),'utf8'),sandbox);
  return {favorites:window.KookCloudFavorites,calls,visibility,played,document,updates:()=>updates};
}
test('Cloud collections use user-level routes with no Bot target or Relay path',async()=>{
  const p=cloud();await p.favorites.call('list',{page:1,keyword:'音乐',platform:''});
  await p.favorites.call('add',{platform:'qq',source_id:'mid123',page:1,name:'Song'});
  await p.favorites.call('remove',{id:'item-id'});
  assert.ok(p.calls.every(row=>row.url.startsWith('/api/me/favorites')));
  assert.equal(p.calls[1].options.method,'POST');assert.equal(p.calls[2].options.method,'DELETE');
  assert.equal(JSON.parse(p.calls[1].options.body).platform,'qq');
});
test('Cloud mixed-platform playback carries the row identity and Bilibili page',async()=>{
  const p=cloud();
  for(const song of [{platform:'wy',source_id:'123',page:1},{platform:'qq',source_id:'mid123',page:1},{platform:'bili',source_id:'BV1ob411377C',page:2}])await p.favorites.play({...song,name:'Song',artist:'Artist'});
  assert.deepEqual(p.played.map(row=>[row.platform,row.id,row.page]),[['wy','123',1],['qq','mid123',1],['bili','BV1ob411377C',2]]);
});
test('Cloud favorites remain viewable without selecting a robot or playback channel',()=>{
  const p=cloud();p.favorites.open();
  assert.equal(p.favorites.showing,true);assert.equal(p.visibility['cloud-favorites-view'],true);assert.equal(p.visibility['music-search-form'],false);
  assert.equal(p.updates(),1);p.favorites.close();assert.equal(p.visibility['music-search-form'],true);
});
