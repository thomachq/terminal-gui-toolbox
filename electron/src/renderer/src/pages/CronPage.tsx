import { useCallback, useEffect, useState } from 'react'
import { AlertTriangle, Edit3, Play, Plus, RefreshCw, Trash2 } from 'lucide-react'
import { api, type Session } from '../api'
import { DataTable, type Column } from '../components/DataTable'
import { Modal } from '../components/Modal'

type Job = Record<string, unknown> & {
  id: string; source: string; schedule: string; command: string
  user?: string; enabled: boolean; raw: string; unit?: string; next?: string
}
type Props = { sid: string; sessions: Session[] }
const blank = { schedule: '0 3 * * *', command: '', user: 'root' }
const SOURCES = ['全部来源', '用户 crontab', '/etc/crontab', '/etc/cron.d', 'systemd timer', 'Windows 计划任务']

/** 经典版 cron_page：卡片「计划任务」→ 任务列表 → 操作记录；按钮/列/流程逐项对齐。 */
export function CronPage({ sid, sessions }: Props) {
  const [rows, setRows] = useState<Job[]>([])
  const [rawText, setRawText] = useState('')
  const [form, setForm] = useState<(Record<string, string> & { id?: string }) | null>(null)
  const [err, setErr] = useState('')
  const [log, setLog] = useState<string[]>([])
  const [busy, setBusy] = useState(false)
  const [source, setSource] = useState(SOURCES[0])
  const [selected, setSelected] = useState('')

  const appendLog = (s: string) => setLog((old) => [s, ...old].slice(0, 40))
  const load = useCallback(async () => {
    if (!sid) { setErr('先在「连接」页连一台设备'); return }
    setBusy(true); setErr('')
    try {
      const res = await api.exec(sid,
        "echo '@@crontab'; crontab -l 2>/dev/null; echo '@@etccrontab'; cat /etc/crontab 2>/dev/null; echo '@@done'", 30)
      const text = res.out || ''
      setRawText(text)
      const parsed = await api.core<string>('cron.parse_bundle', { text })
      const jobs = await api.core<Job[]>('cron.jobs_from_bundle', { bundle: parsed.result || {} })
      setRows(jobs.result || [])
      appendLog(`[读取] ${jobs.result?.length || 0} 条任务`)
    } catch (e) { setErr(String(e)) } finally { setBusy(false) }
  }, [sid])
  useEffect(() => { if (sid) load() }, [load, sid])

  const write = async (key: string, text: string, label: string) => {
    setBusy(true)
    try {
      const stamp = new Date().toISOString().replace(/[-:T]/g, '').slice(0, 13)
      const bk = await api.core<string>('cron.backup_cmd', { key, stamp })
      const br = await api.exec(sid, bk.result, 30)
      const backupPath = (br.out || '').trim().split('\n').filter(Boolean).pop() || ''
      if (key !== 'crontab' && (br.rc !== 0 || !backupPath)) {
        appendLog('[备份] 失败，未写入'); setErr('备份失败，原文未改动'); return
      }
      appendLog(`[备份] ${backupPath || '无旧文可备'}`)
      const wc = await api.core<string>('cron.write_cmd_for', { key, text })
      const wr = await api.exec(sid, wc.result, 45)
      if (wr.rc === 0) {
        appendLog(`[写入] ${label} 成功`)
        const hint = await api.core<string>('cron.rollback_hint', { key, backupPath })
        appendLog(`[回滚] ${hint.result}`)
        load()
      } else {
        const hint = await api.core<string>('cron.rollback_hint', { key, backupPath })
        setErr(`${wr.err || wr.out || '写入失败'}\n回滚：${hint.result}`)
        appendLog(`[写入] 失败：${wr.err || wr.out}`)
      }
    } catch (e) { setErr(String(e)) } finally { setBusy(false) }
  }
  const save = async () => {
    if (!form) return
    const check = await api.core<string | null>('cron.validate', { spec: form.schedule })
    if (check.result) { setErr(check.result); return }
    const line = await api.core<string>('cron.build_job_line',
      { schedule: form.schedule, command: form.command, user: form.user || '' })
    const newText = form.id
      ? await api.core<string>('cron.replace_raw', { text: rawText, raw: form.id, new_line: line.result })
      : { result: rawText + '\n' + line.result + '\n' }
    if (!newText.result || newText.result === rawText) { setErr('没找到这一行，先刷新'); return }
    setForm(null)
    await write('crontab', newText.result, form.id ? '编辑任务' : '新增任务')
  }
  const toggle = async (r: Job) => {
    const t = await api.core<string>('cron.toggle_raw', { text: rawText, raw: r.raw })
    await write('crontab', t.result, r.enabled ? '停用' : '启用')
  }
  const remove = async (r: Job) => {
    if (!window.confirm(`删除任务「${r.command}」？\n\n${r.raw}\n\n写前会自动备份。`)) return
    const t = await api.core<string>('cron.remove_raw', { text: rawText, raw: r.raw })
    await write('crontab', t.result, '删除任务')
  }
  const runOnce = (r: Job) => api.exec(sid, r.command, 60).then((x) => {
    if (x.rc !== 0) setErr(`执行失败 rc=${x.rc}\n${x.err || x.out}`)
    else { setErr(''); appendLog(`[立即执行] ${r.command} · rc=0`) }
  })

  const visible = rows.filter((r) => {
    if (source === SOURCES[0]) return true
    if (source === 'systemd timer') return !!(r.unit || String(r.source).includes('timer'))
    if (source === 'Windows 计划任务') return String(r.source).includes('schtasks') || String(r.source).includes('Windows')
    const key = source.replace('/etc/', '').replace('用户 ', '')
    return String(r.source).toLowerCase().includes(key.toLowerCase())
  })
  const cur = rows.find((r) => r.id === selected) || visible[0]

  const cols: Column<Job>[] = [
    { key: 'source', title: '来源', width: 100 },
    { key: 'user', title: '用户', width: 80 },
    { key: 'schedule', title: '调度 / 单元', width: 130, render: (r) => <code>{r.unit || r.schedule}</code> },
    { key: 'freq', title: '频率', width: 90, render: (r) => String(r.schedule || '') },
    { key: 'command', title: '命令 / 激活的单元', render: (r) => String(r.command || r.unit || '').slice(0, 80) },
    { key: 'enabled', title: '状态', width: 70, render: (r) => r.enabled ? '启用' : '停用' },
    { key: 'next', title: '下次执行', width: 100, render: (r) => String(r.next || '—') }
  ]

  return (
    <div className="h-full overflow-auto p-6 space-y-4">
      <div className="flex items-center gap-2">
        <h1 className="text-xl font-semibold" style={{ color: 'var(--text)' }}>计划任务</h1>
        <span className="text-[11px] px-2 py-0.5 rounded-full" style={{ background: 'var(--ok-soft)', color: 'var(--ok)' }}>
          {rows.length} 条任务
        </span>
      </div>
      {err && <pre className="rounded-xl px-4 py-2 text-sm whitespace-pre-wrap"
        style={{ background: 'var(--err-soft)', color: 'var(--err)' }}>{err}</pre>}

      <div className="tt-card p-4 space-y-3">
        <div className="flex items-center gap-2">
          <b className="text-sm" style={{ color: 'var(--text)' }}>计划任务</b>
          <span className="text-[11px]" style={{ color: 'var(--text-mute)' }}>cron / cron.d / systemd timer / schtasks</span>
        </div>
        <p className="text-xs" style={{ color: 'var(--text-mute)' }}>
          关掉一条任务＝把它注释掉；删除要单独确认。systemd timer 的开关请用 systemctl。
        </p>
        {/* 经典版按钮顺序（左到右）：编辑 / 新增任务 / 删除 / 启用停用 / 立即执行 / 刷新 + 来源下拉 */}
        <div className="flex flex-wrap items-center gap-2">
          <button className="tt-btn tt-btn-ghost !text-xs" disabled={!cur} onClick={() => cur && setForm({ ...blank, id: cur.raw, schedule: cur.schedule, command: cur.command, user: cur.user || '' })}><Edit3 size={13} /> 编辑</button>
          <button className="tt-btn tt-btn-primary !text-xs" disabled={!sid} onClick={() => setForm({ ...blank })}><Plus size={13} /> 新增任务</button>
          <button className="tt-btn tt-btn-ghost !text-xs" disabled={!cur} onClick={() => cur && remove(cur)}><Trash2 size={13} /> 删除</button>
          <button className="tt-btn tt-btn-ghost !text-xs" disabled={!cur} onClick={() => cur && toggle(cur)}>启用 / 停用</button>
          <button className="tt-btn tt-btn-ghost !text-xs" disabled={!cur} onClick={() => cur && runOnce(cur)}><Play size={13} /> 立即执行</button>
          <button className="tt-btn tt-btn-ghost !text-xs ml-auto" onClick={load} disabled={busy}><RefreshCw size={13} /> 刷新</button>
          <select value={source} onChange={(e) => setSource(e.target.value)} className="tt-input !text-xs w-36">
            {SOURCES.map((s) => <option key={s} value={s}>{s}</option>)}
          </select>
        </div>
      </div>

      <div className="tt-card p-4">
        <div className="flex items-center gap-2 mb-2">
          <b className="text-sm" style={{ color: 'var(--text)' }}>任务列表</b>
          <span className="text-[11px]" style={{ color: 'var(--text-mute)' }}>双击看原文 · 写操作前自动备份</span>
        </div>
        <DataTable columns={cols} rows={visible} rowKey={(r) => r.id}
          selectedKey={selected} onRowClick={(r) => setSelected(r.id)}
          searchKeys={['schedule', 'command', 'user', 'source']} height={400} />
      </div>

      <div className="tt-card p-5">
        <div className="text-sm font-medium mb-2" style={{ color: 'var(--text)' }}>操作记录</div>
        <pre className="text-xs whitespace-pre-wrap max-h-40 overflow-auto"
          style={{ color: 'var(--text-dim)' }}>{log.join('\n') || '（暂无操作）'}</pre>
      </div>

      {form && (
        <Modal title={form.id ? '编辑调度、命令' : '新增任务'} subtitle="写前自动备份；停用状态保持不变" width={620}
          onClose={() => setForm(null)}
          footer={<><button className="tt-btn tt-btn-ghost" onClick={() => setForm(null)}>取消</button>
            <button className="tt-btn tt-btn-primary" onClick={save} disabled={busy}>备份并写入</button></>}>
          <div className="space-y-4">
            <label className="block"><span className="text-xs" style={{ color: 'var(--text-dim)' }}>调度（分 时 日 月 周）</span>
              <input value={form.schedule} onChange={(e) => setForm({ ...form, schedule: e.target.value })}
                className="tt-input mt-1 w-full font-mono" /></label>
            <label className="block"><span className="text-xs" style={{ color: 'var(--text-dim)' }}>命令</span>
              <input value={form.command} onChange={(e) => setForm({ ...form, command: e.target.value })}
                className="tt-input mt-1 w-full font-mono" /></label>
            <label className="block"><span className="text-xs" style={{ color: 'var(--text-dim)' }}>运行用户（系统级任务才有）</span>
              <input value={form.user} onChange={(e) => setForm({ ...form, user: e.target.value })}
                className="tt-input mt-1 w-full" /></label>
          </div>
        </Modal>
      )}
    </div>
  )
}
