import { useCallback, useEffect, useState } from 'react'
import { AlertTriangle, RefreshCw, Route as RouteIcon } from 'lucide-react'
import { api } from '../api'
import { DataTable, type Column } from '../components/DataTable'

type RouteRow = Record<string, unknown> & { dst?: string; via?: string; dev?: string; metric?: number }
type Props = { sid: string }

export function RoutesPage({ sid }: Props) {
  const [rows, setRows] = useState<RouteRow[]>([])
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)
  const [log, setLog] = useState('')

  const load = useCallback(async () => {
    if (!sid) { setErr('先连接一台设备'); return }
    setBusy(true); setErr('')
    try {
      const r = await api.exec(sid, 'ip route show 2>/dev/null || route -n 2>/dev/null', 30)
      const text = r.out || ''
      setRows(text.split('\n').filter(Boolean).map((line, i) => ({
        __i: i, raw: line, dst: line.split(' ')[0],
        via: (line.match(/via (\S+)/) || [])[1] || '',
        dev: (line.match(/dev (\S+)/) || [])[1] || ''
      })))
    } catch (e) { setErr(String(e)) } finally { setBusy(false) }
  }, [sid])

  useEffect(() => { if (sid) load() }, [load])

  const plan = async (action: string, row: RouteRow) => {
    setBusy(true)
    try {
      // 用经典版 core 生成命令（不自己拼），再交给用户确认
      const result = await api.core<string[]>('routes.plan', {
        backend: {}, action, route: { dst: row.dst, via: row.via, dev: row.dev }
      })
      const cmds = result.result || []
      setLog(`${action} ${row.dst}\n` + cmds.map((c) => `  $ ${c}`).join('\n'))
    } catch (e) { setErr(String(e)) } finally { setBusy(false) }
  }

  const cols: Column<RouteRow>[] = [
    { key: 'dst', title: '目标网段', width: 160 },
    { key: 'via', title: '网关', width: 140 },
    { key: 'dev', title: '接口', width: 100 },
    { key: 'raw', title: '原始行' },
    { key: 'actions', title: '操作', width: 130, render: (r) => (
      <div className="flex gap-1">
        <button className="tt-btn tt-btn-ghost !px-2 !py-1" onClick={(e) => { e.stopPropagation(); plan('del', r) }} title="生成删除计划">删</button>
        <button className="tt-btn tt-btn-ghost !px-2 !py-1" onClick={(e) => { e.stopPropagation(); plan('default', r) }} title="设为默认">默认</button>
      </div>
    ) }
  ]

  return (
    <div className="h-full overflow-auto p-7 space-y-4">
      <div className="flex items-center gap-3">
        <h1 className="text-xl font-semibold" style={{ color: 'var(--text)' }}>路由表</h1>
        <div className="ml-auto flex gap-2">
          <button className="tt-btn tt-btn-ghost" onClick={load} disabled={busy}><RefreshCw size={14} /> 刷新</button>
        </div>
      </div>
      <div className="flex items-start gap-2 text-xs px-4 py-3 rounded-xl"
        style={{ background: 'var(--warn-soft)', color: 'var(--warn)' }}>
        <AlertTriangle size={15} className="shrink-0 mt-0.5" />
        改路由会影响网络连通性；这里只生成命令计划，不自动执行。确认后再去终端执行。
      </div>
      {err && <div className="rounded-xl px-4 py-2 text-sm" style={{ background: 'var(--err-soft)', color: 'var(--err)' }}>{err}</div>}
      <DataTable columns={cols} rows={rows} rowKey={(r) => String(r.__i)}
        searchKeys={['dst', 'via', 'dev', 'raw']} height={420}
        toolbar={<><RouteIcon size={14} style={{ color: 'var(--brand)' }} /> {rows.length} 条路由</>} />
      {log && <div className="tt-card p-5">
        <div className="text-sm font-medium mb-2" style={{ color: 'var(--text)' }}>命令计划（未执行）</div>
        <pre className="text-xs whitespace-pre-wrap" style={{ color: 'var(--text-dim)' }}>{log}</pre>
      </div>}
    </div>
  )
}
