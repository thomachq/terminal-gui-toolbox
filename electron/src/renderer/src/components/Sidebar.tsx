
export const ALL_PAGES = [
  '连接', '终端', '主机管理', '代理池', '凭证管理', '脚本库', '网络工具',
  '远程管理', '系统信息', '文件管理', '路由表', '安全中心', 'Docker',
  'Web 服务', '数据库', '计划任务', '隧道服务', '智能体接入'
] as const
export type Page = typeof ALL_PAGES[number]

// 与经典版 app.py 的 U.Nav 分组/顺序一致：连接/终端在顶栏，不占侧栏。
const GROUPS: { title: string; pages: Page[] }[] = [
  { title: '主机资源', pages: ['主机管理', '代理池', '凭证管理', '脚本库'] },
  { title: '运维工具', pages: ['网络工具', '远程管理', '系统信息', '文件管理', '路由表',
    '安全中心', 'Docker', 'Web 服务', '数据库', '计划任务', '隧道服务', '智能体接入'] }
]

type Props = {
  page: Page; onPage: (p: Page) => void; sessions: number; activeLabel: string
  dark: boolean; onTheme: () => void
}

export function Sidebar({ page, onPage, sessions, activeLabel, dark, onTheme }: Props) {
  return (
    <aside className="w-full h-full flex flex-col overflow-y-auto"
      style={{ background: 'var(--card)', borderRight: '1px solid var(--border)' }}>
      <nav className="flex-1 py-2">
        {GROUPS.map((g) => (
          <div key={g.title}>
            <div className="px-3 pt-3 pb-1 text-[9px] uppercase tracking-wider"
              style={{ color: 'var(--text-mute)' }}>{g.title}</div>
            {g.pages.map((id) => (
              <button key={id} onClick={() => onPage(id)}
                className="w-full flex items-center gap-2 px-3 py-1.5 text-left text-[11px] transition-colors"
                style={page === id
                  ? { background: 'var(--brand-soft)', color: 'var(--brand-deep)', fontWeight: 600, borderLeft: '3px solid var(--brand)' }
                  : { color: 'var(--text-dim)' }}>
                <span className="truncate">{id}</span>
              </button>
            ))}
          </div>
        ))}
      </nav>
      <div className="p-2 space-y-1" style={{ borderTop: '1px solid var(--border)' }}>
        <div className="flex gap-1">
          <button onClick={onTheme} className="tt-btn tt-btn-ghost flex-1 !py-1 !px-1 !text-[10px]">
            {dark ? '浅色' : '深色'}
          </button>
          <button onClick={() => window.ttb.openClassic(page).catch(() => {})}
            className="tt-btn tt-btn-ghost flex-1 !py-1 !px-1 !text-[10px]">经典版</button>
        </div>
      </div>
    </aside>
  )
}
