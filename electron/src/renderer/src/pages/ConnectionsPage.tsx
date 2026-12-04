import { useEffect, useState } from 'react'
import {
  Cable, Eye, EyeOff, Fingerprint, FolderOpen, Link2, Loader2, Plus,
  RefreshCw, Save, Trash2, Unplug
} from 'lucide-react'
import { api, type Session } from '../api'

type Props = {
  sessions: Session[]; activeId: string; onActive: (id: string) => void
  onConnect: () => void; reload: () => void; goTerminal: () => void
}
type Host = Record<string, unknown> & {
  name?: string; host?: string; port?: number; user?: string; proto?: string
  os_name?: string; com_port?: string; baud?: number; parity?: string
  data_bits?: number; stop_bits?: number; flow?: string; device_id?: string
}

const initial = {
  protocol: 'ssh', host: '', port: '22', user: '', auth: 'password',
  password: '', key_path: '', key_passphrase: '',
  com_port: '', baud: '115200', parity: 'none', data_bits: '8', stop_bits: '1', flow: 'none',
  device_id: '', os_name: '', sudo_user: '', sudo_pass: '',
  use_sudo: '0', save_pass: '0', note: ''
}
const PROTOS = ['ssh', 'telnet', 'local', 'com', 'adb', 'hdc']

