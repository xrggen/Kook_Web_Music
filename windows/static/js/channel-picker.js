/* Shared Cloud/WebView2 channel picker. Hover never changes the playback target. */
(function (root) {
    'use strict';
    let instance = 0;
    class ChannelPicker {
        constructor(select, {getContext = () => ({}), fetchMembers, watchMembers, label, emptyText = '没有可用的语音频道'} = {}) {
            this.select = select; this.getContext = getContext; this.fetchMembers = fetchMembers;
            this.watchMembers = watchMembers;
            this.membersEnabled = typeof fetchMembers === 'function'; this.emptyText = emptyText;
            this.label = label || select.getAttribute('aria-label') || (this.membersEnabled ? '语音频道' : '选择选项');
            this.original = {hidden: select.hidden, tabIndex: select.tabIndex, ariaHidden: select.getAttribute('aria-hidden'), className: select.className};
            this.labels = [];
            this.serial = 0; this.rows = []; this.active = -1; this.opened = false;
            this.uid = 'channel-picker-' + (++instance);
            this.trigger = this.el('button', 'channel-picker-trigger ' + select.className);
            this.trigger.type = 'button'; this.trigger.id = this.uid;
            this.trigger.setAttribute('role', 'combobox');
            this.trigger.setAttribute('aria-label', this.label);
            this.trigger.setAttribute('aria-haspopup', 'listbox'); this.trigger.setAttribute('aria-expanded', 'false');
            this.menu = this.el('div', 'channel-picker-menu'); this.menu.id = this.uid + '-menu';
            this.menu.setAttribute('role', 'listbox'); this.menu.setAttribute('aria-label', '选择' + this.label);
            this.trigger.setAttribute('aria-controls', this.menu.id);
            this.preview = this.el('div', 'channel-members-preview');
            this.preview.id = this.uid + '-members'; this.preview.setAttribute('role', 'region');
            this.preview.setAttribute('aria-label', '频道成员预览');
            this.preview.setAttribute('aria-live', 'polite');
            this.menu.hidden = this.preview.hidden = true;
            select.hidden = true; select.setAttribute('aria-hidden', 'true'); select.tabIndex = -1;
            select.classList.add('channel-picker-source');
            select.after(this.trigger); document.body.append(this.menu, this.preview);
            for (const label of document.querySelectorAll('label')) {
                if (label.htmlFor === select.id) { this.labels.push(label); label.htmlFor = this.trigger.id; }
            }
            this.trigger.addEventListener('click', () => this.opened ? this.close() : this.open());
            this.trigger.addEventListener('keydown', event => this.key(event));
            this.menu.addEventListener('keydown', event => this.key(event));
            this.changed = () => this.sync(); select.addEventListener('change', this.changed);
            this.observer = new MutationObserver(() => this.sync());
            this.observer.observe(select, {childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ['disabled', 'value', 'data-channel-name']});
            this.preview.addEventListener('pointerenter', () => clearTimeout(this.hideTimer));
            this.preview.addEventListener('pointerleave', () => this.scheduleHide());
            this.outside = event => {
                if (![this.trigger, this.menu, this.preview].some(el => el.contains(event.target))) this.close();
            };
            this.scrolled = event => {
                if (!this.opened) return;
                if (this.preview.contains(event.target)) return;
                if (this.menu.contains(event.target)) {
                    this.hidePreview();
                    if (this.membersEnabled && this.keyboardNavigation && this.active >= 0) this.hoverTimer = setTimeout(() => this.showPreview(this.active), 250);
                } else {
                    const rect = this.trigger.getBoundingClientRect();
                    if (['left', 'right', 'top', 'bottom'].some(edge => Math.abs(rect[edge]-this.anchorRect[edge]) > 1)) this.close();
                }
            };
            document.addEventListener('pointerdown', this.outside);
            document.addEventListener('scroll', this.scrolled, true);
            this.resized = () => this.close(); this.pageHidden = () => this.close();
            this.visibilityChanged = () => { if (document.hidden) this.close(); };
            window.addEventListener('resize', this.resized);
            window.addEventListener('pagehide', this.pageHidden);
            document.addEventListener('visibilitychange', this.visibilityChanged);
            this.sync();
        }
        el(tag, cls, text) {
            const element = document.createElement(tag); if (cls) element.className = cls;
            if (text !== undefined) element.textContent = text;
            return element;
        }
        context() { return this.getContext() || {}; }
        contextKey() { return JSON.stringify(this.context()); }
        availableOptions() { return Array.from(this.select.options).filter(option => option.value && !option.disabled); }
        sync() {
            this.trigger.disabled = this.select.disabled;
            const selected = Array.from(this.select.options).find(option => option.value === this.select.value);
            const label = selected?.textContent || '选择' + this.label;
            if (this.trigger.textContent !== label) this.trigger.textContent = label;
            if (!this.opened) return;
            const options = this.availableOptions();
            if (this.select.disabled || this.openContext !== this.contextKey() || this.openValue !== this.select.value ||
                    options.length !== this.rows.length || options.some((option, index) => option.value !== this.rows[index].id)) {
                this.close(); return;
            }
            // Playback polls may rewrite option text. Update labels in place so
            // hovering, keyboard position, member reads and scrolling survive.
            options.forEach((option, index) => {
                const item = this.rows[index];
                if (item.label.textContent !== option.textContent) item.label.textContent = option.textContent;
                item.info?.setAttribute('aria-label', '查看 ' + option.textContent + ' 的成员');
                item.name = option.dataset.channelName || option.textContent;
                if (index === this.active && !this.preview.hidden) {
                    const heading = this.preview.querySelector('.channel-members-heading');
                    if (heading && heading.textContent !== item.name) heading.textContent = item.name;
                }
            });
        }
        open() {
            if (this.trigger.disabled) return;
            this.opened = true; this.openContext = this.contextKey(); this.openValue = this.select.value;
            this.menu.replaceChildren(); this.rows = [];
            const options = this.availableOptions();
            for (const [index, option] of options.entries()) {
                const row = this.el('div', 'channel-picker-option'); row.id = this.uid + '-option-' + index;
                row.tabIndex = -1; row.setAttribute('role', 'option');
                row.setAttribute('aria-selected', String(option.value === this.select.value));
                const label = this.el('span', 'channel-picker-name', option.textContent); row.append(label);
                let info = null;
                if (this.membersEnabled) {
                    info = this.el('button', 'channel-picker-info', 'ⓘ'); info.type = 'button';
                    info.tabIndex = -1; info.setAttribute('aria-label', '查看 ' + option.textContent + ' 的成员');
                    info.addEventListener('click', event => {
                        event.stopPropagation(); this.activate(index, false); this.showPreview(index);
                    });
                    row.append(info);
                }
                row.addEventListener('pointerenter', event => { this.keyboardNavigation = false; if (event.pointerType !== 'touch') this.activate(index); });
                row.addEventListener('pointerleave', () => this.scheduleHide());
                row.addEventListener('focus', () => this.activate(index));
                row.addEventListener('click', () => this.choose(index));
                this.rows.push({row, label, info, id: option.value, name: option.dataset.channelName || option.textContent});
                this.menu.append(row);
            }
            if (!options.length) this.menu.append(this.el('div', 'channel-members-message', this.emptyText));
            this.menu.hidden = false; this.trigger.setAttribute('aria-expanded', 'true');
            const rect = this.trigger.getBoundingClientRect();
            this.anchorRect = rect;
            this.menu.style.width = Math.min(Math.max(rect.width, 240), window.innerWidth - 16) + 'px';
            this.menu.style.left = Math.max(8, Math.min(rect.left, window.innerWidth-this.menu.offsetWidth-8)) + 'px';
            const below = window.innerHeight-rect.bottom-12;
            const above = rect.top-12;
            const upwards = below < 150 && above > below;
            this.menu.style.maxHeight = Math.max(80, Math.min(350, upwards ? above : below)) + 'px';
            this.menu.style.top = (upwards ? Math.max(8, rect.top-this.menu.offsetHeight-6) : rect.bottom+6) + 'px';
            this.active = -1;
        }
        activate(index, preview = true) {
            if (!this.opened || !this.rows[index]) return;
            clearTimeout(this.hoverTimer); clearTimeout(this.hideTimer);
            if (index !== this.active) this.hidePreview();
            this.active = index;
            this.rows.forEach((item, i) => item.row.classList.toggle('is-hovered', i === index));
            this.trigger.setAttribute('aria-activedescendant', this.rows[index].row.id);
            if (preview && this.membersEnabled) this.hoverTimer = setTimeout(() => this.showPreview(index), 250);
        }
        scheduleHide() {
            if (!this.membersEnabled) return;
            clearTimeout(this.hoverTimer); clearTimeout(this.hideTimer);
            this.hideTimer = setTimeout(() => this.hidePreview(), 130);
        }
        hidePreview() {
            ++this.serial; clearTimeout(this.hoverTimer); clearTimeout(this.refreshTimer);
            this.stopWatching?.(); this.stopWatching = null; this.watching = null; this.reading = false; this.dirty = false;
            this.watchEpoch = (this.watchEpoch || 0)+1;
            this.controller?.abort(); this.controller = null; this.preview.hidden = true;
            this.memberSignature = '';
        }
        close() {
            this.opened = false; clearTimeout(this.hideTimer); this.hidePreview();
            this.menu.hidden = true; this.trigger.setAttribute('aria-expanded', 'false');
            this.trigger.removeAttribute('aria-activedescendant'); this.trigger.removeAttribute('aria-describedby');
        }
        destroy() {
            this.close(); this.observer.disconnect();
            this.select.removeEventListener('change', this.changed);
            document.removeEventListener('pointerdown', this.outside);
            document.removeEventListener('scroll', this.scrolled, true);
            document.removeEventListener('visibilitychange', this.visibilityChanged);
            window.removeEventListener('resize', this.resized); window.removeEventListener('pagehide', this.pageHidden);
            this.menu.remove(); this.preview.remove(); this.trigger.remove();
            this.select.hidden = this.original.hidden; this.select.tabIndex = this.original.tabIndex;
            this.select.className = this.original.className;
            if (this.original.ariaHidden === null) this.select.removeAttribute('aria-hidden');
            else this.select.setAttribute('aria-hidden', this.original.ariaHidden);
            this.labels.forEach(label => { if (label.htmlFor === this.uid) label.htmlFor = this.select.id; });
        }
        choose(index) {
            const item = this.rows[index];
            if (!item || !this.opened || this.openContext !== this.contextKey()) { this.close(); return; }
            this.select.value = item.id; this.close(); this.sync();
            this.select.dispatchEvent(new Event('change', {bubbles: true})); this.trigger.focus();
        }
        key(event) {
            if (event.key === 'Escape') { this.close(); this.trigger.focus(); return; }
            if (event.key === 'Tab') { this.close(); return; }
            if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
                this.keyboardNavigation = true;
                event.preventDefault(); if (!this.opened) this.open();
                if (!this.rows.length) return;
                const next = this.active < 0 ? (event.key === 'ArrowDown' ? 0 : this.rows.length-1)
                    : (this.active+(event.key === 'ArrowDown' ? 1 : -1)+this.rows.length)%this.rows.length;
                this.activate(next); this.rows[next].row.scrollIntoView({block: 'nearest'}); return;
            }
            if ((event.key === 'Enter' || event.key === ' ') && this.opened && this.active >= 0) { event.preventDefault(); this.choose(this.active); }
        }
        positionPreview(row) {
            const rect = row.getBoundingClientRect(), width = Math.min(280, window.innerWidth-16);
            this.preview.style.width = width + 'px';
            let left = this.menu.getBoundingClientRect().right+8;
            if (left+width > window.innerWidth-8) left = this.menu.getBoundingClientRect().left-width-8;
            this.preview.style.left = Math.max(8, Math.min(left, window.innerWidth-width-8)) + 'px';
            this.preview.style.top = Math.max(8, Math.min(rect.top, window.innerHeight-this.preview.offsetHeight-8)) + 'px';
        }
        async showPreview(index, quiet = false) {
            if (!this.membersEnabled) return;
            clearTimeout(this.hoverTimer); clearTimeout(this.refreshTimer); clearTimeout(this.hideTimer);
            if (!this.opened || index !== this.active || this.openContext !== this.contextKey()) return;
            if (this.watchMembers && this.watching !== index) {
                this.watching = index;
                const epoch = this.watchEpoch = (this.watchEpoch || 0)+1;
                this.preview.replaceChildren(this.el('strong','channel-members-heading',this.rows[index].name),this.el('div','channel-members-message','正在连接成员事件…'));
                this.preview.hidden = false; this.positionPreview(this.rows[index].row);
                this.stopWatching = this.watchMembers(this.rows[index].id,this.context(),notice=>{
                    if (!this.opened || this.watchEpoch !== epoch || this.watching !== index || index !== this.active || this.openContext !== this.contextKey()) return;
                    if (['ready','changed','resync'].includes(notice.type)) {
                        this.dirty = true;
                        if (!this.reading) { clearTimeout(this.refreshTimer); this.refreshTimer = setTimeout(()=>this.showPreview(index,true),150); }
                    } else {
                        this.controller?.abort(); ++this.serial; this.reading = false; this.dirty = false;
                        this.preview.replaceChildren(this.el('strong','channel-members-heading',this.rows[index].name),
                            this.el('div','channel-members-message is-error',notice.type==='unavailable'?'成员连接已断开，名单暂不可用':'成员实时更新不可用，请重新打开'));
                        this.memberSignature = ''; this.positionPreview(this.rows[index].row);
                    }
                });
                return;
            }
            if (this.reading) { this.dirty = true; return; }
            this.reading = true; this.dirty = false;
            this.controller?.abort(); this.controller = new AbortController();
            const requestId = ++this.serial, item = this.rows[index], context = this.context();
            const current = () => this.opened && index === this.active && requestId === this.serial && this.openContext === this.contextKey();
            if (!quiet || this.preview.hidden) {
                this.memberSignature = '';
                this.preview.replaceChildren(this.el('strong', 'channel-members-heading', item.name),
                    this.el('div', 'channel-members-message', '正在读取频道成员…'));
            }
            this.preview.hidden = false; this.positionPreview(item.row);
            this.trigger.setAttribute('aria-describedby', this.preview.id);
            try {
                const data = await this.fetchMembers(item.id, context, this.controller.signal);
                if (!current()) return;
                if (data?.success !== true || data.channel_id !== item.id || data.guild_id !== context.guild || !Array.isArray(data.members) || data.members.length > 1000) {
                    throw new Error(data?.error || '频道成员响应无效');
                }
                const signature = JSON.stringify(data.members);
                if (signature !== this.memberSignature) {
                const count = data.members.length;
                const scroll = this.preview.querySelector('.channel-members-list')?.scrollTop || 0;
                this.preview.replaceChildren(this.el('strong', 'channel-members-heading', item.name),
                    this.el('div', 'channel-members-count', count + ' 位成员'));
                const list = this.el('div', 'channel-members-list'); list.setAttribute('role', 'list');
                for (const member of data.members) {
                    const row = this.el('div', 'channel-member'); row.setAttribute('role', 'listitem');
                    const avatar = this.el('span', 'channel-member-avatar', String(member.name || '?').slice(0, 1));
                    if (typeof member.avatar === 'string' && /^https:\/\/img\.(?:kookapp|kaiheila)\.cn\//.test(member.avatar)) {
                        const image = this.el('img'); image.alt = ''; image.src = member.avatar; image.referrerPolicy = 'no-referrer';
                        image.addEventListener('error', () => image.remove()); avatar.append(image);
                    }
                    row.append(avatar, this.el('span', 'channel-member-name', member.name || '未知用户'));
                    if (member.bot === true) row.append(this.el('span', 'channel-member-badge', '机器人'));
                    list.append(row);
                }
                if (!count) list.append(this.el('div', 'channel-members-message', '当前没有成员'));
                list.scrollTop = scroll;
                this.preview.append(list); this.memberSignature = signature; this.positionPreview(item.row);
                }
            } catch (error) {
                if (!current()) return;
                this.memberSignature = '';
                this.preview.replaceChildren(this.el('strong', 'channel-members-heading', item.name),
                    this.el('div', 'channel-members-message is-error', error.message || '暂时无法读取频道成员'));
                this.positionPreview(item.row);
            }
            if (current()) {
                this.reading = false;
                if (this.dirty) this.refreshTimer = setTimeout(() => this.showPreview(index,true),150);
            }
        }
    }
    root.KookChannelPicker = ChannelPicker;
    if (typeof module === 'object' && module.exports) module.exports = ChannelPicker;
})(typeof window === 'object' ? window : globalThis);
