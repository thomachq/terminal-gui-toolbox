import { useCallback, useEffect, useState } from 'react'
import { Bot, KeyRound, PlugZap, RefreshCw, Save, Trash2 } from 'lucide-react'
import { api } from '../api'
import { DataTable, type Column } from '../components/DataTable'
import { Modal } from '../components/Modal'

type Tab = 'model' | 'mcp'
type Mcp = Record<string, unknown> & { sid: string; name: string; command?: string; args?: string[]; url?: string }

export function AgentPage() {
  const [tab, setTab] = useState<Tab>('model')
  const [ai, setAi] = useState<Record<string, unknown>>({})
  const [key, setKey] = useState('')
  const [mcp, setMcp] = useState<Mcp[]>([])
  const [mcpForm, setMcpForm] = useState<Record<string, string> | null>(null)
  const [err, setErr] = useState('')
  const [msg, setMsg] = useState('')
  const [busy, setBusy] = useState(false)

  const load = useCallback(async () => {
    setErr('')
    try {
      const r = await api.storeList('ai')
      setAi((r.ai as Record<string, unknown>[] | undefined)?.[0] || {})
    } catch (e) { setErr(String(e)) }
    try {
      const r = await api.storeList('mcp')
      setMcp((r.mcp as Mcp[] | undefined) || [])
    } catch (e) { setErr(String(e)) }
  }, [])
  useEffect(() => { load() }, [load])

  const saveAi = async () => {
    setBusy(true)
    try {
      await api.storeUpsert('ai', {
        provider: ai.provider, base: ai.base, model: ai.model,
        temperature: Number(ai.temperature || 0.2),
        max_tokens: Number(ai.max_tokens || 1200),
        timeout: Number(ai.timeout || 90)
      })
      if (key.trim()) await api.call('POST', '/v1/tools/ai/key', { key })
      setMsg('已保存（密钥只写不回显）'); setKey(''); load()
    } catch (e) { setErr(String(e)) } finally { setBusy(false) }
  }

  const saveMcp = async () => {
    if (!mcpForm) return
    setBusy(true)
    try {
      const rec = mcpForm.args?.trim()
        ? { ...mcpForm, args: mcpForm.args.split(/\s+/).filter(Boolean) }
        : { ...mcpForm, args: [] }
      await api.storeUpsert('mcp', rec)
      setMcpForm(null); load()
    } catch (e) { setErr(String(e)) } finally { setBusy(false) }
  }

  const tryMcp = async (row: Mcp) => {
    setBusy(true); setMsg(`试连 ${row.name}…`)
    try {
      const r = await api.call<{ ok: boolean; error?: string; tools: { name?: string }[]; count: number }>(
        'POST', '/v1/tools/mcp/try', { sid: row.sid })
      setMsg(r.ok ? `连接成功，发现 ${r.count} 个工具：${r.tools.map((t) => t.name).join(', ')}`
        : `连接失败：${r.error || '未知错误'}`)
    } catch (e) { setErr(String(e)) } finally { setBusy(false) }
  }

  const removeMcp = async (row: Mcp) => {
    if (!window.confirm(`删除 MCP 服务器「${row.name}」？`)) return
    try { await api.storeRemove('mcp', row.sid); load() } catch (e) { setErr(String(e)) }
  }

  const cols: Column<Mcp>[] = [
    { key: 'name', title: '名称', width: 160, render: (r) => <b style={{ color: 'var(--brand-deep)' }}>{r.name}</b> },
    { key: 'sid', title: 'ID', width: 120 },
    { key: 'command', title: '命令', render: (r) => String(r.command || r.url || '') },
    { key: 'actions', title: '操作', width: 130, render: (r) => (
      <div className="flex gap-1">
        <button className="tt-btn tt-btn-ghost !px-2 !py-1" onClick={(e) => { e.stopPropagation(); tryMcp(r) }} title="试连"><PlugZap size={13} /></button>
        <button className="tt-btn tt-btn-ghost !px-2 !py-1" onClick={(e) => { e.stopPropagation(); setMcpForm({ sid: r.sid, name: r.name, command: String(r.command || ''), args: (r.args || []).join(' '), url: String(r.url || '') }) }} title="编辑">编辑</button>
        <button className="tt-btn tt-btn-ghost !px-2 !py-1" onClick={(e) => { e.stopPropagation(); removeMcp(r) }} title="删除"><Trash2 size={13} /></button>
      </div>
    ) }
  ]

  return (
    <div className="h-full overflow-auto p-7 space-y-4">
      <div className="flex items-center gap-3">
        <h1 className="text-xl font-semibold" style={{ color: 'var(--text)' }}>智能体接入</h1>
        <div className="ml-auto flex gap-2">
          <button className={`tt-btn ${tab === 'model' ? 'tt-btn-primary' : 'tt-btn-ghost'}`} onClick={() => setTab('model')}><Bot size={14} /> 模型配置</button>
          <button className={`tt-btn ${tab === 'mcp' ? 'tt-btn-primary' : 'tt-btn-ghost'}`} onClick={() => setTab('mcp')}><PlugZap size={14} /> MCP 服务器</button>
          <button className="tt-btn tt-btn-ghost" onClick={load}><RefreshCw size={14} /></button>
        </div>
      </div>
      {err && <div className="rounded-xl px-4 py-2 text-sm" style={{ background: 'var(--err-soft)', color: 'var(--err)' }}>{err}</div>}
      {msg && <div className="rounded-xl px-4 py-2 text-sm" style={{ background: 'var(--ok-soft)', color: 'var(--ok)' }}>{msg}</div>}

      {tab === 'model' ? (
        <div className="tt-card p-6 max-w-2xl space-y-4">
          {([['provider', '服务商'], ['base', 'API 地址'], ['model', '模型名'],
            ['temperature', '温度'], ['max_tokens', '最大 Token'], ['timeout', '超时(秒)']] as [string, string][]).map(([k, label]) => (
            <label key={k} className="block">
              <span className="text-xs" style={{ color: 'var(--text-dim)' }}>{label}</span>
              <input value={String(ai[k] ?? '')} onChange={(e) => setAi({ ...ai, [k]: e.target.value })}
                className="tt-input mt-1 w-full" />
            </label>
          ))}
          <label className="block">
            <span className="text-xs" style={{ color: 'var(--text-dim)' }}>
              API 密钥 {ai.configured ? '（已配置，留空则不改）' : '（未配置）'}
            </span>
            <input type="password" value={key} onChange={(e) => setKey(e.target.value)}
              placeholder="sk-…" className="tt-input mt-1 w-full" />
          </label>
          <div className="flex items-center gap-2 text-xs" style={{ color: 'var(--text-mute)' }}>
            <KeyRound size={13} /> 密钥加密存放，界面只读状态、不回显原文
          </div>
          <button className="tt-btn tt-btn-primary" onClick={saveAi} disabled={busy}>
            <Save size={14} /> 保存
          </button>
        </div>
      ) : (
        <>
          <DataTable columns={cols} rows={mcp} rowKey={(r) => r.sid}
            searchKeys={['name', 'sid', 'command']}
            toolbar={<button className="tt-btn tt-btn-primary"
              onClick={() => setMcpForm({ sid: '', name: '', command: '', args: '', url: '' })}>新增</button>} />
          {mcpForm && (
            <Modal title={mcpForm.sid ? '编辑 MCP 服务器' : '新增 MCP 服务器'} onClose={() => setMcpForm(null)}
              footer={<>
                <button className="tt-btn tt-btn-ghost" onClick={() => setMcpForm(null)}>取消</button>
                <button className="tt-btn tt-btn-primary" onClick={saveMcp} disabled={busy}>保存</button>
              </>}>
              <div className="space-y-4">
                {([['sid', 'ID'], ['name', '名称'], ['command', '命令'], ['args', '参数（空格分隔）'], ['url', 'HTTP URL']] as [string, string][]).map(([k, label]) => (
                  <label key={k} className="block">
                    <span className="text-xs" style={{ color: 'var(--text-dim)' }}>{label}</span>
                    <input value={mcpForm[k] || ''} onChange={(e) => setMcpForm({ ...mcpForm, [k]: e.target.value })}
                      className="tt-input mt-1 w-full" />
                  </label>
                ))}
              </div>
            </Modal>
          )}
        </>
      )}
    </div>
  )
}
