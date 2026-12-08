/* User-level Cloud storage never uses the selected Bot's Relay. */
(() => {
    'use strict';
    const favorites=new window.KookFavorites({
        call:(action,value)=>action==='list'?requestJSON('/api/me/favorites?'+new URLSearchParams(value),{cache:'no-store'}):requestJSON('/api/me/favorites'+(action==='remove'?'/'+encodeURIComponent(value.id):''),{method:action==='remove'?'DELETE':'POST',headers:{'Content-Type':'application/json'},...(action==='add'?{body:JSON.stringify(value)}:{})}),
        play:song=>addSongToPlaylist({id:song.source_id,name:song.name,artist:song.artist,platform:song.platform,page:song.page},document.createElement('button')),
        notify:showSuccess,confirm:async text=>window.confirm(text)
    });
    let signature='';
    favorites.showing=false;
    favorites.open=()=>{favorites.showing=true;setVisible('cloud-favorites-view',true);setVisible('music-search-form',false);setVisible('search-results',false);favorites.view(document.getElementById('cloud-favorites-view'));updateTargetUI();};
    favorites.close=()=>{favorites.showing=false;setVisible('cloud-favorites-view',false);setVisible('music-search-form',true);};
    favorites.now=song=>{const host=document.getElementById('current-favorite');if(!host)return;const next=JSON.stringify(song?[song.platform,song.source_id,song.page,song.name,song.artist]:null);if(next!==signature){signature=next;host.replaceChildren(...(song?[favorites.button(song)]:[]));}};
    window.KookCloudFavorites=favorites;
    document.addEventListener('DOMContentLoaded',()=>{favorites.refresh().catch(()=>{});});
})();
