'use strict';
const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');

function page(loader,watchMembers,{generic=false}={}) {
    const timers=new Map(),listeners={},calls=[];let now=0,sequence=0,changes=0;
    class Element {
        constructor(tag='div'){this.tag=tag;this.children=[];this.events={};this.attrs={};this.dataset={};this.style={};this.hidden=false;this.className='';this.value='';this.disabled=false;this.scrollTop=0;this._text='';this.classList={add:name=>{this.className+=' '+name;},toggle:(name,on)=>{const words=new Set(this.className.split(' '));on?words.add(name):words.delete(name);this.className=[...words].join(' ');}};}
        set textContent(value){this._text=String(value);this.children=[];}
        get textContent(){return this._text+this.children.map(child=>child.textContent).join(' ');}
        set innerHTML(_){throw new Error('Must not render member markup');}
        append(...items){for(const item of items){item.parentElement=this;this.children.push(item);}}
        replaceChildren(...items){this._text='';this.children=[];this.append(...items);}
        after(item){item.geometry=this.geometry;this.sibling=item;}
        setAttribute(name,value){this.attrs[name]=String(value);}
        getAttribute(name){return this.attrs[name]??null;}
        removeAttribute(name){delete this.attrs[name];}
        addEventListener(name,fn){(this.events[name]||=[]).push(fn);}
        removeEventListener(name,fn){this.events[name]=(this.events[name]||[]).filter(item=>item!==fn);}
        dispatchEvent(event){event.target=this;for(const fn of this.events[event.type]||[])fn(event);}
        fire(type,extra={}){this.dispatchEvent({type,preventDefault(){},stopPropagation(){},pointerType:'mouse',...extra});}
        focus(){document.activeElement=this;this.fire('focus');}
        scrollIntoView(){}
        contains(target){return target===this||this.children.some(child=>child.contains(target));}
        querySelector(selector){return this.children.find(child=>child.className.split(' ').includes(selector.slice(1)))||this.children.map(child=>child.querySelector(selector)).find(Boolean)||null;}
        remove(){if(this.parentElement)this.parentElement.children=this.parentElement.children.filter(item=>item!==this);}
        get options(){return this.children;}
        get offsetWidth(){return parseFloat(this.style.width)||260;}
        get offsetHeight(){return Math.min(360,Math.max(70,this.children.length*42+12));}
        getBoundingClientRect(){if(this.geometry)return this.geometry;const left=parseFloat(this.style.left)||80,top=parseFloat(this.style.top)||130;return {left,right:left+this.offsetWidth,top,bottom:top+this.offsetHeight,width:this.offsetWidth,height:this.offsetHeight};}
    }
    const removeListener=(type,fn)=>{listeners[type]=(listeners[type]||[]).filter(item=>item!==fn);};
    const labels=[];
    const document={body:new Element('body'),hidden:false,createElement:tag=>new Element(tag),querySelectorAll:()=>labels,addEventListener:(type,fn)=>(listeners[type]||=[]).push(fn),removeEventListener:removeListener};
    const select=new Element('select');select.id='channel';select.geometry={left:80,right:330,top:80,bottom:122,width:250,height:42};
    for(const [value,name] of [['','请选择语音频道'],['a','Channel A'],['b','Channel B']]){const option=new Element('option');option.value=value;option.textContent=name;if(value)option.dataset.channelName=name;select.append(option);}
    select.value='a';select.addEventListener('change',()=>changes++);
    const caption=new Element('label');caption.htmlFor=select.id;labels.push(caption);
    const window={innerWidth:900,innerHeight:700,addEventListener:(type,fn)=>(listeners[type]||=[]).push(fn),removeEventListener:removeListener};
    const sandbox={window,document,AbortController,Event:class {constructor(type){this.type=type;}},MutationObserver:class {constructor(fn){this.fn=fn;}observe(){}disconnect(){this.disconnected=true;}},
        setTimeout:(fn,delay)=>{const id=++sequence;timers.set(id,{fn,at:now+delay});return id;},clearTimeout:id=>timers.delete(id)};
    vm.runInNewContext(fs.readFileSync(require.resolve('../windows/static/js/channel-picker.js'),'utf8'),sandbox);
    let context={guild:'g',bot:'robot',generation:'one'};
    const picker=new window.KookChannelPicker(select,{getContext:()=>context,...(generic?{label:'播放方式',emptyText:'没有可用的播放方式'}:{watchMembers,fetchMembers:async(id,ctx,signal)=>{calls.push({id,ctx,signal});return loader?loader(id,ctx):{success:true,guild_id:ctx.guild,channel_id:id,members:[{id:'u',name:'User '+id,bot:false}]};}})});
    return {picker,select,calls,document,window,timers,caption,listeners,changes:()=>changes,setContext:value=>{context=value;},
        emit(type,target){for(const fn of listeners[type]||[])fn({target});},
        async tick(ms){now+=ms;const ready=[...timers].filter(([,timer])=>timer.at<=now);for(const [id,timer]of ready){timers.delete(id);timer.fn();}for(let i=0;i<8;i++)await Promise.resolve();},
        async settle(){for(let i=0;i<8;i++)await Promise.resolve();}};
}

