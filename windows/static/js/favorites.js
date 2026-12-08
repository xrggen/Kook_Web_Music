/* Personal collections shared by Cloud Web and the native Windows renderer. */
(() => {
    'use strict';
    const names={wy:'网易云',qq:'QQ 音乐',bili:'Bilibili'};
    function entry(row){
        const platform=row?.platform,source=row?.source_id||row?.song_id,page=row?.page??1;
        const patterns={wy:/^[0-9]{1,32}$/,qq:/^[A-Za-z0-9]{1,64}$/,bili:/^BV[A-Za-z0-9]{10}$/};
        if(!patterns[platform]||typeof source!=='string'||!patterns[platform].test(source)||!Number.isInteger(page)||page<1||page>10000||(platform!=='bili'&&page!==1))return null;
        return {platform,source_id:source,page,name:String(row.name||source).slice(0,256),artist:String(row.artist||'').slice(0,256)};
    }
    const key=row=>row?`${row.platform}:${row.source_id}:${row.page}`:'';
    function node(tag,cls,text){const el=document.createElement(tag);if(cls)el.className=cls;if(text!==undefined)el.textContent=text;return el;}
    class Favorites {
        constructor({call,play,notify,confirm,files=false}){Object.assign(this,{call,play,notify,confirm,files});this.keys={};this.buttons=new Set();this.query={page:1,keyword:'',platform:''};this.sequence=0;}
        async action(action,data={}){const response=await this.call(action,data);if(response?.ok===false||response?.success===false)throw new Error(response.error||'收藏操作未完成');return response?.data||response;}
        async refresh(){const generation=++this.sequence;const data=await this.action('list',this.query);if(generation!==this.sequence)return;this.keys=data.keys||{};this.data=data;this.updateStars();if(this.root?.isConnected)this.render();}
        updateStars(){for(const button of this.buttons){if(!button.isConnected){this.buttons.delete(button);continue;}const saved=!!this.keys[button.dataset.favoriteKey];button.textContent=saved?'★ 已收藏':'☆ 收藏';button.classList.toggle('is-saved',saved);button.setAttribute('aria-pressed',String(saved));button.title=saved?'取消收藏':'添加到收藏';}}
        button(row){
            if(this.buttons.size>1000)for(const old of this.buttons)if(!old.isConnected)this.buttons.delete(old);
            const value=entry(row),button=node('button','favorite-star subtle');button.type='button';
            if(!value){button.textContent='☆';button.disabled=true;button.title='来源信息不完整，暂不能收藏';button.setAttribute('aria-label',button.title);return button;}
            const saved=!!this.keys[key(value)];button.dataset.favoriteKey=key(value);button.textContent=saved?'★ 已收藏':'☆ 收藏';button.title=saved?'取消收藏':'添加到收藏';button.classList.toggle('is-saved',saved);button.setAttribute('aria-pressed',String(saved));this.buttons.add(button);
            button.addEventListener('click',async()=>{if(button.disabled)return;button.disabled=true;try{const id=this.keys[key(value)];await this.action(id?'remove':'add',id?{id}:value);await this.refresh();this.notify(id?'已取消收藏':'已添加到收藏');}catch(e){this.notify(e.message);}finally{button.disabled=false;}});return button;
        }
        view(root){this.root=root;root.replaceChildren(node('p','favorites-message','正在读取收藏…'));this.refresh().catch(e=>{if(this.root===root&&root.isConnected)root.replaceChildren(node('p','favorites-message',e.message));});}
        control(text,action){const button=node('button','favorite-control subtle',text);button.type='button';button.addEventListener('click',async()=>{button.disabled=true;try{await action();}catch(e){this.notify(e.message);}finally{button.disabled=false;}});return button;}
        async importFile(){
            const result=await this.action('import');if(result.cancelled)return;
            const details=result.invalid.slice(0,5).map(row=>`第 ${row.row} 项：${row.error}`).join('\n');
            const yes=await this.confirm(`导入预览：新增 ${result.added} 首，重复 ${result.duplicates} 首，无效 ${result.invalid.length} 首。\n${details}\n确认合并有效条目？`);
            const done=await this.action(yes?'import.confirm':'import.cancel',{handle:result.handle});
            if(yes){await this.refresh();this.notify(`已导入 ${done.added} 首收藏`);}
        }
        render(){
            const root=this.root,data=this.data;root.replaceChildren();
            const head=node('div','favorites-toolbar');head.append(node('strong','',`我的收藏 · ${data.total} 首`));
            if(this.files)head.append(this.control('导入收藏夹',()=>this.importFile()),this.control('导出收藏夹',async()=>{const result=await this.action('export');if(!result.cancelled)this.notify(`已导出 ${result.count} 首收藏`);}));root.append(head);
            const filters=node('div','favorites-filters');
            for(const [platform,name] of Object.entries({'':'全部',...names})){const button=this.control(name,async()=>{this.query.platform=platform;this.query.page=1;await this.refresh();});button.classList.toggle('active',this.query.platform===platform);button.setAttribute('aria-pressed',String(this.query.platform===platform));filters.append(button);}root.append(filters);
            const form=node('form','favorites-search'),input=node('input');input.type='search';input.placeholder='搜索收藏的歌曲或歌手';input.setAttribute('aria-label','搜索收藏');input.maxLength=200;input.value=this.query.keyword;
            const submit=node('button','favorite-control subtle','筛选');submit.type='submit';form.append(input,submit);form.addEventListener('submit',async e=>{e.preventDefault();this.query.keyword=input.value.trim();this.query.page=1;submit.disabled=true;try{await this.refresh();}catch(error){this.notify(error.message);}finally{submit.disabled=false;}});root.append(form);
            const list=node('div','favorites-list');root.append(list);
            if(!data.items.length)list.append(node('p','favorites-message',this.query.keyword||this.query.platform?'当前筛选没有收藏':'还没有收藏，点击歌曲旁的星标即可添加'));
            for(const row of data.items){const item=node('div','favorite-row'),copy=node('div','favorite-copy');copy.append(node('strong','',row.name),node('span','favorite-artist',row.artist||'未知歌手'));
                item.append(copy,node('span','favorite-platform',names[row.platform]+(row.platform==='bili'&&row.page>1?' · P'+row.page:'')),this.control('点播',()=>this.play(row)),this.button(row));list.append(item);}
            const footer=node('div','favorites-pagination'),previous=this.control('上一页',async()=>{this.query.page=data.page-1;await this.refresh();}),next=this.control('下一页',async()=>{this.query.page=data.page+1;await this.refresh();});previous.disabled=data.page<=1;next.disabled=data.page>=data.pages;footer.append(previous,node('span','',`${data.page} / ${data.pages}`),next);root.append(footer);
        }
    }
    window.KookFavorites=Favorites;window.KookFavoriteEntry=entry;
})();
