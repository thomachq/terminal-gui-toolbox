import { useEffect, useState } from 'react'
import { Monitor, TerminalSquare } from 'lucide-react'
import { Modal } from './Modal'

type Props = { onClose: () => void }

export function SettingsModal({ onClose }: Props) {
  const [value, setValue] = useState('classic')
  const [saving, setSaving] = useState(false)
  const [msg, setMsg] = useState('')

  useEffect(() => {
    window.ttb.settingsGet?.().then((s) => setValue(s?.startup_ui || 'classic')).catch(() => {})
  }, [])

  const choose = async (next: string) => {
    setSaving(true)
    setValue(next)
    try {
      const r = await window.ttb.settingsSet?.({ startup_ui: next })
      setMsg(r?.ok ? `已保存：${next === 'electron' ? '新界面 (Electron)' : '经典界面'}，下次从入口打开生效` : (r?.error || '保存失败'))
    } finally {
      setSaving(false)
    }
  }

  return (
    <Modal title="设置" subtitle="启动界面 · 与经典版共用同一份 settings.json" width={520}
      onClose={onClose}
      footer={<button className="tt-btn tt-btn-primary" onClick={onClose}>完成</button>}>
      <div className="space-y-3">
        <div className="text-sm font-semibold" style={{ color: 'var(--text)' }}>启动界面</div>
        <div className="text-xs" style={{ color: 'var(--text-mute)' }}>
          桌面唯一入口「终端工具箱」按这里选的界面启动；进入后仍可用顶栏按钮随时互切。
        </div>
        <div className="grid grid-cols-2 gap-3">
          {[
            { key: 'classic', label: '经典界面', desc: 'Tk 经典 UI', icon: TerminalSquare },
            { key: 'electron', label: '新界面 (Electron)', desc: 'Electron 外壳', icon: Monitor }
          ].map((it) => {
            const Icon = it.icon
            const on = value === it.key
            return (
              <button key={it.key} disabled={saving} onClick={() => choose(it.key)}
                className="rounded-xl p-4 text-left transition-colors"
                style={{ background: on ? 'var(--brand-soft)' : 'var(--alt)',
                  border: `1px solid ${on ? 'var(--brand)' : 'var(--border)'}` }}>
                <div className="flex items-center gap-2 text-sm font-medium" style={{ color: 'var(--text)' }}>
                  <Icon size={16} style={{ color: 'var(--brand)' }} /> {it.label}
                </div>
                <div className="text-[11px] mt-2" style={{ color: 'var(--text-mute)' }}>{it.desc}</div>
              </button>
            )
          })}
        </div>
        {msg && <div className="text-xs" style={{ color: 'var(--ok)' }}>{msg}</div>}
      </div>
    </Modal>
  )
}
