export type Config = { ok: boolean; port: number; token: string; error?: string }
export type Session = {
  id: string
  protocol?: string
  note?: string
  device?: { hostname?: string; os_name?: string; os_family?: string }
  [k: string]: unknown
}

declare global {
  interface Window {
    ttb: {
      config: () => Promise<Config>
      openClassic: (page?: string) => Promise<{ ok: boolean; error?: string }>
      uiState: () => Promise<{ ui?: string; page?: string; active_sid?: string }>
      savePage: (page: string) => Promise<void>
      trayState: (state: string) => Promise<void>
      settingsGet: () => Promise<{ startup_ui: string }>
      settingsSet: (patch: { startup_ui: string }) => Promise<{ ok: boolean; startup_ui?: string; error?: string }>
      onMenu: (fn: (action: string) => void) => void
    }
  }
}

let cfg: Config | null = null

export async function initConfig(): Promise<Config> {
  cfg = await window.ttb.config()
  return cfg
}

export function getConfig(): Config {
  return cfg || { ok: false, port: 0, token: '', error: '桥未就绪' }
}

async function call<T>(method: string, path: string, body?: unknown): Promise<T> {
  const c = getConfig()
  if (!c.ok) throw new Error(c.error || '桥未就绪')
  const res = await fetch(`http://127.0.0.1:${c.port}${path}`, {
    method,
    headers: { Authorization: `Bearer ${c.token}`, 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body)
  })
  const data = await res.json().catch(() => ({}))
  if (!res.ok) throw new Error(String((data as { error?: string }).error || `HTTP ${res.status}`))
  return data as T
}

export const api = {
  call: call,
  health: () => call<{ ok: boolean }>('GET', '/v1/health'),
  sessions: () => call<{ sessions: Session[]; count: number }>('GET', '/v1/sessions'),
  hosts: () => call<{ hosts?: unknown[]; count?: number }>('GET', '/v1/hosts'),
  hostsProbe: (hosts: Record<string, unknown>[]) =>
    call<{ results: { name: string; state: string; note: string }[]; count: number }>(
      'POST', '/v1/tools/hosts/probe', { hosts }),
  mcpList: () => call<{ servers: { id: string; name: string; enabled: boolean; transport: string }[]; count: number }>(
    'GET', '/v1/tools/mcp/list'),
  mcpToggle: (id: string, enabled: boolean) =>
    call<{ ok: boolean }>('POST', '/v1/tools/mcp/toggle', { id, enabled }),
  aiPrompt: () => call<{ prompt: string }>('GET', '/v1/tools/ai/prompt'),
  aiPromptSave: (prompt: string) =>
    call<{ ok: boolean }>('POST', '/v1/tools/ai/prompt', { prompt }),
  connect: (spec: Record<string, unknown>) =>
    call<{ id: string; device?: Session['device'] }>('POST', '/v1/sessions', spec),
  close: (id: string) => call<{ closed: boolean }>('DELETE', `/v1/sessions/${id}`),
  exec: (id: string, cmd: string, timeout = 60, admin = false) =>
    call<{ rc: number; out: string; err: string; ms: number }>(
      'POST', `/v1/sessions/${id}/exec`, { cmd, timeout, admin }),

  // core 白名单桥：全功能页面的通用入口（68 个函数，core 一行不重写）
  coreCatalog: () => call<{ items: { name: string; desc: string; session: boolean }[]; count: number }>(
    'GET', '/v1/tools/core/catalog'),
  core: <T = unknown>(name: string, args: Record<string, unknown> = {}, session = '') =>
    call<{ ok: boolean; result: T }>('POST', '/v1/tools/core',
      session ? { name, args, session } : { name, args }),

  // 通用实体 CRUD（档案/凭证/脚本/代理/审计）
  storeList: <T = Record<string, unknown>>(entity: string) =>
    call<Record<string, T[] | number>>('GET', `/v1/tools/store/${entity}`),
  storeGet: <T = Record<string, unknown>>(entity: string, key: string) =>
    call<{ record: T }>('GET', `/v1/tools/store/${entity}/get?key=${encodeURIComponent(key)}`),
  storeUpsert: (entity: string, rec: Record<string, unknown>) =>
    call<{ ok: boolean; key: string }>('POST', `/v1/tools/store/${entity}`, rec),
  storeRemove: (entity: string, key: string) =>
    call<{ ok: boolean }>('DELETE', `/v1/tools/store/${entity}?key=${encodeURIComponent(key)}`),

  // AI 配置状态（只读，不回显密钥）
  aiStatus: () => call<{ configured: boolean; provider?: string; model?: string;
                         model_id?: string; thinking_levels?: string[]; thinking?: string;
                         error?: string }>('GET', '/v1/tools/ai/status'),

  // 模型服务（对齐旧版 model_page / Cherry Craft 模型服务，仅 LLM）
  aiOverview: () => call<{
    providers: { pid: string; name: string; base: string; enabled: boolean;
                 configured: boolean; models: number; builtin: boolean;
                 endpoints: string[]; kind: string }[]
    models: Record<string, unknown> & { id: string; name: string; provider: string;
                                        model: string; group: string; state: string }[]
    current: string
    current_name: string
    provider_presets: { pid: string; label: string; base: string;
                        need_key: boolean; hint: string }[]
  }>('GET', '/v1/tools/ai/overview'),
  aiModelSave: (rec: Record<string, unknown>) =>
    call<{ ok: boolean }>('POST', '/v1/tools/ai/model', rec),
  aiModelActive: (id: string) =>
    call<{ ok: boolean }>('POST', '/v1/tools/ai/model/active', { id }),
  aiModelRemove: (id: string) =>
    call<{ ok: boolean; error?: string }>('DELETE', `/v1/tools/ai/model?id=${encodeURIComponent(id)}`),
  aiProviderSave: (rec: Record<string, unknown>) =>
    call<{ ok: boolean }>('POST', '/v1/tools/ai/provider', rec),
  aiProviderAdd: (rec: Record<string, unknown>) =>
    call<{ ok: boolean; pid: string }>('POST', '/v1/tools/ai/provider/add', rec),
  aiProviderRemove: (pid: string) =>
    call<{ ok: boolean }>('DELETE', `/v1/tools/ai/provider?id=${encodeURIComponent(pid)}`),
  aiEndpoint: (pid: string, op: string, url: string) =>
    call<{ ok: boolean }>('POST', '/v1/tools/ai/provider/endpoint', { pid, op, url }),
  aiSessions: () => call<{ sessions: { id: string; title: string; created: number; updated: number;
    tokens: number; digest: string;
    transcript: { role: string; text: string }[] }[]; count: number }>('GET', '/v1/tools/ai/sessions'),
  aiSessionSave: (rec: Record<string, unknown>) =>
    call<{ ok: boolean; id: string }>('POST', '/v1/tools/ai/sessions', rec),
  aiSessionRemove: (id: string) =>
    call<{ ok: boolean }>('DELETE', `/v1/tools/ai/sessions?id=${encodeURIComponent(id)}`),

  // 常用 tools 端点
  sysinfo: (session?: string) =>
    call<Record<string, unknown>>('GET', `/v1/tools/sysinfo${session ? `?session=${session}` : ''}`),
  docker: (what = 'all', session?: string) =>
    call<Record<string, unknown>>('GET', `/v1/tools/docker?what=${what}${session ? `&session=${session}` : ''}`),
  services: (session?: string) =>
    call<Record<string, unknown>>('GET', `/v1/tools/services${session ? `?session=${session}` : ''}`)
}
