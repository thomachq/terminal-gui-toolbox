import { execFile, spawn, type ChildProcess } from 'node:child_process'
import nodeFs, { existsSync } from 'node:fs'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { app, BrowserWindow, ipcMain, Menu, nativeImage, Tray } from 'electron'

const here = dirname(fileURLToPath(import.meta.url))

function findRepoRoot(from: string): string {
  // 打包后 __dirname = electron/out/main（往上两级只到 electron/），
  // dev 下又可能不同。向上找真正带 app.py 的那层，别硬编码层数。
  let dir = from
  for (let i = 0; i < 6; i++) {
    if (existsSync(join(dir, 'app.py')) && existsSync(join(dir, 'electron', 'bridge', 'api_main.py'))) return dir
    const parent = dirname(dir)
    if (parent === dir) break
    dir = parent
  }
  return resolve(from, '..', '..')
}

const repoRoot = findRepoRoot(here)
const bridgeScript = join(repoRoot, 'electron', 'bridge', 'api_main.py')
// 与经典版 ui/icon.py 同一份 ico：任务栏分组、标题栏、窗口图标都用它
const appIconPath = join(repoRoot, 'assets', 'app.ico')
const appIcon = existsSync(appIconPath) ? nativeImage.createFromPath(appIconPath) : undefined

type BridgeInfo = { ok: boolean; port: number; token: string; message?: string; error?: string }
let bridge: ChildProcess | null = null
let info: BridgeInfo | null = null
let tray: Tray | null = null
let mainWin: BrowserWindow | null = null
let trayConnState = '未连接'

function pythonExe(): string {
  if (process.env.TTB_PYTHON) return process.env.TTB_PYTHON
  // 经典版本身就是 Python 程序，用户机器上必有 Python；按常见安装路径探测，
  // 别只靠 PATH（Windows 上 python 常常不在 PATH 里）。
  if (process.platform === 'win32') {
    const candidates = [
      'C:\\Python314\\python.exe', 'C:\\Python313\\python.exe',
      'C:\\Python312\\python.exe', 'C:\\Python311\\python.exe',
      'C:\\Python310\\python.exe',
      join(process.env.LOCALAPPDATA || '', 'Programs', 'Python', 'Python314', 'python.exe'),
      join(process.env.LOCALAPPDATA || '', 'Programs', 'Python', 'Python313', 'python.exe'),
      join(process.env.LOCALAPPDATA || '', 'Programs', 'Python', 'Python312', 'python.exe')
    ]
    for (const p of candidates) if (existsSync(p)) return p
    return 'python'
  }
  return 'python3'
}

function startBridge(): Promise<BridgeInfo> {
  return new Promise((done) => {
    if (!existsSync(bridgeScript)) {
      done({ ok: false, port: 0, token: '', error: `找不到桥脚本：${bridgeScript}` })
      return
    }
    const child = spawn(pythonExe(), [bridgeScript], {
      cwd: repoRoot,
      // 显式告诉桥去读用户真实在用的数据目录（与经典版同一份档案）
      env: { ...process.env, PYTHONIOENCODING: 'utf-8',
             TB_DATA_DIR: process.env.TTB_DATA_DIR || 'D:\\Tools\\Terminal-GUI-Toolbox\\data',
             // 独立端口：经典版内嵌 API 固定 41483，两者同端口会互相顶掉，
             // 前端连到经典版旧 API 就表现为「新版数据/改动全不生效」。
             TTB_BRIDGE_PORT: '41484' },
      stdio: ['ignore', 'pipe', 'pipe']
    })
    bridge = child
    let buf = ''
    let settled = false
    const finish = (v: BridgeInfo) => {
      if (settled) return
      settled = true
      done(v)
    }
    child.stdout?.on('data', (chunk: Buffer) => {
      buf += chunk.toString('utf-8')
      const i = buf.indexOf('\n')
      if (i < 0) return
      try {
        const obj = JSON.parse(buf.slice(0, i).trim()) as BridgeInfo
        if (obj.ok) done(obj)
        else finish(obj)
      } catch {
        finish({ ok: false, port: 0, token: '', error: '桥的启动输出不是 JSON' })
      }
    })
    child.stderr?.on('data', (chunk: Buffer) => {
      // 令牌绝不写日志；stderr 只留最后 500 字节给排障
      const text = chunk.toString('utf-8').slice(-500)
      console.error('[bridge]', text.replace(/ttb_[A-Za-z0-9_-]+/g, '<token>'))
    })
    child.on('exit', (code) => {
      if (!settled) finish({ ok: false, port: 0, token: '', error: `桥提前退出 rc=${code}` })
    })
    setTimeout(() => finish({ ok: false, port: 0, token: '', error: '桥启动超时（20s）' }), 20000)
  })
}

function stopBridge(): void {
  if (bridge && !bridge.killed) {
    bridge.kill()
    bridge = null
  }
}

