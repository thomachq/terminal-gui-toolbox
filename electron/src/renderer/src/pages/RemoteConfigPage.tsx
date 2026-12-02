import { useCallback, useEffect, useState } from 'react'
import { Clipboard, KeyRound, Monitor, RefreshCw, ScanSearch, Server, TerminalSquare } from 'lucide-react'
import { api } from '../api'
import { DataTable, type Column } from '../components/DataTable'

type Props = { sid: string }
type Tab = 'ssh' | 'key' | 'rdp' | 'xrdp'
type Tool = { label: string; cmd: string; parser?: string; columns?: { key: string; title: string }[] }

const TOOLS: Record<Tab, Tool[]> = {
  ssh: [
    { label: '读取当前配置', cmd: "cat /etc/ssh/sshd_config 2>/dev/null", parser: 'sec.parse_kv' },
    { label: '监听端口', cmd: "ss -lntp 2>/dev/null | grep -i sshd", parser: 'sec.parse_listeners' },
    { label: '远程入口检测', cmd: "systemctl status sshd --no-pager 2>/dev/null | head -12" },
  ],
  key: [
    { label: '现有公钥', cmd: "cat ~/.ssh/authorized_keys 2>/dev/null | head -20" },
    { label: '密钥文件', cmd: "ls -l ~/.ssh 2>/dev/null" },
    { label: '指纹', cmd: "ssh-keygen -lf ~/.ssh/id_ed25519.pub 2>/dev/null || ssh-keygen -lf ~/.ssh/id_rsa.pub 2>/dev/null" },
  ],
  rdp: [
    { label: '读取状态', cmd: "powershell -NoProfile -Command \"Get-ItemProperty 'HKLM:\\SYSTEM\\CurrentControlSet\\Control\\Terminal Server' -Name fDenyTSConnections -ErrorAction SilentlyContinue | Select-Object -ExpandProperty fDenyTSConnections\" 2>/dev/null" },
    { label: 'RDP 端口', cmd: "powershell -NoProfile -Command \"Get-ItemProperty 'HKLM:\\SYSTEM\\CurrentControlSet\\Control\\Terminal Server\\WinStations\\RDP-Tcp' -Name PortNumber -ErrorAction SilentlyContinue | Select-Object -ExpandProperty PortNumber\" 2>/dev/null" },
    { label: 'NLA 状态', cmd: "powershell -NoProfile -Command \"Get-ItemProperty 'HKLM:\\SYSTEM\\CurrentControlSet\\Control\\Terminal Server\\WinStations\\RDP-Tcp' -Name UserAuthentication -ErrorAction SilentlyContinue | Select-Object -ExpandProperty UserAuthentication\" 2>/dev/null" },
  ],
  xrdp: [
    { label: '读取配置', cmd: "cat /etc/xrdp/xrdp.ini 2>/dev/null | head -60" },
    { label: '服务状态', cmd: "systemctl status xrdp --no-pager 2>/dev/null | head -12" },
    { label: '其它远程服务', cmd: "systemctl list-units --type=service --no-pager 2>/dev/null | grep -iE 'xrdp|vnc|teamviewer|anydesk|ssh'" },
  ],
}