test('hover is delayed, read-only, and click alone selects the playback target',async()=>{
    const p=page();p.picker.open();p.picker.rows[1].row.fire('pointerenter');
    await p.tick(249);assert.equal(p.calls.length,0);
    await p.tick(1);assert.equal(p.calls.length,1);assert.match(p.picker.preview.textContent,/User b/);
    assert.equal(p.select.value,'a');assert.equal(p.changes(),0);
    p.picker.rows[1].row.fire('click');assert.equal(p.select.value,'b');assert.equal(p.changes(),1);assert.equal(p.picker.preview.hidden,true);
});

test('leaving before dwell cancels reads; moving into preview keeps it open',async()=>{
    const p=page();p.picker.open();p.picker.rows[0].row.fire('pointerenter');p.picker.rows[0].row.fire('pointerleave');
    await p.tick(300);assert.equal(p.calls.length,0);
    p.picker.rows[0].row.fire('pointerenter');await p.tick(250);
    p.picker.rows[0].row.fire('pointerleave');p.picker.preview.fire('pointerenter');await p.tick(140);
    assert.equal(p.picker.preview.hidden,false);
    p.picker.preview.fire('pointerleave');await p.tick(130);assert.equal(p.picker.preview.hidden,true);
});

test('slow previous-channel results cannot overwrite current preview or reopen a closed menu',async()=>{
    const pending={};const p=page(id=>new Promise(resolve=>{pending[id]=resolve;}));
    p.picker.open();p.picker.activate(0);await p.tick(250);p.picker.activate(1);await p.tick(250);
    pending.b({success:true,guild_id:'g',channel_id:'b',members:[{name:'Latest B'}]});await p.settle();
    pending.a({success:true,guild_id:'g',channel_id:'a',members:[{name:'Stale A'}]});await p.settle();
    assert.match(p.picker.preview.textContent,/Latest B/);assert.doesNotMatch(p.picker.preview.textContent,/Stale A/);
    p.picker.activate(0);await p.tick(250);p.picker.close();pending.a({success:true,guild_id:'g',channel_id:'a',members:[]});await p.settle();
    assert.equal(p.picker.preview.hidden,true);
});

test('context change invalidates a pending response and cannot select an old channel',async()=>{
    let reply;const p=page(()=>new Promise(resolve=>{reply=resolve;}));p.picker.open();p.picker.activate(0);await p.tick(250);
    p.setContext({guild:'other',bot:'another',generation:'two'});p.picker.sync();
    reply({success:true,guild_id:'g',channel_id:'a',members:[{name:'Old'}]});await p.settle();
    p.picker.choose(1);assert.equal(p.changes(),0);assert.equal(p.picker.preview.hidden,true);
});

test('empty room, permission errors and untrusted member markup remain distinct',async()=>{
    const p=page(async()=>{throw new Error('无权读取该频道成员');});p.picker.open();p.picker.activate(0);await p.tick(250);
    assert.match(p.picker.preview.textContent,/无权/);assert.doesNotMatch(p.picker.preview.textContent,/当前没有成员/);
    const empty=page((id,ctx)=>({success:true,guild_id:ctx.guild,channel_id:id,members:[]}));empty.picker.open();empty.picker.activate(0);await empty.tick(250);assert.match(empty.picker.preview.textContent,/当前没有成员/);
    const markup=page((id,ctx)=>({success:true,guild_id:ctx.guild,channel_id:id,members:[{name:'<img onerror=bad()>',bot:true}]}));markup.picker.open();markup.picker.activate(0);await markup.tick(250);assert.match(markup.picker.preview.textContent,/<img onerror=bad\(\)>/);assert.match(markup.picker.preview.textContent,/机器人/);
});

