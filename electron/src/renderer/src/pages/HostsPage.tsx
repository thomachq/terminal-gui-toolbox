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
  const [groupFilter, setGroupFilter] = useState('')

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

  const toast = (msg: string, ms = 5000) => {
    setErr(msg)
    window.setTimeout(() => setErr((cur) => cur === msg ? '' : cur), ms)
  }
  const [passRow, setPassRow] = useState<Host | null>(null)
  const [passValue, setPassValue] = useState('')
  const connect = async (row: Host, secret = '') => {
    setErr(''); setBusy(true)
    try {
      await api.connect({
        // profile / cred_id 让服务端从 profiles.dat + creds.dat 注入口令与私钥；
        // 加密私钥的口令前端手填（档案/桥都不回显 secret）。
        profile: row.name, cred_id: row.cred_id || '',
        key_passphrase: secret || undefined,
        protocol: row.proto || 'ssh', host: row.host || '', port: Number(row.port || 22),
        user: row.user || '', auth: row.auth || 'password',
        com_port: row.com_port, baud: row.baud, parity: row.parity,
        device_id: row.device_id, note: row.name
      })
      onConnect(); reloadSessions()
    } catch (e) { toast(String(e)) } finally { setBusy(false) }
  }
  // 私钥认证且没有凭证：先问口令（经典版在连接表单里也有这一格）
  const connectWithSecret = (row: Host) => {
    if (String(row.auth || '') === 'key' && !row.cred_id) {
      setPassRow(row); setPassValue(''); return
    }
    connect(row)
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
        <button className="tt-btn tt-btn-ghost !px-1 !py-0.5 !text-[10px]" onClick={(e) => { e.stopPropagation(); connectWithSecret(r) }} title="连接"><Cable size={12} /></button>
        <button className="tt-btn tt-btn-ghost !px-1 !py-0.5" onClick={(e) => { e.stopPropagation(); setForm({ ...blank, ...r, port: String(r.port || 22) }) }} title="编辑"><Edit3 size={12} /></button>
        <button className="tt-btn tt-btn-ghost !px-1 !py-0.5" onClick={(e) => { e.stopPropagation(); remove(r) }} title="删除"><Trash2 size={12} /></button>
        <b style={{ color: 'var(--brand-deep)' }}>{r.name}</b>
      </div>
    ) },
    { key: 'addr', title: '地址', render: (r) => `${r.host || ''}:${r.port || ''}` },
    { key: 'os_name', title: '系统', width: 90, render: (r) => String(r.os_name || '—').slice(0, 24) },
    { key: 'proto', title: '协议', width: 70 },
    { key: 'group', title: '分组', width: 90 },
    { key: 'tags', title: '标签', width: 90, render: (r) => String(r.tags || '').slice(0, 24) },
    { key: 'cred', title: '凭证', width: 70, render: (r) => r.cred ? '● 有' : '—' },
    { key: 'last_used', title: '最近连接', width: 100, render: (r) => String(r.last_used || '—') }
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
          <select value={groupFilter} onChange={(e) => setGroupFilter(e.target.value)} className="tt-input !text-xs ml-auto w-32">
            <option value="">全部分组</option>
            {Array.from(new Set(rows.map((r) => String(r.group || '未分组')))).filter((g) => g !== '未分组').map((g) => (
              <option key={g} value={g}>{g}</option>
            ))}
          </select>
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
      <DataTable columns={cols} rows={groupFilter ? rows.filter((r) => String(r.group || '未分组') === groupFilter) : rows} rowKey={(r) => r.name}
        selectedKey={selected} onRowClick={(r) => setSelected(r.name)}
        searchKeys={['name', 'host', 'user', 'group', 'os_name']}
        toolbar={<>
          <button className="tt-btn tt-btn-ghost" onClick={load}><RefreshCw size={14} /> 刷新</button>
          <button className="tt-btn tt-btn-ghost" onClick={() => selected && setForm({ ...blank, ...rows.find((r) => r.name === selected), port: String(rows.find((r) => r.name === selected)?.port || 22) })} disabled={!selected}><Edit3 size={14} /> 编辑</button>
          <button className="tt-btn tt-btn-primary" onClick={() => setForm({ ...blank })}><Plus size={14} /> 添加主机</button>
        </>} />
      )}

      {form && (
        <Modal title={form.name ? '编辑主机' : '添加主机'} subtitle={form.name ? '编辑主机' : '添加主机'} width={680}
          onClose={() => setForm(null)}
          footer={<>
            <button className="tt-btn tt-btn-ghost" onClick={() => setForm(null)}>取消</button>
            <button className="tt-btn tt-btn-primary" onClick={save} disabled={busy}>{busy ? '保存中…' : '确定'}</button>
          </>}>
          <div className="rounded-xl p-4 space-y-3" style={{ background: 'var(--alt)' }}>
            {/* 经典版 host_form：单列 + 右侧说明 */}
            {([
              ['name', '名称 *', '清单里显示的名字，同一名称会覆盖原记录', 'text'],
              ['proto', '协议', '', 'select:ssh,telnet,local,com,adb,hdc'],
              ['host', '地址', 'IP 或域名；IPv6 直接写', 'text'],
              ['port', '端口', '', 'text'],
              ['user', '用户', '', 'text'],
              ['os_name', '目标系统', '决定提权方式；留「自动」的话连上后按 uname / ver 认出来并记住', 'select:自动,Linux / Unix,Windows,网络设备,Android'],
              ['auth', '认证', '', 'select:password,key,agent'],
              ['key_path', '私钥路径', '留空表示用 SSH 默认密钥或已在 agent 里的密钥', 'text'],
              ['key_pass', '私钥密码', '', 'password'],
              ['tags', '标签', '逗号分隔，例如：web，生产，上海', 'text'],
              ['cred', '凭证', '选了凭证就以凭证为准，上面手填的口令不生效', 'select:不使用凭证（手填口令）'],
              ['proxy', '代理', '从「代理池」里挑一条链路进来', 'select:直连（不走代理）'],
            ] as [string, string, string, string][]).map(([key, label, hint, type]) => (
              <div key={key} className="grid grid-cols-[92px_1fr_1fr] items-center gap-3">
                <span className="text-xs" style={{ color: 'var(--text-dim)' }}>{label}</span>
                {type.startsWith('select:')
                  ? <select value={form[key] || type.split(':')[1].split(',')[0]}
                      onChange={(e) => setForm({ ...form, [key]: e.target.value })} className="tt-input !text-xs">
                      {type.slice(7).split(',').map((v) => <option key={v} value={v === '自动' ? '' : v}>{v}</option>)}
                    </select>
                  : <input value={form[key] || ''} onChange={(e) => setForm({ ...form, [key]: e.target.value })}
                      type={type === 'password' ? 'password' : 'text'} className="tt-input !text-xs" />}
                <span className="text-[10px] leading-tight" style={{ color: 'var(--text-mute)' }}>{hint}</span>
              </div>
            ))}
            <div className="grid grid-cols-[92px_1fr_1fr] items-center gap-3">
              <span />
              <label className="flex items-center gap-2 text-xs" style={{ color: 'var(--text)' }}>
                <input type="checkbox" checked={form.auto_sudo !== '0'} onChange={(e) => setForm({ ...form, auto_sudo: e.target.checked ? '1' : '0' })} />
                连接后自动提权
              </label>
              <span className="text-[10px]" style={{ color: 'var(--text-mute)' }}>类 Unix 执行 sudo -i，交换机 / 路由器进 enable；不勾也能用，写操作时才问密码</span>
            </div>
            <div className="grid grid-cols-[92px_1fr_1fr] items-center gap-3">
              <span className="text-xs" style={{ color: 'var(--text-dim)' }}>sudo 密码</span>
              <input value={form.sudo_pass || ''} onChange={(e) => setForm({ ...form, sudo_pass: e.target.value })}
                type="password" className="tt-input !text-xs" />
              <span className="text-[10px]" style={{ color: 'var(--text-mute)' }}>留空表示每次询问</span>
            </div>
            <div className="grid grid-cols-[92px_1fr_1fr] items-center gap-3">
              <span className="text-xs" style={{ color: 'var(--text-dim)' }}>分组</span>
              <input value={form.group || ''} onChange={(e) => setForm({ ...form, group: e.target.value })}
                className="tt-input !text-xs" />
              <span className="text-[10px]" style={{ color: 'var(--text-mute)' }}>留空归到「未分组」</span>
            </div>
          </div>
        </Modal>
      )}
      {passRow && <Modal title={`连接 · ${passRow.name}`} subtitle="私钥已加密，输入私钥口令后连接（口令不落盘、不回显）" width={480}
        onClose={() => setPassRow(null)}
        footer={<>
          <button className="tt-btn tt-btn-ghost" onClick={() => setPassRow(null)}>取消</button>
          <button className="tt-btn tt-btn-primary" onClick={() => { const r = passRow; setPassRow(null); connect(r, passValue) }} disabled={busy}>连接</button>
        </>}>
        <label className="block">
          <span className="text-xs" style={{ color: 'var(--text-dim)' }}>私钥口令</span>
          <input type="password" autoFocus value={passValue}
            onChange={(e) => setPassValue(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter') { const r = passRow; setPassRow(null); connect(r, passValue) } }}
            className="tt-input mt-1 w-full !text-xs" placeholder="私钥的 passphrase" />
        </label>
        <div className="mt-2 text-[10px]" style={{ color: 'var(--text-mute)' }}>
          档案 {String(passRow.key_path || '')} · 用户 {String(passRow.user || '')}
        </div>
      </Modal>}
    </div>
  )
}