/** 经典版 remote_page：SSH服务 / SSH密钥 / RDP / XRDP 四段。 */
export function RemoteConfigPage({ sid }: Props) {
  const [tab, setTab] = useState<Tab>('ssh')
  const [active, setActive] = useState(0)
  const [rows, setRows] = useState<Record<string, unknown>[]>([])
  const [raw, setRaw] = useState('')
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)

  const run = useCallback(async (idx = active) => {
    if (!sid) { setErr('先连接一台设备'); return }
    const t = TOOLS[tab][idx]
    if (!t) return
    setBusy(true); setErr(''); setRows([]); setRaw('')
    try {
      const r = await api.exec(sid, t.cmd, 40)
      const text = r.out || ''
      setRaw(text)
      if (t.parser) {
        const p = await api.core<unknown[]>(t.parser, { text })
        setRows((Array.isArray(p.result) ? p.result : []).map((x, i) => ({ ...(x as Record<string, unknown>), __i: i })))
      } else {
        setRows(text.split('\n').filter(Boolean).map((line, i) => ({ line: i + 1, text: line })))
      }
    } catch (e) { setErr(String(e)) } finally { setBusy(false) }
  }, [active, tab, sid])

  useEffect(() => { if (sid) run(0) }, [sid, tab]) // eslint-disable-line react-hooks/exhaustive-deps
  const spec = TOOLS[tab][active]
  const keys = spec?.columns?.map((c) => c.key)
    || (rows.length ? Object.keys(rows[0]).filter((k) => k !== '__i' && k !== '_tone').slice(0, 8) : ['text'])
  const cols: Column<Record<string, unknown>>[] = keys.map((k) => ({
    key: k, title: spec?.columns?.find((c) => c.key === k)?.title || k,
    render: (r) => String(r[k] ?? '').slice(0, 120)
  }))
  const icons = { ssh: TerminalSquare, key: KeyRound, rdp: Monitor, xrdp: Server }

  return (
    <div className="h-full overflow-auto p-6 space-y-4">
      <div className="flex items-center gap-2">
        <h1 className="text-xl font-semibold" style={{ color: 'var(--text)' }}>远程管理</h1>
        <button className="tt-btn tt-btn-ghost !py-1 ml-auto" onClick={() => run()} disabled={busy}><RefreshCw size={13} /> 刷新</button>
      </div>
      <div className="flex gap-1" style={{ borderBottom: '1px solid var(--border)' }}>
        {([['ssh', 'SSH 服务'], ['key', 'SSH 密钥'], ['rdp', 'RDP'], ['xrdp', 'XRDP']] as [Tab, string][]).map(([k, label]) => {
          const Icon = icons[k]
          return (
            <button key={k} className="px-3 py-2 text-sm flex items-center gap-1.5" onClick={() => { setTab(k); setActive(0) }}
              style={tab === k ? { color: 'var(--brand-deep)', borderBottom: '2px solid var(--brand)' } : { color: 'var(--text-dim)' }}>
              <Icon size={14} /> {label}
            </button>
          )
        })}
      </div>
      {err && <div className="rounded-xl px-4 py-2 text-sm" style={{ background: 'var(--err-soft)', color: 'var(--err)' }}>{err}</div>}
      <div className="tt-card p-4">
        <div className="flex flex-wrap gap-2 mb-3">
          {TOOLS[tab].map((t, i) => (
            <button key={t.label} onClick={() => { setActive(i); run(i) }}
              className={`tt-btn ${i === active ? 'tt-btn-primary' : 'tt-btn-ghost'} !text-xs`}>
              <ScanSearch size={13} /> {t.label}
            </button>
          ))}
          {tab === 'ssh' && (
            <button className="tt-btn tt-btn-secondary !text-xs" disabled={!sid}
              onClick={() => { setErr('一键仅允许密钥登录：请先在经典版确认备份；这里只生成变更计划，避免误锁。') }}>
              <KeyRound size={13} /> 一键仅允许密钥登录
            </button>
          )}
          {tab === 'key' && (
            <>
              <button className="tt-btn tt-btn-secondary !text-xs" disabled={!sid}
                onClick={async () => { try { const r = await api.exec(sid, 'ssh-keygen -t ed25519 -N "" -f ~/.ssh/id_ed25519 -q 2>&1 || echo exists'); setRaw(r.out || '') } catch (e) { setErr(String(e)) } }}>
                <KeyRound size={13} /> 生成 ed25519 密钥
              </button>
              <button className="tt-btn tt-btn-ghost !text-xs" onClick={() => navigator.clipboard?.writeText(raw)}>
                <Clipboard size={13} /> 复制公钥
              </button>
            </>
          )}
        </div>
        <DataTable columns={cols} rows={rows} rowKey={(r) => String(r.__i ?? r.line ?? '')} searchKeys={keys} height={380} />
        <details className="mt-3">
          <summary className="text-xs cursor-pointer" style={{ color: 'var(--text-dim)' }}>原始输出（{raw.length} 字节）</summary>
          <pre className="mt-2 text-xs whitespace-pre-wrap max-h-48 overflow-auto p-2 rounded-lg"
            style={{ background: 'var(--alt)', color: 'var(--text)' }}>{raw || '（无输出）'}</pre>
        </details>
      </div>
    </div>
  )
}