async function createWindow(): Promise<void> {
  const win = new BrowserWindow({
    width: 1360, height: 860, minWidth: 960, minHeight: 620,
    title: 'Terminal GUI Toolbox',
    icon: appIcon,
    backgroundColor: '#F5F9FF',
    webPreferences: {
      preload: join(here, '..', 'preload', 'index.js'),
      contextIsolation: true, nodeIntegration: false, sandbox: false
    }
  })
  const boot = await startBridge()
  info = boot
  // 标记当前界面为 Electron，**保留上次页**：无论从哪端切来都要停在同一页。
  // 以前只有 prev.ui==='classic' 才留 page，从经典版切 Electron 时 page 被清空。
  const prev = readUiState()
  writeUiState('electron', prev.page || '')
  win.loadFile(join(here, '..', 'renderer', 'index.html'))
  mainWin = win
  win.on('closed', () => { if (mainWin === win) mainWin = null })
  if (process.env.TTB_DEV === '1') win.webContents.openDevTools()
  createTray()
}

/** 经典版托盘（ui/tray.py）：常驻图标 + 右键菜单 + 双击显示主窗口。 */
function createTray(): void {
  if (tray || !appIcon) return
  try {
    tray = new Tray(appIcon)
    tray.setToolTip('Terminal GUI Toolbox')
    tray.setContextMenu(buildTrayMenu())
    tray.on('double-click', showMainWindow)
    tray.on('click', showMainWindow)
  } catch (e) { console.error('托盘启动失败', e); tray = null }
}
function showMainWindow(): void {
  if (!mainWin || mainWin.isDestroyed()) { createWindow().catch(() => {}); return }
  mainWin.show(); mainWin.focus()
}
function buildTrayMenu(): Menu {
  return Menu.buildFromTemplate([
    { label: '显示主窗口', click: showMainWindow },
    { type: 'separator' },
    { label: `状态：${trayConnState}`, enabled: false },
    { type: 'separator' },
    { label: '隐藏到托盘', click: () => mainWin?.hide() },
    { label: '退出', click: () => { app.exit(0) } }
  ])
}

ipcMain.handle('ttb:config', () => info)
// 渲染进程连接状态变化时更新托盘菜单里的状态行
ipcMain.handle('ttb:tray-state', (_e, state: string) => {
  trayConnState = String(state || '未连接').slice(0, 40)
  tray?.setContextMenu(buildTrayMenu())
})

// 与经典版共用的窗口状态：切换时只保留一个窗口，但把「当前页 / 当前界面」落盘，
// 另一边启动后据此恢复。数据目录与桥一致：D:\Tools\Terminal-GUI-Toolbox\data。
const DATA_DIR = process.env.TTB_DATA_DIR || 'D:\\Tools\\Terminal-GUI-Toolbox\\data'
const UI_STATE = join(DATA_DIR, 'ui_state.json')

function writeUiState(ui: 'electron' | 'classic', page?: string): void {
  try {
    nodeFs.mkdirSync(DATA_DIR, { recursive: true })
    nodeFs.writeFileSync(UI_STATE, JSON.stringify({ ui, page: page || '', ts: Date.now() }))
  } catch (e) { console.error('写 ui_state 失败', e) }
}

function readUiState(): { ui?: string; page?: string } {
  try { return JSON.parse(nodeFs.readFileSync(UI_STATE, 'utf-8')) }
  catch { return {} }
}

// 中文页名 → 经典版 key（ui_state.page 统一存经典 key，两边才能互认）
const PAGE_TO_CLASSIC: Record<string, string> = {
  '连接': 'conn', '终端': 'term', '主机管理': 'hosts', '代理池': 'proxy',
  '凭证管理': 'cred', '脚本库': 'script', '网络工具': 'tools',
  '远程管理': 'rmt', '系统信息': 'sys', '文件管理': 'files',
  '路由表': 'routes', '安全中心': 'sec', 'Docker': 'docker',
  'Web 服务': 'web', '数据库': 'db', '计划任务': 'cron',
  '隧道服务': 'vpn', '智能体接入': 'api'
}
const toClassicPage = (p: string) => PAGE_TO_CLASSIC[p] || p

ipcMain.handle('ttb:ui-state', () => readUiState())
ipcMain.handle('ttb:save-page', (_e, page: string) => {
  const prev = readUiState()
  nodeFs.mkdirSync(DATA_DIR, { recursive: true })
  try {
    nodeFs.writeFileSync(UI_STATE, JSON.stringify({
      ...prev, ui: 'electron', page: toClassicPage(page), ts: Date.now()
    }))
  } catch (e) { console.error('写 ui_state 失败', e) }
})
const HIDDEN_FLAG = join(DATA_DIR, 'electron_hidden.json')
const SHOW_FLAG = join(DATA_DIR, 'show_electron.json')

