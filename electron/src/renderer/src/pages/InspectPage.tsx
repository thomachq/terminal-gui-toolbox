import { useCallback, useEffect, useState } from 'react'
import { Database, RefreshCw, ScanSearch, Wrench } from 'lucide-react'
import { api } from '../api'
import { DataTable, type Column } from '../components/DataTable'

type Props = {
  name: string; sid: string
  commands: { label: string; cmd: string; parser?: string; argKey?: string }[]
}

/** 通用探测页：发命令 → core 解析 → 表格显示；命令与解析器都来自经典版 core。 */
export function InspectPage({ name, sid, commands }: Props) {
  const [active, setActive] = useState(0)
  const [rows, setRows] = useState<Record<string, unknown>[]>([])
  const [raw, setRaw] = useState('')
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)

  const run = useCallback(async (idx = active) => {
    if (!sid) { setErr('先连接一台设备'); return }
    const c = commands[idx]
    if (!c) return
    setBusy(true); setErr(''); setRaw('')
    try {
      const res = await api.exec(sid, c.cmd, 40)
      const text = res.out || ''
      setRaw(text)
      if (c.parser) {
        const r = await api.core<unknown[]>(c.parser, { [c.argKey || 'text']: text })
        const list = Array.isArray(r.result) ? r.result : []
        setRows(list.map((x, i) => ({ ...(x as Record<string, unknown>), __i: i })))
      } else {
        setRows(text.split('\n').filter(Boolean).slice(0, 100).map((line, i) => ({ line: i + 1, text: line })))
      }
    } catch (e) { setErr(e instanceof Error ? e.message : String(e)) }
    finally { setBusy(false) }
  }, [active, commands, sid])

  useEffect(() => { if (sid) run(0) }, [sid])  // eslint-disable-line react-hooks/exhaustive-deps

  const keys = rows.length > 0 ? Object.keys(rows[0]).filter((k) => k !== '_tone').slice(0, 7) : ['text']
  const cols: Column<Record<string, unknown>>[] = keys.map((k) => ({
    key: k, title: k, render: (r) => String(r[k] ?? '').slice(0, 80)
  }))

  return (
    <div className="h-full overflow-auto p-7 space-y-4">
      <div className="flex items-center gap-3">
        <h1 className="text-xl font-semibold" style={{ color: 'var(--text)' }}>{name}</h1>
        <div className="ml-auto flex gap-2">
          {commands.map((c, i) => (
            <button key={c.label} onClick={() => { setActive(i); run(i) }}
              className={`tt-btn ${i === active ? 'tt-btn-primary' : 'tt-btn-ghost'}`}>
              <ScanSearch size={14} /> {c.label}
            </button>
          ))}
          <button className="tt-btn tt-btn-ghost" onClick={() => run()} disabled={busy}><RefreshCw size={14} /></button>
        </div>
      </div>
      {err && <div className="rounded-xl px-4 py-2 text-sm" style={{ background: 'var(--err-soft)', color: 'var(--err)' }}>{err}</div>}
      <DataTable columns={cols} rows={rows} rowKey={(r) => String(r.__i ?? r.line ?? r.name ?? '')}
        searchKeys={keys} height={420} />
      {raw && <details className="tt-card p-4">
        <summary className="text-xs cursor-pointer" style={{ color: 'var(--text-dim)' }}>原始输出（{raw.length} 字节）</summary>
        <pre className="mt-3 text-xs whitespace-pre-wrap max-h-60 overflow-auto"
          style={{ color: 'var(--text)' }}>{raw}</pre>
      </details>}
    </div>
  )
}