test('an idle open preview never polls members and closing cancels all work',async()=>{
    const p=page();p.picker.open();p.picker.activate(0);await p.tick(250);
    const list=p.picker.preview.querySelector('.channel-members-list');list.scrollTop=12;
    await p.tick(60000);assert.equal(p.calls.length,1);assert.equal(p.picker.preview.querySelector('.channel-members-list'),list);assert.equal(list.scrollTop,12);
    p.picker.close();await p.tick(5000);assert.equal(p.calls.length,1);
});

test('event ready initializes once, burst changes coalesce and closing unsubscribes',async()=>{
    let notify,stopped=0;const p=page(null,(_id,_context,callback)=>{notify=callback;return ()=>stopped++;});
    p.picker.open();p.picker.activate(0);await p.tick(250);assert.equal(p.calls.length,0);
    notify({type:'ready'});await p.tick(150);assert.equal(p.calls.length,1);
    await p.tick(60000);assert.equal(p.calls.length,1);
    notify({type:'changed'});notify({type:'changed'});notify({type:'resync'});await p.tick(150);assert.equal(p.calls.length,2);
    p.picker.close();assert.equal(stopped,1);notify({type:'changed'});await p.tick(5000);assert.equal(p.calls.length,2);
});

test('events during a read trigger one follow-up; obsolete subscriptions cannot update reopened previews',async()=>{
    const notifications=[],pending=[];const p=page(()=>new Promise(resolve=>pending.push(resolve)),(_id,_ctx,notify)=>{notifications.push(notify);return ()=>{};});
    p.picker.open();p.picker.activate(0);await p.tick(250);notifications[0]({type:'ready'});await p.tick(150);
    notifications[0]({type:'changed'});notifications[0]({type:'changed'});
    pending.shift()({success:true,guild_id:'g',channel_id:'a',members:[]});await p.settle();await p.tick(150);assert.equal(p.calls.length,2);
    p.picker.close();p.picker.open();p.picker.activate(0);await p.tick(250);
    notifications[0]({type:'changed'});await p.tick(500);assert.equal(p.calls.length,2);
    notifications[1]({type:'ready'});await p.tick(150);assert.equal(p.calls.length,3);
    notifications[1]({type:'unavailable'});assert.match(p.picker.preview.textContent,/断开/);assert.equal(p.calls[2].signal.aborted,true);
    p.picker.close();
});

test('periodic option status rewrites preserve the open menu, scroll and pending preview',async()=>{
    let reply;const p=page(()=>new Promise(resolve=>{reply=resolve;}));
    p.picker.open();p.picker.activate(0);await p.tick(250);
    const row=p.picker.rows[0].row,signal=p.calls[0].signal;p.picker.menu.scrollTop=36;
    for(let cycle=0;cycle<3;cycle++){
        await p.tick(5000);
        p.select.options[1].textContent='正在播放 · Channel A';p.picker.observer.fn();
        assert.equal(p.picker.opened,true);assert.equal(p.picker.rows[0].row,row);
        assert.equal(p.picker.active,0);assert.equal(p.picker.menu.scrollTop,36);
        assert.equal(signal.aborted,false);assert.equal(p.select.value,'a');assert.equal(p.changes(),0);
    }
    assert.equal(p.picker.trigger.textContent,'正在播放 · Channel A');
    assert.equal(row.children[0].textContent,'正在播放 · Channel A');
    reply({success:true,guild_id:'g',channel_id:'a',members:[{name:'Still current'}]});await p.settle();
    assert.equal(p.picker.preview.hidden,false);assert.match(p.picker.preview.textContent,/Still current/);
});

test('channel renames update visible labels without replacing member rows or resetting hover',async()=>{
    const p=page();p.picker.open();p.picker.activate(0);await p.tick(250);
    const list=p.picker.preview.querySelector('.channel-members-list'),row=p.picker.rows[0].row;
    p.select.options[1].textContent='Renamed';p.select.options[1].dataset.channelName='Renamed';p.picker.observer.fn();
    assert.equal(p.picker.opened,true);assert.equal(p.picker.rows[0].row,row);
    assert.equal(p.picker.preview.querySelector('.channel-members-list'),list);
    assert.match(p.picker.preview.textContent,/Renamed/);assert.equal(p.calls.length,1);
    assert.equal(row.children[1].getAttribute('aria-label'),'查看 Renamed 的成员');
});

