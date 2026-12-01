import { useCallback, useEffect, useState } from 'react'
import { CircleDot } from 'lucide-react'
import { api, getConfig, initConfig, type Session } from './api'
import { Sidebar, type Page } from './components/Sidebar'
import { TopBar } from './components/TopBar'
import { AssistantDock } from './components/AssistantDock'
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
import { ModelsPage } from './pages/ModelsPage'
import { RemoteConfigPage } from './pages/RemoteConfigPage'
import { LIGHT, DARK, applyTheme } from './theme'
import { ALL_PAGES } from './components/Sidebar'

export default function App() {
  const [ready, setReady] = useState(false)
  const [error, setError] = useState('')
  const [page, setPage] = useState<Page>('主机管理')
  const [sessions, setSessions] = useState<Session[]>([])
  const [active, setActive] = useState('')
  const [dark, setDark] = useState(false)
  const [assistantOpen, setAssistantOpen] = useState(true)
  const [logCollapsed, setLogCollapsed] = useState(true)
  const [sidebarW, setSidebarW] = useState(132)
  const [assistantW, setAssistantW] = useState(380)
  const [logH, setLogH] = useState(176)

  const toggleTheme = () => {
    const next = !dark
    setDark(next); applyTheme(next ? DARK : LIGHT)
    localStorage.setItem('ttb-theme', next ? 'dark' : 'light')
  }
  useEffect(() => {
    const d = localStorage.getItem('ttb-theme') === 'dark'
    setDark(d); applyTheme(d ? DARK : LIGHT)
  }, [])
  // 从经典版切回时恢复上次所在页（切换只保留一个窗口，但状态不丢）
  useEffect(() => {
    window.ttb.uiState?.().then((s) => {
      if (s?.page && (ALL_PAGES as readonly string[]).includes(s.page)) setPage(s.page as Page)
    }).catch(() => {})
  }, [])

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
      case '主机管理': return <HostsPage sessions={sessions} onConnect={() => {}} reloadSessions={reload} />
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
      case '模型设置': return <ModelsPage />
      case '数据库': return <InspectPage name="数据库" sid={active} commands={[
        { label: '进程', cmd: "ps aux | grep -iE 'mysql|postgres|mariadb|redis' | grep -v grep", parser: 'db.parse_ps' },
        { label: '监听', cmd: "ss -lntp 2>/dev/null || netstat -lntp 2>/dev/null", parser: 'db.parse_listeners' },
        { label: 'SQLite 文件', cmd: "find / -name '*.db' -o -name '*.sqlite' 2>/dev/null | head -50", parser: 'db.parse_sqlite' }
      ]} />
      case 'Web 服务': return <InspectPage name="Web 服务" sid={active} commands={[
        { label: '监听端口', cmd: "ss -lntp 2>/dev/null || netstat -lntp 2>/dev/null", parser: 'web.parse_listeners_detail' },
        { label: '进程', cmd: "ps aux | grep -iE 'nginx|apache|httpd|caddy' | grep -v grep", parser: 'web.parse_processes_detail' },
        { label: 'systemd 单元', cmd: "systemctl list-units --type=service --all --no-pager 2>/dev/null | grep -iE 'nginx|apache|caddy'", parser: 'web.parse_systemd' }
      ]} />
      case '网络工具': return <InspectPage name="网络工具" sid={active} commands={[
        { label: '监听服务', cmd: "ss -lntp 2>/dev/null || netstat -lntp 2>/dev/null", parser: 'sec.parse_listeners' },
        { label: '路由表', cmd: "ip route 2>/dev/null || route -n 2>/dev/null" },
        { label: '网络接口', cmd: "ip -br addr 2>/dev/null || ifconfig -a 2>/dev/null" }
      ]} />
      case '安全中心': return <InspectPage name="安全中心" sid={active} commands={[
        { label: 'sshd 配置', cmd: "cat /etc/ssh/sshd_config 2>/dev/null", parser: 'sec.parse_kv' },
        { label: '监听暴露面', cmd: "ss -lntp 2>/dev/null || netstat -lntp 2>/dev/null", parser: 'sec.parse_listeners' },
        { label: '账号', cmd: "cat /etc/passwd 2>/dev/null", parser: 'sec.parse_passwd' },
        { label: '登录失败', cmd: "last -n 50 2>/dev/null" }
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
        onSettings={() => setPage('模型设置')} />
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
            <AssistantDock onOpenSettings={() => setPage('模型设置')} />
          </div>
        </>)}
      </div>
      <StatusBar />
    </div>
  )
}
