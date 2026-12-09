import { useCallback, useEffect, useState } from 'react'
import { api } from '../api'
import { DataTable, type Column } from '../components/DataTable'

export type ToolSpec = {
  label: string; cmd: string; parser?: string; argKey?: string
  parserArgs?: Record<string, unknown>
  admin?: boolean          // 走 run_admin：Linux sudo / Windows UAC 助手
  winCmd?: string          // Windows 会话专用命令（例如 Test-Connection）
  columns?: { key: string; title: string; width?: number }[]
}
const SIZE_KEYS = new Set(['total', 'used', 'free', 'avail', 'size'])
function fmtCell(key: string, v: unknown): string {
  if (!SIZE_KEYS.has(key)) return String(v ?? '').slice(0, 120)
  const n = Number(v)
  if (!Number.isFinite(n) || n <= 0) return String(v ?? '')
  const units = ['B', 'KB', 'MB', 'GB', 'TB']
  let x = n, i = 0
  while (x >= 1024 && i < units.length - 1) { x /= 1024; i++ }
  return `${x >= 100 ? x.toFixed(0) : x.toFixed(1)} ${units[i]}`
}

export type CardSpec = {
  title: string; hint?: string; tools: ToolSpec[]
  kv?: { key: string; label: string }[]
  columns?: { key: string; title: string; width?: number }[]
}
type Props = {
  name: string; sid: string; hint?: string
  tabs?: string[]
  cards: CardSpec[]
  targetLabel?: string
  windows?: boolean        // 当前会话是不是 Windows（Ping 参数不同）
  viewTabs?: string[]      // 明细分段（如 磁盘/进程/原始输出），按顺序对应各工具
  kv?: { key: string; label: string }[]
  refreshLabel?: string
}

/**
 * 经典版页面严格规格渲染器。
 * 每张卡片按 cards 顺序渲染，卡片内按钮按 tools 顺序；点击按钮发真实命令 +
 * core 解析，结果按该工具的 columns 显示。不是通用占位 —— 页面结构、文案、
 * 表格列全部由各页规格给出，与 docs/界面对齐规格-逐页.md 一一对应。
 */
