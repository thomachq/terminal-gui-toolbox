import { useCallback, useEffect, useState } from 'react'
import {
  Boxes, FileText, Play, Plus, RefreshCw, Square, Trash2, Zap
} from 'lucide-react'
import { api } from '../api'
import { DataTable, type Column } from '../components/DataTable'
import { Modal } from '../components/Modal'

type Container = Record<string, unknown> & {
  name: string; image?: string; status?: string; id?: string; ports?: string
  detail?: string
}
type Props = { sid: string }
type Tab = 'containers' | 'images' | 'stats'

export function DockerPage({ sid }: Props) {
  const [rows, setRows] = useState<Container[]>([])
  const [images, setImages] = useState<Record<string, unknown>[]>([])
  const [stats, setStats] = useState<Record<string, unknown>[]>([])
  const [tab, setTab] = useState<Tab>('containers')
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)
  const [version, setVersion] = useState('—')
  const [logs, setLogs] = useState<{ name: string; text: string } | null>(null)
  const [newForm, setNewForm] = useState(false)
  const [form, setForm] = useState<Record<string, string>>({ image: '', name: '', ports: '', volumes: '', env: '', restart: 'no', extra: '', detach: '1' })

  const load = useCallback(async () => {
    if (!sid) { setErr('先连接一台设备'); return }
    setBusy(true); setErr('')
    try {
      const v = await api.exec(sid, 'docker version --format "{{.Server.Version}}" 2>/dev/null', 30)
      setVersion(v.out?.trim() || '未检测到 Docker')
      const r = await api.docker(tab === 'images' ? 'images' : 'containers', sid)
      const info = (r.docker || {}) as { status?: string; version?: string; detail?: string }
      if (info.version) setVersion(String(info.version))
      if (r.ready === false) {
        setErr(`${String(r.title || 'Docker 不可用')}${r.why ? '：' + String(r.why) : (info.detail ? '：' + info.detail : '')}`)
      }
      const list = (r.containers || r.items || r.images || r.data || []) as Record<string, unknown>[]
      if (tab === 'containers') setRows(list as Container[])
      else if (tab === 'images') setImages(list)
      if (tab === 'stats') {
        const s = await api.exec(sid, 'docker stats --no-stream --format "table {{.Name}}\\t{{.CPUPerc}}\\t{{.MemPerc}}\\t{{.MemUsage}}\\t{{.NetIO}}\\t{{.BlockIO}}\\t{{.PIDs}}" 2>/dev/null', 40)
        const lines = (s.out || '').split('\n').filter(Boolean)
        setStats(lines.slice(1).map((l, i) => {
          const p = l.split(/\s+/)
          return { __i: i, name: p[0], cpu: p[1], mem: p[2], memUsage: p[3], net: p[4], disk: p[5], pids: p[6] }
        }))
      }
    } catch (e) { setErr(e instanceof Error ? e.message : String(e)) }
    finally { setBusy(false) }
  }, [tab, sid])

  useEffect(() => { load() }, [load])

  const act = async (c: Container, action: string) => {
    if (!window.confirm(`${action} 容器「${c.name}」？`)) return
    setBusy(true)
    try {
      const res = await api.exec(sid, `docker ${action} ${c.id || c.name}`, 60)
      if (res.rc !== 0) setErr(res.err || res.out || `rc=${res.rc}`)
      else load()
    } catch (e) { setErr(String(e)) } finally { setBusy(false) }
  }
  const showLogs = async (c: Container) => {
    try {
      const r = await api.exec(sid, `docker logs --tail 80 ${c.id || c.name} 2>&1`, 40)
      setLogs({ name: c.name, text: r.out || r.err || '（无日志）' })
    } catch (e) { setErr(String(e)) }
  }
  const runNew = async () => {
    if (!form.image.trim()) { setErr('镜像不能为空'); return }
    const args = [
      'docker run', form.detach === '1' ? '-d' : '-it',
      ...(form.name.trim() ? [`--name ${form.name.trim()}`] : []),
      ...(form.ports.trim() ? form.ports.split(/[,，]/).map((p) => `-p ${p.trim()}`) : []),
      ...(form.volumes.trim() ? form.volumes.split(/[,，]/).map((v) => `-v ${v.trim()}`) : []),
      ...(form.env.trim() ? form.env.split(/[,，]/).map((e) => `-e ${e.trim()}`) : []),
      `--restart ${form.restart || 'no'}`, form.extra.trim(), form.image.trim()
    ].filter(Boolean).join(' ')
    try {
      const r = await api.exec(sid, args, 90)
      if (r.rc !== 0) setErr(r.err || r.out || `rc=${r.rc}`)
      else { setNewForm(false); load() }
    } catch (e) { setErr(String(e)) }
  }

  const cols: Column<Container>[] = [
    { key: 'name', title: '容器', width: 180, render: (r) => <b style={{ color: 'var(--brand-deep)' }}>{r.name}</b> },
    { key: 'image', title: '镜像', width: 160 },
    { key: 'status', title: '状态', width: 130, render: (r) => String(r.status || '').slice(0, 30) },
    { key: 'detail', title: '详情', width: 160, render: (r) => String(r.detail || '—').slice(0, 40) },
    { key: 'ports', title: '端口', width: 180 },
    { key: 'id', title: 'ID', width: 140, render: (r) => String(r.id || '').slice(0, 12) },
    { key: 'actions', title: '操作', width: 210, render: (r) => (
      <div className="flex gap-1">
        <button className="tt-btn tt-btn-ghost !px-1 !py-0.5" title="启动" onClick={() => act(r, 'start')}><Play size={12} /></button>
        <button className="tt-btn tt-btn-ghost !px-1 !py-0.5" title="停止" onClick={() => act(r, 'stop')}><Square size={12} /></button>
        <button className="tt-btn tt-btn-ghost !px-1 !py-0.5" title="重启" onClick={() => act(r, 'restart')}><RefreshCw size={12} /></button>
        <button className="tt-btn tt-btn-ghost !px-1 !py-0.5" title="日志" onClick={() => showLogs(r)}><FileText size={12} /></button>
        <button className="tt-btn tt-btn-ghost !px-1 !py-0.5" title="删除" onClick={() => act(r, 'rm')}><Trash2 size={12} /></button>
      </div>
    ) }
  ]
  const imgCols: Column<Record<string, unknown>>[] = [
    { key: 'repository', title: '仓库', width: 220 },
    { key: 'tag', title: '标签', width: 120 },
    { key: 'id', title: 'ID', width: 140 },
    { key: 'size', title: '大小', width: 120 },
    { key: 'created', title: '创建', width: 140 },
  ]
  const statCols: Column<Record<string, unknown>>[] = [
    { key: 'name', title: '容器', width: 180 },
    { key: 'cpu', title: 'CPU %', width: 90 },
    { key: 'mem', title: '内存 %', width: 90 },
    { key: 'memUsage', title: '内存用量', width: 140 },
    { key: 'net', title: '网络 I/O', width: 140 },
    { key: 'disk', title: '磁盘 I/O', width: 140 },
    { key: 'pids', title: '进程', width: 80 },
  ]

  return (
    <div className="h-full overflow-auto p-6 space-y-4">
      <div className="flex items-center gap-2">
        <h1 className="text-xl font-semibold" style={{ color: 'var(--text)' }}>Docker</h1>
        <div className="ml-auto flex gap-2">
          <button className="tt-btn tt-btn-primary !text-xs" onClick={load} disabled={busy}><RefreshCw size={13} /> 重新检测</button>
          <button className="tt-btn tt-btn-secondary !text-xs" onClick={() => setNewForm(true)} disabled={!sid}><Plus size={13} /> 新起容器</button>
        </div>
      </div>
      {err && <div className="rounded-xl px-4 py-2 text-sm whitespace-pre-wrap" style={{ background: 'var(--err-soft)', color: 'var(--err)' }}>{err}</div>}

      <div className="tt-card p-4 flex items-center gap-4">
        <span className="text-xs" style={{ color: 'var(--text-dim)' }}>检测状态</span>
        <span className="text-xs px-2 py-0.5 rounded" style={{ background: version === '未检测到 Docker' ? 'var(--warn-soft)' : 'var(--ok-soft)', color: version === '未检测到 Docker' ? 'var(--warn)' : 'var(--ok)' }}>
          {version === '未检测到 Docker' ? '未检测到' : '就绪'}
        </span>
        <span className="text-xs" style={{ color: 'var(--text)' }}>版本 {version}</span>
        <span className="ml-auto flex items-center gap-1 text-[11px]" style={{ color: 'var(--text-mute)' }}><Zap size={12} /> 容器 {rows.length} · 镜像 {images.length}</span>
      </div>

      <div className="flex gap-1" style={{ borderBottom: '1px solid var(--border)' }}>
        {([['containers', '容器'], ['images', '镜像'], ['stats', '资源占用']] as [Tab, string][]).map(([k, label]) => (
          <button key={k} className="px-3 py-2 text-sm flex items-center gap-1.5" onClick={() => setTab(k)}
            style={tab === k ? { color: 'var(--brand-deep)', borderBottom: '2px solid var(--brand)' } : { color: 'var(--text-dim)' }}>
            <Boxes size={14} /> {label}
          </button>
        ))}
      </div>

      {tab === 'containers' && <DataTable columns={cols} rows={rows} rowKey={(r) => r.id || r.name} searchKeys={['name', 'image', 'status']} height={480} />}
      {tab === 'images' && <DataTable columns={imgCols} rows={images} rowKey={(r) => String(r.id || r.repository)} searchKeys={['repository', 'tag']} height={480} />}
      {tab === 'stats' && <DataTable columns={statCols} rows={stats} rowKey={(r) => String(r.__i)} searchKeys={['name']} height={480} />}

      {logs && <Modal title={`日志 · ${logs.name}`} width={820} onClose={() => setLogs(null)}
        footer={<button className="tt-btn tt-btn-ghost" onClick={() => setLogs(null)}>关闭</button>}>
        <pre className="text-xs whitespace-pre-wrap max-h-[520px] overflow-auto">{logs.text}</pre>
      </Modal>}
      {newForm && <Modal title="新起容器" width={620} onClose={() => setNewForm(false)}
        footer={<><button className="tt-btn tt-btn-ghost" onClick={() => setNewForm(false)}>取消</button>
          <button className="tt-btn tt-btn-primary" onClick={runNew}>运行</button></>}>
        <div className="space-y-3">
          {([['image', '镜像 *'], ['name', '容器名'], ['ports', '端口映射（逗号分隔）'], ['volumes', '卷映射（逗号分隔）'],
            ['env', '环境变量（逗号分隔）'], ['restart', '重启策略'], ['extra', '附加参数']] as [string, string][]).map(([k, label]) => (
            <label key={k} className="block">
              <span className="text-xs" style={{ color: 'var(--text-dim)' }}>{label}</span>
              <input value={form[k] || ''} onChange={(e) => setForm({ ...form, [k]: e.target.value })} className="tt-input mt-1 w-full !text-xs" />
            </label>
          ))}
          <label className="flex items-center gap-2 text-xs"><input type="checkbox" checked={form.detach === '1'}
            onChange={(e) => setForm({ ...form, detach: e.target.checked ? '1' : '0' })} /> 后台运行</label>
        </div>
      </Modal>}
    </div>
  )
}
