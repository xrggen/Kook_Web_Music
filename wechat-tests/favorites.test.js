const {test}=require('node:test');
const assert=require('node:assert/strict');
const vm=require('node:vm');
const fs=require('node:fs');
function setup(){
  class Element{
    constructor(tag){this.tag=tag;this.children=[];this.dataset={};this.attrs={};this.events={};this.isConnected=true;this.disabled=false;this._text='';this.classList={toggle(){}};}
    set textContent(value){this._text=String(value);this.children=[];}
    get textContent(){return this._text+this.children.map(row=>row.textContent).join('');}
    set innerHTML(_){throw new Error('Untrusted HTML must not be used');}
    append(...items){this.children.push(...items);}
    replaceChildren(...items){this.children.forEach(item=>item.isConnected=false);this.children=items;}
    setAttribute(k,v){this.attrs[k]=v;}
    addEventListener(name,fn){this.events[name]=fn;}
    async fire(name){return this.events[name]?.({preventDefault(){}});}
  }
  const window={},document={createElement:tag=>new Element(tag)};
  vm.runInNewContext(fs.readFileSync(require.resolve('../windows/static/js/favorites.js'),'utf8'),{window,document});
  const songs=[{platform:'wy',source_id:'123',page:1,name:'<img onerror=bad()>',artist:'Artist'}, {platform:'qq',source_id:'mid123',page:1,name:'QQ song'}, {platform:'bili',source_id:'BV1ob411377C',page:2,name:'Video'}];
  const items=new Map(),calls=[],played=[],notices=[];
  const key=row=>`${row.platform}:${row.source_id}:${row.page}`;
  const call=async(action,value)=>{calls.push({action,value});if(action==='add')items.set(key(value),{...value,id:key(value)});if(action==='remove')items.delete(value.id);return {ok:true,data:{items:[...items.values()],keys:Object.fromEntries([...items.keys()].map(k=>[k,k])),total:items.size,page:1,pages:1}};};
  const favorites=new window.KookFavorites({call,play:async row=>played.push(row),notify:text=>notices.push(text),confirm:async()=>false});
  return {window,document,Element,favorites,songs,items,calls,played,notices,key};
}
test('source identity never falls back to a queue UUID, active platform or a URL',()=>{
  const p=setup();
  for(const song of p.songs)assert.equal(p.window.KookFavoriteEntry(song).platform,song.platform);
  for(const song of [{id:'queue-uuid',platform:'qq'},{platform:'wy',source_id:'https://example.invalid/'},{platform:'bili',source_id:'BV1ob411377C',page:true},{platform:'qq',source_id:'mid123',page:2}])assert.equal(p.window.KookFavoriteEntry(song),null);
});
test('stars add only allowlisted metadata and toggle to remove without duplicating',async()=>{
  const p=setup(),button=p.favorites.button({...p.songs[0],url:'https://ignored.invalid/'});
  await button.fire('click');assert.equal(p.items.size,1);assert.match(button.textContent,/已收藏/);
  assert.equal(p.calls[0].value.url,undefined);assert.equal(button.attrs['aria-pressed'],'true');
  await button.fire('click');assert.equal(p.items.size,0);assert.match(button.textContent,/收藏/);
});
test('mixed-platform favorites play their own source and render names as text',async()=>{
  const p=setup();for(const song of p.songs)await p.favorites.action('add',song);
  p.favorites.root=new p.Element('div');await p.favorites.refresh();
  const list=p.favorites.root.children.find(node=>node.className==='favorites-list');
  assert.match(list.textContent,/<img onerror=bad\(\)>/);
  for(const row of list.children)await row.children.find(node=>node.textContent==='点播').fire('click');
  assert.deepEqual(p.played.map(row=>[row.platform,row.source_id,row.page]),p.songs.map(row=>[row.platform,row.source_id,row.page]));
});
test('late list responses cannot replace newer filter results',async()=>{
  const p=setup(),pending=[];p.favorites.call=()=>new Promise(resolve=>pending.push(resolve));
  const old=p.favorites.refresh(),latest=p.favorites.refresh();
  pending[1]({data:{keys:{fresh:'id'},items:[]}});await latest;
  pending[0]({data:{keys:{stale:'id'},items:[]}});await old;
  assert.deepEqual(Object.keys(p.favorites.keys),['fresh']);
});
test('cancelled import preview calls cancellation and never confirms a merge',async()=>{
  const p=setup();p.favorites.call=async(action)=>{p.calls.push(action);return {data:action==='import'?{handle:'one-use',added:1,duplicates:2,invalid:[]}:{cancelled:true}};};
  await p.favorites.importFile();assert.deepEqual(p.calls,['import','import.cancel']);
});
