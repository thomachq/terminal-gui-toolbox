import { useCallback, useEffect, useState } from 'react'
import { CircleDot } from 'lucide-react'
import { api, getConfig, initConfig, type Session } from './api'
import { Sidebar, type Page } from './components/Sidebar'
import { TopBar } from './components/TopBar'
import { AssistantDock } from './components/AssistantDock'
import { SettingsModal } from './components/SettingsModal'
import { LogDock } from './components/LogDock'
import { StatusBar } from './components/StatusBar'
import { Splitter } from './components/Splitter'
import { ConnectionsPage } from './pages/ConnectionsPage'
import { TerminalPage } from './pages/TerminalPage'
import { FeaturePage } from './pages/FeaturePage'
import { HostsPage } from './pages/HostsPage'
import { ScriptsPage } from './pages/ScriptsPage'
import { CronPage } from './pages/CronPage'
import { EntityPage } from './pages/EntityPage'
import { FilesPage } from './pages/FilesPage'
import { DockerPage } from './pages/DockerPage'
import { InspectPage } from './pages/InspectPage'
import { RoutesPage } from './pages/RoutesPage'
import { VpnPage } from './pages/VpnPage'
import { AgentPage } from './pages/AgentPage'
import { RemoteConfigPage } from './pages/RemoteConfigPage'
import { ClassicInspectPage } from './pages/ClassicInspectPage'
import { LIGHT, DARK, applyTheme } from './theme'
import { ALL_PAGES } from './components/Sidebar'

