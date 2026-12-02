import { useCallback, useEffect, useMemo, useState } from 'react'
import {
  Bot, ChevronDown, ChevronRight, KeyRound, PlugZap, Plus, RefreshCw,
  Save, Search, Trash2, Pencil, Check, Settings2, Eye, EyeOff
} from 'lucide-react'
import { api } from '../api'
import { DataTable, type Column } from '../components/DataTable'
import { Modal } from '../components/Modal'

type Tab = 'model' | 'mcp'
type Provider = {
  pid: string; name: string; base: string; enabled: boolean; configured: boolean
  models: number; builtin: boolean; endpoints: string[]; kind: string
}
type Model = {
  id: string; name: string; provider: string; model: string; group: string
  ctx?: number; context?: number; max_input?: number; max_output?: number
  caps?: Record<string, unknown>; state: string; base?: string; note?: string
  [k: string]: unknown
}
type Overview = {
  providers: Provider[]; models: Model[]; current: string; current_name: string
  provider_presets: { pid: string; label: string; base: string; need_key: boolean; hint: string }[]
}
type Mcp = Record<string, unknown> & { sid: string; name: string; command?: string; args?: string[]; url?: string }

const fmtTok = (n: unknown) => {
  const v = Number(n || 0)
  return v <= 0 ? '未知' : v >= 1024 && v % 1024 === 0 ? `${v / 1024}K` : String(v)
}
const capsText = (m: Model) => {
  const c = m.caps || {}
  const out: string[] = []
  if (c.thinking) out.push('思考')
  if (c.tools) out.push('工具')
  const mod = m.modalities as string[] | undefined
  if (mod?.includes('image')) out.push('视觉')
  return out.join(' · ') || '—'
}

