import { useEffect, useState } from 'react'
import { Bot, KeyRound, Send, Settings2, Sparkles } from 'lucide-react'
import { api } from '../api'

type Msg = { role: 'user' | 'ai'; text: string }

type Props = { onOpenSettings: () => void }

/** 助手面板：与经典版共用 core/aiops；密钥未配置时**照实说**，不伪造对话。 */
export function AssistantDock({ onOpenSettings }: Props) {
  const [msgs, setMsgs] = useState<Msg[]>([])
  const [input, setInput] = useState('')
  const [ready, setReady] = useState<boolean | null>(null)

  useEffect(() => {
    api.aiStatus().then((d) => setReady(!!d.configured)).catch(() => setReady(false))
  }, [])

  const send = async () => {
    if (!input.trim()) return
    const q = input.trim()
    setMsgs((m) => [...m, { role: 'user', text: q },
      { role: 'ai', text: '思考中…' }])
    setInput('')
    try {
      const r = await api.call<{ answer: string }>('POST', '/v1/tools/ai/ask', { question: q })
      setMsgs((m) => [...m.slice(0, -1), { role: 'ai', text: r.answer }])
    } catch (e) {
      setMsgs((m) => [...m.slice(0, -1), {
        role: 'ai', text: e instanceof Error ? e.message : String(e)
      }])
    }
  }

  return (
    <aside className="w-full flex flex-col"
      style={{ background: 'var(--card)', borderLeft: '1px solid var(--border)' }}>
      <div className="flex items-center gap-2 px-4 py-3" style={{ borderBottom: '1px solid var(--border)' }}>
        <div className="w-7 h-7 rounded-lg flex items-center justify-center" style={{ background: 'var(--brand-soft)' }}>
          <Bot size={16} style={{ color: 'var(--brand)' }} />
        </div>
        <span className="text-sm font-semibold" style={{ color: 'var(--text)' }}>AI 智能运维助手</span>
        <span className="ml-auto text-[10px] px-1.5 py-0.5 rounded"
          style={{ background: ready ? 'var(--ok-soft)' : 'var(--warn-soft)',
            color: ready ? 'var(--ok)' : 'var(--warn)' }}>
          {ready === null ? '检查中' : ready ? '在线' : '未配置'}
        </span>
      </div>
      <div className="flex-1 overflow-auto p-4 space-y-3">
        {msgs.length === 0 && (
          <div className="rounded-xl p-4 text-xs leading-relaxed"
            style={{ background: 'var(--alt)', color: 'var(--text-dim)' }}>
            用户已连上助手，无需硬件设备，简单跟我说想做什么，具体指令。
            {ready === false && (
              <div className="mt-3 flex items-center gap-2" style={{ color: 'var(--warn)' }}>
                <KeyRound size={13} /> 尚未配置模型密钥
                <button className="tt-btn tt-btn-ghost !py-1 !px-2 !text-[10px]" onClick={onOpenSettings}>
                  <Settings2 size={11} /> 去设置
                </button>
              </div>
            )}
          </div>
        )}
        {msgs.map((m, i) => (
          <div key={i} className="rounded-xl px-3 py-2 text-xs leading-relaxed"
            style={m.role === 'user'
              ? { background: 'var(--brand)', color: '#fff', marginLeft: 32 }
              : { background: 'var(--alt)', color: 'var(--text)', marginRight: 16 }}>
            {m.text}
          </div>
        ))}
      </div>
      <div className="p-3" style={{ borderTop: '1px solid var(--border)' }}>
        <div className="flex items-center gap-2 mb-2 text-[11px]" style={{ color: 'var(--text-mute)' }}>
          <Sparkles size={12} /> {ready === false ? '未配置' : 'DeepSeek 官方 · 自动'}
        </div>
        <div className="flex gap-2">
          <input value={input} onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter') send() }}
            placeholder="输入指令…" className="tt-input flex-1 !text-xs" />
          <button className="tt-btn tt-btn-primary !px-3" onClick={send}><Send size={13} /></button>
        </div>
      </div>
    </aside>
  )
}
