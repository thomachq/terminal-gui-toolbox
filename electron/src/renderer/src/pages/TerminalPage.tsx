import { useEffect, useRef, useState } from 'react'
import { Terminal as XTerm } from '@xterm/xterm'
import { FitAddon } from '@xterm/addon-fit'
import { CircleAlert, TerminalSquare } from 'lucide-react'
import { api } from '../api'
import '@xterm/xterm/css/xterm.css'

type Props = { sid: string; label: string }

export function TerminalPage({ sid, label }: Props) {
  const host = useRef<HTMLDivElement>(null)
  const term = useRef<XTerm | null>(null)
  const line = useRef('')
  const busy = useRef(false)
  const sidRef = useRef(sid)
  const [disconnected, setDisconnected] = useState(false)
  const [syncCmd, setSyncCmd] = useState(false)
  const [syncApi, setSyncApi] = useState(false)
  const [mode, setMode] = useState<'inline' | 'box'>('inline')
  const [activity, setActivity] = useState<string[]>([])
  const [showAct, setShowAct] = useState(false)
  const [box, setBox] = useState('')
  sidRef.current = sid
  const note = (cmd: string) => setActivity((old) => [`${new Date().toLocaleTimeString()}  ${cmd}`, ...old].slice(0, 30))

  useEffect(() => {
    if (!host.current) return
    const t = new XTerm({
      fontFamily: 'Cascadia Code, Consolas, monospace', fontSize: 13,
      cursorBlink: true, scrollback: 5000,
      theme: { background: '#0E1A2B', foreground: '#D7E3F4', cursor: '#7DD3FC',
        selectionBackground: '#3A66AC55', green: '#86EFAC', red: '#FCA5A5',
        cyan: '#7DD3FC' }
    })
    const fit = new FitAddon()
    t.loadAddon(fit)
    t.open(host.current)
    fit.fit()
    term.current = t
    const prompt = () => t.write(`\r\n\x1b[38;2;125;211;252m${label}\x1b[0m \x1b[38;2;134;239;172m❯\x1b[0m `)
    t.writeln('\x1b[38;2;143;163;191mTerminal GUI Toolbox · Electron（与经典版共用内核）\x1b[0m')
    t.writeln('\x1b[38;2;143;163;191m命令式终端：每条命令走内核会话，与经典版行为一致\x1b[0m')
    prompt()

    const sub = t.onData(async (data) => {
      if (busy.current) return
      if (data === '\r') {
        const cmd = line.current.trim()
        line.current = ''
        if (!cmd) { prompt(); return }
        note(cmd)
        busy.current = true
        t.write('\r\n')
        try {
          const res = await api.exec(sidRef.current, cmd, 60)
          if (res.out) t.write(res.out.replace(/\n/g, '\r\n'))
          if (res.err) t.write(`\x1b[31m${res.err.replace(/\n/g, '\r\n')}\x1b[0m`)
          if (res.rc !== 0) t.write(`\x1b[31m[退出码 ${res.rc}]\x1b[0m\r\n`)
        } catch (e) {
          t.write(`\x1b[31m${e instanceof Error ? e.message : String(e)}\x1b[0m\r\n`)
          setDisconnected(true)
        } finally {
          busy.current = false
          prompt()
        }
        return
      }
      if (data === '\u007f') {
        if (line.current.length) { line.current = line.current.slice(0, -1); t.write('\b \b') }
        return
      }
      if (data === '\u0003') { line.current = ''; t.write('^C'); prompt(); return }
      line.current += data
      t.write(data)
    })
    const onResize = () => fit.fit()
    window.addEventListener('resize', onResize)
    return () => { sub.dispose(); window.removeEventListener('resize', onResize); t.dispose(); term.current = null }
  }, [label])

  const runBox = async () => {
    const cmd = box.trim()
    if (!cmd || busy.current) return
    const t = term.current
    if (!t) return
    setBox(''); note(cmd); busy.current = true
    t.writeln(`\r\n\x1b[38;2;125;211;252m${label}\x1b[0m \x1b[38;2;134;239;172m❯\x1b[0m ${cmd}`)
    try {
      const res = await api.exec(sidRef.current, cmd, 60)
      if (res.out) t.write(res.out.replace(/\n/g, '\r\n'))
      if (res.err) t.write(`\x1b[31m${res.err.replace(/\n/g, '\r\n')}\x1b[0m`)
      if (res.rc !== 0) t.write(`\x1b[31m[退出码 ${res.rc}]\x1b[0m\r\n`)
    } catch (e) {
      t.write(`\x1b[31m${e instanceof Error ? e.message : String(e)}\x1b[0m\r\n`)
      setDisconnected(true)
    } finally { busy.current = false }
  }

  const closeSession = async () => {
    try { await api.close(sid) } catch { /* 已经断开也按断开处理 */ }
    setDisconnected(true)
    term.current?.writeln('\r\n\x1b[31m[已关闭会话]\x1b[0m')
  }

  return (
    <div className="h-full flex flex-col">
      <div className="h-14 shrink-0 flex items-center gap-3 px-6"
        style={{ background: 'var(--card)', borderBottom: '1px solid var(--border)' }}>
        <TerminalSquare size={17} style={{ color: 'var(--brand)' }} />
        <span className="text-sm font-medium" style={{ color: 'var(--text)' }}>{label}</span>
        <span className="text-[11px]" style={{ color: 'var(--text-mute)' }}>{sid.slice(0, 8)}</span>
        {disconnected && (
          <span className="ml-auto flex items-center gap-1.5 text-xs" style={{ color: 'var(--err)' }}>
            <CircleAlert size={14} /> 会话已断开，请回连接页重连
          </span>
        )}
      </div>
      <div className="shrink-0 flex items-center gap-2 px-4 py-1.5 text-[11px]"
        style={{ background: 'var(--card)', borderBottom: '1px solid var(--border)', color: 'var(--text-dim)' }}>
        <button className="tt-btn tt-btn-ghost !py-0.5 !text-[11px]" onClick={() => setShowAct(!showAct)}>AI 活动</button>
        <label className="flex items-center gap-1">
          <input type="checkbox" checked={syncCmd} onChange={(e) => setSyncCmd(e.target.checked)} /> 同步命令
        </label>
        <label className="flex items-center gap-1">
          <input type="checkbox" checked={syncApi} onChange={(e) => setSyncApi(e.target.checked)} /> 同步 API
        </label>
        <span className="mx-1" style={{ color: 'var(--border)' }}>|</span>
        <button className={`tt-btn !py-0.5 !text-[11px] ${mode === 'inline' ? 'tt-btn-primary' : 'tt-btn-ghost'}`}
          onClick={() => setMode('inline')}>行内</button>
        <button className={`tt-btn !py-0.5 !text-[11px] ${mode === 'box' ? 'tt-btn-primary' : 'tt-btn-ghost'}`}
          onClick={() => setMode('box')}>输入框</button>
        <button className="tt-btn tt-btn-ghost !py-0.5 !text-[11px]"
          onClick={() => term.current?.clear()}>清屏</button>
        <button className="tt-btn tt-btn-ghost !py-0.5 !text-[11px] ml-auto"
          style={{ color: 'var(--err)' }} onClick={closeSession}>关闭</button>
      </div>
      {showAct && (
        <div className="shrink-0 max-h-36 overflow-auto px-4 py-2 text-[11px] font-mono"
          style={{ background: 'var(--alt)', borderBottom: '1px solid var(--border)', color: 'var(--text-dim)' }}>
          <div className="flex items-center gap-2 mb-1">
            <b style={{ color: 'var(--text)' }}>AI 活动</b>
            <span>{activity.length} 条本地命令</span>
            <button className="tt-btn tt-btn-ghost !py-0 !text-[10px] ml-auto" onClick={() => setActivity([])}>清空</button>
          </div>
          {activity.length ? activity.map((a, i) => <div key={i}>{a}</div>)
            : <div style={{ color: 'var(--text-mute)' }}>还没有命令</div>}
        </div>
      )}
      <div ref={host} className="flex-1 min-h-0" style={{ background: 'var(--console-bg)' }} />
      {mode === 'box' && (
        <div className="shrink-0 flex items-center gap-2 px-4 py-2"
          style={{ background: 'var(--card)', borderTop: '1px solid var(--border)' }}>
          <span style={{ color: 'var(--brand)' }}>❯</span>
          <input value={box} onChange={(e) => setBox(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter') runBox() }}
            placeholder="输入命令，Enter 执行" className="tt-input flex-1 !text-xs" />
          <button className="tt-btn tt-btn-primary !py-1 !text-xs" onClick={runBox}>执行</button>
        </div>
      )}
    </div>
  )
}