export function ModelsPage(props?: { onClose?: () => void }) {
  const compact = !!props?.onClose
  const [tab, setTab] = useState<Tab>('model')
  const [ov, setOv] = useState<Overview | null>(null)
  const [pid, setPid] = useState('')
  const [collapsed, setCollapsed] = useState<Record<string, boolean>>({})
  const [search, setSearch] = useState('')
  const [modelForm, setModelForm] = useState<Record<string, unknown> | null>(null)
  const [providerForm, setProviderForm] = useState<Record<string, unknown> | null>(null)
  const [showKey, setShowKey] = useState(false)
  const [mcp, setMcp] = useState<Mcp[]>([])
  const [mcpForm, setMcpForm] = useState<Record<string, string> | null>(null)
  const [err, setErr] = useState('')
  const [msg, setMsg] = useState('')
  const [busy, setBusy] = useState(false)

  const load = useCallback(async () => {
    setErr('')
    try {
      const r = await api.aiOverview()
      setOv(r)
      if (!pid || !r.providers.some((p) => p.pid === pid)) {
        // 优先选中含模型的供应商，否则第一个
        const withModels = r.providers.find((p) => p.models > 0)
        setPid((withModels || r.providers[0])?.pid || '')
      }
    } catch (e) { setErr(String(e)) }
    try {
      const r = await api.storeList<Mcp>('mcp')
      setMcp((r.mcp as Mcp[] | undefined) || [])
    } catch (e) { setErr(String(e)) }
  }, [pid])
  useEffect(() => { load() }, [load])

  const provider = ov?.providers.find((p) => p.pid === pid)
  const models = useMemo(() => (ov?.models || []).filter(
    (m) => m.provider === pid && (!search || `${m.name}${m.model}${m.group}`.toLowerCase().includes(search.toLowerCase()))
  ), [ov, pid, search])
  const groups = useMemo(() => {
    const g: Record<string, Model[]> = {}
    for (const m of models) {
      const k = m.group || m.provider || '未分组'
      ;(g[k] ||= []).push(m)
    }
    return g
  }, [models])

  const act = async (fn: () => Promise<unknown>, okMsg = '已保存') => {
    setBusy(true); setErr(''); setMsg('')
    try { await fn(); setMsg(okMsg); await load() }
    catch (e) { setErr(e instanceof Error ? e.message : String(e)) }
    finally { setBusy(false) }
  }

  const saveModel = async () => {
    if (!modelForm) return
    const rec: Record<string, unknown> = { ...modelForm, provider: pid }
    if (!String(rec.name || '').trim()) rec.name = String(rec.model || '未命名')
    await act(() => api.aiModelSave(rec), '模型已保存')
    setModelForm(null)
  }
  const saveProvider = async () => {
    if (!providerForm) return
    const isNew = !providerForm.pid
    await act(() => isNew
      ? api.aiProviderAdd(providerForm)
      : api.aiProviderSave({ ...providerForm, key: providerForm.key || '' }),
      isNew ? '供应商已新增' : '供应商设置已保存')
    setProviderForm(null); setShowKey(false)
  }

  const tryMcp = async (row: Mcp) => {
    await act(async () => {
      const r = await api.call<{ ok: boolean; error?: string; tools: { name?: string }[]; count: number }>(
        'POST', '/v1/tools/mcp/try', { sid: row.sid })
      setMsg(r.ok ? `连接成功，发现 ${r.count} 个工具：${r.tools.map((t) => t.name).join(', ')}`
        : `连接失败：${r.error || '未知错误'}`)
    }, '')
  }
  const saveMcp = async () => {
    if (!mcpForm) return
    const rec = mcpForm.args?.trim()
      ? { ...mcpForm, args: mcpForm.args.split(/\s+/).filter(Boolean) }
      : { ...mcpForm, args: [] }
    await act(() => api.storeUpsert('mcp', rec), 'MCP 已保存'); setMcpForm(null)
  }

  const mcpCols: Column<Mcp>[] = [
    { key: 'name', title: '名称', width: 160, render: (r) => <b style={{ color: 'var(--brand-deep)' }}>{r.name}</b> },
    { key: 'sid', title: 'ID', width: 120 },
    { key: 'command', title: '命令', render: (r) => String(r.command || r.url || '') },
    { key: 'actions', title: '操作', width: 130, render: (r) => (
      <div className="flex gap-1">
        <button className="tt-btn tt-btn-ghost !px-2 !py-1" onClick={(e) => { e.stopPropagation(); tryMcp(r) }} title="试连"><PlugZap size={13} /></button>
        <button className="tt-btn tt-btn-ghost !px-2 !py-1" onClick={(e) => { e.stopPropagation(); setMcpForm({ sid: r.sid, name: r.name, command: String(r.command || ''), args: (r.args || []).join(' '), url: String(r.url || '') }) }} title="编辑">编辑</button>
        <button className="tt-btn tt-btn-ghost !px-2 !py-1" onClick={(e) => { e.stopPropagation(); act(() => api.storeRemove('mcp', r.sid), '已删除') }} title="删除"><Trash2 size={13} /></button>
      </div>
    ) }
  ]

  return (
    <div className={`h-full flex flex-col ${compact ? 'p-2 space-y-2' : 'p-5 space-y-3'} overflow-hidden`}>
      <div className="flex items-center gap-2 shrink-0">
        {!compact && <h1 className="text-xl font-semibold" style={{ color: 'var(--text)' }}>智能体接入</h1>}
        <div className={compact ? 'w-full flex justify-end gap-2' : 'ml-auto flex gap-2'}>
          <button className={`tt-btn ${tab === 'model' ? 'tt-btn-primary' : 'tt-btn-ghost'} ${compact ? '!text-[10px] !py-1' : ''}`} onClick={() => setTab('model')}><Bot size={14} /> 模型服务</button>
          {!compact && <button className={`tt-btn ${tab === 'mcp' ? 'tt-btn-primary' : 'tt-btn-ghost'}`} onClick={() => setTab('mcp')}><PlugZap size={14} /> MCP 服务器</button>}
          <button className="tt-btn tt-btn-ghost" onClick={load}><RefreshCw size={14} /></button>
        </div>
      </div>
      {err && <div className="rounded-xl px-4 py-2 text-sm shrink-0" style={{ background: 'var(--err-soft)', color: 'var(--err)' }}>{err}</div>}
      {msg && <div className="rounded-xl px-4 py-2 text-sm shrink-0" style={{ background: 'var(--ok-soft)', color: 'var(--ok)' }}>{msg}</div>}

      {tab === 'model' ? (
        <div className={`flex-1 min-h-0 flex ${compact ? 'gap-2' : 'gap-3'}`}>
          {/* 左栏：供应商列表（对齐 Cherry Craft / 旧版） */}
          <div className={`${compact ? 'w-20' : 'w-56'} shrink-0 rounded-xl overflow-auto`} style={{ background: 'var(--card)', border: '1px solid var(--border)' }}>
            <div className="px-3 py-3 text-xs font-semibold" style={{ color: 'var(--text-dim)', borderBottom: '1px solid var(--border)' }}>模型服务</div>
            <div className="p-2 space-y-0.5">
              {(ov?.providers || []).map((p) => (
                <button key={p.pid} onClick={() => setPid(p.pid)}
                  className="w-full text-left rounded-lg px-2.5 py-2 flex items-start gap-1.5"
                  style={{ background: pid === p.pid ? 'var(--brand-soft)' : 'transparent' }}>
                  <span className="text-[10px] mt-0.5" style={{ color: 'var(--brand)' }}>{pid === p.pid ? '●' : ''}</span>
                  <span className="min-w-0 flex-1">
                    <span className="block text-xs truncate" style={{ color: pid === p.pid ? 'var(--brand-deep)' : 'var(--text)' }}>{p.name}</span>
                    {!compact && <span className="block text-[10px]" style={{ color: 'var(--text-mute)' }}>{p.models} 个模型{p.configured ? ' · 已配置' : ''}</span>}
                  </span>
                </button>
              ))}
            </div>
            <div className="p-2" style={{ borderTop: '1px solid var(--border)' }}>
              <button className="tt-btn tt-btn-ghost w-full !text-xs" onClick={() => { setProviderForm({ name: '', kind: 'openai', base: '', key: '' }); setShowKey(false) }}>
                <Plus size={13} /> 添加服务商
              </button>
            </div>
          </div>

          {/* 右栏：供应商详情 + 模型分组表 */}
          <div className="flex-1 min-w-0 flex flex-col gap-3">
            {provider && (
              <div className="tt-card p-4 shrink-0">
                <div className="flex items-center gap-2 mb-3">
                  <b className="text-sm" style={{ color: 'var(--text)' }}>{provider.name}</b>
                  <span className="text-[10px]" style={{ color: 'var(--text-mute)' }}>{provider.models} 个模型 · {provider.kind} 接口</span>
                  <div className="ml-auto flex gap-1.5">
                    <button className="tt-btn tt-btn-ghost !px-2 !py-1 !text-[11px]" onClick={() => { setProviderForm({ ...provider, key: '' }); setShowKey(false) }}><Settings2 size={12} /> 设置</button>
                    {!provider.builtin && <button className="tt-btn tt-btn-ghost !px-2 !py-1 !text-[11px]" onClick={() => act(() => api.aiProviderRemove(provider.pid), '已删除服务商')}><Trash2 size={12} /></button>}
                  </div>
                </div>
                <div className={`grid ${compact ? 'grid-cols-1' : 'grid-cols-2'} gap-3`}>
                  <label className="block"><span className="text-[11px]" style={{ color: 'var(--text-dim)' }}>API 地址</span>
                    <input value={provider.base} readOnly className="tt-input mt-1 w-full !text-xs" /></label>
                  <label className="block"><span className="text-[11px]" style={{ color: 'var(--text-dim)' }}>API 密钥</span>
                    <input value={provider.configured ? 'sk-••••••••' : '未配置'} readOnly className="tt-input mt-1 w-full !text-xs" /></label>
                </div>
                {provider.endpoints.length > 0 && (
                  <div className="mt-2 text-[10px] flex flex-wrap gap-1 items-center" style={{ color: 'var(--text-mute)' }}>
                    端点：{provider.endpoints.map((e) => <span key={e} className="px-1.5 py-0.5 rounded" style={{ background: 'var(--alt)' }}>{e}</span>)}
                  </div>
                )}
              </div>
            )}

            <div className="tt-card flex-1 min-h-0 flex flex-col p-3">
              <div className="flex items-center gap-2 mb-2 shrink-0">
                <div className="relative"><Search size={13} className="absolute left-2 top-2" style={{ color: 'var(--text-mute)' }} />
                  <input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="搜索模型…" className="tt-input !pl-7 !text-xs !w-48" /></div>
                <span className="text-[10px]" style={{ color: 'var(--text-mute)' }}>{models.length} 项 · {Object.keys(groups).length} 个分组</span>
                <button className="tt-btn tt-btn-ghost !text-[11px] ml-2" onClick={() => setCollapsed({})}>展开分组</button>
                <button className="tt-btn tt-btn-ghost !text-[11px]" onClick={() => setCollapsed(Object.fromEntries(Object.keys(groups).map((k) => [k, true])))}>收起分组</button>
                <button className="tt-btn tt-btn-primary !text-[11px] ml-auto" onClick={() => { setModelForm({ name: '', model: '', group: '', ctx: 0, max_input: 0, max_output: 0 }); }}>
                  <Plus size={12} /> 新增模型</button>
              </div>
              <div className="flex-1 min-h-0 overflow-auto">
                {Object.entries(groups).map(([grp, rows]) => (
                  <div key={grp} className="mb-1">
                    <button className="w-full text-left px-2 py-1.5 text-xs flex items-center gap-1 rounded"
                      style={{ background: 'var(--alt)', color: 'var(--text)' }}
                      onClick={() => setCollapsed((c) => ({ ...c, [grp]: !c[grp] }))}>
                      {collapsed[grp] ? <ChevronRight size={13} /> : <ChevronDown size={13} />}
                      <b>{grp}</b> <span className="text-[10px]" style={{ color: 'var(--text-mute)' }}>({rows.length})</span>
                    </button>
                    {!collapsed[grp] && (
                      <table className="w-full text-xs" style={{ borderCollapse: 'collapse' }}>
                        <thead><tr style={{ color: 'var(--text-dim)' }}>
                          {['当前', '名称', '模型名', '上下文', '最大输入', '最大输出', '能力', '状态', ''].map((h, i) =>
                            <th key={i} className="text-left font-normal px-2 py-1.5" style={{ borderBottom: '1px solid var(--border)' }}>{h}</th>)}
                        </tr></thead>
                        <tbody>
                          {rows.map((m) => (
                            <tr key={m.id} style={{ color: 'var(--text)' }}>
                              <td className="px-2 py-1.5">{ov?.current === m.id ? <Check size={13} style={{ color: 'var(--brand)' }} /> : ''}</td>
                              <td className="px-2 py-1.5">{m.name}</td>
                              <td className="px-2 py-1.5" style={{ color: 'var(--text-dim)' }}>{m.model}</td>
                              <td className="px-2 py-1.5">{fmtTok(m.context ?? m.ctx)}</td>
                              <td className="px-2 py-1.5">{fmtTok(m.max_input)}</td>
                              <td className="px-2 py-1.5">{fmtTok(m.max_output)}</td>
                              <td className="px-2 py-1.5">{capsText(m)}</td>
                              <td className="px-2 py-1.5" style={{ color: m.state === '就绪' ? 'var(--ok)' : 'var(--warn)' }}>{m.state}</td>
                              <td className="px-2 py-1.5 whitespace-nowrap">
                                <button className="tt-btn tt-btn-ghost !px-1 !py-0.5 !text-[10px]" disabled={busy || ov?.current === m.id} onClick={() => act(() => api.aiModelActive(m.id), '已设为当前模型')}>当前</button>
                                <button className="tt-btn tt-btn-ghost !px-1 !py-0.5" onClick={() => setModelForm({ ...m })} title="编辑"><Pencil size={12} /></button>
                                <button className="tt-btn tt-btn-ghost !px-1 !py-0.5" onClick={() => act(() => api.aiModelRemove(m.id), '已删除')} title="删除"><Trash2 size={12} /></button>
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    )}
                  </div>
                ))}
                {models.length === 0 && <div className="p-6 text-center text-xs" style={{ color: 'var(--text-mute)' }}>这家服务商下还没有模型，点「新增模型」</div>}
              </div>
            </div>
            <div className="text-[10px] shrink-0" style={{ color: 'var(--text-mute)' }}>
              共 {ov?.models.length || 0} 个模型 · 当前：{ov?.current_name || '—'}（切换只影响当前模型；密钥只写不回显）
            </div>
          </div>
        </div>
      ) : (
        <div className="flex-1 min-h-0">
          <DataTable columns={mcpCols} rows={mcp} rowKey={(r) => r.sid}
            searchKeys={['name', 'sid', 'command']}
            toolbar={<button className="tt-btn tt-btn-primary" onClick={() => setMcpForm({ sid: '', name: '', command: '', args: '', url: '' })}>新增</button>} />
        </div>
      )}

      {/* 模型编辑抽屉 */}
      {modelForm && (
        <Modal title={modelForm.id ? '编辑模型' : '新增模型'} onClose={() => setModelForm(null)}
          footer={<><button className="tt-btn tt-btn-ghost" onClick={() => setModelForm(null)}>取消</button>
            <button className="tt-btn tt-btn-primary" onClick={saveModel} disabled={busy}><Save size={14} /> 保存</button></>}>
          <div className="space-y-3">
            {([['name', '名称'], ['model', '模型名'], ['group', '分组'], ['base', '接口地址（留空继承服务商）']] as [string, string][]).map(([k, label]) => (
              <label key={k} className="block"><span className="text-xs" style={{ color: 'var(--text-dim)' }}>{label}</span>
                <input value={String(modelForm[k] ?? '')} onChange={(e) => setModelForm({ ...modelForm, [k]: e.target.value })} className="tt-input mt-1 w-full" /></label>
            ))}
            <div className="grid grid-cols-3 gap-2">
              {([['ctx', '上下文'], ['max_input', '最大输入'], ['max_output', '最大输出']] as [string, string][]).map(([k, label]) => (
                <label key={k} className="block"><span className="text-xs" style={{ color: 'var(--text-dim)' }}>{label}</span>
                  <input type="number" value={Number(modelForm[k] || 0)} onChange={(e) => setModelForm({ ...modelForm, [k]: Number(e.target.value) })} className="tt-input mt-1 w-full" /></label>
              ))}
            </div>
            <p className="text-[11px]" style={{ color: 'var(--text-mute)' }}>只管文本模型。Token 限制抓不到填 0，界面显示「未知」，不瞎猜。</p>
          </div>
        </Modal>
      )}

      {/* 供应商设置抽屉 */}
      {providerForm && (
        <Modal title={providerForm.pid ? `设置 · ${providerForm.name || providerForm.pid}` : '添加服务商'} onClose={() => setProviderForm(null)}
          footer={<><button className="tt-btn tt-btn-ghost" onClick={() => setProviderForm(null)}>取消</button>
            <button className="tt-btn tt-btn-primary" onClick={saveProvider} disabled={busy}><Save size={14} /> 保存</button></>}>
          <div className="space-y-3">
            {([['name', '名称'], ['kind', '类型（openai / dsh）'], ['base', 'API 地址']] as [string, string][]).map(([k, label]) => (
              <label key={k} className="block"><span className="text-xs" style={{ color: 'var(--text-dim)' }}>{label}</span>
                <input value={String(providerForm[k] ?? '')} onChange={(e) => setProviderForm({ ...providerForm, [k]: e.target.value })} className="tt-input mt-1 w-full" /></label>
            ))}
            <label className="block"><span className="text-xs" style={{ color: 'var(--text-dim)' }}>API 密钥（留空＝不修改，永不回显）</span>
              <div className="flex gap-1 mt-1">
                <input type={showKey ? 'text' : 'password'} value={String(providerForm.key ?? '')} onChange={(e) => setProviderForm({ ...providerForm, key: e.target.value })} placeholder="sk-…" className="tt-input flex-1" />
                <button className="tt-btn tt-btn-ghost !px-2" onClick={() => setShowKey(!showKey)}>{showKey ? <EyeOff size={14} /> : <Eye size={14} />}</button>
              </div></label>
            {Boolean(providerForm.pid) && <label className="flex items-center gap-2 text-xs" style={{ color: 'var(--text-dim)' }}>
              <input type="checkbox" checked={!!providerForm.enabled} onChange={(e) => setProviderForm({ ...providerForm, enabled: e.target.checked })} /> 启用这家服务商</label>}
          </div>
        </Modal>
      )}

      {/* MCP 编辑 */}
      {mcpForm && (
        <Modal title={mcpForm.sid ? '编辑 MCP 服务器' : '新增 MCP 服务器'} onClose={() => setMcpForm(null)}
          footer={<><button className="tt-btn tt-btn-ghost" onClick={() => setMcpForm(null)}>取消</button>
            <button className="tt-btn tt-btn-primary" onClick={saveMcp} disabled={busy}>保存</button></>}>
          <div className="space-y-3">
            {([['sid', 'ID'], ['name', '名称'], ['command', '命令'], ['args', '参数（空格分隔）'], ['url', 'HTTP URL']] as [string, string][]).map(([k, label]) => (
              <label key={k} className="block"><span className="text-xs" style={{ color: 'var(--text-dim)' }}>{label}</span>
                <input value={mcpForm[k] || ''} onChange={(e) => setMcpForm({ ...mcpForm, [k]: e.target.value })} className="tt-input mt-1 w-full" /></label>
            ))}
          </div>
        </Modal>
      )}
    </div>
  )
}
