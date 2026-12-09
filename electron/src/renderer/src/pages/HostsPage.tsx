import { useCallback, useEffect, useState } from 'react'
import { api, type Session } from '../api'
import { DataTable, type Column } from '../components/DataTable'
import { Modal } from '../components/Modal'

type Host = Record<string, unknown> & {
  name: string; host?: string; port?: number; user?: string; proto?: string
  auth?: string; group?: string; note?: string; os_name?: string
  has_key_passphrase?: boolean; has_password?: boolean; has_sudo_pass?: boolean
}

type Props = { sessions: Session[]; onConnect: () => void; reloadSessions: () => void }

const blank: Record<string, string> = {
  name: '', host: '', port: '22', user: 'root', proto: 'ssh',
  auth: 'password', password: '', key_path: '', note: '', group: ''
}

export function HostsPage({ sessions, onConnect, reloadSessions }: Props) {
  const [rows, setRows] = useState<Host[]>([])
  const [selected, setSelected] = useState('')
  const [form, setForm] = useState<Record<string, string> | null>(null)
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)
  const [status, setStatus] = useState<Record<string, string>>({})
  const [tab, setTab] = useState<'hosts' | 'conns'>('hosts')
  const [groupFilter, setGroupFilter] = useState('')
  // 口令三态：填了且勾保存→落盘；填了没勾→本次不改；留空→不改。
  // 经典版每个口令框后跟一个「保存」勾，就是这个语义。
  const [saveFlags, setSaveFlags] = useState<Record<string, boolean>>({})
  const openEdit = (r: Host) => {
    const { has_key_passphrase, has_password, has_sudo_pass, ...rest } = r
    setForm({ ...blank, ...rest, port: String(r.port || 22) } as Record<string, string>)
    setSaveFlags({
      key_passphrase: !!r.has_key_passphrase,
      password: !!r.has_password,
      sudo_pass: !!r.has_sudo_pass,
      enable_pass: !!r.has_sudo_pass,
    })
  }

  const load = useCallback(async () => {
    try { const r = await api.storeList<Host>('hosts'); setRows((r.hosts as Host[]) || []) }
    catch (e) { setErr(String(e)) }
  }, [])
  useEffect(() => { load() }, [load])

  const save = async () => {
    if (!form) return
    const proto = String(form.proto || 'ssh')
    if (!form.name.trim()) { setErr('名称不能为空'); return }
    if (['ssh', 'telnet', 'adb', 'hdc'].includes(proto) && !form.host.trim()
        && !['adb', 'hdc'].includes(proto)) { setErr('地址不能为空'); return }
    setBusy(true); setErr('')
    try {
      const rec: Record<string, unknown> = { ...form, port: Number(form.port || 22) }
      // 口令三态：没勾保存就删掉这个字段，保留档案原值；留空也不覆盖。
      for (const k of ['key_passphrase', 'password', 'sudo_pass', 'enable_pass']) {
        if (!saveFlags[k] || !String(form[k] || '')) delete rec[k]
      }
      await api.storeUpsert('hosts', rec)
      setForm(null); load()
    } catch (e) { setErr(String(e)) } finally { setBusy(false) }
  }

  const remove = async (row: Host) => {
    if (!window.confirm(`确定删除档案「${row.name}」？`)) return
    try { await api.storeRemove('hosts', row.name); load() } catch (e) { setErr(String(e)) }
  }

  const probe = async () => {
    setBusy(true); setErr('')
    try {
      const r = await api.hostsProbe(rows.map((h) => ({
        name: h.name, host: h.host, port: h.port, proto: h.proto })))
      const m: Record<string, string> = {}
      for (const x of r.results) m[x.name] = x.state
      setStatus(m)
      const good = r.results.filter((x) => x.state === 'ok').length
      setErr(`连通检测：${good}/${r.count} 台可达`)
    } catch (e) { setErr(String(e)) } finally { setBusy(false) }
  }
  const importHosts = () => {
    const inp = document.createElement('input')
    inp.type = 'file'; inp.accept = '.json,application/json'
    inp.onchange = async () => {
      const f = inp.files?.[0]; if (!f) return
      try {
        const d = JSON.parse(await f.text())
        const list = Array.isArray(d) ? d : (d.hosts || [])
        for (const h of list) await api.storeUpsert('hosts', h)
        load(); setErr(`已导入 ${list.length} 台主机`)
      } catch (e) { setErr(`导入失败：${String(e)}`) }
    }
    inp.click()
  }
  const localTerminal = async () => {
    try {
      await api.connect({ protocol: 'local', note: '本机' })
      onConnect(); reloadSessions()
    } catch (e) { setErr(String(e)) }
  }

  const toast = (msg: string, ms = 5000) => {
    setErr(msg)
    window.setTimeout(() => setErr((cur) => cur === msg ? '' : cur), ms)
  }
  const [passRow, setPassRow] = useState<Host | null>(null)
  const [passValue, setPassValue] = useState('')
  const connect = async (row: Host, secret = '') => {
    setErr(''); setBusy(true)
    try {
      await api.connect({
        // profile / cred_id 让服务端从 profiles.dat + creds.dat 注入口令与私钥；
        // 加密私钥的口令前端手填（档案/桥都不回显 secret）。
        profile: row.name, cred_id: row.cred_id || '',
        key_passphrase: secret || undefined,
        protocol: row.proto || 'ssh', host: row.host || '', port: Number(row.port || 22),
        user: row.user || '', auth: row.auth || 'password',
        com_port: row.com_port, baud: row.baud, parity: row.parity,
        device_id: row.device_id, note: row.name,
        // 档案勾了「连接后自动提权」→ 服务端连上后开 sudo -i 持久 shell
        sudo: row.sudo !== false && row.sudo !== '0' ? '1' : '0'
      })
      onConnect(); reloadSessions()
    } catch (e) { toast(String(e)) } finally { setBusy(false) }
  }
  // 档案「记住密码」时服务端会自动从 profiles.dat 注入口令，不用再问。
  // 只有没记住、又没绑凭证的私钥档案才弹口令框。
  const connectWithSecret = (row: Host) => {
    if (String(row.auth || '') === 'key' && !row.cred_id && !row.has_key_passphrase) {
      setPassRow(row); setPassValue(''); return
    }
    connect(row)
  }

  const cols: Column<Host>[] = [
    // 经典版 HOST_COLS 的第一列是动作列：连接/断开 + 编辑，都是文字按钮。
    { key: 'act', title: '', width: 132, render: (r) => (
      <div className="flex items-center gap-1 whitespace-nowrap">
        <button className="tt-btn tt-btn-ghost !px-2 !py-0.5 !text-[10px]"
          onClick={(e) => { e.stopPropagation(); connectWithSecret(r) }}>连接</button>
        <button className="tt-btn tt-btn-ghost !px-2 !py-0.5 !text-[10px]"
          onClick={(e) => { e.stopPropagation(); openEdit(r) }}>编辑</button>
      </div>
    ) },
    { key: 'state', title: '状态', width: 86, render: (r) => {
      const s = status[r.name]
      const local = String(r.proto || '').toLowerCase() === 'local'
      return s === 'ok' ? <span style={{ color: 'var(--ok)' }}>● 可达</span>
        : s === 'bad' ? <span style={{ color: 'var(--err)' }}>● 不可达</span>
        : local ? <span style={{ color: 'var(--text-dim)' }}>● 本机</span>
        : <span style={{ color: 'var(--text-mute)' }}>—</span>
    } },
    { key: 'name', title: '名称', width: 180, render: (r) => (
      <b style={{ color: 'var(--brand-deep)' }}>{r.name}</b>
    ) },
    { key: 'addr', title: '地址', width: 240, render: (r) => {
      const proto = String(r.proto || '').toLowerCase()
      if (proto === 'local') return 'localhost'
      const host = String(r.host || '')
      const port = r.port ? `:${r.port}` : ''
      return r.user ? `${r.user}@${host}${port}` : `${host}${port}`
    } },
    { key: 'os_name', title: '系统', width: 110, render: (r) => {
      if (String(r.proto || '').toLowerCase() === 'local') return 'Windows（本机）'
      return String(r.os_name || '—').slice(0, 24)
    } },
    { key: 'proto', title: '协议', width: 76, render: (r) => String(r.proto || '').toUpperCase() },
    { key: 'group', title: '分组', width: 100, render: (r) => String(r.group || '未分组') },
    { key: 'tags', title: '标签', width: 96, render: (r) => String(r.tags || '—').slice(0, 24) },
    { key: 'cred', title: '凭证', width: 80, render: (r) => r.cred ? '● 有' : '—' },
    { key: 'last_used', title: '最近连接', width: 140, render: (r) => {
      const v = r.last_used
      const n = Number(v)
      if (!v || !Number.isFinite(n) || n <= 0) return '—'
      const d = new Date(n < 1e12 ? n * 1000 : n)
      const p = (x: number) => String(x).padStart(2, '0')
      return `${d.getFullYear()}/${p(d.getMonth() + 1)}/${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`
    } }
  ]

  const groupCount = new Set(rows.map((r) => String(r.group || '未分组')).filter((g) => g !== '未分组')).size
  return (
    <div className="h-full overflow-auto p-5">
      {/* 动作条严格按经典版顺序：添加 / 编辑 / 本地终端 / 导入主机 / 检测连通，右侧刷新 + 分组 */}
      <div className="flex items-center gap-2 mb-2 flex-wrap">
        <button className="tt-btn tt-btn-primary" onClick={() => setForm({ ...blank })}>＋ 添加主机</button>
        <button className="tt-btn tt-btn-secondary" disabled={!selected}
          onClick={() => { const r = rows.find((x) => x.name === selected); if (r) openEdit(r) }}>编辑</button>
        <button className="tt-btn tt-btn-secondary" onClick={localTerminal}>本地终端</button>
        <button className="tt-btn tt-btn-secondary" onClick={importHosts}>导入主机</button>
        <button className="tt-btn tt-btn-ghost" onClick={probe} disabled={busy}>检测连通</button>
        <div className="ml-auto flex gap-2">
          <button className="tt-btn tt-btn-ghost" onClick={load}>刷新</button>
          <select value={groupFilter} onChange={(e) => setGroupFilter(e.target.value)} className="tt-input !text-xs w-32">
            <option value="">全部分组</option>
            {Array.from(new Set(rows.map((r) => String(r.group || '未分组')))).filter((g) => g !== '未分组').map((g) => (
              <option key={g} value={g}>{g}</option>
            ))}
          </select>
        </div>
      </div>
      {err && <div className="rounded-xl px-4 py-2 text-sm mb-2" style={{ background: 'var(--err-soft)', color: 'var(--err)' }}>{err}</div>}
      <div className="flex gap-1 mb-2" style={{ borderBottom: '1px solid var(--border)' }}>
        <button className="px-3 py-2 text-sm" onClick={() => setTab('hosts')}
          style={tab === 'hosts' ? { color: 'var(--brand-deep)', borderBottom: '2px solid var(--brand)' } : { color: 'var(--text-dim)' }}>主机清单</button>
        <button className="px-3 py-2 text-sm" onClick={() => setTab('conns')}
          style={tab === 'conns' ? { color: 'var(--brand-deep)', borderBottom: '2px solid var(--brand)' } : { color: 'var(--text-dim)' }}>连接与设备</button>
        <span className="ml-auto self-center text-xs" style={{ color: 'var(--text-mute)' }}>
          共 {rows.length} 项 · {groupCount} 个分组
        </span>
      </div>
      {tab === 'conns' ? (
        <DataTable
          columns={[
            { key: 'id', title: '连接 ID', width: 120, render: (r) => String(r.id || '').slice(0, 12) },
            { key: 'note', title: '别名 / 主机', render: (r) => String(r.note || (r.device as { hostname?: string } | undefined)?.hostname || '') },
            { key: 'device', title: '设备', render: (r) => String((r.device as { os_name?: string } | undefined)?.os_name || '—') },
            { key: 'actions', title: '操作', width: 90, render: (r) => (
              <button className="tt-btn tt-btn-ghost !px-2 !py-1" onClick={() => api.close(String(r.id)).then(reloadSessions)}>断开</button>
            ) }
          ]}
          rows={sessions as unknown as Record<string, unknown>[]} rowKey={(r) => String(r.id)}
          searchKeys={['note', 'id']} />
      ) : (
      <DataTable columns={cols} rows={groupFilter ? rows.filter((r) => String(r.group || '未分组') === groupFilter) : rows} rowKey={(r) => r.name}
        selectedKey={selected} onRowClick={(r) => setSelected(r.name)}
        searchKeys={['name', 'host', 'user', 'group', 'os_name']}
        searchPlaceholder="搜索主机名称和 IP 地址"
        countText={(shown) => `${shown} 项`} />
      )}

      {form && (
        <Modal title={form.name ? '编辑主机' : '添加主机'} subtitle={form.name ? '编辑主机' : '添加主机'} width={680}
          onClose={() => setForm(null)}
          footer={<>
            <button className="tt-btn tt-btn-ghost" onClick={() => setForm(null)}>取消</button>
            {form.name && (
              <button className="tt-btn tt-btn-ghost" style={{ color: 'var(--err)' }}
                onClick={async () => { const r = rows.find((x) => x.name === form.name); if (r) { await remove(r); setForm(null) } }}>删除</button>
            )}
            <button className="tt-btn tt-btn-primary" onClick={save} disabled={busy}>{busy ? '保存中…' : '确定'}</button>
          </>}>
          <div className="rounded-xl p-4 space-y-3" style={{ background: 'var(--alt)' }}>
            {/* 经典版 host_form 规则：协议决定显隐；认证=私钥只问私钥密码，
                认证=登录密码才问登录密码；提权按目标系统；每个口令框带保存勾 */}
            {(() => {
              const proto = String(form.proto || 'ssh')
              const auth = String(form.auth || 'key')
              const os = String(form.os_name || form.ostype || '')
              const unix = /linux|unix|mac|自动|auto/i.test(os) || !os
              const net = /网络|network|交换机|路由/i.test(os)
              const win = /windows/i.test(os)
              const remote = ['ssh', 'telnet', 'adb', 'hdc'].includes(proto)
              const netdev = ['ssh', 'telnet'].includes(proto)
              const loginPw = proto === 'telnet' || proto === 'com' || (proto === 'ssh' && auth === 'password')
              const row = (key: string, label: string, control: React.ReactNode, hint = '') => (
                <div key={key} className="grid grid-cols-[100px_1fr_1fr] items-center gap-3">
                  <span className="text-xs" style={{ color: 'var(--text-dim)' }}>{label}</span>
                  {control}
                  <span className="text-[10px] leading-tight" style={{ color: 'var(--text-mute)' }}>{hint}</span>
                </div>
              )
              const input = (key: string, type = 'text', hint = '') => row(key,
                ({ name: '名称 *', host: '地址', port: '端口', user: '用户',
                   com_port: '串口', baud: '波特率', databits: '数据位', parity: '校验',
                   stopbits: '停止位', flow: '流控', tool_src: '组件来源',
                   device_id: '设备序列号', key_path: '私钥路径', key_passphrase: '私钥密码',
                   password: '登录密码', sudo_pass: 'sudo 密码', enable_pass: 'enable 密码',
                   tags: '标签' } as Record<string, string>)[key] || key,
                <div className={`flex items-center gap-1 ${['key_passphrase','password','sudo_pass','enable_pass'].includes(key) ? 'col-span-1' : ''}`}>
                  <input value={String(form[key] || '')}
                    onChange={(e) => setForm({ ...form, [key]: e.target.value })}
                    type={type} className="tt-input !text-xs flex-1" />
                  {['key_passphrase', 'password', 'sudo_pass', 'enable_pass'].includes(key) && (
                    <label className="flex items-center gap-0.5 text-[10px] shrink-0" style={{ color: 'var(--text-mute)' }}
                      title="勾了才加密落盘；不勾只本次输入，不覆盖档案原值">
                      <input type="checkbox" checked={!!saveFlags[key]}
                        onChange={(e) => setSaveFlags({ ...saveFlags, [key]: e.target.checked })} />保存
                    </label>
                  )}
                </div>, hint)
              const sel = (key: string, label: string, opts: [string, string][], hint = '') => row(key, label,
                <select value={String(form[key] || opts[0][0])} onChange={(e) => setForm({ ...form, [key]: e.target.value })}
                  className="tt-input !text-xs">
                  {opts.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
                </select>, hint)

              return <>
                {row('name', '名称 *', <input value={form.name || ''}
                  onChange={(e) => setForm({ ...form, name: e.target.value })} className="tt-input !text-xs" />,
                  '清单里显示的名字，同一名称会覆盖原记录')}
                {sel('proto', '协议', [
                  ['ssh', 'ssh'], ['telnet', 'telnet'], ['local', 'local'],
                  ['com', 'com'], ['adb', 'adb'], ['hdc', 'hdc']
                ])}
                {remote && <>
                  {input('host', 'text', 'IP 或域名；IPv6 直接写。ADB / HDC 留空＝USB 直连')}
                  {input('port', 'text', proto === 'ssh' ? '默认 22' : '')}
                </>}
                {['ssh', 'telnet', 'com'].includes(proto) && input('user', 'text', 'COM 口可留空（console 免登录时不用填）')}
                {proto === 'com' && <>
                  {input('com_port', 'text', '串口名，例如 COM3')}
                  {sel('baud', '波特率', [['115200','115200'],['9600','9600'],['19200','19200'],['38400','38400'],['57600','57600']])}
                  {sel('databits', '数据位', [['8','8'],['7','7'],['6','6'],['5','5']])}
                  {sel('parity', '校验', [['none','无 (N)'],['even','偶 (E)'],['odd','奇 (O)'],['mark','标记 (M)'],['space','空格 (S)']])}
                  {sel('stopbits', '停止位', [['1','1'],['1.5','1.5'],['2','2']])}
                  {sel('flow', '流控', [['none','无'],['rtscts','硬件 RTS/CTS'],['xonxoff','软件 XON/XOFF']], 'console 线绝大多数是「无」')}
                </>}
                {['adb', 'hdc'].includes(proto) && <>
                  {sel('tool_src', '组件来源', [['auto','自动（环境变量优先）'],['env','环境变量（PATH）'],['bundled','内置组件']])}
                  {input('device_id', 'text', '留空＝自动（只有一台设备时）')}
                </>}
                {(netdev || proto === 'com') ? sel('os_name', '目标系统', [
                  ['', '自动'], ['linux', 'Linux / Unix'], ['windows', 'Windows'],
                  ['network', '网络设备'], ['android', 'Android']
                ], '决定提权方式；留「自动」连上后按 uname / ver 认出来并记住') : null}
                {proto === 'ssh' && sel('auth', '认证', [['key', '私钥'], ['password', '登录密码']])}
                {proto === 'ssh' && auth === 'key' && <>
                  {row('key_path', '私钥路径',
                    <div className="flex items-center gap-1">
                      <input value={String(form.key_path || '')}
                        onChange={(e) => setForm({ ...form, key_path: e.target.value })}
                        className="tt-input !text-xs flex-1" />
                      <button className="tt-btn tt-btn-ghost !px-2 !py-1 !text-[10px]" title="选择私钥"
                        onClick={() => {
                          const inp = document.createElement('input')
                          inp.type = 'file'
                          inp.onchange = () => { const f = inp.files?.[0]; if (f) setForm({ ...form, key_path: (f as File & { path?: string }).path || f.name }) }
                          inp.click()
                        }}>浏览</button>
                    </div>, '留空表示用 SSH 默认密钥或 agent 里的密钥')}
                  {input('key_passphrase', 'password', '加密私钥必填；留空＝不改')}
                </>}
                {loginPw && input('password', 'password', '填了勾保存会加密存进档案；多台共用建议用凭证管理')}
                {(unix || net) && proto !== 'adb' && proto !== 'hdc' && <>
                  <div className="grid grid-cols-[100px_1fr_1fr] items-center gap-3">
                    <span />
                    <label className="flex items-center gap-2 text-xs">
                      <input type="checkbox" checked={String(form.sudo) !== 'false' && String(form.sudo) !== '0'}
                        onChange={(e) => setForm({ ...form, sudo: e.target.checked ? '1' : '0' })} /> 连接后自动提权
                    </label>
                    <span className="text-[10px]" style={{ color: 'var(--text-mute)' }}>类 Unix 执行 sudo -i，交换机进 enable</span>
                  </div>
                  {String(form.sudo) !== 'false' && String(form.sudo) !== '0' && unix && input('sudo_pass', 'password', '留空表示每次现问')}
                  {String(form.sudo) !== 'false' && String(form.sudo) !== '0' && net && input('enable_pass', 'password', '留空表示每次现问')}
                </>}
                {proto === 'local' && win && sel('shell', 'Shell', [
                  ['', '自动'], ['powershell', 'PowerShell'], ['cmd', 'cmd']
                ])}
                {row('group', '分组', <input value={form.group || ''}
                  onChange={(e) => setForm({ ...form, group: e.target.value })} className="tt-input !text-xs" />,
                  '留空归到「未分组」')}
                {input('tags', 'text', '逗号分隔，例如：web, 生产, 上海')}
                {netdev && sel('cred_id', '凭证', [['', '不使用凭证（手填口令）']], '选了凭证就以凭证为准，上面手填的口令不生效')}
                {netdev && sel('proxy_id', '代理', [['', '直连（不走代理）']], '从「代理池」里挑一条链路进来')}
              </>
            })()}
          </div>
        </Modal>
      )}
      {passRow && <Modal title={`连接 · ${passRow.name}`} subtitle="私钥已加密，输入私钥口令后连接（口令不落盘、不回显）" width={480}
        onClose={() => setPassRow(null)}
        footer={<>
          <button className="tt-btn tt-btn-ghost" onClick={() => setPassRow(null)}>取消</button>
          <button className="tt-btn tt-btn-primary" onClick={() => { const r = passRow; setPassRow(null); connect(r, passValue) }} disabled={busy}>连接</button>
        </>}>
        <label className="block">
          <span className="text-xs" style={{ color: 'var(--text-dim)' }}>私钥口令</span>
          <input type="password" autoFocus value={passValue}
            onChange={(e) => setPassValue(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter') { const r = passRow; setPassRow(null); connect(r, passValue) } }}
            className="tt-input mt-1 w-full !text-xs" placeholder="私钥的 passphrase" />
        </label>
        <div className="mt-2 text-[10px]" style={{ color: 'var(--text-mute)' }}>
          档案 {String(passRow.key_path || '')} · 用户 {String(passRow.user || '')}
        </div>
      </Modal>}
    </div>
  )
}
