'use strict'

const config = require('../config')
const PROTOCOL = 'kook-members-v1'
const PATH = '/client/v1/member-events'

function watchMembers(api, wxApi, target, onView, options = {}) {
  const later = options.setTimeout || setTimeout
  const cancelTimer = options.clearTimeout || clearTimeout
  let stopped = false, socket = null, reconnect = null, merge = null, opening = null, reading = null, handshake = null
  let connection = 0, attempt = 0, revision = -1, dirty = false, readBusy = false, ready = false, refreshing = false

  function view(patch) { if (!stopped) onView(patch) }
  function scheduleRead() {
    if (!ready || stopped) return
    dirty = true
    if (readBusy || merge) return
    merge = later(async () => {
      merge = null
      if (stopped || !ready) return
      dirty = false
      readBusy = true
      const current = connection
      try {
        const body = await api.members(target, { onCancel: cancel => { reading = cancel } })
        if (stopped || current !== connection) return
        if (body.guild_id !== target.guild_id || body.channel_id !== target.channel_id || !Array.isArray(body.members)) {
          throw new Error('成员快照与当前频道不一致')
        }
        view({ members: body.members, memberState: 'live', memberError: '' })
      } catch (error) {
        if (!stopped && current === connection && error.code !== 'CANCELLED') {
          view({ memberState: 'stale', memberError: error.message || '成员读取失败，请重新打开面板' })
        }
      } finally {
        reading = null
        readBusy = false
        if (dirty) scheduleRead()
      }
    }, 100)
  }

  function disconnect() {
    ready = false
    connection += 1
    reading?.(); reading = null
    opening?.(); opening = null
    if (merge) cancelTimer(merge)
    if (handshake) cancelTimer(handshake)
    handshake = null
    merge = null; dirty = false
    const previous = socket
    socket = null
    try { previous?.close({ code: 1000, reason: 'panel closed' }) } catch {}
  }

  function retry(message, permanent = false) {
    if (stopped || reconnect) return
    disconnect()
    view({ memberState: 'stale', memberError: message })
    if (permanent) return
    reconnect = later(() => { reconnect = null; open() }, Math.min(15000, 1000 * 2 ** Math.min(attempt++, 4)))
  }

  async function refreshContext(current) {
    if (refreshing) return
    refreshing = true
    ready = false
    try {
      const result = await api.discoverBots()
      if (stopped || current !== connection) return
      const bot = result.bots.find(row => row.bot_id === target.bot_id)
      if (!bot || result.selected !== target.bot_id) {
        retry('当前机器人授权已变化，请重新选择', true); return
      }
      view({ memberBot: bot })
      retry('机器人已重新连接，正在校准成员名单')
    } catch (error) {
      if (!stopped && current === connection) retry('暂无法确认机器人状态，正在重连',
        ['UNAUTHORIZED', 'FORBIDDEN', 'PASSWORD_REQUIRED'].includes(error.code))
    } finally { refreshing = false }
  }

  async function open() {
    if (stopped) return
    const current = ++connection
    view({ memberState: 'connecting', memberError: '' })
    let ticket = ''
    try {
      const invitation = await api.subscribeMembers(target, { onCancel: cancel => { opening = cancel } })
      opening = null
      if (stopped || current !== connection) return
      if (invitation.protocol !== PROTOCOL || invitation.path !== PATH || typeof invitation.ticket !== 'string' ||
          !/^[A-Za-z0-9_-]{16,512}$/.test(invitation.ticket) || !config.apiBaseUrl.startsWith('https://')) {
        throw Object.assign(new Error('成员实时协议不匹配，请更新服务端'), { code: 'PROTOCOL_MISMATCH' })
      }
      ticket = invitation.ticket
      const task = wxApi.connectSocket({ url: config.apiBaseUrl.replace(/^https:/, 'wss:') + PATH,
        timeout: 15000, success() {}, fail() { if (current === connection) retry('实时连接失败，正在重连') } })
      socket = task
      handshake = later(() => { if (current === connection) retry('成员连接等待超时，正在重连') }, 15000)
      task.onOpen(() => {
        if (stopped || current !== connection) return
        task.send({ data: JSON.stringify({ type: 'subscribe', protocol: PROTOCOL, ticket }),
          fail: () => { if (current === connection) retry('成员订阅失败，正在重连') } })
        ticket = ''
      })
      task.onMessage(event => {
        if (stopped || current !== connection || typeof event.data !== 'string' || event.data.length > 16384) return
        let frame
        try { frame = JSON.parse(event.data) } catch { retry('成员事件格式无效', true); return }
        if (frame.protocol !== PROTOCOL || frame.bot_id !== target.bot_id ||
            frame.guild_id !== target.guild_id || frame.channel_id !== target.channel_id) return
        if (frame.type === 'error') {
          retry('成员订阅已失效，请重新打开面板', true); return
        }
        if (frame.type === 'unavailable') {
          retry('机器人暂不可用，成员名单待校准'); return
        }
        if (!['ready', 'changed', 'resync'].includes(frame.type)) return
        const bot = api.botContext()
        if (frame.service_generation !== bot?.service_generation || frame.connection_epoch !== bot?.connection_epoch) {
          refreshContext(current); return
        }
        if (!Number.isSafeInteger(frame.revision) || frame.revision < 0) return
        if (frame.type === 'ready') {
          if (handshake) cancelTimer(handshake)
          handshake = null
          ready = true; attempt = 0; revision = frame.revision; scheduleRead()
        } else if (ready && (frame.type === 'resync' || frame.revision > revision)) {
          revision = Math.max(revision, frame.revision); scheduleRead()
        }
      })
      task.onError(() => { if (current === connection) retry('成员实时连接中断，正在重连') })
      task.onClose(() => { if (current === connection) retry('成员实时连接已断开，正在重连') })
    } catch (error) {
      ticket = ''
      if (!stopped && current === connection && error.code !== 'CANCELLED') {
        retry(error.code === 'FORBIDDEN' ? '当前账号没有此频道成员权限' : '成员实时服务暂不可用，请稍后重试',
          ['FORBIDDEN', 'UNAUTHORIZED', 'PASSWORD_REQUIRED', 'PROTOCOL_MISMATCH'].includes(error.code) || error.httpStatus === 404)
      }
    }
  }

  open()
  return () => {
    stopped = true
    if (reconnect) cancelTimer(reconnect)
    reconnect = null
    disconnect()
  }
}

module.exports = { watchMembers }
