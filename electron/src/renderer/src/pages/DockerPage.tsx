import { useCallback, useEffect, useState } from 'react'
import { Boxes, Play, RefreshCw, Square, Trash2 } from 'lucide-react'
import { api } from '../api'
import { DataTable, type Column } from '../components/DataTable'

type Container = Record<string, unknown> & { name: string; image?: string; status?: string; id?: string; ports?: string }
type Props = { sid: string }

export function DockerPage({ sid }: Props) {
  const [rows, setRows] = useState<Container[]>([])
  const [images, setImages] = useState<Record<string, unknown>[]>([])
  const [what, setWhat] = useState<'containers' | 'images'>('containers')
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)

  const load = useCallback(async () => {
    if (!sid) { setErr('先连接一台设备'); return }
    setBusy(true); setErr('')
    try {
      const r = await api.docker(what, sid)
      const list = (r.containers || r.items || r.images || r.data || []) as Record<string, unknown>[]
      if (what === 'containers') setRows(list as Container[])
      else setImages(list)
    } catch (e) { setErr(e instanceof Error ? e.message : String(e)) }
    finally { setBusy(false) }
  }, [what, sid])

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

  const cols: Column<Container>[] = [
    { key: 'name', title: '名称', width: 180, render: (r) => <b style={{ color: 'var(--brand-deep)' }}>{r.name}</b> },
    { key: 'image', title: '镜像' },
    { key: 'status', title: '状态', width: 130, render: (r) => String(r.status || '').slice(0, 30) },
    { key: 'ports', title: '端口', width: 160 },
    { key: 'actions', title: '操作', width: 180, render: (r) => (
      <div className="flex gap-1">
        <button className="tt-btn tt-btn-ghost !px-2 !py-1" onClick={(e) => { e.stopPropagation(); act(r, 'start') }} title="启动"><Play size={13} /></button>
        <button className="tt-btn tt-btn-ghost !px-2 !py-1" onClick={(e) => { e.stopPropagation(); act(r, 'stop') }} title="停止"><Square size={13} /></button>
        <button className="tt-btn tt-btn-ghost !px-2 !py-1" onClick={(e) => { e.stopPropagation(); act(r, 'restart') }} title="重启"><RefreshCw size={13} /></button>
        <button className="tt-btn tt-btn-ghost !px-2 !py-1" onClick={(e) => { e.stopPropagation(); act(r, 'rm') }} title="删除"><Trash2 size={13} /></button>
      </div>
    ) }
  ]

  const imgCols: Column<Record<string, unknown>>[] = [
    { key: 'repository', title: '仓库', width: 220 },
    { key: 'tag', title: '标签', width: 120 },
    { key: 'size', title: '大小', width: 120 },
    { key: 'id', title: 'ID', width: 140 }
  ]

  return (
    <div className="h-full overflow-auto p-7 space-y-4">
      <div className="flex items-center gap-3">
        <h1 className="text-xl font-semibold" style={{ color: 'var(--text)' }}>Docker</h1>
        <div className="ml-auto flex gap-2">
          <button className={`tt-btn ${what === 'containers' ? 'tt-btn-primary' : 'tt-btn-ghost'}`}
            onClick={() => setWhat('containers')}><Boxes size={14} /> 容器</button>
          <button className={`tt-btn ${what === 'images' ? 'tt-btn-primary' : 'tt-btn-ghost'}`}
            onClick={() => setWhat('images')}><Boxes size={14} /> 镜像</button>
          <button className="tt-btn tt-btn-ghost" onClick={load} disabled={busy}><RefreshCw size={14} /> 刷新</button>
        </div>
      </div>
      {err && <div className="rounded-xl px-4 py-2 text-sm whitespace-pre-wrap"
        style={{ background: 'var(--err-soft)', color: 'var(--err)' }}>{err}</div>}
      {what === 'containers' ? (
        <DataTable columns={cols} rows={rows} rowKey={(r) => r.id || r.name}
          searchKeys={['name', 'image', 'status']} height={520} />
      ) : (
        <DataTable columns={imgCols} rows={images} rowKey={(r) => String(r.id || r.repository)}
          searchKeys={['repository', 'tag']} height={520} />
      )}
    </div>
  )
}
