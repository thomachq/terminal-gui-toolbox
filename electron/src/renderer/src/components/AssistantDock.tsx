import { useEffect, useRef, useState } from 'react'
import {
  Bot, ChevronDown, Clock3, Copy, History, MoreHorizontal, Plus,
  RotateCcw, Send, Settings2, X
} from 'lucide-react'
import { api } from '../api'
import { ModelsPage } from '../pages/ModelsPage'
import { Modal } from './Modal'

type AiCmd = { cmd: string; why?: string; risk?: string }
type Msg = { role: 'user' | 'ai'; text: string; step?: number;
             commands?: AiCmd[]; done?: boolean; decided?: boolean }
type Session = { id: string; title: string; msgs: Msg[]; created: number }

type Props = { onClose: () => void }

const SKILLS = [
  '自动判断', '服务器资源与性能检查', '安全诊断与加固', '服务与计划任务诊断',
  '网络与防火墙诊断', '网站与 SSL 诊断', '数据库诊断', '日志分析', '文件与 FTP 诊断'
]
// 自动执行权限 4 档（对齐用户截图；与经典版 exec_mode 对应并存）
const MODES: { key: string; label: string; hint: string; icon: string; danger?: boolean }[] = [
  { key: 'confirm', label: '逐次确认', hint: '编辑文件或执行命令前询问。', icon: '✋' },
  { key: 'autoedit', label: '自动接受编辑', hint: '可自由编辑文件，执行命令前询问。', icon: '▱' },
  { key: 'smart', label: '智能批准', hint: '自主执行，识别到风险操作时才询问。', icon: '🛡', danger: true },
  { key: 'full', label: '完全访问', hint: '跳过权限检查，可删除文件、访问网络。', icon: '❗', danger: true },
]
const SUGGESTIONS = ['看看 80 端口是谁占用的', '检查一下系统资源', '帮我诊断 SSH 登录问题']
const uid = () => Math.random().toString(36).slice(2, 9)

const dayLabel = (ts: number) => {
  const d = new Date(ts), now = new Date()
  const days = Math.floor((now.getTime() - ts) / 86400000)
  if (d.toDateString() === now.toDateString()) return '今天'
  if (days <= 1) return '昨天'
  if (days < 7) return `${days}天前`
  return d.toLocaleDateString('zh-CN')
}

