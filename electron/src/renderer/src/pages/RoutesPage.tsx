import { useCallback, useEffect, useState } from 'react'
import { AlertTriangle, Edit3, Plus, RefreshCw, RotateCcw, Star, Trash2 } from 'lucide-react'
import { api } from '../api'
import { DataTable, type Column } from '../components/DataTable'
import { Modal } from '../components/Modal'

type RouteRow = Record<string, unknown> & {
  dst?: string; via?: string; dev?: string; metric?: number
  src?: string; kind?: string; raw?: string; __i?: number
}
type Props = { sid: string }
const blank = { dst: '0.0.0.0/0', via: '', dev: '', metric: '0', persist: false }

/** 经典版 routes_page：KV 信息 + 刷新/新增/编辑/删除选中/设为默认/撤销上一步 + 当前路由表。 */
export function RoutesPage({ sid }: Props) {
  const [rows, setRows] = useState<RouteRow[]>([])
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)
  const [selected, setSelected] = useState('')
  const [form, setForm] = useState<(Record<string, unknown> & { edit?: boolean }) | null>(null)
  const [undo, setUndo] = useState<{ action: string; old: RouteRow; new?: RouteRow } | null>(null)
  const [undoCmds, setUndoCmds] = useState<string[]>([])
  const [log, setLog] = useState('')

  const load = useCallback(async () => {
    if (!sid) { setErr('先连接一台设备'); return }
    setBusy(true); setErr('')
    try {
      const r = await api.exec(sid, 'ip route show 2>/dev/null || route -n 2>/dev/null', 30)
      const text = r.out || ''
      setRows(text.split('\n').filter(Boolean).map((line, i) => ({
        __i: i, raw: line,
        dst: line.split(' ')[0],
        via: (line.match(/via (\S+)/) || [])[1] || '',
        dev: (line.match(/dev (\S+)/) || [])[1] || '',
        metric: Number((line.match(/metric (\d+)/) || [])[1] || 0),
        src: (line.match(/src (\S+)/) || [])[1] || '',
        kind: line.includes('default') ? '默认' : '静态'
      })))
    } catch (e) { setErr(String(e)) } finally { setBusy(false) }
  }, [sid])
  useEffect(() => { if (sid) load() }, [load])

  const cur = rows.find((r) => String(r.__i) === selected) || rows[0]
  const asRoute = (r: Record<string, unknown>) => ({
    dst: String(r.dst || ''), via: String(r.via || ''), dev: String(r.dev || ''),
    metric: Number(r.metric || 0), persist: !!r.persist
  })

  // 生成命令 → 备份 → 确认 → 执行 → 记录撤销
  const apply = async (action: string, route: Record<string, unknown>, old?: RouteRow, label = '') => {
    setBusy(true)
    try {
      const plan = await api.core<string[]>('routes.plan', {
        backend: {}, action, route: asRoute(route), old: old ? asRoute(old) : undefined
      })
      const cmds = plan.result || []
      if (!cmds.length) { setErr('没能生成命令'); return }
      setLog(`${label || action}\n` + cmds.map((c) => `  $ ${c}`).join('\n'))
      if (!window.confirm(`${label || action}\n\n将执行：\n${cmds.join('\n')}\n\n写前会先备份到 data/route_backup/，可能断网，确定继续？`)) return
      // 备份
      const stamp = new Date().toISOString().replace(/[-:T]/g, '').slice(0, 13)
      const bk = await api.exec(sid, `mkdir -p data/route_backup 2>/dev/null; ip route show > data/route_backup/routes-${stamp}.txt 2>/dev/null; echo data/route_backup/routes-${stamp}.txt`, 20)
      const backup = (bk.out || '').trim().split('\n').filter(Boolean).pop() || ''
      // 执行
      for (const c of cmds) {
        const r = await api.exec(sid, c, 30)
        if (r.rc !== 0) { setErr(`执行失败：${c}\n${r.err || r.out}`); return }
      }
      setLog((s) => s + `\n[完成] 备份：${backup || '无'}`)
      // 记录撤销命令
      try {
        const u = await api.core<{ cmds?: string[] }>('routes.undo_cmds', {
          backend: {}, action, old: old ? asRoute(old) : asRoute(route), new: old ? asRoute(route) : undefined
        })
        setUndo({ action, old: old || route, new: old ? route : undefined })
        setUndoCmds(u.result?.cmds || [])
      } catch { setUndo(null); setUndoCmds([]) }
      load()
    } catch (e) { setErr(String(e)) } finally { setBusy(false) }
  }
  const doUndo = async () => {
    if (!undo) return
    if (!window.confirm(`撤销上一步（${undo.action}）？\n\n${undoCmds.map((c) => '$ ' + c).join('\n')}\n\n会再次备份。`)) return
    for (const c of undoCmds) {
      const r = await api.exec(sid, c, 30)
      if (r.rc !== 0) { setErr(`撤销失败：${c}\n${r.err || r.out}`); return }
    }
    setUndo(null); setUndoCmds([]); load()
  }
  const saveForm = async () => {
    if (!form) return
    if (!form.dst) { setErr('目标网段必填'); return }
    if (form.action !== 'del' && !form.via) { setErr('网关必填'); return }
    await apply(form.action as string, form, form.edit ? cur : undefined,
      form.edit ? '编辑路由' : form.action === 'del' ? '删除路由' : '新增路由')
    setForm(null)
  }

  const cols: Column<RouteRow>[] = [
    { key: 'dst', title: '目标网段', width: 150, render: (r) => (
      <span style={{ color: String(r.kind) === '默认' ? 'var(--brand)' : 'var(--text)', fontWeight: String(r.kind) === '默认' ? 600 : 400 }}>
        {String(r.dst || '')}
      </span>
    ) },
    { key: 'via', title: '网关', width: 140 },
    { key: 'dev', title: '接口 / 出站', width: 110 },
    { key: 'metric', title: '跃点', width: 70 },
    { key: 'src', title: '来源', width: 110 },
    { key: 'kind', title: '类型', width: 80 }
  ]

  return (
    <div className="h-full overflow-auto p-6 space-y-4">
      <div className="flex items-center gap-2">
        <h1 className="text-xl font-semibold" style={{ color: 'var(--text)' }}>路由表</h1>
        <span className="text-[11px]" style={{ color: 'var(--text-mute)' }}>点「刷新」读取设备当前路由表。</span>
      </div>
      {err && <div className="rounded-xl px-4 py-2 text-sm whitespace-pre-wrap" style={{ background: 'var(--err-soft)', color: 'var(--err)' }}>{err}</div>}

      <div className="tt-card p-4 space-y-3">
        <div className="grid grid-cols-5 gap-3 text-xs">
          {[['后端', 'ip route'], ['路由条数', String(rows.length)], ['默认路由', String(rows.filter((r) => String(r.kind) === '默认').length)], ['可写', '是'], ['持久化', 'route -p']].map(([k, v]) => (
            <div key={k}><span style={{ color: 'var(--text-mute)' }}>{k}：</span><span style={{ color: 'var(--text)' }}>{v}</span></div>
          ))}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button className="tt-btn tt-btn-primary !text-xs" onClick={load} disabled={busy}><RefreshCw size={13} /> 刷新</button>
          <button className="tt-btn tt-btn-ghost !text-xs" disabled={!sid} onClick={() => setForm({ ...blank, action: 'add' })}><Plus size={13} /> 新增路由</button>
          <button className="tt-btn tt-btn-ghost !text-xs" disabled={!cur} onClick={() => setForm({ ...blank, action: 'edit', edit: true, dst: cur?.dst, via: cur?.via, dev: cur?.dev, metric: String(cur?.metric || 0) })}><Edit3 size={13} /> 编辑</button>
          <button className="tt-btn tt-btn-ghost !text-xs" disabled={!cur} onClick={() => cur && apply('del', cur, undefined, '删除选中路由')}><Trash2 size={13} /> 删除选中</button>
          <button className="tt-btn tt-btn-ghost !text-xs" disabled={!cur} onClick={() => cur && apply('default', cur, undefined, '设为默认路由')}><Star size={13} /> 设为默认</button>
          <button className="tt-btn tt-btn-ghost !text-xs ml-auto" disabled={!undo} onClick={doUndo}><RotateCcw size={13} /> 撤销上一步</button>
        </div>
      </div>

      <div className="tt-card p-4">
        <div className="flex items-center gap-2 mb-2">
          <b className="text-sm" style={{ color: 'var(--text)' }}>当前路由</b>
          <span className="text-[11px]" style={{ color: 'var(--text-mute)' }}>双击编辑 · 右键更多 · 写操作前自动备份</span>
        </div>
        <DataTable columns={cols} rows={rows} rowKey={(r) => String(r.__i)}
          selectedKey={selected} onRowClick={(r) => setSelected(String(r.__i))}
          onRowDoubleClick={(r) => setForm({ ...blank, action: 'edit', edit: true, dst: r.dst, via: r.via, dev: r.dev, metric: String(r.metric || 0) })}
          searchKeys={['dst', 'via', 'dev', 'src']} height={400} />
      </div>

      {log && <div className="tt-card p-4">
        <div className="text-sm font-medium mb-2" style={{ color: 'var(--text)' }}>操作记录</div>
        <pre className="text-xs whitespace-pre-wrap" style={{ color: 'var(--text-dim)' }}>{log}</pre>
      </div>}

      {form && <Modal title={form.edit ? '编辑路由' : form.action === 'del' ? '删除路由' : '新增路由'} width={560}
        onClose={() => setForm(null)}
        footer={<><button className="tt-btn tt-btn-ghost" onClick={() => setForm(null)}>取消</button>
          <button className="tt-btn tt-btn-primary" onClick={saveForm} disabled={busy}>备份并写入</button></>}>
        <div className="space-y-3">
          <label className="block"><span className="text-xs" style={{ color: 'var(--text-dim)' }}>目标网段 *</span>
            <input value={String(form.dst || '')} onChange={(e) => setForm({ ...form, dst: e.target.value })}
              className="tt-input mt-1 w-full font-mono !text-xs" placeholder="0.0.0.0/0" /></label>
          <label className="block"><span className="text-xs" style={{ color: 'var(--text-dim)' }}>网关 *</span>
            <input value={String(form.via || '')} onChange={(e) => setForm({ ...form, via: e.target.value })}
              className="tt-input mt-1 w-full font-mono !text-xs" /></label>
          <label className="block"><span className="text-xs" style={{ color: 'var(--text-dim)' }}>接口</span>
            <input value={String(form.dev || '')} onChange={(e) => setForm({ ...form, dev: e.target.value })}
              className="tt-input mt-1 w-full !text-xs" /></label>
          <label className="block"><span className="text-xs" style={{ color: 'var(--text-dim)' }}>跃点</span>
            <input value={String(form.metric || '0')} onChange={(e) => setForm({ ...form, metric: e.target.value })}
              className="tt-input mt-1 w-full !text-xs" /></label>
          <label className="flex items-center gap-2 text-xs"><input type="checkbox" checked={!!form.persist}
            onChange={(e) => setForm({ ...form, persist: e.target.checked })} /> 重启后保留（route -p）</label>
          <div className="flex items-start gap-2 text-[11px] px-3 py-2 rounded-lg" style={{ background: 'var(--warn-soft)', color: 'var(--warn)' }}>
            <AlertTriangle size={13} className="shrink-0 mt-0.5" /> 改路由可能断网；写前自动备份，失败可「撤销上一步」。
          </div>
        </div>
      </Modal>}
    </div>
  )
}
