import { useCallback, useEffect, useState } from 'react'
import { Clipboard, RefreshCw, ScanSearch, TerminalSquare } from 'lucide-react'
import { api } from '../api'
import { DataTable, type Column } from '../components/DataTable'

export type ToolSpec = {
  label: string; cmd: string; parser?: string; argKey?: string
  columns?: { key: string; title: string; width?: number }[]
  hint?: string
}
type Props = {
  name: string; sid: string; hint?: string
  tabs?: string[]
  tools: ToolSpec[]
  targetLabel?: string
}

/** 经典版探测页外壳：卡片 + 工具按钮 + 表格/原始输出分段，数据走真实命令 + core 解析。 */
export function ClassicInspectPage({ name, sid, hint, tabs = [], tools, targetLabel }: Props) {
  const [active, setActive] = useState(0)
  const [tab, setTab] = useState(tabs[0] || '')
  const [target, setTarget] = useState('')
  const [rows, setRows] = useState<Record<string, unknown>[]>([])
  const [raw, setRaw] = useState('')
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)
  const [view, setView] = useState<'table' | 'raw'>('table')

  const run = useCallback(async (idx = active) => {
    if (!sid) { setErr('先连接一台设备'); return }
    const c = tools[idx]
    if (!c) return
    setBusy(true); setErr(''); setRaw(''); setRows([])
    try {
      const cmd = target && targetLabel ? `${c.cmd} ${target}` : c.cmd
      const res = await api.exec(sid, cmd, 60)
      const text = res.out || ''
      setRaw(text)
      if (c.parser) {
        const r = await api.core<unknown[]>(c.parser, { [c.argKey || 'text']: text })
        const list = Array.isArray(r.result) ? r.result : []
        setRows(list.map((x, i) => ({ ...(x as Record<string, unknown>), __i: i })))
      } else {
        setRows(text.split('\n').filter(Boolean).slice(0, 200).map((line, i) => ({ line: i + 1, text: line })))
      }
    } catch (e) { setErr(e instanceof Error ? e.message : String(e)) }
    finally { setBusy(false) }
  }, [active, tools, sid, target, targetLabel])

  useEffect(() => { if (sid) run(0) }, [sid]) // eslint-disable-line react-hooks/exhaustive-deps

  const spec = tools[active]
  const keys = spec?.columns?.map((c) => c.key)
    || (rows.length ? Object.keys(rows[0]).filter((k) => k !== '_tone' && k !== '__i').slice(0, 8) : ['text'])
  const titleOf = (k: string) => spec?.columns?.find((c) => c.key === k)?.title || k
  const cols: Column<Record<string, unknown>>[] = keys.map((k) => ({
    key: k, title: titleOf(k), width: spec?.columns?.find((c) => c.key === k)?.width,
    render: (r) => String(r[k] ?? '').slice(0, 120)
  }))

  return (
    <div className="h-full overflow-auto p-6 space-y-4">
      <div className="flex items-center gap-2">
        <h1 className="text-xl font-semibold" style={{ color: 'var(--text)' }}>{name}</h1>
        <button className="tt-btn tt-btn-ghost !py-1" onClick={() => run()} disabled={busy}><RefreshCw size={13} /> 刷新</button>
        <button className="tt-btn tt-btn-ghost !py-1 ml-auto"
          onClick={() => navigator.clipboard?.writeText(raw)}><Clipboard size={13} /> 复制原始输出</button>
      </div>

      {targetLabel && (
        <div className="tt-card p-4 flex items-center gap-3">
          <span className="text-xs" style={{ color: 'var(--text-dim)' }}>{targetLabel}</span>
          <input value={target} onChange={(e) => setTarget(e.target.value)}
            placeholder="主机 / IP" className="tt-input !text-xs flex-1" />
        </div>
      )}

      <div className="tt-card p-4">
        <div className="flex flex-wrap gap-2 mb-2">
          {tools.map((c, i) => (
            <button key={c.label} onClick={() => { setActive(i); run(i) }}
              className={`tt-btn ${i === active ? 'tt-btn-primary' : 'tt-btn-ghost'} !text-xs`}>
              <ScanSearch size={13} /> {c.label}
            </button>
          ))}
        </div>
        {spec?.hint && <p className="text-xs" style={{ color: 'var(--text-mute)' }}>{spec.hint}</p>}
        {tabs.length > 0 && (
          <div className="flex gap-1 mt-2" style={{ borderBottom: '1px solid var(--border)' }}>
            {tabs.map((t) => (
              <button key={t} className="px-3 py-1.5 text-xs" onClick={() => setTab(t)}
                style={tab === t
                  ? { color: 'var(--brand-deep)', borderBottom: '2px solid var(--brand)' }
                  : { color: 'var(--text-dim)' }}>{t}</button>
            ))}
          </div>
        )}
      </div>

      {err && <div className="rounded-xl px-4 py-2 text-sm" style={{ background: 'var(--err-soft)', color: 'var(--err)' }}>{err}</div>}

      <div className="tt-card p-4">
        <div className="flex items-center gap-2 mb-2">
          <TerminalSquare size={14} style={{ color: 'var(--brand)' }} />
          <b className="text-sm" style={{ color: 'var(--text)' }}>输出</b>
          <span className="text-[11px]" style={{ color: 'var(--text-mute)' }}>{rows.length} 条</span>
          <div className="ml-auto flex gap-1">
            <button className={`tt-btn !text-[10px] ${view === 'table' ? 'tt-btn-primary' : 'tt-btn-ghost'}`}
              onClick={() => setView('table')}>表格</button>
            <button className={`tt-btn !text-[10px] ${view === 'raw' ? 'tt-btn-primary' : 'tt-btn-ghost'}`}
              onClick={() => setView('raw')}>原始输出</button>
          </div>
        </div>
        {view === 'table'
          ? <DataTable columns={cols} rows={rows} rowKey={(r) => String(r.__i ?? r.line ?? '')} searchKeys={keys} height={420} />
          : <pre className="text-xs whitespace-pre-wrap max-h-[420px] overflow-auto p-3 rounded-lg"
              style={{ background: 'var(--alt)', color: 'var(--text)' }}>{raw || '（无输出，先连接设备并刷新）'}</pre>}
      </div>
      {hint && <div className="text-[11px]" style={{ color: 'var(--text-mute)' }}>{hint}</div>}
    </div>
  )
}
