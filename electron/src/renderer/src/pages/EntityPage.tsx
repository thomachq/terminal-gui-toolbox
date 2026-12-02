import { useCallback, useEffect, useState } from 'react'
import { Clipboard, Edit3, FileUp, Plus, RefreshCw, Trash2, Zap } from 'lucide-react'
import { api } from '../api'
import { DataTable, type Column } from '../components/DataTable'
import { Modal } from '../components/Modal'

type Props = {
  entity: 'creds' | 'proxies'
  title: string
  fields: { key: string; label: string; type?: string; options?: string[] }[]
}
type Row = Record<string, unknown>

/** 经典版 cred_page / proxy_page：列、筛选、复制动作、测试链路、摘要。 */
export function EntityPage({ entity, title, fields }: Props) {
  const [rows, setRows] = useState<Row[]>([])
  const [form, setForm] = useState<Record<string, string> | null>(null)
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)
  const [filter, setFilter] = useState('')
  const [creds, setCreds] = useState<Row[]>([])
  const [proxies, setProxies] = useState<Row[]>([])

  const load = useCallback(async () => {
    setErr('')
    try {
      const r = await api.storeList(entity)
      const list = ((r[entity] || r.creds || r.proxies || []) as Row[]) || []
      setRows(list)
      if (entity === 'proxies') {
        api.storeList('creds').then((c) => setCreds((c.creds || []) as Row[])).catch(() => {})
        setProxies(list)
      }
    } catch (e) { setErr(String(e)) }
  }, [entity])
  useEffect(() => { load() }, [load])

  const save = async () => {
    if (!form) return
    setBusy(true); setErr('')
    try {
      // 代理成环校验
      if (entity === 'proxies' && form.parent_id && form.parent_id === form.id) {
        throw new Error('上级代理不能是自己（会成环）')
      }
      await api.storeUpsert(entity, form); setForm(null); load()
    } catch (e) { setErr(String(e)) } finally { setBusy(false) }
  }
  const remove = async (row: Row) => {
    const key = String(row.id || row.name || '')
    if (!window.confirm(`确定删除「${row.name || key}」？`)) return
    try { await api.storeRemove(entity, key); load() } catch (e) { setErr(String(e)) }
  }
  const copy = (v: unknown, label: string) => {
    navigator.clipboard?.writeText(String(v || '')).then(() => setErr(`已复制${label}`))
  }
  const testChain = async (row: Row) => {
    setBusy(true); setErr('')
    try {
      const host = String(row.host || ''), port = Number(row.port || 22)
      const r = await api.core<unknown>('proxy.describe_chain', { rows: proxies, id: String(row.id || row.name || '') })
      setErr(`链路测试：${String((r.result as { chain?: string })?.chain || `${host}:${port}`)} —— 请在目标设备上验证连通`)
    } catch { setErr(`链路：${String(row.host || '')}:${String(row.port || '')}`) }
    finally { setBusy(false) }
  }

  const visible = rows.filter((r) => {
    if (!filter) return true
    const k = String(r.kind || r.type || '').toLowerCase()
    return k.includes(filter.toLowerCase()) || String(r.name || '').toLowerCase().includes(filter.toLowerCase())
  })

  const credsCols: Column<Row>[] = [
    { key: 'name', title: '名称', width: 160, render: (r) => <b style={{ color: 'var(--brand-deep)' }}>{String(r.name || '')}</b> },
    { key: 'kind', title: '类型', width: 90 },
    { key: 'user', title: '用户名', width: 130 },
    { key: 'secret', title: '口令/私钥', width: 160, render: (r) => String(r.secret ? '••••••••' : '—') },
    { key: 'used', title: '使用中', width: 80, render: (r) => r.used ? <span style={{ color: 'var(--ok)' }}>● 是</span> : '—' },
    { key: 'created', title: '创建时间', width: 140, render: (r) => String(r.created || '—') },
    { key: 'note', title: '备注', width: 180 },
    { key: 'actions', title: '操作', width: 150, render: (r) => (
      <div className="flex gap-1">
        <button className="tt-btn tt-btn-ghost !px-1 !py-0.5" title="编辑" onClick={() => setForm(Object.fromEntries(fields.map((f) => [f.key, String(r[f.key] ?? '')])))}><Edit3 size={12} /></button>
        <button className="tt-btn tt-btn-ghost !px-1 !py-0.5" title="复制用户名" onClick={() => copy(r.user, '用户名')}><Clipboard size={12} /></button>
        <button className="tt-btn tt-btn-ghost !px-1 !py-0.5" title="复制私钥路径" onClick={() => copy(r.secret, '私钥路径')}><FileUp size={12} /></button>
        <button className="tt-btn tt-btn-ghost !px-1 !py-0.5" title="删除" onClick={() => remove(r)}><Trash2 size={12} /></button>
      </div>
    ) }
  ]
  const proxiesCols: Column<Row>[] = [
    { key: 'name', title: '名称', width: 150, render: (r) => <b style={{ color: 'var(--brand-deep)' }}>{String(r.name || '')}</b> },
    { key: 'kind', title: '类型', width: 80 },
    { key: 'host', title: '地址', width: 170, render: (r) => `${String(r.host || '')}:${String(r.port || '')}` },
    { key: 'user', title: '用户', width: 110 },
    { key: 'chain', title: '链路', width: 150, render: (r) => String(r.parent_id || '直连') },
    { key: 'hops', title: '跳数', width: 70, render: (r) => String(r.hops || 1) },
    { key: 'used', title: '使用中', width: 80, render: (r) => r.used ? <span style={{ color: 'var(--ok)' }}>● 是</span> : '—' },
    { key: 'actions', title: '操作', width: 150, render: (r) => (
      <div className="flex gap-1">
        <button className="tt-btn tt-btn-ghost !px-1 !py-0.5" title="测试链路" onClick={() => testChain(r)}><Zap size={12} /></button>
        <button className="tt-btn tt-btn-ghost !px-1 !py-0.5" title="编辑" onClick={() => setForm(Object.fromEntries(fields.map((f) => [f.key, String(r[f.key] ?? '')])))}><Edit3 size={12} /></button>
        <button className="tt-btn tt-btn-ghost !px-1 !py-0.5" title="删除" onClick={() => remove(r)}><Trash2 size={12} /></button>
      </div>
    ) }
  ]

  return (
    <div className="h-full overflow-auto p-6 space-y-4">
      <div className="flex items-center gap-2">
        <h1 className="text-xl font-semibold" style={{ color: 'var(--text)' }}>{title}</h1>
        <span className="text-[11px] px-2 py-0.5 rounded" style={{ background: 'var(--alt)', color: 'var(--text-mute)' }}>{rows.length} 条</span>
      </div>
      {err && <div className="rounded-xl px-4 py-2 text-sm" style={{ background: err.startsWith('已复制') || err.startsWith('链路测试') ? 'var(--ok-soft)' : 'var(--err-soft)', color: err.startsWith('已复制') || err.startsWith('链路测试') ? 'var(--ok)' : 'var(--err)' }}>{err}</div>}
      <div className="tt-card p-4">
        <div className="flex flex-wrap items-center gap-2 mb-2">
          <button className="tt-btn tt-btn-primary !text-xs" onClick={() => setForm(Object.fromEntries(fields.map((f) => [f.key, ''])))}><Plus size={13} /> {entity === 'creds' ? '新增' : '添加'}</button>
          <button className="tt-btn tt-btn-ghost !text-xs" onClick={load}><RefreshCw size={13} /> 刷新</button>
          {entity === 'proxies' && <button className="tt-btn tt-btn-ghost !text-xs" onClick={() => visible.forEach((r) => testChain(r))} disabled={busy}><Zap size={13} /> 测试链路</button>}
          <select value={filter} onChange={(e) => setFilter(e.target.value)} className="tt-input !text-xs ml-auto w-36">
            <option value="">全部类型</option>
            {(entity === 'creds' ? ['password', 'key'] : ['socks5', 'http', 'ssh']).map((k) => <option key={k} value={k}>{k}</option>)}
          </select>
        </div>
        <DataTable columns={entity === 'creds' ? credsCols : proxiesCols} rows={visible}
          rowKey={(r) => String(r.id || r.name)} searchKeys={['name', 'host', 'user', 'note']} height={480} />
      </div>
      {form && <Modal title={`${title} · ${form.id ? '编辑' : '新增'}`} width={620} onClose={() => setForm(null)}
        footer={<><button className="tt-btn tt-btn-ghost" onClick={() => setForm(null)}>取消</button>
          <button className="tt-btn tt-btn-primary" onClick={save} disabled={busy}>{busy ? '保存中…' : '确定'}</button></>}>
        <div className="grid grid-cols-2 gap-4">
          {fields.map((f) => (
            <label key={f.key} className={f.key === 'note' ? 'col-span-2' : ''}>
              <span className="text-xs" style={{ color: 'var(--text-dim)' }}>{f.label}</span>
              {entity === 'proxies' && f.key === 'cred_id' ? (
                <select value={form[f.key] || ''} onChange={(e) => setForm({ ...form, [f.key]: e.target.value })} className="tt-input mt-1 w-full !text-xs">
                  <option value="">（不使用凭证）</option>
                  {creds.map((c, i) => <option key={i} value={String(c.id || c.name || '')}>{String(c.name || c.id || '')}</option>)}
                </select>
              ) : entity === 'proxies' && f.key === 'parent_id' ? (
                <select value={form[f.key] || ''} onChange={(e) => setForm({ ...form, [f.key]: e.target.value })} className="tt-input mt-1 w-full !text-xs">
                  <option value="">（直连，不上级）</option>
                  {proxies.filter((p) => String(p.id || p.name) !== form.id).map((p, i) => <option key={i} value={String(p.id || p.name || '')}>{String(p.name || p.id || '')}</option>)}
                </select>
              ) : f.options ? (
                <select value={form[f.key] || ''} onChange={(e) => setForm({ ...form, [f.key]: e.target.value })} className="tt-input mt-1 w-full !text-xs">
                  {f.options.map((o) => <option key={o} value={o}>{o}</option>)}
                </select>
              ) : (
                <input value={form[f.key] || ''} onChange={(e) => setForm({ ...form, [f.key]: e.target.value })}
                  type={f.type || 'text'} className="tt-input mt-1 w-full !text-xs" />
              )}
            </label>
          ))}
          {entity === 'creds' && (
            <label className="col-span-2 flex items-center gap-2 text-xs cursor-pointer" style={{ color: 'var(--text-mute)' }}>
              <input type="file" onChange={(e) => { const f = e.target.files?.[0]; if (f) setForm({ ...form, secret: f.name }) }} /> 从文件选择私钥
            </label>
          )}
        </div>
      </Modal>}
    </div>
  )
}