test('changed targets and channel topology still invalidate the open menu and preview',async()=>{
    for(const change of [p=>{p.select.value='b';},p=>{p.select.disabled=true;},
        p=>{p.select.children.splice(1,1);},p=>{p.select.children.reverse();},
        p=>p.setContext({guild:'new',bot:'other',generation:'two'})]){
        const p=page();p.picker.open();p.picker.activate(0);await p.tick(250);change(p);p.picker.observer.fn();
        assert.equal(p.picker.opened,false);assert.equal(p.picker.preview.hidden,true);assert.equal(p.changes(),0);
    }
});

test('unrelated pane scrolling preserves menus; moving the selector closes stale positioned popups',async()=>{
    const p=page();p.picker.open();p.picker.activate(0);await p.tick(250);
    p.emit('scroll',p.document.createElement('aside'));
    assert.equal(p.picker.opened,true);assert.equal(p.picker.preview.hidden,false);
    p.picker.trigger.geometry={left:80,right:330,top:30,bottom:72,width:250,height:42};
    p.emit('scroll',p.document);
    assert.equal(p.picker.opened,false);assert.equal(p.picker.preview.hidden,true);
});

test('keyboard selection and touch info preview preserve explicit selection',async()=>{
    const p=page();p.picker.trigger.fire('keydown',{key:'ArrowDown'});await p.tick(250);assert.equal(p.changes(),0);
    p.picker.trigger.fire('keydown',{key:'ArrowDown'});p.picker.trigger.fire('keydown',{key:'Enter'});assert.equal(p.select.value,'b');
    p.picker.open();p.picker.rows[0].row.children[1].fire('click');await p.settle();assert.equal(p.select.value,'b');assert.equal(p.picker.preview.hidden,false);
    p.picker.trigger.fire('keydown',{key:'Escape'});assert.equal(p.picker.menu.hidden,true);
});

test('side preview flips inside viewport and disabled selector cannot open',async()=>{
    const p=page();p.picker.trigger.geometry={left:750,right:890,top:80,bottom:122,width:140,height:42};p.picker.open();p.picker.activate(0);await p.tick(250);
    assert.ok(parseFloat(p.picker.preview.style.left)+parseFloat(p.picker.preview.style.width)<=892);
    p.select.disabled=true;p.picker.sync();p.picker.open();assert.equal(p.picker.menu.hidden,true);
});

test('generic selectors share the menu, survive status sync and never request members',async()=>{
    const p=page(null,null,{generic:true});
    assert.equal(p.picker.trigger.getAttribute('aria-label'),'播放方式');
    assert.equal(p.picker.menu.getAttribute('aria-label'),'选择播放方式');
    p.picker.open();p.picker.rows[1].row.fire('pointerenter');
    assert.equal(p.picker.rows[1].info,null);assert.equal(p.timers.size,0);
    const row=p.picker.rows[1].row;p.picker.menu.scrollTop=20;
    p.select.options[2].textContent='<本机音频设备>';p.picker.observer.fn();
    await p.tick(60000);
    assert.equal(p.picker.opened,true);assert.equal(p.picker.rows[1].row,row);
    assert.equal(p.picker.menu.scrollTop,20);assert.equal(p.calls.length,0);
    assert.equal(row.textContent,'<本机音频设备>');assert.equal(p.picker.preview.hidden,true);
    p.picker.trigger.fire('keydown',{key:' '});
    assert.equal(p.select.value,'b');assert.equal(p.changes(),1);assert.equal(p.picker.opened,false);
    p.select.replaceChildren();p.picker.open();
    assert.match(p.picker.menu.textContent,/没有可用的播放方式/);
});

test('destroying a page selector restores its source and releases all global listeners',()=>{
    const p=page(null,null,{generic:true});
    assert.equal(p.caption.htmlFor,p.picker.uid);p.picker.open();
    p.picker.destroy();
    assert.equal(p.picker.observer.disconnected,true);assert.equal(p.picker.opened,false);
    assert.equal(p.document.body.children.length,0);assert.equal(p.timers.size,0);
    assert.equal(p.select.hidden,false);assert.equal(p.select.getAttribute('aria-hidden'),null);
    assert.equal(p.select.className,'');assert.equal(p.caption.htmlFor,p.select.id);
    assert.equal(p.select.events.change.length,1);
    assert.ok(Object.values(p.listeners).every(list=>list.length===0));
});
