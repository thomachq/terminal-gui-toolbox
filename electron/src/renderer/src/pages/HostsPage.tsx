import { useCallback, useEffect, useState } from 'react'
import { Cable, Edit3, FileUp, Plus, RefreshCw, TerminalSquare, Trash2 } from 'lucide-react'
import { api, type Session } from '../api'
import { DataTable, type Column } from '../components/DataTable'
import { Modal } from '../components/Modal'

type Host = Record<string, unknown> & {
  name: string; host?: string; port?: number; user?: string; proto?: string
  auth?: string; group?: string; note?: string; os_name?: string
}

type Props = { sessions: Session[]; onConnect: () => void; reloadSessions: () => void }

const blank: Record<string, string> = {
  name: '', host: '', port: '22', user: 'root', proto: 'ssh',
  auth: 'password', password: '', key_path: '', note: '', group: ''
}

export function HostsPage({ sessions, onConnect, reloadSessions }: Props) {
  const [rows, setRows] = useState<Host[]>([])
  const [selected, setSelected] = useState('')
  const [form, setForm] = useState<Record<string, string> | null>(null)
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)
  const [status, setStatus] = useState<Record<string, string>>({})
  const [tab, setTab] = useState<'hosts' | 'conns'>('hosts')

  const load = useCallback(async () => {
    try { const r = await api.storeList<Host>('hosts'); setRows((r.hosts as Host[]) || []) }
    catch (e) { setErr(String(e)) }
  }, [])
  useEffect(() => { load() }, [load])

  const save = async () => {
    if (!form) return
    if (!form.name.trim() || !form.host.trim()) { setErr('名称和主机不能为空'); return }
    setBusy(true); setErr('')
    try {
      await api.storeUpsert('hosts', {
        ...form, port: Number(form.port || 22)
      })
      setForm(null); load()
    } catch (e) { setErr(String(e)) } finally { setBusy(false) }
  }

  const remove = async (row: Host) => {
    if (!window.confirm(`确定删除档案「${row.name}」？`)) return
    try { await api.storeRemove('hosts', row.name); load() } catch (e) { setErr(String(e)) }
  }

  const probe = async () => {
    setBusy(true); setErr('')
    try {
      const r = await api.hostsProbe(rows.map((h) => ({
        name: h.name, host: h.host, port: h.port, proto: h.proto })))
      const m: Record<string, string> = {}
      for (const x of r.results) m[x.name] = x.state
      setStatus(m)
      const good = r.results.filter((x) => x.state === 'ok').length
      setErr(`连通检测：${good}/${r.count} 台可达`)
    } catch (e) { setErr(String(e)) } finally { setBusy(false) }
  }
  const importHosts = () => {
    const inp = document.createElement('input')
    inp.type = 'file'; inp.accept = '.json,application/json'
    inp.onchange = async () => {
      const f = inp.files?.[0]; if (!f) return
      try {
        const d = JSON.parse(await f.text())
        const list = Array.isArray(d) ? d : (d.hosts || [])
        for (const h of list) await api.storeUpsert('hosts', h)
        load(); setErr(`已导入 ${list.length} 台主机`)
      } catch (e) { setErr(`导入失败：${String(e)}`) }
    }
    inp.click()
  }
  const localTerminal = async () => {
    try {
      await api.connect({ protocol: 'local', note: '本机' })
      onConnect(); reloadSessions()
    } catch (e) { setErr(String(e)) }
  }

  const connect = async (row: Host) => {
    setErr(''); setBusy(true)
    try {
      await api.connect({
        protocol: row.proto || 'ssh', host: row.host || '', port: Number(row.port || 22),
        user: row.user || '', auth: row.auth || 'password',
        com_port: row.com_port, baud: row.baud, parity: row.parity,
        device_id: row.device_id, note: row.name
      })
      onConnect(); reloadSessions()
    } catch (e) { setErr(String(e)) } finally { setBusy(false) }
  }

  const cols: Column<Host>[] = [
    { key: 'state', title: '状态', width: 70, render: (r) => {
      const s = status[r.name]
      return s === 'ok' ? <span style={{ color: 'var(--ok)' }}>● 可达</span>
        : s === 'bad' ? <span style={{ color: 'var(--err)' }}>● 不可达</span>
        : <span style={{ color: 'var(--text-mute)' }}>—</span>
    } },
    { key: 'name', title: '名称', width: 150, render: (r) => (
      <div className="flex items-center gap-1">
        <button className="tt-btn tt-btn-ghost !px-1 !py-0.5 !text-[10px]" onClick={(e) => { e.stopPropagation(); connect(r) }} title="连接"><Cable size={12} /></button>
        <button className="tt-btn tt-btn-ghost !px-1 !py-0.5" onClick={(e) => { e.stopPropagation(); setForm({ ...blank, ...r, port: String(r.port || 22) }) }} title="编辑"><Edit3 size={12} /></button>
        <b style={{ color: 'var(--brand-deep)' }}>{r.name}</b>
      </div>
    ) },
    { key: 'host', title: '地址', render: (r) => `${r.host || ''}:${r.port || ''}` },
    { key: 'user', title: '用户', width: 100 },
    { key: 'proto', title: '协议', width: 80 },
    { key: 'group', title: '分组', width: 100 },
    { key: 'os_name', title: '系统', render: (r) => String(r.os_name || '—').slice(0, 30) },
    { key: 'actions', title: '操作', width: 150, render: (r) => (
      <div className="flex gap-1">
        <button className="tt-btn tt-btn-ghost !px-2 !py-1" onClick={(e) => { e.stopPropagation(); connect(r) }}
          title="连接"><Cable size={13} /></button>
        <button className="tt-btn tt-btn-ghost !px-2 !py-1" onClick={(e) => { e.stopPropagation(); setForm({ ...blank, ...r, port: String(r.port || 22) }) }}
          title="编辑"><Edit3 size={13} /></button>
        <button className="tt-btn tt-btn-ghost !px-2 !py-1" onClick={(e) => { e.stopPropagation(); remove(r) }}
          title="删除"><Trash2 size={13} /></button>
      </div>
    ) }
  ]

  return (
    <div className="h-full overflow-auto p-7 space-y-4">
      <div className="flex items-center gap-3">
        <div>
          <h1 className="text-xl font-semibold" style={{ color: 'var(--text)' }}>主机管理</h1>
          <p className="text-xs mt-1" style={{ color: 'var(--text-dim)' }}>
            与经典版共用 profiles.dat（加密）；口令不会在列表里回传。
          </p>
        </div>
        <div className="ml-auto flex gap-2">
          <button className="tt-btn tt-btn-ghost" onClick={localTerminal}><TerminalSquare size={14} /> 本地终端</button>
          <button className="tt-btn tt-btn-ghost" onClick={importHosts}><FileUp size={14} /> 导入主机</button>
          <button className="tt-btn tt-btn-ghost" onClick={probe} disabled={busy}><RefreshCw size={14} /> 检测连通</button>
        </div>
      </div>
      {err && <div className="rounded-xl px-4 py-2 text-sm" style={{ background: 'var(--err-soft)', color: 'var(--err)' }}>{err}</div>}
      <div className="flex gap-1" style={{ borderBottom: '1px solid var(--border)' }}>
        <button className="px-3 py-2 text-sm" onClick={() => setTab('hosts')}
          style={tab === 'hosts' ? { color: 'var(--brand-deep)', borderBottom: '2px solid var(--brand)' } : { color: 'var(--text-dim)' }}>主机清单</button>
        <button className="px-3 py-2 text-sm" onClick={() => setTab('conns')}
          style={tab === 'conns' ? { color: 'var(--brand-deep)', borderBottom: '2px solid var(--brand)' } : { color: 'var(--text-dim)' }}>连接与设备 ({sessions.length})</button>
      </div>
      {tab === 'conns' ? (
        <DataTable
          columns={[
            { key: 'id', title: '连接 ID', width: 120, render: (r) => String(r.id || '').slice(0, 12) },
            { key: 'note', title: '别名 / 主机', render: (r) => String(r.note || (r.device as { hostname?: string } | undefined)?.hostname || '') },
            { key: 'device', title: '设备', render: (r) => String((r.device as { os_name?: string } | undefined)?.os_name || '—') },
            { key: 'actions', title: '操作', width: 90, render: (r) => (
              <button className="tt-btn tt-btn-ghost !px-2 !py-1" onClick={() => api.close(String(r.id)).then(reloadSessions)}>断开</button>
            ) }
          ]}
          rows={sessions as unknown as Record<string, unknown>[]} rowKey={(r) => String(r.id)}
          searchKeys={['note', 'id']} />
      ) : (
      <DataTable columns={cols} rows={rows} rowKey={(r) => r.name}
        selectedKey={selected} onRowClick={(r) => setSelected(r.name)}
        searchKeys={['name', 'host', 'user', 'group', 'os_name']}
        toolbar={<>
          <button className="tt-btn tt-btn-ghost" onClick={load}><RefreshCw size={14} /> 刷新</button>
          <button className="tt-btn tt-btn-ghost" onClick={() => selected && setForm({ ...blank, ...rows.find((r) => r.name === selected), port: String(rows.find((r) => r.name === selected)?.port || 22) })} disabled={!selected}><Edit3 size={14} /> 编辑</button>
          <button className="tt-btn tt-btn-primary" onClick={() => setForm({ ...blank })}><Plus size={14} /> 添加主机</button>
        </>} />
      )}

      {form && (
        <Modal title={form.name ? `编辑 · ${form.name}` : '添加主机'}
          subtitle="保存后写入加密档案，与经典版完全一致"
          onClose={() => setForm(null)}
          footer={<>
            <button className="tt-btn tt-btn-ghost" onClick={() => setForm(null)}>取消</button>
            <button className="tt-btn tt-btn-primary" onClick={save} disabled={busy}>{busy ? '保存中…' : '保存'}</button>
          </>}>
          <div className="grid grid-cols-2 gap-4">
            {([
              ['name', '名称 *'], ['host', '主机地址 *'], ['port', '端口'], ['user', '用户名'],
              ['proto', '协议'], ['auth', '认证方式'], ['password', '密码'], ['key_path', '私钥路径'],
              ['group', '分组'], ['note', '备注']
            ] as [string, string][]).map(([key, label]) => (
              <label key={key} className={key === 'note' ? 'col-span-2' : ''}>
                <span className="text-xs" style={{ color: 'var(--text-dim)' }}>{label}</span>
                <input value={form[key] || ''} onChange={(e) => setForm({ ...form, [key]: e.target.value })}
                  type={key === 'password' ? 'password' : 'text'}
                  className="tt-input mt-1 w-full" />
              </label>
            ))}
          </div>
        </Modal>
      )}
    </div>
  )
}