export function ConnectionsPage({ sessions, activeId, onActive, onConnect, reload, goTerminal }: Props) {
  const [f, setF] = useState({ ...initial })
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const [hosts, setHosts] = useState<Host[]>([])
  const [showPass, setShowPass] = useState(false)
  const [devices, setDevices] = useState<string[]>([])

  const loadHosts = () => api.hosts().then((r) => setHosts((r.hosts || []) as Host[])).catch(() => setHosts([]))
  useEffect(() => { loadHosts() }, [])
  const set = (k: string, v: string) => setF((old) => ({ ...old, [k]: v }))

  const pickProfile = (name: string) => {
    const h = hosts.find((x) => x.name === name)
    if (!h) return
    setF((old) => ({
      ...old, protocol: String(h.proto || old.protocol), host: String(h.host || ''),
      port: String(h.port || old.port), user: String(h.user || ''), os_name: String(h.os_name || ''),
      com_port: String(h.com_port || ''), baud: String(h.baud || old.baud), parity: String(h.parity || old.parity),
      data_bits: String(h.data_bits || old.data_bits), stop_bits: String(h.stop_bits || old.stop_bits),
      flow: String(h.flow || old.flow), device_id: String(h.device_id || ''), note: name
    }))
  }
  const saveProfile = async () => {
    if (!f.note.trim()) { setErr('先填档案名称'); return }
    try {
      await api.storeUpsert('hosts', { ...f, name: f.note, port: Number(f.port || 22), baud: Number(f.baud || 115200) })
      loadHosts(); setErr(`已保存档案「${f.note}」`)
    } catch (e) { setErr(String(e)) }
  }
  const removeProfile = async () => {
    if (!f.note.trim() || !window.confirm(`删除档案「${f.note}」？`)) return
    try { await api.storeRemove('hosts', f.note); setF((o) => ({ ...o, note: '' })); loadHosts() } catch (e) { setErr(String(e)) }
  }
  const scanDevices = async () => {
    try {
      const r = await api.exec('', `adb devices 2>/dev/null || hdc list targets 2>/dev/null`, 20)
      setDevices((r.out || '').split('\n').filter((l) => /\b(device|Connected)\b/.test(l)).map((l) => l.split(/\s+/)[0]))
    } catch { setDevices([]) }
  }

  const connect = async () => {
    setErr(''); setBusy(true)
    try {
      if (f.protocol !== 'local' && f.protocol !== 'com' && !f.host && !f.device_id) throw new Error('请填主机地址或设备 ID')
      if (f.protocol === 'com' && !f.com_port) throw new Error('请填串口名')
      await api.connect({
        protocol: f.protocol, host: f.host,
        port: Number(f.port || ({ ssh: 22, telnet: 23, adb: 5555, hdc: 8710 } as Record<string, number>)[f.protocol] || 0),
        user: f.user, auth: f.auth, password: f.password,
        key_path: f.key_path, key_passphrase: f.key_passphrase,
        com_port: f.com_port, baud: Number(f.baud || 115200), parity: f.parity || 'none',
        device_id: f.device_id || devices[0] || '', note: f.note || 'Electron 外壳',
        sudo: f.use_sudo === '1' ? '1' : '0',
        sudo_password: f.sudo_pass || ''
      })
      setF((old) => ({ ...old, password: '', key_passphrase: '' }))
      onConnect(); reload(); goTerminal()
    } catch (e) { setErr(e instanceof Error ? e.message : String(e)) }
    finally { setBusy(false) }
  }
  const disconnect = async (id: string) => {
    try { await api.close(id); reload() } catch (e) { setErr(String(e)) }
  }
  const label = (s: Session) => s.device?.hostname || s.note || s.id.slice(0, 8)

  const field = (key: string, labelText: string, type = 'text', placeholder = '', hint = '') => (
    <label className="block">
      <span className="text-xs" style={{ color: 'var(--text-dim)' }}>{labelText}</span>
      <div className="flex items-center gap-1">
        <input type={type === 'password' && showPass ? 'text' : type} value={String((f as Record<string, string>)[key] || '')}
          placeholder={placeholder} onChange={(e) => set(key, e.target.value)}
          className="tt-input mt-1.5 w-full !text-xs" />
        {type === 'password' && <button className="tt-btn tt-btn-ghost !px-1" onClick={() => setShowPass(!showPass)}>{showPass ? <EyeOff size={13} /> : <Eye size={13} />}</button>}
      </div>
      {hint && <span className="text-[10px]" style={{ color: 'var(--text-mute)' }}>{hint}</span>}
    </label>
  )
  const select = (key: string, labelText: string, opts: string[], hint = '') => (
    <label className="block">
      <span className="text-xs" style={{ color: 'var(--text-dim)' }}>{labelText}</span>
      <select value={(f as Record<string, string>)[key] || opts[0]} onChange={(e) => set(key, e.target.value)} className="tt-input mt-1.5 w-full !text-xs">
        {opts.map((v) => <option key={v} value={v}>{v}</option>)}
      </select>
      {hint && <span className="text-[10px]" style={{ color: 'var(--text-mute)' }}>{hint}</span>}
    </label>
  )

  return (
    <div className="h-full overflow-auto p-6 space-y-4">
      <div className="flex items-center gap-2">
        <h1 className="text-xl font-semibold" style={{ color: 'var(--text)' }}>连接</h1>
        <span className="text-[11px] px-2 py-0.5 rounded" style={{ background: sessions.length ? 'var(--ok-soft)' : 'var(--alt)', color: sessions.length ? 'var(--ok)' : 'var(--text-mute)' }}>
          {sessions.length ? `已连接 ${sessions.length}` : '未连接'}
        </span>
      </div>
      {err && <div className="rounded-xl px-4 py-2 text-sm" style={{ background: err.startsWith('已保存') ? 'var(--ok-soft)' : 'var(--err-soft)', color: err.startsWith('已保存') ? 'var(--ok)' : 'var(--err)' }}>{err}</div>}

      {/* 会话卡：协议单选 + 档案行 */}
      <div className="tt-card p-4 space-y-4">
        <div>
          <div className="text-xs font-semibold mb-2" style={{ color: 'var(--text)' }}>协议</div>
          <div className="flex flex-wrap gap-2">
            {PROTOS.map((p) => (
              <button key={p} onClick={() => set('protocol', p)}
                className={`tt-btn !text-xs ${f.protocol === p ? 'tt-btn-primary' : 'tt-btn-ghost'}`}>{p.toUpperCase()}</button>
            ))}
          </div>
        </div>
        <div className="grid grid-cols-[100px_1fr_auto_auto_auto] gap-2 items-end">
          {select('os_name', '目标系统', ['', '自动', 'Linux / Unix', 'Windows', '网络设备', 'Android'])}
          <label className="block">
            <span className="text-xs" style={{ color: 'var(--text-dim)' }}>档案</span>
            <select value={f.note} onChange={(e) => { set('note', e.target.value); pickProfile(e.target.value) }} className="tt-input mt-1.5 w-full !text-xs">
              <option value="">（不套用档案）</option>
              {hosts.map((h, i) => <option key={i} value={String(h.name || '')}>{String(h.name || '')}</option>)}
            </select>
          </label>
          <button className="tt-btn tt-btn-ghost !text-xs" onClick={saveProfile} title="保存档案"><Save size={13} /> 保存</button>
          <button className="tt-btn tt-btn-ghost !text-xs" onClick={removeProfile} title="删除档案"><Trash2 size={13} /> 删除</button>
          <button className="tt-btn tt-btn-ghost !text-xs" onClick={() => setErr('从 SSH config 导入请在经典版操作；档案文件共用。')} title="导入 ssh config"><FolderOpen size={13} /> 导入</button>
        </div>
        <div className="grid grid-cols-3 gap-3">
          {field('host', '地址', 'text', 'IP 或域名')}
          {field('port', '端口')}
          {field('user', '用户')}
        </div>
        {(f.protocol === 'com') && (
          <div className="grid grid-cols-5 gap-3">
            {field('com_port', '串口')}
            {field('baud', '波特率')}
            {select('data_bits', '数据位', ['5', '6', '7', '8'])}
            {select('parity', '校验', ['none', 'even', 'odd'])}
            {select('flow', '流控', ['none', 'rtscts', 'xonxoff'])}
          </div>
        )}
        {(f.protocol === 'adb' || f.protocol === 'hdc') && (
          <div className="grid grid-cols-[1fr_auto] gap-2 items-end">
            {select('device_id', '设备', [f.device_id || '（扫描后选择）', ...devices])}
            <button className="tt-btn tt-btn-ghost !text-xs" onClick={scanDevices}><RefreshCw size={13} /> 扫描</button>
          </div>
        )}
        <div className="grid grid-cols-3 gap-3">
          {select('auth', '认证', ['password', 'key', 'agent'])}
          {field('key_path', '私钥路径', 'text', '', '留空用 SSH 默认密钥或 agent 中的密钥')}
          {field('key_passphrase', '私钥口令', 'password')}
        </div>
        <div className="grid grid-cols-[100px_1fr] gap-3 items-end">
          <label className="flex items-center gap-2 text-xs pb-2"><input type="checkbox" checked={f.use_sudo === '1'} onChange={(e) => set('use_sudo', e.target.checked ? '1' : '0')} /> 连接后提权</label>
          {field('sudo_pass', 'sudo 密码', 'password', '', '留空表示每次询问')}
        </div>
        <div className="flex items-center gap-2">
          <label className="flex items-center gap-1.5 text-xs"><input type="checkbox" checked={f.save_pass === '1'} onChange={(e) => set('save_pass', e.target.checked ? '1' : '0')} /> 逐项保存口令</label>
          <button className="tt-btn tt-btn-ghost !text-xs" onClick={() => setErr('指纹校验：连接后可在终端页查看主机指纹。')}><Fingerprint size={13} /> 指纹</button>
        </div>
        <div className="flex gap-2">
          <button className="tt-btn tt-btn-primary !text-xs" onClick={connect} disabled={busy}>
            {busy ? <Loader2 size={13} className="animate-spin" /> : <Link2 size={13} />} 连接并探测
          </button>
          {activeId && <button className="tt-btn tt-btn-ghost !text-xs" onClick={() => disconnect(activeId)}><Unplug size={13} /> 断开</button>}
        </div>
      </div>

      {/* 已连接会话 + 设备概览 */}
      <div className="tt-card p-4">
        <div className="text-xs font-semibold mb-2" style={{ color: 'var(--text)' }}>已连接会话 · 设备概览</div>
        {sessions.length === 0 ? (
          <div className="text-xs py-3" style={{ color: 'var(--text-mute)' }}>还没有连接。上面填目标后点「连接并探测」。</div>
        ) : (
          <div className="space-y-2">
            {sessions.map((s) => (
              <div key={s.id} className="flex items-center gap-2 rounded-lg px-3 py-2" style={{ background: s.id === activeId ? 'var(--brand-soft)' : 'var(--alt)' }}>
                <button className="flex-1 text-left text-xs" onClick={() => onActive(s.id)}>
                  <b style={{ color: 'var(--text)' }}>{label(s)}</b>
                  <span className="ml-2" style={{ color: 'var(--text-mute)' }}>
                    {s.device?.os_name || s.device?.os_family || ''} · {(s.device as { cpu_model?: string } | undefined)?.cpu_model || ''}
                  </span>
                </button>
                <button className="tt-btn tt-btn-ghost !px-1 !py-0.5" onClick={() => disconnect(s.id)} title="断开"><Unplug size={12} /></button>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  )
}