ipcMain.handle('ttb:open-classic', (_e, page?: string) => {
  const candidates = [
    join(repoRoot, 'TerminalToolbox.exe'),
    'D:\\Tools\\Terminal-GUI-Toolbox\\TerminalToolbox.exe'
  ]
  const exe = candidates.find((p) => existsSync(p))
  if (!exe) return { ok: false, error: '找不到经典版 TerminalToolbox.exe' }
  writeUiState('classic', page)
  try {
    nodeFs.mkdirSync(DATA_DIR, { recursive: true })
    nodeFs.writeFileSync(join(DATA_DIR, 'switch_to_classic.json'),
      JSON.stringify({ ts: Date.now() }), 'utf-8')
    // 隐藏宿主标记：经典版再切回来时只唤醒本进程，避免第二个 Electron 抢桥端口。
    nodeFs.writeFileSync(HIDDEN_FLAG, JSON.stringify({ pid: process.pid }), 'utf-8')
  } catch (e) { console.error('写切换标记失败', e) }
  // 不加 windowsHide：PyInstaller onefile 在 Electron 的 CREATE_NO_WINDOW 下会 exit 5。
  // Electron 保持存活（无窗口宿主），子进程就不会被作业对象连带终止。
  const child = spawn(exe, [], { cwd: dirname(exe), stdio: 'ignore' })
  const classicAlive = () => new Promise<boolean>((resolve) => {
    execFile('tasklist.exe', ['/FI', 'IMAGENAME eq TerminalToolbox.exe', '/FO', 'CSV', '/NH'],
      (err, out) => resolve(!err && String(out).includes('TerminalToolbox.exe')))
  })
  const cleanup = () => {
    for (const f of [HIDDEN_FLAG, join(DATA_DIR, 'switch_to_classic.json')]) {
      try { if (existsSync(f)) nodeFs.unlinkSync(f) } catch { /* ignore */ }
    }
  }
  // PyInstaller onefile 的父进程可能先退出（真正窗口还在子进程里）。
  // 不能一收到 exit 就退：等 2.5 秒确认经典版进程是否还在，再接一个轮询。
  let watching = false
  const watchClassic = () => {
    if (watching) return
    watching = true
    const timer = setInterval(async () => {
      if (await classicAlive()) return
      clearInterval(timer); cleanup(); app.exit(0)
    }, 3000)
  }
  child.on('exit', () => {
    setTimeout(async () => {
      if (await classicAlive()) { watchClassic(); return }
      cleanup(); createTray(); showMainWindow()
    }, 2500)
  })
  mainWin?.hide()
  tray?.destroy(); tray = null
  return { ok: true }
})

// 经典版点「新版界面」时只写这个标记；隐藏的 Electron 轮询到就复活窗口。
setInterval(() => {
  if (!existsSync(SHOW_FLAG)) return
  try { nodeFs.unlinkSync(SHOW_FLAG) } catch { /* ignore */ }
  try { if (existsSync(HIDDEN_FLAG)) nodeFs.unlinkSync(HIDDEN_FLAG) } catch { /* ignore */ }
  createTray()
  showMainWindow()
}, 1000).unref()

app.on('before-quit', () => {
  for (const f of [HIDDEN_FLAG, SHOW_FLAG, join(DATA_DIR, 'switch_to_classic.json')]) {
    try { if (existsSync(f)) nodeFs.unlinkSync(f) } catch { /* ignore */ }
  }
})

const SETTINGS_FILE = join(DATA_DIR, 'settings.json')
ipcMain.handle('ttb:settings-get', () => {
  try {
    const obj = JSON.parse(nodeFs.readFileSync(SETTINGS_FILE, 'utf-8'))
    return { startup_ui: obj?.startup_ui === 'electron' ? 'electron' : 'classic' }
  } catch { return { startup_ui: 'classic' } }
})
ipcMain.handle('ttb:settings-set', (_e, patch: { startup_ui?: string }) => {
  try {
    nodeFs.mkdirSync(DATA_DIR, { recursive: true })
    let obj: Record<string, unknown> = {}
    try { obj = JSON.parse(nodeFs.readFileSync(SETTINGS_FILE, 'utf-8')) } catch { obj = {} }
    const v = patch?.startup_ui === 'electron' ? 'electron' : 'classic'
    obj.startup_ui = v
    nodeFs.writeFileSync(SETTINGS_FILE, JSON.stringify(obj, null, 2), 'utf-8')
    return { ok: true, startup_ui: v }
  } catch (e) { return { ok: false, error: String(e) } }
})

/** 中文菜单：替换 Electron 默认的 File/Edit/View/Window/Help 英文菜单栏。 */
app.whenReady().then(() => {
  // 任务栏归到独立应用组（与经典版 set_app_id 同款），别和别的 Electron 混在一起
  app.setAppUserModelId('TerminalToolbox.App.1')
  // 经典版没有菜单栏，强对齐时也去掉 Electron 的 File/Edit/View 菜单。
  Menu.setApplicationMenu(null)
  createWindow().catch((e) => console.error('启动失败', e))
  app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0) createWindow().catch(() => {})
  })
})

app.on('window-all-closed', () => {
  stopBridge()
  if (process.platform !== 'darwin') app.quit()
})
app.on('before-quit', () => {
  stopBridge()
  tray?.destroy(); tray = null
})
