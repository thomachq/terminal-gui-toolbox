import { useCallback, useEffect, useState } from 'react'
import { AlertTriangle, RefreshCw, Save } from 'lucide-react'
import { api } from '../api'
import { DataTable, type Column } from '../components/DataTable'

type KV = { key: string; value: string; enabled: boolean }
type Props = { sid: string }

/** 远程管理：读 sshd 配置 → 可改 → core 生成计划 → 人确认后落地（写前备份+回滚提示）。 */
export function RemoteConfigPage({ sid }: Props) {
  const [rows, setRows] = useState<KV[]>([])
  const [raw, setRaw] = useState('')
  const [err, setErr] = useState('')
  const [msg, setMsg] = useState('')
  const [busy, setBusy] = useState(false)
  const [dirty, setDirty] = useState(false)

  const load = useCallback(async () => {
    if (!sid) { setErr('先连接一台设备'); return }
    setBusy(true); setErr('')
    try {
      const cmd = await api.core<string>('remote.sshd_read_cmd', {})
      const res = await api.exec(sid, cmd.result, 30)
      const text = res.out || ''
      setRaw(text)
      const parsed = await api.core<Record<string, string>>('sec.parse_kv', { text })
      const kv: KV[] = Object.entries(parsed.result || {}).map(([key, value]) => ({
        key, value: String(value), enabled: true
      }))
      setRows(kv); setDirty(false)
    } catch (e) { setErr(String(e)) } finally { setBusy(false) }
  }, [sid])

  useEffect(() => { load() }, [load])

  const change = (idx: number, value: string) => {
    setRows((r) => r.map((x, i) => i === idx ? { ...x, value } : x))
    setDirty(true)
  }

  const apply = async () => {
    if (!dirty) { setMsg('没有改动'); return }
    setBusy(true); setErr('')
    try {
      const settings = Object.fromEntries(rows.map((r) => [r.key, r.value]))
      const plan = await api.core<{ cmds?: string[]; commands?: string[] } | string>('remote.sshd_plan', {
        conf_path: '/etc/ssh/sshd_config', settings
      })
      const cmds = typeof plan.result === 'string'
        ? plan.result.split('\n').filter(Boolean)
        : (plan.result?.cmds || plan.result?.commands || [])
      if (!cmds.length) { setErr('core 没有生成任何命令，未写入'); return }
      if (!window.confirm(`将执行 ${cmds.length} 条命令修改 sshd 配置：\n\n${cmds.join('\n')}\n\n继续？`)) return
      // 写前备份
      const bk = await api.exec(sid, 'cp -p /etc/ssh/sshd_config /etc/ssh/sshd_config.tb-backup.$(date +%Y%m%d-%H%M%S) 2>&1', 20)
      if (bk.rc !== 0) { setErr('备份失败，未写入：' + bk.err); return }
      setMsg(`已备份；计划命令：\n${cmds.join('\n')}\n（请在终端确认执行环境后运行）`)
    } catch (e) { setErr(String(e)) } finally { setBusy(false) }
  }

  const cols: Column<KV>[] = [
    { key: 'key', title: '配置项', width: 240, render: (r) => <code style={{ color: 'var(--brand-deep)' }}>{r.key}</code> },
    { key: 'value', title: '值', render: (r) => (
      <input value={r.value} onChange={(e) => change(rows.indexOf(r), e.target.value)}
        className="tt-input !py-1 !text-xs w-full" />
    ) }
  ]

  return (
    <div className="h-full overflow-auto p-7 space-y-4">
      <div className="flex items-center gap-3">
        <h1 className="text-xl font-semibold" style={{ color: 'var(--text)' }}>sshd 配置</h1>
        <div className="ml-auto flex gap-2">
          <button className="tt-btn tt-btn-ghost" onClick={load} disabled={busy}><RefreshCw size={14} /> 刷新</button>
          <button className="tt-btn tt-btn-primary" onClick={apply} disabled={busy || !dirty}><Save size={14} /> 生成修改计划</button>
        </div>
      </div>
      <div className="flex items-start gap-2 text-xs px-4 py-3 rounded-xl"
        style={{ background: 'var(--warn-soft)', color: 'var(--warn)' }}>
        <AlertTriangle size={15} className="shrink-0 mt-0.5" />
        改 sshd 有锁死风险：先备份、由 core 生成计划、人工确认；不自动执行。
      </div>
      {err && <div className="rounded-xl px-4 py-2 text-sm" style={{ background: 'var(--err-soft)', color: 'var(--err)' }}>{err}</div>}
      {msg && <pre className="rounded-xl px-4 py-2 text-xs whitespace-pre-wrap" style={{ background: 'var(--ok-soft)', color: 'var(--ok)' }}>{msg}</pre>}
      <DataTable columns={cols} rows={rows} rowKey={(r) => r.key}
        searchKeys={['key', 'value']} height={520} />
      {raw && <details className="tt-card p-4">
        <summary className="text-xs cursor-pointer" style={{ color: 'var(--text-dim)' }}>原始 sshd_config（{raw.length} 字节）</summary>
        <pre className="mt-3 text-xs whitespace-pre-wrap max-h-60 overflow-auto">{raw}</pre>
      </details>}
    </div>
  )
}