/** 助手面板：严格对齐经典版 ai_dock 对话界面；密钥未配置时照实说，不伪造对话。 */
export function AssistantDock({ onClose }: Props) {
  const [sessions, setSessions] = useState<Session[]>([{ id: uid(), title: '新会话', msgs: [], created: Date.now() }])
  const [activeId, setActiveId] = useState('')
  const [view, setView] = useState<'chat' | 'history'>('chat')
  const [showModels, setShowModels] = useState(false)
  const [histSearch, setHistSearch] = useState('')
  const [histMode, setHistMode] = useState<'title' | 'question'>('title')
  const [input, setInput] = useState('')
  const [ready, setReady] = useState<{ configured: boolean; model?: string; thinking?: string; levels?: string[]; ctx?: number } | null>(null)
  const [mode, setMode] = useState('smart')
  const [skill, setSkill] = useState('自动判断')
  const [thinking, setThinking] = useState('')
  const [tokens, setTokens] = useState(0)
  const [busy, setBusy] = useState(false)
  const [more, setMore] = useState(false)
  const [menu, setMenu] = useState<'plus' | 'model' | 'mode' | 'think' | ''>('')
  const [models, setModels] = useState<{ id: string; name: string; model: string; state: string; provider: string }[]>([])
  const bottomRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    api.aiStatus().then((d) => {
      setReady({ configured: !!d.configured, model: d.model, thinking: d.thinking,
        levels: d.thinking_levels })
      setThinking(d.thinking || '')
    }).catch(() => setReady({ configured: false }))
    api.aiOverview().then((r) => setModels(r.models || [])).catch(() => {})
    // 从经典版共用的 data/agent_sessions 加载真实历史会话
    api.aiSessions().then((r) => {
      const rows = (r.sessions || []).map((s) => ({
        id: s.id, title: s.title || s.digest || '新会话', created: s.created * 1000 || Date.now(),
        msgs: (s.transcript || []).map((t) => ({ role: (t.role === 'user' ? 'user' : 'ai') as 'user' | 'ai', text: t.text }))
      }))
      setSessions(rows.length ? rows : [{ id: uid(), title: '新会话', msgs: [], created: Date.now() }])
      setActiveId(rows[0]?.id || '')
    }).catch(() => { /* 读不到历史就用空会话 */ })
  }, [])

  useEffect(() => { if (view === 'chat') bottomRef.current?.scrollIntoView() }, [sessions, activeId, view])

  const cur = sessions.find((s) => s.id === activeId) || sessions[0]
  const patchMsgs = (fn: (m: Msg[]) => Msg[]) => setSessions((ss) => ss.map((s) =>
    s.id === cur.id ? { ...s, msgs: fn(s.msgs) } : s))

  const newSession = () => {
    const s = { id: uid(), title: '新会话', msgs: [], created: Date.now() }
    setSessions((ss) => [...ss, s]); setActiveId(s.id); setView('chat')
  }
  const closeSession = (id: string) => {
    if (sessions.length <= 1) return
    setSessions((ss) => ss.filter((s) => s.id !== id))
    if (activeId === id) setActiveId(sessions.find((s) => s.id !== id)?.id || '')
  }

  const send = async (text?: string) => {
    const q = (text ?? input).trim()
    if (!q || busy) return
    if (cur.title === '新会话') setSessions((ss) => ss.map((s) =>
      s.id === cur.id ? { ...s, title: q.slice(0, 18) } : s))
    const step = cur.msgs.filter((m) => m.role === 'ai').length + 1
    patchMsgs((m) => [...m, { role: 'user', text: q },
      { role: 'ai', text: '思考中…', step }])
    setInput(''); setBusy(true)
    try {
      const recent = cur.msgs.slice(-8).map((m) => ({ role: m.role, content: m.text }))
      const r = await api.call<{ answer: string; tokens?: number; usage?: { total?: number };
        commands?: AiCmd[]; done?: boolean }>(
        'POST', '/v1/tools/ai/ask', { question: q, recent, session: cur.id })
      patchMsgs((m) => [...m.slice(0, -1), { role: 'ai', text: r.answer || '（无回答）',
        step, commands: r.commands || [], done: r.done }])
      if (r.tokens || r.usage?.total) setTokens(Number(r.tokens || r.usage?.total || 0))
    } catch (e) {
      patchMsgs((m) => [...m.slice(0, -1), {
        role: 'ai', text: e instanceof Error ? e.message : String(e), step
      }])
    } finally {
      setBusy(false)
      // 持久化到与经典版共用的 data/agent_sessions（CodeBuddy 式历史）
      setTimeout(() => {
        setSessions((ss) => {
          const s = ss.find((x) => x.id === cur.id)
          if (s) api.aiSessionSave({ id: s.id, title: s.title, tokens,
            transcript: s.msgs.map((m) => ({ role: m.role, text: m.text })) }).catch(() => {})
          return ss
        })
      }, 0)
    }
  }

  const runCmd = async (idx: number, c: AiCmd, approve: boolean) => {
    if (!approve) {
      patchMsgs((m) => m.map((x, i) => i === idx ? { ...x, decided: true } : x))
      return
    }
    patchMsgs((m) => m.map((x, i) => i === idx
      ? { ...x, decided: true, text: x.text + `\n\n▶ ${c.cmd}\n（执行中…）` } : x))
    try {
      const ss = await api.sessions()
      const sid = ss.sessions?.[0]?.id
      if (!sid) throw new Error('没有连接中的会话，请先在「连接」页连一台设备')
      const r = await api.exec(sid, c.cmd, 120)
      patchMsgs((m) => m.map((x, i) => i === idx
        ? { ...x, text: x.text.replace('（执行中…）',
            `\n退出码 ${r.rc}\n${(r.out || '') + (r.err || '')}`.slice(0, 1500)) } : x))
    } catch (e) {
      patchMsgs((m) => m.map((x, i) => i === idx
        ? { ...x, text: x.text.replace('（执行中…）', `\n错误：${String(e)}`) } : x))
    }
  }

  const sortedHistory = [...sessions].sort((a, b) => b.created - a.created)
    .filter((s) => !histSearch || (histMode === 'title'
      ? s.title.includes(histSearch)
      : s.msgs.some((m) => m.text.includes(histSearch))))
  const groups = new Map<string, Session[]>()
  for (const s of sortedHistory) {
    const k = dayLabel(s.created)
    groups.set(k, [...(groups.get(k) || []), s])
  }

  return (
    <aside className="w-full h-full flex flex-col" style={{ background: 'var(--card)', borderLeft: '1px solid var(--border)' }}>
      {/* 头部：完全对齐旧版 */}
      <div className="flex items-center gap-2 px-3 py-2.5 shrink-0" style={{ borderBottom: '1px solid var(--border)' }}>
        <div className="w-6 h-6 rounded-full flex items-center justify-center" style={{ background: 'var(--brand)' }}>
          <Bot size={14} className="text-white" />
        </div>
        <span className="text-sm font-semibold" style={{ color: 'var(--text)' }}>AI 智能运维助手</span>
        <span className="text-[10px] px-1.5 py-0.5 rounded flex items-center gap-1"
          style={{ background: ready?.configured ? 'var(--ok-soft)' : 'var(--warn-soft)',
            color: ready?.configured ? 'var(--ok)' : 'var(--warn)' }}>
          <span className="w-1.5 h-1.5 rounded-full" style={{ background: 'currentColor' }} />
          {ready === null ? '检查中' : ready.configured ? '就绪' : '缺 Key'}
        </span>
        <div className="ml-auto flex items-center gap-1" style={{ color: 'var(--text-mute)' }}>
          <button className="tt-btn tt-btn-ghost !px-1 !py-1" title="历史会话" onClick={() => setView(view === 'history' ? 'chat' : 'history')}><Clock3 size={14} /></button>
          <div className="relative">
            <button className="tt-btn tt-btn-ghost !px-1 !py-1" title="更多" onClick={() => setMore(!more)}><MoreHorizontal size={15} /></button>
            {more && (
              <div className="absolute right-0 top-7 z-20 w-40 rounded-lg p-1 text-xs shadow-lg"
                style={{ background: 'var(--card)', border: '1px solid var(--border)' }}>
                {[['助手设置', () => setShowModels(true)], ['新建会话', newSession],
                  ['技能库', () => setShowModels(true)], ['清空当前会话', () => patchMsgs(() => [])]].map(([label, fn]) => (
                  <button key={label as string} className="w-full text-left px-2 py-1.5 rounded"
                    style={{ color: 'var(--text)' }}
                    onClick={() => { (fn as () => void)(); setMore(false) }}>{label as string}</button>
                ))}
              </div>
            )}
          </div>
          <button className="tt-btn tt-btn-ghost !px-1 !py-1" title="收起助手" onClick={onClose}><X size={14} /></button>
        </div>
      </div>

      {view === 'history' ? (
        /* 历史对话：参考 CodeBuddy IDE 插件会话历史 */
        <div className="flex-1 min-h-0 flex flex-col p-3 space-y-3 overflow-auto">
          <div className="flex items-center gap-2">
            <button className="tt-btn tt-btn-ghost !px-1 !py-1" onClick={() => setView('chat')}><RotateCcw size={13} /> 返回</button>
            <b className="text-sm" style={{ color: 'var(--text)' }}>历史对话</b>
            <label className="tt-btn tt-btn-ghost !text-[10px] ml-auto cursor-pointer">导入
              <input type="file" accept=".json,application/json" className="hidden" onChange={(e) => {
                const f = e.target.files?.[0]
                if (!f) return
                const rd = new FileReader()
                rd.onload = () => {
                  try {
                    const obj = JSON.parse(String(rd.result))
                    const msgs = (obj.transcript || obj.messages || obj).map?.((t: Record<string, string>) => ({
                      role: (t.role === 'user' ? 'user' : 'ai') as 'user' | 'ai', text: String(t.text || t.content || '')
                    })) || []
                    const s = { id: uid(), title: String(obj.title || f.name.replace(/\.json$/, '')),
                      msgs, created: Date.now() }
                    setSessions((ss) => [...ss, s]); setActiveId(s.id); setView('chat')
                    api.aiSessionSave({ id: s.id, title: s.title, transcript: msgs }).catch(() => {})
                  } catch { /* 文件格式不对就忽略 */ }
                }
                rd.readAsText(f)
                e.target.value = ''
              }} />
            </label>
          </div>
          <div className="flex items-center gap-1 rounded-lg px-2 py-1.5" style={{ border: '1px solid var(--border)' }}>
            <History size={13} style={{ color: 'var(--text-mute)' }} />
            <input value={histSearch} onChange={(e) => setHistSearch(e.target.value)}
              placeholder="搜索历史对话" className="flex-1 !text-xs bg-transparent outline-none"
              style={{ color: 'var(--text)' }} />
            <button className="tt-btn !px-2 !py-0.5 !text-[10px]" style={{ background: histMode === 'title' ? 'var(--brand)' : 'transparent', color: histMode === 'title' ? '#fff' : 'var(--text-mute)' }} onClick={() => setHistMode('title')}>搜标题</button>
            <button className="tt-btn !px-2 !py-0.5 !text-[10px]" style={{ background: histMode === 'question' ? 'var(--brand)' : 'transparent', color: histMode === 'question' ? '#fff' : 'var(--text-mute)' }} onClick={() => setHistMode('question')}>搜提问</button>
          </div>
          {[...groups.entries()].map(([day, rows]) => (
            <div key={day}>
              <div className="text-[11px] mb-1" style={{ color: 'var(--text-mute)' }}>{day}</div>
              {rows.map((s) => (
                <button key={s.id} onClick={() => { setActiveId(s.id); setView('chat') }}
                  className="w-full text-left flex items-center gap-2 px-2 py-2 rounded-lg text-xs"
                  style={{ borderBottom: '1px solid var(--border)' }}>
                  <span className="truncate" style={{ color: 'var(--text)' }}>{s.title}</span>
                  {s.id === cur.id && <span className="text-[9px] px-1.5 py-0.5 rounded shrink-0" style={{ background: 'var(--ok-soft)', color: 'var(--ok)' }}>当前对话</span>}
                  <span className="ml-auto text-[10px] shrink-0" style={{ color: 'var(--text-mute)' }}>
                    {new Date(s.created).toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' })}
                  </span>
                </button>
              ))}
            </div>
          ))}
        </div>
      ) : (
        <>
          {/* 会话页签 */}
          <div className="flex items-center gap-1 px-2 py-1.5 overflow-x-auto shrink-0" style={{ borderBottom: '1px solid var(--border)' }}>
            {sessions.map((s) => (
              <button key={s.id} onClick={() => setActiveId(s.id)}
                className="shrink-0 text-[10px] px-2 py-1 rounded flex items-center gap-1 max-w-[110px]"
                style={{ background: s.id === cur.id ? 'var(--brand-soft)' : 'transparent',
                  color: s.id === cur.id ? 'var(--brand-deep)' : 'var(--text-dim)' }}>
                <span className="truncate">{s.title}</span>
                {sessions.length > 1 && <X size={10} onClick={(e) => { e.stopPropagation(); closeSession(s.id) }} />}
              </button>
            ))}
            <button className="tt-btn tt-btn-ghost !px-1 !py-0.5" onClick={newSession} title="新建会话"><Plus size={12} /></button>
          </div>

          {/* 消息流 / 欢迎卡片 */}
          <div className="flex-1 min-h-0 overflow-auto p-3 space-y-3">
            {cur.msgs.length === 0 && (
              <div className="rounded-xl p-3 text-[11px] leading-relaxed" style={{ background: 'var(--alt)', color: 'var(--text-dim)' }}>
                <div className="font-semibold mb-1 text-xs" style={{ color: 'var(--text)' }}>我能帮你做什么</div>
                <div>· 看资源、查端口占用、翻日志 · 诊断服务与网络 · 检查 SSL / 数据库</div>
                <div className="mt-2 space-y-1">
                  {SUGGESTIONS.map((s) => (
                    <button key={s} className="block w-full text-left px-2 py-1.5 rounded text-[11px]"
                      style={{ background: 'var(--card)', color: 'var(--brand)' }} onClick={() => send(s)}>{s}</button>
                  ))}
                </div>
                {ready?.configured === false && (
                  <div className="mt-2 flex items-center gap-1" style={{ color: 'var(--warn)' }}>
                    <Settings2 size={11} /> 尚未配置模型密钥
                    <button className="underline" onClick={() => setShowModels(true)}>去设置</button>
                  </div>
                )}
              </div>
            )}
            {cur.msgs.map((m, i) => m.role === 'user' ? (
              <div key={i} className="rounded-lg px-3 py-2 text-xs ml-auto max-w-[85%]"
                style={{ background: 'var(--brand-soft)', color: 'var(--text)', width: 'fit-content' }}>
                {m.text}
              </div>
            ) : (
              <div key={i} className="text-xs" style={{ color: 'var(--text)' }}>
                <div className="flex items-center gap-2 mb-1">
                  <div className="w-5 h-5 rounded-full flex items-center justify-center shrink-0" style={{ background: 'var(--brand)' }}>
                    <Bot size={11} className="text-white" />
                  </div>
                  <b className="text-[11px]">智能运维助手</b>
                  {m.step && <span className="text-[10px]" style={{ color: 'var(--text-mute)' }}>第 {m.step} 步</span>}
                  <button className="ml-auto text-[10px] flex items-center gap-1" style={{ color: 'var(--text-mute)' }}
                    onClick={() => navigator.clipboard?.writeText(m.text)}><Copy size={10} /> 复制</button>
                </div>
                <div className="pl-7 whitespace-pre-wrap leading-relaxed">{m.text}</div>
                {!!m.commands?.length && (
                  <div className="pl-7 mt-2 space-y-1.5">
                    {m.commands.map((c, ci) => (
                      <div key={ci} className="rounded-lg p-2 text-[10px]"
                        style={{ background: 'var(--alt)', border: '1px solid var(--border)' }}>
                        <div className="flex items-center gap-1.5 mb-1">
                          <span className="px-1.5 py-0.5 rounded"
                            style={{ background: c.risk === 'danger' ? 'var(--err-soft)' : c.risk === 'write' ? 'var(--warn-soft)' : 'var(--ok-soft)',
                              color: c.risk === 'danger' ? 'var(--err)' : c.risk === 'write' ? 'var(--warn)' : 'var(--ok)' }}>
                            {c.risk === 'danger' ? '高风险' : c.risk === 'write' ? '有改动' : '只读'}
                          </span>
                          {c.why && <span style={{ color: 'var(--text-mute)' }}>{c.why}</span>}
                        </div>
                        <code className="block break-all" style={{ color: 'var(--text)' }}>{c.cmd}</code>
                        {!m.decided && (
                          <div className="flex gap-1.5 mt-1.5">
                            <button className="tt-btn tt-btn-primary !px-2 !py-0.5 !text-[10px]" onClick={() => runCmd(i, c, true)}>执行</button>
                            <button className="tt-btn tt-btn-ghost !px-2 !py-0.5 !text-[10px]" onClick={() => runCmd(i, c, false)}>跳过</button>
                          </div>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </div>
            ))}
            <div ref={bottomRef} />
          </div>

          {/* 输入区：严格按旧版 —— 输入框块 + 底部一行按钮（点击弹菜单，不用 select） */}
          <div className="px-2.5 pb-2.5 pt-1.5 shrink-0" style={{ borderTop: '1px solid var(--border)' }}
            onClick={() => { if (menu) setMenu('') }}>
            <textarea value={input} onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send() } }}
              placeholder="" rows={3} className="tt-input w-full !text-xs resize-none" disabled={busy} />
            <div className="flex flex-wrap items-center gap-x-2 gap-y-1 mt-1.5 text-[10px]"
              style={{ color: 'var(--brand-deep)' }}>
              {/* ＋：技能 / 模型管理 / 清空（旧版是两级菜单） */}
              <div className="relative shrink-0">
                <button className="tt-btn tt-btn-ghost !px-1 !py-0.5" title="更多"
                  onClick={(e) => { e.stopPropagation(); setMenu(menu === 'plus' ? '' : 'plus') }}><Plus size={13} /></button>
                {menu === 'plus' && (
                  <div className="absolute bottom-7 left-0 z-20 w-44 rounded-lg p-1 text-[10px] shadow-lg"
                    style={{ background: 'var(--card)', border: '1px solid var(--border)' }}
                    onClick={(e) => e.stopPropagation()}>
                    <div className="px-2 py-1" style={{ color: 'var(--text-mute)' }}>技能</div>
                    {SKILLS.map((s) => (
                      <button key={s} className="w-full text-left px-2 py-1 rounded flex items-center gap-1"
                        style={{ color: skill === s ? 'var(--brand)' : 'var(--text)' }}
                        onClick={() => { setSkill(s); setMenu('') }}>{skill === s ? '●' : ''}{s}</button>
                    ))}
                    <div className="my-1" style={{ borderTop: '1px solid var(--border)' }} />
                    <button className="w-full text-left px-2 py-1 rounded" style={{ color: 'var(--text)' }}
                      onClick={() => { setMenu(''); setShowModels(true) }}>配置自定义模型</button>
                    <button className="w-full text-left px-2 py-1 rounded" style={{ color: 'var(--text)' }}
                      onClick={() => { patchMsgs(() => []); setMenu('') }}>清空会话</button>
                  </div>
                )}
              </div>
              {/* 当前模型：按钮弹列表（严格对齐经典版助手模型下拉） */}
              <div className="relative shrink-0">
                <button className="flex items-center gap-0.5 !text-[10px] !px-1.5 w-[86px] rounded"
                  style={{ border: '1px solid var(--border)' }}
                  onClick={(e) => { e.stopPropagation(); setMenu(menu === 'model' ? '' : 'model') }}>
                  <span className="truncate block flex-1 min-w-0 text-left">{ready?.model || '默认模型'}</span><ChevronDown size={10} className="shrink-0" />
                </button>
                {menu === 'model' && (
                  <div className="absolute bottom-8 left-0 z-30 w-72 max-h-[360px] overflow-auto rounded-lg p-1 text-[11px] shadow-xl"
                    style={{ background: 'var(--card)', border: '1px solid var(--border)' }}
                    onClick={(e) => e.stopPropagation()}>
                    {models.length === 0 && <div className="px-2 py-1" style={{ color: 'var(--text-mute)' }}>没有模型，点下方配置</div>}
                    {models.map((m) => {
                      const isCur = ready?.model === m.name
                      const local = m.provider === 'dsh' || m.provider === 'ollama' || m.provider === 'lmstudio'
                      const noKey = m.state === '缺 Key'
                      return (
                        <button key={m.id} className="w-full text-left px-2 py-1.5 rounded flex items-center gap-2"
                          style={{ background: isCur ? 'var(--brand-soft)' : 'transparent' }}
                          onClick={async () => { await api.aiModelActive(m.id); setMenu(''); setReady((r) => r ? { ...r, model: m.name } : r) }}>
                          <span className="w-5 h-5 rounded-full flex items-center justify-center shrink-0 text-[10px] font-bold text-white"
                            style={{ background: 'var(--brand)' }}>{String(m.name || 'M').slice(0, 1).toUpperCase()}</span>
                          <span className="truncate flex-1" style={{ color: 'var(--text)' }}>{m.name}</span>
                          {isCur && <span className="text-[9px] px-1 rounded shrink-0" style={{ background: 'var(--brand-soft)', color: 'var(--brand-deep)' }}>当前</span>}
                          {!isCur && local && <span className="text-[9px] px-1 rounded shrink-0" style={{ background: 'var(--ok-soft)', color: 'var(--ok)' }}>本地</span>}
                          {!isCur && noKey && <span className="text-[9px] px-1 rounded shrink-0" style={{ background: 'var(--warn-soft)', color: 'var(--warn)' }}>缺 Key</span>}
                          <span className="text-[10px] truncate max-w-[90px]" style={{ color: 'var(--text-mute)' }}>{m.model}</span>
                          {isCur && <span style={{ color: 'var(--brand)' }}>✓</span>}
                        </button>
                      )
                    })}
                    <div className="my-1" style={{ borderTop: '1px solid var(--border)' }} />
                    <button className="w-full text-left px-2 py-1.5 rounded flex items-center gap-2"
                      style={{ color: 'var(--brand-deep)' }}
                      onClick={() => { setMenu(''); setShowModels(true) }}>
                      <Settings2 size={13} /> 配置自定义模型
                    </button>
                  </div>
                )}
              </div>
              {/* 执行权限：4 档富菜单（对齐用户截图：图标 + 档位 + 说明 + 危险标识 + 勾选） */}
              <div className="relative shrink-0">
                <button className="flex items-center gap-0.5 !text-[10px] !px-1"
                  onClick={(e) => { e.stopPropagation(); setMenu(menu === 'mode' ? '' : 'mode') }}>
                  {MODES.find((m) => m.key === mode)?.label || '智能批准'}<ChevronDown size={10} />
                </button>
                {menu === 'mode' && (
                  <div className="absolute bottom-8 right-0 z-30 w-[340px] rounded-xl p-1.5 text-[11px] shadow-xl"
                    style={{ background: 'var(--card)', border: '1px solid var(--border)' }}
                    onClick={(e) => e.stopPropagation()}>
                    {MODES.map((m) => (
                      <button key={m.key} className="w-full text-left px-3 py-2 rounded-lg flex items-center gap-2.5"
                        style={{ background: mode === m.key ? 'var(--alt)' : 'transparent' }}
                        onClick={() => { setMode(m.key); setMenu('') }}>
                        <span className="text-sm shrink-0" style={{ color: m.danger ? 'var(--err)' : 'var(--text-mute)' }}>{m.icon}</span>
                        <span className="font-medium shrink-0" style={{ color: m.danger ? 'var(--err)' : 'var(--text)' }}>{m.label}</span>
                        <span className="ml-auto text-[10px] truncate" style={{ color: m.danger ? 'var(--err)' : 'var(--text-mute)' }}>{m.hint}</span>
                        {m.danger && <span className="text-[10px] shrink-0" style={{ color: 'var(--warn)' }}>⚠</span>}
                        {mode === m.key && <span className="text-[11px] shrink-0" style={{ color: m.danger ? 'var(--err)' : 'var(--brand)' }}>✓</span>}
                      </button>
                    ))}
                  </div>
                )}
              </div>
              {/* 思考档位：按钮弹菜单（旧版「思考·高」） */}
              <div className="relative shrink-0">
                <button className="flex items-center gap-0.5 !text-[10px] !px-1"
                  onClick={(e) => { e.stopPropagation(); setMenu(menu === 'think' ? '' : 'think') }}>
                  思考·{thinking || '关'}<ChevronDown size={10} />
                </button>
                {menu === 'think' && (
                  <div className="absolute bottom-7 left-0 z-20 w-24 rounded-lg p-1 text-[10px] shadow-lg"
                    style={{ background: 'var(--card)', border: '1px solid var(--border)' }}
                    onClick={(e) => e.stopPropagation()}>
                    {(ready?.levels || ['off', 'low', 'high', 'max']).map((s) => (
                      <button key={s} className="w-full text-left px-2 py-1 rounded"
                        style={{ color: thinking === s ? 'var(--brand)' : 'var(--text)' }}
                        onClick={() => { setThinking(s); setMenu('') }}>{thinking === s ? '● ' : ''}{s}</button>
                    ))}
                  </div>
                )}
              </div>
              <span className="ml-auto shrink-0 text-[10px]" style={{ color: 'var(--text-mute)' }}>
                {tokens.toLocaleString()} / {(ready?.ctx || 1048576).toLocaleString()} · 0%
              </span>
              <button className="tt-btn tt-btn-primary !px-2 !py-1 shrink-0" onClick={() => send()} disabled={busy} title="发送"><Send size={13} /></button>
            </div>
          </div>
        </>
      )}
      {showModels && (
        <Modal title="配置自定义模型" subtitle="与经典版模型管理一致 · 仅文本 LLM" width={1120}
          onClose={() => setShowModels(false)}>
          <div style={{ height: 640 }}><ModelsPage /></div>
        </Modal>
      )}
    </aside>
  )
}
