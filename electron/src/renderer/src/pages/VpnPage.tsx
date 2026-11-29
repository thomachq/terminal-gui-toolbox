import { useEffect, useState } from 'react'
import { Anchor, KeyRound, ShieldCheck } from 'lucide-react'
import { api } from '../api'

type Props = { sid: string }

/** 隧道服务：经典版用独立窗口 vpncert_gui.py，core 里没有对应模块。
 *  这里先做「证书现状探测 + 部署提示」，生命周期管理仍走经典版独立窗口。 */
export function VpnPage({ sid }: Props) {
  const [text, setText] = useState('')
  const [err, setErr] = useState('')
  const [hint, setHint] = useState('')

  useEffect(() => {
    if (!sid) { setErr('先连接一台设备'); return }
    ;(async () => {
      try {
        const r = await api.exec(sid,
          "echo '=== 证书 ==='; ls -l /etc/letsencrypt/live/ 2>/dev/null || true; echo '=== 服务 ==='; systemctl list-units --type=service --no-pager 2>/dev/null | grep -iE 'wireguard|openvpn|tailscale' || true", 30)
        setText(r.out || '(无输出)')
      } catch (e) { setErr(String(e)) }
    })()
  }, [sid])

  return (
    <div className="h-full overflow-auto p-7 space-y-4">
      <div className="flex items-center gap-3">
        <h1 className="text-xl font-semibold" style={{ color: 'var(--text)' }}>隧道服务管理</h1>
        <span className="text-xs px-2 py-1 rounded" style={{ background: 'var(--brand-soft)', color: 'var(--brand-deep)' }}>
          与经典版共用证书
        </span>
      </div>
      <div className="grid grid-cols-2 gap-4">
        <button className="tt-card p-5 flex items-center gap-3 text-left hover:border-blue-300"
          onClick={() => window.ttb.openClassic().catch(() => {})}>
          <KeyRound size={22} style={{ color: 'var(--brand)' }} />
          <div>
            <div className="text-sm font-semibold" style={{ color: 'var(--text)' }}>证书申请 / 安装</div>
            <div className="text-xs mt-1" style={{ color: 'var(--text-mute)' }}>经典版独立窗口（功能完整）</div>
          </div>
        </button>
        <button className="tt-card p-5 flex items-center gap-3 text-left"
          onClick={async () => {
            const r = await api.core<string>('cert.deploy_hint', { target: 'tunnel' })
            setHint(r.result)
          }}>
          <ShieldCheck size={22} style={{ color: 'var(--brand)' }} />
          <div>
            <div className="text-sm font-semibold" style={{ color: 'var(--text)' }}>部署提示</div>
            <div className="text-xs mt-1" style={{ color: 'var(--text-mute)' }}>从 core 读取，不猜</div>
          </div>
        </button>
      </div>
      {err && <div className="rounded-xl px-4 py-2 text-sm" style={{ background: 'var(--err-soft)', color: 'var(--err)' }}>{err}</div>}
      {hint && <div className="tt-card p-4 text-xs" style={{ color: 'var(--text-dim)' }}>{hint}</div>}
      <div className="tt-card p-5">
        <div className="flex items-center gap-2 mb-3 text-sm font-medium" style={{ color: 'var(--text)' }}>
          <Anchor size={16} style={{ color: 'var(--brand)' }} /> 当前证书与服务
        </div>
        <pre className="text-xs whitespace-pre-wrap max-h-72 overflow-auto"
          style={{ color: 'var(--text)' }}>{text || '读取中…'}</pre>
      </div>
    </div>
  )
}
