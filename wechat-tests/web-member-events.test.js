'use strict';
const {test}=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
function transport(ticketReply={success:true,protocol:'kook-members-v1',ticket:'s'.repeat(43),path:'/client/v1/member-events'}){
    const sockets=[],calls=[],timers=new Map(),notices=[];let sequence=0;
    class Socket{constructor(url){this.url=url;sockets.push(this);}send(raw){this.sent=JSON.parse(raw);}close(){this.closed=true;}}
    const context={URL,AbortController,location:{href:'https://cloud.test:28443/dashboard'},WebSocket:Socket,
        async fetch(path,options){calls.push({path,options});return {ok:true,status:200,json:async()=>({...ticketReply})};},
        setTimeout:(fn,delay)=>{const id=++sequence;timers.set(id,{fn,delay});return id;},clearTimeout:id=>timers.delete(id)};
    context.window=context;vm.runInNewContext(fs.readFileSync(require.resolve('../windows/static/js/member-events.js'),'utf8'),context);
    const stop=context.KookMemberEvents.subscribe('channel',{guild:'guild',bot:'bot'},notice=>notices.push(notice));
    return {sockets,calls,timers,notices,stop,async settle(){for(let i=0;i<8;i++)await Promise.resolve();}};
}
test('web member stream authenticates once without tickets in URLs and never queries a member list',async()=>{
    const p=transport();await p.settle();const socket=p.sockets[0];socket.onopen();
    assert.equal(socket.url,'wss://cloud.test:28443/client/v1/member-events');assert.equal(socket.sent.ticket,'s'.repeat(43));
    socket.onmessage({data:JSON.stringify({protocol:'kook-members-v1',type:'ready',bot_id:'bot',guild_id:'guild',channel_id:'channel'})});
    assert.equal(p.notices[0].type,'ready');assert.equal(p.calls.length,1);assert.equal(p.timers.size,0);p.stop();assert.equal(socket.closed,true);
});
test('foreign frames are rejected; closing prevents retries and late reconnects',async()=>{
    const p=transport();await p.settle();p.sockets[0].onmessage({data:JSON.stringify({protocol:'kook-members-v1',type:'changed',bot_id:'foreign',guild_id:'guild',channel_id:'channel'})});
    assert.equal(p.notices[0].type,'error');assert.equal(p.sockets[0].closed,true);
    p.sockets[0].onclose({code:1006});assert.equal(p.timers.size,0);
    const retry=transport();await retry.settle();retry.sockets[0].onclose({code:1006});assert.equal(retry.timers.size,1);retry.stop();assert.equal(retry.timers.size,0);
});
test('unexpected stream destinations and authorization failures never create a socket',async()=>{
    const p=transport({success:true,protocol:'kook-members-v1',ticket:'s'.repeat(43),path:'https://foreign.invalid/events'});await p.settle();
    assert.equal(p.sockets.length,0);assert.equal(p.timers.size,0);assert.equal(p.notices[0].type,'error');p.stop();
});
