/* Event transport only: no periodic member queries and no credentials in URLs. */
(function(root){
    'use strict';
    const protocol='kook-members-v1';
    root.KookMemberEvents={subscribe(channel,context,notify){
        if(!context.bot){
            const query=new URLSearchParams({guild_id:context.guild,channel_id:channel});
            const source=new EventSource('/api/channels/members/events?'+query);
            source.onmessage=event=>{try{const data=JSON.parse(event.data);if(data.guild_id===context.guild&&data.channel_id===channel)notify(data);}catch{notify({type:'error'});source.close();}};
            source.onerror=()=>notify({type:'unavailable'});
            return ()=>source.close();
        }
        let stopped=false,socket=null,retry=null,attempt=0,controller=null;
        const target={bot_id:context.bot,guild_id:context.guild,channel_id:channel};
        const report=type=>{if(!stopped)notify({type,...target});};
        async function connect(){
            controller=new AbortController();
            try{
                const response=await fetch('/api/channels/members/subscribe',{method:'POST',cache:'no-store',signal:controller.signal,
                    headers:{'Content-Type':'application/json'},body:JSON.stringify({guild_id:context.guild,channel_id:channel})});
                const body=await response.json();
                if(stopped)return;
                if(!response.ok||body.success!==true)throw Object.assign(new Error('成员实时更新暂不可用'),{permanent:[401,403,404,428].includes(response.status)});
                if(body.protocol!==protocol||body.path!=='/client/v1/member-events'||!/^[A-Za-z0-9_-]{43}$/.test(body.ticket))throw Object.assign(new Error('成员事件协议不匹配'),{permanent:true});
                const url=new URL(body.path,location.href);url.protocol=url.protocol==='https:'?'wss:':'ws:';
                socket=new WebSocket(url.href);
                socket.onopen=()=>{if(stopped){socket.close();return;}socket.send(JSON.stringify({type:'subscribe',protocol,ticket:body.ticket}));body.ticket='';};
                socket.onmessage=event=>{
                    if(stopped)return;
                    try{
                        if(typeof event.data!=='string'||event.data.length>4096)throw new Error();
                        const data=JSON.parse(event.data);
                        if(data.protocol!==protocol||Object.keys(target).some(key=>data[key]!==target[key])||!['ready','changed','resync','unavailable','error'].includes(data.type))throw new Error();
                        if(data.type==='ready')attempt=0;
                        notify(data);
                    }catch{report('error');stopped=true;socket.close();}
                };
                socket.onclose=event=>{if(stopped)return;if(event.code===4003){report('error');stopped=true;return;}report('unavailable');retry=setTimeout(connect,Math.min(15000,1000*2**Math.min(attempt++,4)));};
            }catch(error){
                if(stopped)return;
                report('error');
                if(!error.permanent)retry=setTimeout(connect,Math.min(15000,1000*2**Math.min(attempt++,4)));
            }
        }
        connect();
        return ()=>{stopped=true;clearTimeout(retry);controller?.abort();socket?.close();};
    }};
})(window);