export default function App() {
  const [ready, setReady] = useState(false)
  const [error, setError] = useState('')
  const [page, setPage] = useState<Page>('主机管理')
  const [sessions, setSessions] = useState<Session[]>([])
  const [active, setActive] = useState('')
  const [dark, setDark] = useState(false)
  const [assistantOpen, setAssistantOpen] = useState(false)
  const [logCollapsed, setLogCollapsed] = useState(true)
  const [sidebarW, setSidebarW] = useState(132)
  const [assistantW, setAssistantW] = useState(380)
  const [logH, setLogH] = useState(176)
  const [settingsOpen, setSettingsOpen] = useState(false)

  const toggleTheme = () => {
    const next = !dark
    setDark(next); applyTheme(next ? DARK : LIGHT)
    localStorage.setItem('ttb-theme', next ? 'dark' : 'light')
  }
  useEffect(() => {
    const d = localStorage.getItem('ttb-theme') === 'dark'
    setDark(d); applyTheme(d ? DARK : LIGHT)
  }, [])
  // 从经典版切回时恢复上次所在页（ui_state.page 统一存经典 key）
  const CLASSIC_TO_PAGE: Record<string, string> = {
    conn: '连接', term: '终端', hosts: '主机管理', proxy: '代理池', cred: '凭证管理',
    script: '脚本库', tools: '网络工具', rmt: '远程管理', sys: '系统信息',
    files: '文件管理', routes: '路由表', sec: '安全中心', docker: 'Docker',
    web: 'Web 服务', db: '数据库', cron: '计划任务', vpn: '隧道服务', api: '智能体接入'
  }
  useEffect(() => {
    window.ttb.uiState?.().then((s) => {
      const want = s?.page ? (CLASSIC_TO_PAGE[s.page] || s.page) : ''
      if (want && (ALL_PAGES as readonly string[]).includes(want)) setPage(want as Page)
    }).catch(() => {})
  }, [])
  // 运行中切页即写状态，经典版切回来才能停在同一页
  useEffect(() => { window.ttb.savePage?.(page).catch(() => {}) }, [page])

  useEffect(() => {
    window.ttb.onMenu((action) => {
      if ((ALL_PAGES as readonly string[]).includes(action)) {
        setPage(action as Page)
      } else if (action === '关于') {
        window.alert(`Terminal GUI Toolbox v${__APP_VERSION__}\nElectron 外壳 · Python 内核（与经典版共用数据）`)
      }
    })
  }, [])

  const reload = useCallback(async () => {
    try {
      const r = await api.sessions()
      setSessions(r.sessions || [])
      setActive((old) => old && (r.sessions || []).some((s) => s.id === old)
        ? old : (r.sessions?.[0]?.id || ''))
      // 托盘菜单里的状态行跟着连接走（经典版 _conn_summary 同款）
      const cur = (r.sessions || []).find((s) => s.id === active)
      window.ttb.trayState?.(cur ? (cur.device?.hostname || cur.note || '已连接') : '未连接').catch(() => {})
    } catch { /* 桥掉了就留着上次列表 */ }
  }, [])

  useEffect(() => {
    initConfig().then((c) => {
      if (!c.ok) { setError(c.error || 'Python 桥启动失败'); return }
      setReady(true); reload()
    }).catch((e) => setError(String(e)))
  }, [reload])

  useEffect(() => {
    if (!ready) return
    const t = setInterval(reload, 5000)
    return () => clearInterval(t)
  }, [ready, reload])

  const activeSession = sessions.find((s) => s.id === active)
  const label = activeSession?.device?.hostname || activeSession?.note || active || '未选择设备'

  const content = () => {
    switch (page) {
      case '连接': return <ConnectionsPage sessions={sessions} activeId={active}
        onActive={setActive} onConnect={() => {}} reload={reload} goTerminal={() => setPage('终端')} />
      case '终端': return active ? <TerminalPage sid={active} label={label} /> : (
        <div className="h-full flex items-center justify-center text-sm" style={{ color: 'var(--text-mute)' }}>
          先在「连接」页连一台设备
        </div>)
      case '主机管理': return <HostsPage sessions={sessions} onConnect={() => {}} reloadSessions={reload}
        activeId={active} onActive={setActive} goTerminal={() => setPage('终端')} />
      case '脚本库': return <ScriptsPage sessions={sessions} />
      case '计划任务': return <CronPage sid={active} sessions={sessions} />
      case '凭证管理': return <EntityPage entity="creds" title="凭证管理"
        fields={[{ key: 'id', label: 'ID' }, { key: 'name', label: '名称' },
          { key: 'kind', label: '类型', options: ['password', 'key'] },
          { key: 'user', label: '用户' }, { key: 'secret', label: '密钥/口令', type: 'password' },
          { key: 'note', label: '备注' }]} />
      case '代理池': return <EntityPage entity="proxies" title="代理池"
        fields={[{ key: 'id', label: 'ID' }, { key: 'name', label: '名称' },
          { key: 'kind', label: '类型', options: ['socks5', 'http', 'ssh'] },
          { key: 'host', label: '主机' }, { key: 'port', label: '端口' },
          { key: 'user', label: '用户' }, { key: 'cred_id', label: '凭证 ID' },
          { key: 'parent_id', label: '上级代理' }, { key: 'note', label: '备注' }]} />
      case '文件管理': return <FilesPage sid={active} />
      case 'Docker': return <DockerPage sid={active} />
      case '路由表': return <RoutesPage sid={active} />
      case '隧道服务': return <VpnPage sid={active} />
      case '智能体接入': return <AgentPage />
      case '数据库': return <ClassicInspectPage name="数据库" sid={active}
        hint="ps + 端口 + 服务名三方对照 · 探测不需要口令"
        tabs={[]}
        cards={[
          { title: '数据库实例', tools: [
            { label: '重新探测', cmd: "ps aux | grep -iE 'mysql|postgres|mariadb|redis|mongod' | grep -v grep", parser: 'db.parse_ps' },
          ] },
          { title: '实例详情', tools: [], kv: [{ key: 'label', label: '标签' }, { key: 'kind', label: '类型' }, { key: 'port', label: '端口' }] },
          { title: '巡检', hint: '只读查询 · 备份单独确认', tools: [
            { label: '连接测试', cmd: "mysql --version 2>/dev/null || psql --version 2>/dev/null || redis-cli --version 2>/dev/null" },
            { label: '列出数据库', cmd: "ps aux | grep -iE 'mysql|postgres|redis' | grep -v grep", parser: 'db.parse_ps' },
            { label: '运行状态', cmd: "ss -lntp 2>/dev/null || netstat -lntp 2>/dev/null", parser: 'db.parse_listeners' },
            { label: 'SQLite 文件', cmd: "find / -name '*.db' -o -name '*.sqlite' 2>/dev/null | head -50", parser: 'db.parse_sqlite' }
          ] }
        ]} />
      case 'Web 服务': return <ClassicInspectPage name="Web 服务" sid={active}
        hint="探测到的每个服务单独管理，下拉切换"
        tabs={[]}
        cards={[
          { title: 'Web 服务', tools: [
            { label: '重新探测', cmd: "ss -lntp 2>/dev/null || netstat -lntp 2>/dev/null", parser: 'web.parse_listeners_detail' },
            { label: '进程', cmd: "ps aux | grep -iE 'nginx|apache|httpd|caddy' | grep -v grep", parser: 'web.parse_processes_detail' },
            { label: 'systemd 单元', cmd: "systemctl list-units --type=service --all --no-pager 2>/dev/null | grep -iE 'nginx|apache|caddy'", parser: 'web.parse_systemd' },
            { label: '站点配置', cmd: "nginx -T 2>/dev/null | head -200", parser: 'web.parse_nginx_sites' },
            { label: 'TLS 指令', cmd: "nginx -T 2>/dev/null | grep -iE 'ssl_certificate|ssl_protocols' | head -80", parser: 'web.parse_tls' }
          ] },
          { title: '服务详情', tools: [], kv: [{ key: 'type', label: '类型' }, { key: 'version', label: '版本' }, { key: 'status', label: '状态' }, { key: 'port', label: '监听端口' }, { key: 'unit', label: '服务单元' }, { key: 'user', label: '运行用户' }, { key: 'conf', label: '配置文件' }, { key: 'root', label: '站点根目录' }, { key: 'certs', label: '证书条目' }] },
          { title: '站点与域名', tools: [] },
          { title: '服务器 TLS 证书', tools: [] },
          { title: '操作记录', tools: [] }
        ]} />
      case '网络工具': return <ClassicInspectPage name="网络工具" sid={active} targetLabel="主机 / IP"
        windows={/windows/i.test(String(sessions.find((s) => s.id === active)?.device?.os_name || ''))}
        hint="留空则对本机执行"
        tabs={['表格', '原始输出']}
        cards={[
          { title: '目标', hint: '主机 / IP — 留空则对本机执行', tools: [
            { label: 'Ping 测试', cmd: "ping {pingFlag} 4 {target}", winCmd: "powershell -NoProfile -Command \"Test-Connection -ComputerName {target} -Count 4\"", parser: 'net.ping_series', admin: true,
              columns: [{ key: 'seq', title: '序号' }, { key: 'rtt', title: '往返 (ms)' }] },
            { label: '路由追踪', cmd: "traceroute", parser: 'net.traceroute_rows',
              columns: [{ key: 'hop', title: '跳' }, { key: 'host', title: '节点' }, { key: 'avg', title: 'RTT (ms)' }, { key: 'raw', title: '原始' }] },
            { label: 'IP 地址', cmd: "ip -4 addr show 2>/dev/null || ifconfig",
              parser: 'net.ip_table', parserArgs: { session_label: '' },
              columns: [{ key: 'iface', title: '接口' }, { key: 'cidr', title: '地址 / 掩码' }, { key: 'scope', title: '作用域' }, { key: 'mac', title: 'MAC' }, { key: 'state', title: '状态' }] },
            { label: '路由表', cmd: "ip route 2>/dev/null || netstat -rn", parser: 'net.route_table',
              columns: [{ key: 'dst', title: '目标网段' }, { key: 'gateway', title: '网关' }, { key: 'dev', title: '接口 / 出站' }, { key: 'metric', title: '跃点' }, { key: 'proto', title: '类型' }] },
            { label: '监听端口', cmd: "ss -lntp 2>/dev/null || netstat -lntp 2>/dev/null", parser: 'sec.parse_listeners',
              columns: [{ key: 'proto', title: '协议' }, { key: 'addr', title: '监听地址' }, { key: 'port', title: '端口' }, { key: 'proc', title: '进程 / PID' }, { key: 'state', title: '状态' }] },
            { label: 'DNS 配置', cmd: "cat /etc/resolv.conf 2>/dev/null", parser: 'net.dns_rows',
              columns: [{ key: 'kind', title: '类型' }, { key: 'value', title: '值' }] }
          ] },
          { title: '输出', hint: '表格是解析后的视图，原始回显随时可切回', tools: [] }
        ]} />
      case '安全中心': return <ClassicInspectPage name="安全中心" sid={active}
        hint="只读扫描 · 不修改任何配置"
        tabs={['体检结果', '防火墙', '证书管理', '加固建议']}
        cards={[
          { title: '安全体检', tools: [
            { label: '重新体检', cmd: "cat /etc/ssh/sshd_config 2>/dev/null", parser: 'sec.parse_kv' },
            { label: '账号审计', cmd: "cat /etc/passwd 2>/dev/null", parser: 'sec.parse_passwd', columns: [{ key: 'user', title: '用户' }, { key: 'uid', title: 'UID' }, { key: 'shell', title: 'Shell' }] },
            { label: '监听暴露面', cmd: "ss -lntp 2>/dev/null || netstat -lntp 2>/dev/null", parser: 'sec.parse_listeners' },
            { label: '登录失败', cmd: "last -n 50 2>/dev/null" }
          ] },
          { title: '防火墙', hint: '只读读取规则，不修改', tools: [
            { label: '重新探测', cmd: "(ufw status numbered 2>/dev/null || firewall-cmd --list-all 2>/dev/null || nft list ruleset 2>/dev/null || iptables -S 2>/dev/null) | head -80" },
            { label: '监听端口', cmd: "ss -lntp 2>/dev/null || netstat -lntp 2>/dev/null" }
          ] },
          { title: '证书管理', hint: '设备上的证书清单', tools: [
            { label: '重新读取', cmd: "(find /etc/ssl /usr/local/etc/ssl -maxdepth 3 -type f \\( -name '*.crt' -o -name '*.pem' -o -name '*.cer' \\) 2>/dev/null | head -50) || true" },
            { label: '证书详情', cmd: "for f in $(find /etc/ssl /usr/local/etc/ssl -maxdepth 3 -type f -name '*.crt' 2>/dev/null | head -10); do echo \"== $f\"; openssl x509 -in \"$f\" -noout -subject -issuer -dates 2>/dev/null; done" }
          ] },
          { title: '加固建议', hint: '复制走自己执行 · 程序不代跑', tools: [
            { label: '生成建议', cmd: "echo '1. SSH 禁止密码登录前先确认密钥可用'; echo '2. 防火墙默认拒绝入站，只放行业务端口'; echo '3. 证书到期前 30 天续签'; echo '4. 关闭不必要的监听端口'" }
          ] }
        ]} />
      case '系统信息': return <ClassicInspectPage name="系统信息" sid={active}
        hint="按探测到的系统生成命令" refreshLabel="重新探测设备"
        viewTabs={['磁盘', '进程', '原始输出']}
        kv={[{ key: 'os', label: '系统' }, { key: 'kernel', label: '内核' }, { key: 'arch', label: '架构' }]}
        cards={[
          { title: '系统概览', tools: [
            { label: '版本信息', cmd: "uname -a; cat /etc/os-release 2>/dev/null | head -10" },
            { label: '负载', cmd: "uptime; free -h 2>/dev/null" },
            { label: '磁盘', cmd: "df -h 2>/dev/null", parser: 'sys.disk_table',
              columns: [{ key: 'fs', title: '文件系统/卷' }, { key: 'total', title: '总容量' }, { key: 'used', title: '已用' }, { key: 'free', title: '可用' }, { key: 'use_pct', title: '使用率' }, { key: 'mount', title: '挂载点' }] },
            { label: '进程 TOP', cmd: "ps -eo pid,comm,pcpu,pmem,ppid --sort=-pcpu | head -20", parser: 'sys.proc_table',
              columns: [{ key: 'pid', title: 'PID' }, { key: 'comm', title: '进程' }, { key: 'cpu', title: 'CPU %' }, { key: 'mem', title: '内存 %' }, { key: 'ppid', title: '父 PID' }] }
          ] }
        ]} />
      case '远程管理': return <RemoteConfigPage sid={active} />
      default: return <FeaturePage name={page} sid={active} />
    }
  }

  if (!ready) return (
    <div className="h-screen flex flex-col items-center justify-center gap-4" style={{ color: 'var(--text-dim)' }}>
      {error ? (<>
        <CircleDot size={32} style={{ color: 'var(--err)' }} />
        <div className="text-sm" style={{ color: 'var(--err)' }}>{error}</div>
        <div className="text-xs" style={{ color: 'var(--text-mute)' }}>检查 python 是否可用，重启程序</div>
      </>) : (<>
        <CircleDot size={32} className="animate-pulse" style={{ color: 'var(--brand)' }} />
        <div className="text-sm">正在启动 Python 内核…</div>
        <div className="text-xs" style={{ color: 'var(--text-mute)' }}>端口 {getConfig().port || '…'}</div>
      </>)}
    </div>
  )

  return (
    <div className="h-screen flex flex-col" style={{ background: 'var(--page)' }}>
      <TopBar sessions={sessions} active={active} onActive={setActive}
        assistantOpen={assistantOpen} onAssistant={() => setAssistantOpen(!assistantOpen)}
        onSettings={() => setSettingsOpen(true)}
        onPage={(p) => setPage(p as Page)} />
      <div className="flex-1 min-h-0 flex">
        <div style={{ width: sidebarW, flexShrink: 0 }} className="h-full">
          <Sidebar page={page} onPage={setPage} sessions={sessions.length}
            activeLabel={label} dark={dark} onTheme={toggleTheme} />
        </div>
        <Splitter dir="horizontal" size={sidebarW} onSize={setSidebarW}
          min={104} max={280} storageKey="ttb.sidebar.width" />
        <div className="flex-1 min-w-0 flex flex-col">
          <div className="flex-1 min-h-0 overflow-auto p-5">{content()}</div>
          {!logCollapsed && (
            <Splitter dir="vertical" size={logH} onSize={setLogH}
              min={60} max={420} storageKey="ttb.log.height" invert />
          )}
          <div style={logCollapsed ? undefined : { height: logH, flexShrink: 0 }}>
            <LogDock collapsed={logCollapsed} onToggle={() => setLogCollapsed(!logCollapsed)} />
          </div>
        </div>
        {assistantOpen && (<>
          <Splitter dir="horizontal" size={assistantW} onSize={setAssistantW}
            min={320} max={560} storageKey="ttb.assistant.width.v2" invert />
          <div style={{ width: assistantW, flexShrink: 0 }} className="h-full">
            <AssistantDock onClose={() => setAssistantOpen(false)} />
          </div>
        </>)}
      </div>
      <StatusBar sessions={sessions} active={active}
        onToggleLog={() => setLogCollapsed(!logCollapsed)} />
      {settingsOpen && <SettingsModal onClose={() => setSettingsOpen(false)} />}
    </div>
  )
}