export function ClassicInspectPage({ name, sid, hint, tabs = [], cards, targetLabel, windows, viewTabs, kv, refreshLabel = '重新探测' }: Props) {
  const [cardIdx, setCardIdx] = useState(0)
  const [toolIdx, setToolIdx] = useState(0)
  const [tab, setTab] = useState(tabs[0] || '')
  const [view, setView] = useState(viewTabs?.[0] || '')
  const [target, setTarget] = useState('')
  const [rows, setRows] = useState<Record<string, unknown>[]>([])
  const [raw, setRaw] = useState('')
  const [info, setInfo] = useState<Record<string, string>>({})
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)

  const allTools = cards.flatMap((c) => c.tools)
  const findTool = (ci: number, ti: number) => cards[ci]?.tools[ti]

  const run = useCallback(async (ci = cardIdx, ti = toolIdx) => {
    if (!sid) { setErr('先连接一台设备，或到「连接」页连本机'); return }
    const c = findTool(ci, ti)
    if (!c) return
    setBusy(true); setErr(''); setRaw(''); setRows([])
    try {
      const rawCmd = windows && c.winCmd ? c.winCmd : c.cmd
      let cmd = rawCmd
        .replaceAll('{pingFlag}', windows ? '-n' : '-c')
        .replaceAll('{target}', target || '127.0.0.1')
      if (!rawCmd.includes('{target}') && target && targetLabel) cmd += ` ${target}`
      const res = await api.exec(sid, cmd, 60, !!c.admin && !windows)
      const text = res.out || ''
      setRaw(text)
      if (res.rc !== 0 && !text) throw new Error(res.err || `命令失败，退出码 ${res.rc}`)
      if (c.parser) {
        const r = await api.core<unknown[]>(c.parser, { ...(c.parserArgs || {}), [c.argKey || 'text']: text })
        const list = Array.isArray(r.result) ? r.result : []
        setRows(list.map((x, i) => ({ ...(x as Record<string, unknown>), __i: i })))
        if (!list.length && res.rc !== 0) setErr(res.err || `命令失败，退出码 ${res.rc}；可看“原始输出”`)
        else if (!list.length && text) setErr('没有解析到结构化结果，可切到“原始输出”查看')
      } else {
        setRows(text.split('\n').filter(Boolean).slice(0, 200).map((line, i) => ({ line: i + 1, text: line })))
      }
      if (viewTabs?.length) setView(viewTabs[Math.min(ti, viewTabs.length - 1)])
    } catch (e) { setErr(e instanceof Error ? e.message : String(e)) }
    finally { setBusy(false) }
  }, [cardIdx, toolIdx, sid, target, targetLabel, cards, viewTabs])

  useEffect(() => { if (sid && allTools.length) run(0, 0) }, [sid]) // eslint-disable-line react-hooks/exhaustive-deps

  const activeTool = findTool(cardIdx, toolIdx)
  const activeCard = cards[cardIdx]
  const columnSpec = activeTool?.columns?.length ? activeTool.columns : activeCard?.columns
  const keys = columnSpec?.map((c) => c.key)
    || (rows.length ? Object.keys(rows[0]).filter((k) => k !== '__i' && k !== '_tone').slice(0, 8) : ['text'])
  const cols: Column<Record<string, unknown>>[] = keys.map((k) => ({
    key: k, width: columnSpec?.find((c) => c.key === k)?.width,
    title: columnSpec?.find((c) => c.key === k)?.title || k,
    render: (r) => fmtCell(k, r[k])
  }))

  return (
    <div className="h-full overflow-auto p-6 space-y-4">
      {/* 经典版没有页级大标题；标题在每张 Card 的头部，刷新也在卡片工具条里。 */}
      {err && <div className="rounded-xl px-4 py-2 text-sm" style={{ background: 'var(--err-soft)', color: 'var(--err)' }}>{err}</div>}

      {tabs.length > 0 && (
        <div className="flex gap-1" style={{ borderBottom: '1px solid var(--border)' }}>
          {tabs.map((t) => (
            <button key={t} className="px-3 py-2 text-sm" onClick={() => { setTab(t); setCardIdx(Math.max(0, tabs.indexOf(t))) }}
              style={tab === t ? { color: 'var(--brand-deep)', borderBottom: '2px solid var(--brand)' } : { color: 'var(--text-dim)' }}>{t}</button>
          ))}
        </div>
      )}

      {cards.map((card, ci) => (tabs.length > 0 && ci !== cardIdx ? null : (
        <div key={card.title} className="tt-card p-4 space-y-3">
          <div className="flex items-center gap-2">
            <b className="text-sm" style={{ color: 'var(--text)' }}>{card.title}</b>
            {card.hint && <span className="text-[11px]" style={{ color: 'var(--text-mute)' }}>{card.hint}</span>}
          </div>
          {targetLabel && ci === 0 && (
            <div className="flex items-center gap-3">
              <span className="text-xs" style={{ color: 'var(--text-dim)' }}>{targetLabel}</span>
              <input value={target} onChange={(e) => setTarget(e.target.value)} placeholder="主机名或 IP，留空则对本机执行"
                className="tt-input !text-xs flex-1" />
            </div>
          )}
          <div className="flex flex-wrap gap-2">
            {card.tools.map((t, ti) => (
              <button key={t.label} onClick={() => { setCardIdx(ci); setToolIdx(ti); run(ci, ti) }}
                className={`tt-btn !text-xs ${cardIdx === ci && toolIdx === ti ? 'tt-btn-primary' : 'tt-btn-ghost'}`}>
                {t.label}
              </button>
            ))}
          </div>
          {cardIdx === ci && (kv || card.kv) && (
            <div className="grid grid-cols-3 gap-2">
              {(kv || card.kv || []).map((k) => (
                <div key={k.key} className="text-xs">
                  <span style={{ color: 'var(--text-mute)' }}>{k.label}：</span>
                  <span style={{ color: 'var(--text)' }}>{info[k.key] || '—'}</span>
                </div>
              ))}
            </div>
          )}
        </div>
      )))}

      {viewTabs?.length ? (
        <div className="tt-card p-4">
          <div className="flex gap-1 mb-2" style={{ borderBottom: '1px solid var(--border)' }}>
            {viewTabs.map((v) => (
              <button key={v} className="px-3 py-1.5 text-xs" onClick={() => setView(v)}
                style={view === v ? { color: 'var(--brand-deep)', borderBottom: '2px solid var(--brand)' } : { color: 'var(--text-dim)' }}>{v}</button>
            ))}
          </div>
          {view === viewTabs[viewTabs.length - 1] ? (
            <pre className="text-xs whitespace-pre-wrap max-h-[420px] overflow-auto p-3 rounded-lg"
              style={{ background: 'var(--alt)', color: 'var(--text)' }}>{raw || '（无输出）'}</pre>
          ) : rows.length ? (
            <DataTable columns={cols} rows={rows} rowKey={(r) => String(r.__i ?? r.line ?? '')} searchKeys={keys} height={400} />
          ) : (
            <div className="text-xs py-6 text-center" style={{ color: 'var(--text-mute)' }}>还没有读取，点上面的按钮探测一下</div>
          )}
        </div>
      ) : (
        <div className="tt-card p-4">
          <div className="flex items-center gap-2 mb-2">
            <b className="text-sm" style={{ color: 'var(--text)' }}>结果</b>
            <span className="text-[11px]" style={{ color: 'var(--text-mute)' }}>{rows.length} 条</span>
            <button className="tt-btn tt-btn-ghost !text-[10px] ml-auto" onClick={() => navigator.clipboard?.writeText(raw)}>复制原始输出</button>
          </div>
          {rows.length ? <DataTable columns={cols} rows={rows} rowKey={(r) => String(r.__i ?? r.line ?? '')} searchKeys={keys} height={420} />
            : <pre className="text-xs whitespace-pre-wrap max-h-[420px] overflow-auto p-3 rounded-lg"
                style={{ background: 'var(--alt)', color: 'var(--text)' }}>{raw || '（无输出）'}</pre>}
        </div>
      )}
    </div>
  )
}
