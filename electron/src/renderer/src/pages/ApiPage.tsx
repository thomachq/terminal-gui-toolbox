import { useCallback, useEffect, useState } from 'react'
import { Clipboard, KeyRound, RefreshCw, Settings2, Trash2 } from 'lucide-react'
import { api } from '../api'
import { DataTable, type Column } from '../components/DataTable'

type ApiStatus = {
  running: boolean; version: string; host: string; port: number; url: string
  token_masked: string; keepalive: number; idle_ttl: number
  sessions: number; requests: number
  endpoints: { m: string; path: string; desc: string }[]
}

const EP_EXTRA = [
  { m: 'GET', path: '/v1/health', desc: '探活，不需要令牌' },
  { m: 'GET', path: '/v1/openapi.json', desc: '接口自描述，智能体可先读这个' },
  { m: 'POST', path: '/v1/sessions', desc: '建连接并保持（host/user/password）' },
  { m: 'DELETE', path: '/v1/sessions/{id}', desc: '关闭连接' },
  { m: 'POST', path: '/v1/sessions/{id}/exec', desc: '执行命令（连接复用）' },
]

/** 智能体接入 = 本地 HTTP API 服务（对齐经典版 pages/api_page.py）。模型配置在设置中心。 */
export function ApiPage() {
  const [st, setSt] = useState<ApiStatus | null>(null)
  const [sessions, setSessions] = useState<Record<string, unknown>[]>([])
  const [err, setErr] = useState('')
  const [msg, setMsg] = useState('')
  const [newToken, setNewToken] = useState('')

  const load = useCallback(async () => {
    setErr('')
    try {
      const r = await api.call<ApiStatus>('GET', '/v1/tools/api/status')
      setSt(r)
      const ss = await api.sessions()
      setSessions((ss.sessions || []) as Record<string, unknown>[])
    } catch (e) { setErr(String(e)) }
  }, [])
  useEffect(() => { load() }, [load])

  const copy = async (text: string, what: string) => {
    try { await navigator.clipboard.writeText(text); setMsg(`已复制${what}`) }
    catch { setErr(`复制失败，请手动选中：${text}`) }
  }
  const rotate = async () => {
    if (!window.confirm('重置后旧令牌立刻失效，已接入的智能体需要换新令牌。继续？')) return
    try {
      const r = await api.call<{ ok: boolean; token: string }>('POST', '/v1/tools/api/token/rotate')
      setNewToken(r.token); setMsg('令牌已重置（新令牌仅此一次显示，请立即复制）')
      await load()
    } catch (e) { setErr(String(e)) }
  }

  const sessCols: Column<Record<string, unknown>>[] = [
    { key: 'id', title: '连接 ID', width: 110, render: (r) => String(r.id || '').slice(0, 12) },
    { key: 'name', title: '别名 / 主机', width: 170, render: (r) =>
      String(r.note || (r.device as Record<string, string>)?.hostname || r.id || '') },
    { key: 'device', title: '设备', width: 180, render: (r) =>
      String((r.device as Record<string, string>)?.os_name || '—') },
    { key: 'alive', title: '状态', width: 80, render: (r) => r.alive ? '在线' : '已断开' },
    { key: 'idle_seconds', title: '空闲', width: 70, render: (r) => `${Number(r.idle_seconds || 0)}s` },
    { key: 'execs', title: '命令数', width: 70, render: (r) => String(r.execs || 0) },
    { key: 'actions', title: '操作', width: 90, render: (r) => (
      <button className="tt-btn tt-btn-ghost !px-1 !py-0.5 !text-[10px]"
        onClick={() => api.close(String(r.id)).then(load).catch((e) => setErr(String(e)))}>断开</button>
    ) }
  ]
  const epCols: Column<{ m: string; path: string; desc: string }>[] = [
    { key: 'm', title: '方法', width: 76 },
    { key: 'path', title: '路径', width: 300, render: (r) => <code>{r.path}</code> },
    { key: 'desc', title: '说明', width: 380 },
  ]

  return (
    <div className="h-full overflow-auto p-6 space-y-4">
      <div className="flex items-center gap-3">
        <h1 className="text-xl font-semibold" style={{ color: 'var(--text)' }}>智能体接入</h1>
        <button className="tt-btn tt-btn-ghost !py-1" onClick={load}><RefreshCw size={13} /></button>
      </div>
      {err && <div className="rounded-xl px-4 py-2 text-sm" style={{ background: 'var(--err-soft)', color: 'var(--err)' }}>{err}</div>}
      {msg && <div className="rounded-xl px-4 py-2 text-sm" style={{ background: 'var(--ok-soft)', color: 'var(--ok)' }}>{msg}</div>}

      <div className="tt-card p-5">
        <div className="flex items-center gap-3 mb-2">
          <span className="font-semibold" style={{ color: 'var(--text)' }}>
            {st?.running ? '本地 API 正在运行' : '服务未启动'}
          </span>
          <span className="text-[10px] px-2 py-0.5 rounded"
            style={{ background: st?.running ? 'var(--ok-soft)' : 'var(--warn-soft)',
              color: st?.running ? 'var(--ok)' : 'var(--warn)' }}>
            {st?.running ? '运行中' : '已停止'}
          </span>
          <span className="ml-auto text-xs" style={{ color: 'var(--text-mute)' }}>{st?.url || ''}</span>
        </div>
        <p className="text-xs leading-relaxed" style={{ color: 'var(--text-dim)' }}>
          AI 智能体的 SSH 技能可以直接调这些接口：建一次连接，之后反复执行命令，
          服务端每 {st?.keepalive || 25} 秒发 SSH keepalive，掉线自动重连 —— 智能体不必自己管连接。
        </p>
        <div className="grid grid-cols-3 gap-3 mt-4 text-xs">
          {[
            ['监听地址', `${st?.host || ''}:${st?.port || ''}`],
            ['令牌', st?.token_masked || ''],
            ['保活间隔', st?.keepalive ? `${st.keepalive} 秒` : '关闭'],
            ['连接数', String(st?.sessions ?? 0)],
            ['请求数', String(st?.requests ?? 0)],
            ['闲置回收', st?.idle_ttl ? `${st.idle_ttl} 秒` : '不回收'],
          ].map(([k, v]) => (
            <div key={k} className="rounded-lg px-3 py-2" style={{ background: 'var(--alt)' }}>
              <div className="text-[10px]" style={{ color: 'var(--text-mute)' }}>{k}</div>
              <div style={{ color: k === '令牌' ? 'var(--brand)' : 'var(--text)' }}>{v}</div>
            </div>
          ))}
        </div>
        {newToken && (
          <div className="mt-3 rounded-lg p-2 text-xs flex items-center gap-2"
            style={{ background: 'var(--warn-soft)', color: 'var(--warn)' }}>
            <code className="flex-1 break-all">{newToken}</code>
            <button className="tt-btn tt-btn-ghost !px-2" onClick={() => copy(newToken, '新令牌')}><Clipboard size={12} /></button>
          </div>
        )}
        <div className="flex flex-wrap gap-2 mt-4">
          <button className="tt-btn tt-btn-secondary" onClick={() => copy(st?.url || '', '地址')}><Clipboard size={13} /> 复制地址</button>
          <button className="tt-btn tt-btn-ghost" onClick={rotate}><KeyRound size={13} /> 重置令牌</button>
          <button className="tt-btn tt-btn-secondary" onClick={() => copy(
            `接口：${st?.url || ''}\n鉴权：Authorization: Bearer <令牌>\n完整接口：${st?.url || ''}/v1/openapi.json`, '智能体说明')}>
            <Clipboard size={13} /> 给智能体的说明</button>
          <button className="tt-btn tt-btn-ghost" onClick={() => window.alert(
            `API 设置（端口/保活/闲置回收）在 data/api.json 里改；改完重启程序生效。\n\n当前：host=${st?.host}  port=${st?.port}  keepalive=${st?.keepalive}  idle_ttl=${st?.idle_ttl}`)}>
            <Settings2 size={13} /> API 设置</button>
        </div>
      </div>

      <div className="tt-card p-4">
        <div className="font-semibold mb-2 text-sm" style={{ color: 'var(--text)' }}>连接池</div>
        <DataTable columns={sessCols} rows={sessions} rowKey={(r) => String(r.id || '')}
          searchKeys={['id']} />
      </div>

      <div className="tt-card p-4">
        <div className="font-semibold mb-2 text-sm" style={{ color: 'var(--text)' }}>
          接口速查 <span className="text-[10px] font-normal" style={{ color: 'var(--text-mute)' }}>
            （全部含请求字段说明见 /v1/openapi.json）</span>
        </div>
        <DataTable columns={epCols} rows={[...EP_EXTRA, ...(st?.endpoints || []).filter((e) => e.m)]}
          rowKey={(r) => `${r.m}-${r.path}`} searchKeys={['path', 'desc']} />
      </div>
    </div>
  )
}
