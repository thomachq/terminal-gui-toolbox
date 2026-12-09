import { Clock } from 'lucide-react'
import type { Session } from '../api'

export function StatusBar({ sessions, active, onToggleLog }: {
  sessions: Session[]; active: string; onToggleLog?: () => void
}) {
  const cur = sessions.find((s) => s.id === active)
  const name = cur?.device?.hostname || cur?.device?.os_name || cur?.note
  return (
    <div className="shrink-0 h-8 flex items-center gap-5 px-4 text-[11px]"
      style={{ background: 'var(--card)', borderTop: '1px solid var(--border)', color: 'var(--text-dim)' }}>
      {!active && (
        <span className="px-2 py-0.5 rounded-full"
          style={{ background: 'var(--alt)', color: 'var(--text-mute)' }}>未连接</span>
      )}
      {name && <span>{String(name)}</span>}
      <button className="ml-auto tt-btn tt-btn-ghost !py-0.5 !text-[11px]" onClick={onToggleLog}>日志</button>
      <span className="flex items-center gap-1.5"><Clock size={12} /> 7 days</span>
      <span style={{ color: 'var(--brand)' }}>● 已登录 · 内核在线</span>
    </div>
  )
}
