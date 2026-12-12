# -*- coding: utf-8 -*-
"""Terminal GUI Toolbox —— 主程序。

多协议终端工具箱：SSH / Telnet / 本机，连接后自动探测操作系统，
底部状态栏实时显示 CPU / 内存 / 网络 / 运行时长，命令日志是可分离的侧边栏。

模块：
  · 连接与设备    —— 会话、探测、系统概览
  · 网络工具      —— ping / 路由追踪 / 端口 / 接口 / 路由表（表格化）
  · 系统信息      —— 版本、负载、磁盘、进程（表格化）
  · 路由表        —— 读 + 增删
  · 防火墙        —— nftables / iptables / netsh / pf / ipfw 读 + 增删
  · Docker        —— 容器 / 镜像 / 资源占用，未安装时明确提示
  · 隧道服务管理 —— 探测设备上装了什么隧道服务 / 启停 / 在线连接 / OpenVPN 客户端证书（内嵌页）
  · 智能体接入    —— 本地 HTTP API，给 AI 智能体保持 SSH 连接
"""
from __future__ import annotations

import json
import os
import queue
import re
import shlex
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

import tkinter as tk
from tkinter import messagebox, ttk

import crypto_store
import lockmgr
import wbtui as U
from api.pool import API_CMD_TAG
from api.server import make_default as make_api
from core import ai_skills, aitrace
from core import aiops, parsers, routes
from core import audit as audit_core
from core import creds as creds_core
from core import devtools
from core import elev
from core import hosts as hosts_core
from core import modelsync
from core import proxies as proxies_core
from core import serialport as serial_core
from core import scripts as scripts_core
from core import redact
from core import singleinstance
from core import uiswitch
from core import winstate
from core.detect import DeviceInfo, capabilities, detect, dialect_for
from core.metrics import (Sampler, human_bytes, human_gb, human_rate,
                          human_uptime)
from core.sessionmgr import SessionManager
from core.session import (ConnSpec, LocalSession, NeedElevation, SSHSession,
                          SessionError, open_session, term_exec)
from pages.ai_dock import AiDockPage
from pages.log_dock import LogDock
from pages.cred_page import CredPage
from pages.hosts_page import HostsPage
from pages.log_page import LogPage
from pages.proxy_page import ProxyPage
from pages.script_page import ScriptPage
from pages.settings_center import SettingsCenter
from core import agent as agent_core
from core import mcp as mcp_mod
from pages.api_page import ApiPage
from pages.cron_page import CronPage
from pages.db_page import DbPage
from pages.docker_page import DockerPage
from pages.files_page import FilesPage
from pages.remote_page import RemotePage
from pages.routes_page import RoutesPage
from pages.security_page import SecurityPage
from pages.web_page import WebPage
from profiles import ProfileStore, discover_keys, inspect_key, norm_path, passphrase_owner
from ui import forms
from ui.icon import apply_icon, set_app_id, set_window_icon_photo
from ui.logpanel import LogModel
from ui.statusbar import StatusBar
from ui.table import KVGrid, Column, DataTable, Segmented
from ui.tabs import TabBar
from ui.terminal import TerminalPane, TerminalWindow
from ui.tray import Tray

if getattr(sys, "frozen", False):
    APP_DIR = Path(sys.executable).resolve().parent
else:
    APP_DIR = Path(__file__).resolve().parent
DATA_DIR = APP_DIR / "data"
# 自测 / 截图时的数据目录重定向：`TB_DATA_DIR=<临时目录>` 一行就能把档案、
# 设置、窗口状态、审计日志全挪走，真实 data 一个字节都不动。
# 为什么放在模块级：这些存储都是 import 时按 DATA_DIR 定位的，事后改
# `appmod.DATA_DIR` 只对「还没建的对象」有效，容易漏 —— 从源头算更保险。
_env_data = os.environ.get("TB_DATA_DIR", "").strip()
if _env_data:
    DATA_DIR = Path(_env_data).expanduser().resolve()
SAMPLE_MS = 3000


def _asset(name: str) -> Path:
    """找资源文件：优先 exe 同级的 assets\\，其次一行打包时解压出来的临时目录。

    onefile 模式下 datas 会解到 sys._MEIPASS，如果用户只拷了 exe 却没带
    assets\\ 目录，图标不该跟着消失 —— 所以这里做两级兜底。
    """
    local = APP_DIR / "assets" / name
    if local.is_file():
        return local
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        bundled = Path(meipass) / "assets" / name
        if bundled.is_file():
            return bundled
    return local


ICON_ICO = _asset("app.ico")
ICON_PNG = _asset("app.png")

# 「提权失败」要不要再问一遍密码，靠这句话判断。只有密码这一类才有救：
# sudo 没装、用户不在 sudoers、通道都建不起来 —— 输多少遍都一样，问第二遍只会招烦，
# 还会在 passwd_tries / faillock 上累计次数。
_SUDO_NO_PW_HELP = ("not found", "找不到", "command not found", "没有可用的 sudo 密码",
                    "不在 sudoers", "not in the sudoers", "no sudo",
                    "开不了交互式 shell", "连接已断开")
_SUDO_PW_HINTS = ("密码", "password", "sorry", "incorrect", "try again", "denied")


def _sudo_pw_maybe_wrong(msg: str) -> bool:
    """这句失败原因换个密码还有救吗？"""
    t = (msg or "").lower()
    if not t:
        return False
    if any(k in t for k in _SUDO_NO_PW_HELP):
        return False
    return any(k in t for k in _SUDO_PW_HINTS)

APP_NAME = "Terminal GUI Toolbox"
APP_VER = "1.0.42"
APP_SUB = ("多协议终端工具箱 · SSH / Telnet / 本机 · 设备探测 · 安全中心 / 数据库 / "
           "计划任务 / Web 服务 · AI 运维")

# 旧导航键 → 新导航键。防火墙并进安全中心之后，"fw" 仍然能用（--page fw、
# 以前的脚本、截图脚本都指着它），只是指到同一页。
# 已合并/改名的页面：旧键继续可用，--page 与旧脚本不会突然断掉。
NAV_ALIAS = {"fw": "sec", "conn": "hosts"}
# 主体是「一个大表格 + 工具栏」的页面。这些页压缩而不是加外层滚动条 ——
# 表格自己有内滚动，再套一层就成了双重滚动（滚轮不知道在滚哪一层）。
_TABLE_PAGES = {"hosts", "tools", "sys", "files", "routes", "sec"}

# 页面内容的「不许再压」下限（逻辑像素）。0/缺省 = 不设。
# 文件管理：双栏时每栏要有卡片头（~34）+ 路径条（~36）+ 列表头（~28）+ 几行，
# 400 能露 4 行左右；压到 400 以下就不如让整页滚。
# 表格页也有个下限：一张表 = 工具条 + 搜索框 + 表头 + 至少两行 + 底栏，
# 压到 240 逻辑像素以下就连工具条都被裁（实测 1200x760 窗口里 tools/sys/routes
# 各有 4~16 个控件落在视口外，滚也滚不到）。到那个份上不如让整页滚。
_MIN_PAGE_H = {"files": 400, "hosts": 260, "tools": 260, "sys": 260,
               "routes": 260, "web": 1000}

# 需要页面级横向滚动条的页：内容本身有不可压缩的宽度，视口一窄右边就被切。
# 目前只有隧道页那种「一行排好几个输入框」的表单（实测 Entry + Combobox
# 超出视口 127 像素，怎么调列宽都压不下来）。表格页不要开 ——
# DataTable 自己有横滚，页面级再来一条就是两条横滚抢同一件事。
_HSCROLL_PAGES = {"vpn"}


# 运维工具那一组：这些页打的命令都落在「当前活动设备」上，所以顶部要显示
# 并允许切换「操作目标」。上面那组（主机管理 / 代理池 / 凭证 / 脚本）管的是
# 资产本身，跟连没连设备无关，不显示设备条。
TOOL_PAGES = frozenset({
    "tools", "rmt", "sys", "files", "routes", "sec", "docker",
    "web", "db", "cron", "vpn", "api",
})


SYS_COLS = {
    "disk": [Column("fs", "文件系统 / 卷", 200, mono=True, stretch=True),
             Column("total", "总容量", 100, anchor="e",
                    format=lambda v, r: human_bytes(v or 0)),
             Column("used", "已用", 100, anchor="e",
                    format=lambda v, r: human_bytes(v or 0)),
             Column("free", "可用", 100, anchor="e",
                    format=lambda v, r: human_bytes(v or 0)),
             Column("use_pct", "使用率", 90, anchor="e",
                    format=lambda v, r: f"{v}%"),
             Column("mount", "挂载点", 180, stretch=True)],
    "proc": [Column("pid", "PID", 80, anchor="e"),
             Column("comm", "进程", 220, stretch=True),
             Column("cpu", "CPU %", 80, anchor="e",
                    format=lambda v, r: f"{float(v or 0):.1f}"),
             Column("mem", "内存 %", 80, anchor="e",
                    format=lambda v, r: f"{float(v or 0):.1f}"),
             Column("ppid", "父 PID", 80, anchor="e")],
    # Windows 的 Get-Process 给的是「累计 CPU 秒」和「工作集字节」，不是百分比，
    # 列名必须跟着改，否则会让人以为某个进程占了 3000% CPU。
    "proc_win": [Column("pid", "PID", 80, anchor="e"),
                 Column("comm", "进程", 220, stretch=True),
                 Column("cpu_sec", "CPU 时间 (秒)", 120, anchor="e",
                        format=lambda v, r: f"{float(v or 0):.1f}"),
                 Column("mem_mb", "内存 (MB)", 120, anchor="e",
                        format=lambda v, r: f"{float(v or 0):.1f}")],
}

TOOL_COLS = {
    "ip": [Column("iface", "接口", 130), Column("cidr", "地址 / 掩码", 190, mono=True),
           Column("scope", "作用域", 96), Column("mac", "MAC", 150, mono=True),
           Column("state", "状态", 78)],
    "route": [Column("dst", "目标网段", 170, mono=True, stretch=True),
              Column("gateway", "网关", 140, mono=True),
              Column("dev", "接口", 120),
              Column("metric", "跃点", 64, anchor="center"),
              Column("kind", "类型", 70)],
    "ports": [Column("proto", "协议", 70, mono=True),
              Column("addr", "监听地址", 130, mono=True),
              Column("port", "端口", 80, mono=True, anchor="e"),
              Column("proc", "进程 / PID", 150),
              Column("state", "状态", 80)],
    "dns": [Column("kind", "类型", 130), Column("value", "值", 320, mono=True,
                                                 stretch=True)],
    "ping": [Column("seq", "序号", 70, anchor="center"),
             Column("rtt", "往返 (ms)", 110, anchor="e"),
             Column("note", "结果", 200)],
    "trace": [Column("hop", "跳", 60, anchor="center"),
              Column("host", "节点", 190, mono=True),
              Column("rtt", "RTT (ms)", 200, mono=True),
              Column("raw", "原始", 240, stretch=True)],
}


class _TermCtl:
    """把一个终端视图钉在某一台设备上（`sid` 为空表示「跟着当前这台」）。

    为什么需要这一层：终端面板（`ui/terminal.py`）只认 `ctrl.term_*` 这几个
    方法，它不知道「多设备」这件事。以前主程序把自己（`self`）当 ctrl 传进去，
    于是面板读的永远是「当前活动的那台」—— 切设备之后同一个面板换了目标，
    想同时开两台设备的终端根本做不到（v1.0.30 用户报的「点不开第二个终端」）。

    现在每个面板拿一个 `_TermCtl(app, sid)`：面板问哪个方法，就用哪台设备的
    会话去答。会话被关掉时返回「未连接」，而不是偷偷换成别的那台。
    """

    def __init__(self, app, sid: str = ""):
        self.app = app
        self.sid = str(sid or "")

    # 面板要的四个（+两个生命周期）
    def term_ready(self) -> bool:
        return self.app.term_ready(self.sid)

    def term_prompt(self) -> str:
        return self.app.term_prompt(self.sid)

    def term_describe(self) -> str:
        return self.app.term_describe(self.sid)

    def term_cwd(self) -> str:
        return self.app.term_cwd(self.sid)

    def term_chdir(self, path: str):
        return self.app.term_chdir(path, self.sid)

    def term_run(self, cmd: str, done) -> None:
        self.app.term_run(cmd, done, self.sid)

    def term_capture(self, cmd: str, timeout: int = 8) -> tuple[int, str, str]:
        """同步跑一条命令（Tab 补全问目录用）。"""
        return self.app.term_capture(cmd, self.sid, timeout)

    def term_host_kind(self) -> str:
        """`network` / `unix` / `windows`……补全要靠它决定能不能发 `ls`。"""
        return self.app.term_host_kind(self.sid)

    def term_embed(self, w=None) -> None:
        self.app.term_embed(w)

    def term_closed(self, w) -> None:
        self.app.term_closed(w)


class ToolboxApp(RoutesPage, RemotePage, SecurityPage, DbPage, CronPage,
                 DockerPage, FilesPage, AiDockPage, ApiPage, WebPage,
                 SettingsCenter, HostsPage, ProxyPage, CredPage, ScriptPage,
                 LogPage, LogDock, tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(APP_NAME)
        self.configure(bg=U.T.page)
        # ---- 窗口几何：先按屏幕工作区把默认尺寸压进去，再套上次退出时的样子
        self._win_state = winstate.WinState(DATA_DIR / "window.json")
        self._win_pref = dict(self._win_state.data)
        self._win_normal: tuple[int, int, int, int] | None = None
        self._apply_win_geometry()
        # RDP 改分辨率后不会发 <Configure>：记一份屏幕/工作区快照，由定时器比对。
        self._display_seen = self._display_snapshot()
        self.bind("<Configure>", self._on_win_configure)

        # ---- 状态
        # 多设备：一次能连好几台，session / device / dialect / sampler
        # 都是「当前那台」的视图（见类里的四个 property）。
        self.sessions = SessionManager()
        self._local_device = DeviceInfo()
        self.log_model = LogModel()
        self.q: queue.Queue = queue.Queue()
        self._pages: dict[str, tk.Frame] = {}
        # 每个页面的外层滚动宿主（Canvas + 按需滚动条）。_pages 里存的是内胆，
        # 页面的 builder 往内胆里摆控件；切换页面时 grid 的是宿主。
        self._page_host: dict[str, tk.Frame] = {}
        self._keypw_job = None
        self._lock_overlay = None
        self._last_active = time.time()
        self._lock_after = None
        self._sample_after = None
        self._drain_after = None
        # 定时器是否还有必要续期。Tk 的 after 挂在解释器上而不是控件上，
        # 窗口销毁后再排一次不会当场报错，等它真触发时命令已经被删，
        # 才会冒出 invalid command name ..._drain。
        self._alive = True
        self._sampling = False
        self._local_dev: DeviceInfo | None = None
        self._toast_job = None
        self._tray: Tray | None = None
        self._tray_hint_win: tk.Toplevel | None = None
        self._tray_retry_at = 0.0
        self._tray_retry_n = 0
        self._close_to_tray = False
        self._dk_probed = False
        self._web_probed = False
        self._routes_loaded = False
        self._sec_done = False
        self._db_probed = False
        self._cron_loaded = False
        self._hosts_ready = False
        self._proxy_ready = False
        self._cred_ready = False
        self._script_ready = False
        self._audit_ready = False
        self._host_rows_all: list = []
        self._proxy_rows_all: list = []
        self._cred_rows_all: list = []
        self._script_rows_all: list = []
        self.ai_dock = None
        self._ai_dock_on = False
        self._ai_pending = None
        self._api_inited = False
        self._vpn_booted = False
        self._term: tk.Toplevel | None = None
        # 每台设备各自的当前目录。以前只有一个全局值 —— 在两台设备之间切换时
        # 会把 A 的目录带到 B 上（`cd` 明明没敲，提示符却变了）。
        self._term_cwds: dict[str, str] = {}
        # --no-probe：只把界面画出来，不主动跑任何探测。
        # 探测会去调系统命令（Windows 上是 reg.exe / schtasks.exe / netstat），
        # 在受限环境或自动化脚本里容易卡住、弹 UAC 或者干脆被拦掉；
        # 截图与打包验收只需要界面骨架，不需要真数据。
        # 它只压掉「打开页面时自动跑一次」，用户主动点按钮时仍然照跑。
        self._no_probe = "--no-probe" in sys.argv

        # ---- 机密与档案
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        # 页面（尤其是防火墙/路由备份）要往 data 下写东西，统一从这里取，
        # 免得各页自己拼 APP_DIR 拼错。
        self.data_dir = DATA_DIR
        crypto_store.set_key_dir(DATA_DIR)
        # 模型能力的用户覆盖表（vision/audio）：允许用户给自己网关里的模型名补一条，
        # 不用等我们更新预设表。文件不存在就是没有覆盖，不报错。
        modelsync.set_caps_file(DATA_DIR / "model_caps.json")
        self.settings = lockmgr.Settings(DATA_DIR / "settings.json")
        self.lock = lockmgr.LockManager(self.settings)
        self.profiles = ProfileStore(DATA_DIR / "profiles.dat")
        # 主机资源四件套：凭证 / 代理 / 脚本各自一个库，脚本是明文
        self.creds = creds_core.CredStore(DATA_DIR / "creds.dat")
        self.proxies = proxies_core.ProxyStore(DATA_DIR / "proxies.dat")
        self.scripts = scripts_core.ScriptStore(DATA_DIR / "scripts.json")
        # 操作审计：一天一个 jsonl，追加写
        self.audit = audit_core.AuditStore(DATA_DIR / "logs")

        # ---- 外观：先按上次保存的主题与配色定下调色板，再建控件。
        # 反过来做的话，第一帧会闪一下默认配色。
        self.app_ver = APP_VER
        self.app_name = APP_NAME
        # 默认 False：点 × 就是退出。以前默认 True，结果图标被 Win11 收进
        # 右下角「︿」溢出区，用户看到的是「窗口没了、进程还在」，只能去
        # 任务管理器强杀 —— 用户 2026-10-23 明确说这是 bug。想驻留托盘的人
        # 自己去设置里打开。
        self._close_to_tray = bool(self.settings.data.get("close_to_tray", False))
        self._apply_theme_pref()

        # ---- 本地 API（智能体接入）
        self.api_cfg, self.api_pool, self.api_server = make_api(
            DATA_DIR, on_log=self._api_event, on_cmd=self._trace_cmd)

        # ---- 自己的 AI（AI 运维页）：与「给别的智能体用的 API」是两件事
        self.ai_cfg = aiops.AIConfig(DATA_DIR / "ai.json")
        self.ai_assistant = aiops.Assistant(self.ai_cfg)
        self.ai_skill_store = ai_skills.make_store(DATA_DIR)
        # 智能体的「人设」与「模型」分开存：换模型不动人设，改人设不碰凭据
        self.agent_cfg = agent_core.AgentConfig(DATA_DIR / "agent.json")
        self.agent = agent_core.Agent(self.agent_cfg, self.ai_cfg)
        # MCP 库：清单 + 会话池。进程起在**本机**，被管设备上不落任何东西。
        # 懒启动 —— 没人用 MCP 的时候一个进程都不会起。
        self.mcp_store = mcp_mod.MCPStore(DATA_DIR / "mcp.json")
        self.mcp_pool = mcp_mod.MCPPool(self.mcp_store)
        self.ai_busy = False
        self._ai_stop = threading.Event()
        # 助手自己发出去的远端命令：终端别再喂一遍（见 _term_feed）
        self._ai_live_cmds: dict[str, float] = {}
        # 模型这一层的输入输出要能在终端里看见 —— 钩子挂在引擎上，
        # 因为只有引擎手里有请求全文与响应全文
        aiops.set_trace(self._ai_api_trace)

        # ---- 图标 / 任务栏身份
        set_app_id("TerminalToolbox.App.1")
        apply_icon(self, ICON_ICO)
        # 某些 DPI / 远程会话下 iconbitmap 会被 Windows 忽略，任务栏退回 Tk 羽毛；
        # ui/icon.py 里的 PNG 兜底必须真的调用，否则那段代码等于没写。
        set_window_icon_photo(self, ICON_PNG)

        U.configure_ttk(self)
        self._header()
        self._devtabs()
        self._body()
        self._statusbar()
        self._drain_after = self.after(80, self._drain)
        self._load_last_profile()
        self._watch_activity()
        self._start_sampler()
        self._init_tray()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        if self.agent_cfg.data.get("dock_open"):
            self.after(260, self.ai_dock_open)
        # 上次退出时日志面板是开着的，就还开着（高度也在 window.json 里）
        if getattr(self, "_log_want_open", False):
            self.after(500, self.log_dock_open)
        self._maybe_lock_on_start()
        self.after(600, self._boot_api)
        # 单实例：第二个进程双击时会把我们叫醒（见 core/singleinstance.py）。
        # 轮询而不是等 Win32 消息 —— Tk 不暴露窗口过程，收不到自定义消息。
        self.after(700, self._wake_poll)
        # 远程桌面改分辨率也不会通知 Tk：每秒比对一次屏幕/工作区（见 _watch_display）。
        self.after(1000, self._watch_display)

    # ============================================================ 骨架
    def _header(self):
        bar = U.wframe(self, "page")
        bar.pack(fill="x", padx=U.px(18), pady=(U.px(14), U.px(8)))
        self.header_bar = bar

        left = U.wframe(bar, "page")
        left.pack(side="left")
        U.wlabel(left, APP_NAME, "page", U.FONT_H).pack(anchor="w")
        U.wlabel(left, APP_SUB, "pagedim", U.FONT_S).pack(anchor="w", pady=(2, 0))

        right = U.wframe(bar, "page")
        right.pack(side="right")
        # 最右是「设置」：外观、终端、AI、安全（含应用锁）、备份、关于都收在里面。
        # 单独的主题切换和锁按钮都撤了 —— 三个按钮抢同一个位置，不如一个入口。
        self.btn_settings = U.RoundButton(right, "设置", self.open_settings,
                                          variant="ghost", font=U.FONT_S,
                                          height=28, padx=12)
        self.btn_settings.pack(side="right", padx=(U.px(8), 0))
        # 与 Electron 侧「经典版」对称：切到新版界面（互斥单窗口，状态共用）
        self.btn_electron = U.RoundButton(right, "新版界面", self.open_electron,
                                          variant="ghost", font=U.FONT_S,
                                          height=28, padx=12)
        self.btn_electron.pack(side="right", padx=(U.px(8), 0))
        # 紧挨「终端」右边：助手是常驻的，不该占一个选项卡
        self.btn_ai_dock = U.RoundButton(right, "智能运维助手", self.ai_dock_toggle,
                                         variant="primary", font=U.FONT_S,
                                         height=28, padx=12)
        self.btn_ai_dock.pack(side="right", padx=(U.px(8), 0))
        self.btn_term = U.RoundButton(right, "终端", self.open_terminal,
                                      variant="secondary", font=U.FONT_S,
                                      height=28, padx=12)
        self.btn_term.pack(side="right", padx=(U.px(8), 0))
        self.pill_dev = U.Pill(right, "未连接", "mute")
        self.pill_dev.pack(side="right", padx=U.px(5))
        self.pill_proto = U.Pill(right, "—", "mute")
        self.pill_proto.pack(side="right", padx=U.px(5))

    # ============================================================ 多设备标签
    def _devtabs(self):
        """顶部设备标签：本机 + 每个已连接设备，点一下切到那台。

        页面本身不知道有多台设备 —— 它们读的永远是「当前活动的那台」，
        切换的实质是改 sessions.active_id 再把当前页按新设备重取一遍。
        """
        self.host_tabs = U.wframe(self, "page")
        self._tabs_shown = False
        self._rebuild_devtabs()

    def _rebuild_devtabs(self):
        bar = getattr(self, "host_tabs", None)
        if bar is None:
            return
        for w in bar.winfo_children():
            try:
                w.destroy()
            except tk.TclError:
                pass
        active = self.sessions.active_id
        U.wlabel(bar, "设备", "pagedim", U.FONT_XS).pack(
            side="left", padx=(0, U.px(6)))
        U.RoundButton(bar, "本机", lambda: self._switch_device(""),
                      variant=("ghost" if active else "primary"),
                      font=U.FONT_S, height=26, padx=12).pack(side="left")
        for slot in self.sessions:
            box = U.wframe(bar, "page")
            box.pack(side="left", padx=(U.px(6), 0))
            tail = "" if slot.alive() else " · 离线"
            U.RoundButton(box, f"{slot.label}{tail}",
                          lambda sid=slot.sid: self._switch_device(sid),
                          variant=("primary" if slot.sid == active else "secondary"),
                          font=U.FONT_S, height=26, padx=12).pack(side="left")
            U.RoundButton(box, "×",
                          lambda sid=slot.sid: self._close_device(sid),
                          variant="ghost", font=U.FONT_S, height=26,
                          padx=8).pack(side="left")
        n = len(self.sessions)
        if n:
            U.wlabel(bar, f"{n} 台已连接", "pagedim", U.FONT_XS).pack(side="right")
        # 一台都没连的时候把整行收起来 —— 不能让切换器白占一行高度，
        # 小屏（任务栏还挡掉一截）连接页会被挤到看不全。
        if n and not self._tabs_shown:
            bar.pack(fill="x", padx=U.px(18), pady=(0, U.px(2)),
                     after=getattr(self, "header_bar", None))
            self._tabs_shown = True
        elif not n and self._tabs_shown:
            bar.pack_forget()
            self._tabs_shown = False

    def _switch_device(self, sid: str, open_term: bool = True):
        """切到某台设备。

        `open_term` —— 点顶部会话标签时是 True（用户要的是「看那台的终端」）；
        在运维工具页用「操作目标」下拉切换时是 False（人还在当前页，别被拽走）。
        """
        if sid and self.sessions.set_active(sid) is None:
            return
        if not sid:
            self.sessions.active_id = ""
        self._after_switch()
        if not open_term:
            return
        # 点会话标签的直觉就是「看那台设备的终端」——以前切完只是把上下文换掉，
        # 画面还停在原页面，用户点了半天以为没反应（截图反馈就是这个）。
        # 切完顺手打开**这台设备自己的**终端页签；已经开着就只是切过去。
        try:
            self.open_terminal()
        except (AttributeError, tk.TclError):
            pass

    def _close_device(self, sid: str):
        slot = self.sessions.get(sid)
        if slot is None:
            return
        if slot.alive():
            ok = messagebox.askokcancel(
                "断开这台设备",
                f"断开「{slot.label}」？\n该设备上正在跑的命令会中断，"
                f"其它设备不受影响。", parent=self)
            if not ok:
                return
        self.sessions.close(sid)
        self._term_forget(sid)      # 它的终端页签跟着走，别留一个点不开的壳
        self._after_switch()

    # ------------------------------------------- 运维工具顶部的「操作目标」条
    def _build_devstrip(self) -> None:
        strip = self.dev_strip
        U.wlabel(strip, "操作目标", "pagedim", U.FONT_XS).pack(
            side="left", padx=(0, U.px(6)))
        self.cb_target = ttk.Combobox(strip, state="readonly", width=22,
                                      font=U.FONT_S)
        self.cb_target.pack(side="left")
        self.cb_target.bind("<<ComboboxSelected>>", self._target_pick)
        self.pill_target = U.Pill(strip, "未连接", "mute", font=U.FONT_XS)
        self.pill_target.pack(side="left", padx=(U.px(8), 0))
        # 「去连接…」只是跳到主机管理页，既不建立会话也不改变操作目标，
        # 用户实测点了没用；需要连设备直接用顶栏标签或主机管理页。
        self._target_map: dict[str, str] = {}
        self._rebuild_devstrip()

    def _rebuild_devstrip(self) -> None:
        """按当前会话重填下拉：只列真正已连接的设备。

        「本机 · Windows」那条 sid="" 的伪目标已删除：它不会把本机会话
        接上，只会显示「未连接」，用户实测点了没用。
        """
        cb = getattr(self, "cb_target", None)
        if cb is None:
            return
        active = str(self.sessions.active_id or "")
        self._target_map = {}
        vals: list[str] = []

        def _add(label: str, sid: str) -> None:
            lab, i = label, 2
            while lab in self._target_map:   # 同名设备加序号，别出现两条一样的
                lab = f"{label} #{i}"
                i += 1
            self._target_map[lab] = sid
            vals.append(lab)

        for slot in self.sessions:
            try:
                alive = bool(slot.alive())
            except Exception:  # noqa: BLE001
                alive = False
            _add(f"{slot.label}{'' if alive else '（离线）'}", slot.sid)
        if not vals:
            cb.configure(state="normal")
            cb["values"] = ["（未连接设备）"]
            cb.set("（未连接设备）")
            cb.configure(state="disabled")
        else:
            cb.configure(state="readonly")
            cb["values"] = vals
            cb.set(next((k for k, v in self._target_map.items() if v == active),
                        vals[0]))
        self._sync_target_pill()

    def _sync_target_pill(self) -> None:
        pill = getattr(self, "pill_target", None)
        if pill is None:
            return
        active = str(self.sessions.active_id or "")
        if not active:
            # 伪“本机”目标已移除；没有活动会话就是未连接，不再看本机进程。
            alive = False
        else:
            slot = self.sessions.get(active)
            try:
                alive = bool(slot is not None and slot.alive())
            except Exception:  # noqa: BLE001
                alive = False
        pill.set("已连接" if alive else "未连接", "ok" if alive else "mute")

    def _target_pick(self, _e=None) -> None:
        """在运维工具页换了操作目标。

        这里刻意**不**打开终端（open_term=False）：人还在系统信息 / 防火墙
        这一页，切完设备就该就地按新设备重取，被拽到终端反而打断。
        """
        sid = self._target_map.get(self.cb_target.get(), "")
        if sid == str(self.sessions.active_id or ""):
            return
        self._switch_device(sid, open_term=False)
        self.status.set_state(f"操作目标 → {self.cb_target.get()}", "ok")

    def _sync_devstrip(self, key: str) -> None:
        """只有运维工具那组页面需要这条，资产类页面收起来。"""
        strip = getattr(self, "dev_strip", None)
        if strip is None:
            return
        want = key in TOOL_PAGES
        on = bool(getattr(self, "_devstrip_on", False))
        if want and not on:
            strip.pack(side="top", fill="x", pady=(0, U.px(6)),
                       before=getattr(self, "stack", None))
            self._devstrip_on = True
        elif not want and on:
            strip.pack_forget()
            self._devstrip_on = False
        if want:
            self._rebuild_devstrip()

    def _after_switch(self):
        """切换/关闭设备后的统一收尾：重画标签、作废页面缓存、按新设备重取。"""
        self._rebuild_devtabs()
        try:
            self._rebuild_devstrip()      # 运维工具顶部那条「操作目标」跟着变
        except (AttributeError, tk.TclError):
            pass
        self._local_dev = None
        self._routes_loaded = False
        self._sec_done = False
        self._db_probed = False
        self._cron_loaded = False
        self._dk_probed = False
        self._web_probed = False
        self.fw_backend = None
        self._fw_raw = ""
        self._fw_undo = None
        self._routes_undo = None
        self._term_cwd_val = ""
        s = self.session
        dev = self.device
        if s is None:
            # 没有任何会话了 → 回到「本机」，把界面复位成未连接的样子
            self._local_device = DeviceInfo()
            self.status.clear()
            self.pill_dev.set("未连接", "mute")
            self.pill_proto.set("—", "mute")
            self._kv_empty()
            try:
                self.lbl_tool_os.configure(text="未连接 · 将使用本机命令")
                self.lbl_route.configure(text="点「刷新」读取设备当前路由表。")
                self.lbl_fw.configure(text="进页面自动探测用的是哪套防火墙。")
                self.badge_fw.set("未探测", "mute")
            except (AttributeError, tk.TclError):
                pass
            try:
                self._term_refresh_heads()
            except (AttributeError, tk.TclError):
                pass
            self._refresh_current_page()
            return
        alive = True
        try:
            alive = bool(s.alive)
        except Exception:  # noqa: BLE001
            alive = False
        self._render_device(dev, s)
        self.status.set_device(dev.hostname or dev.os_name or s.label,
                               dev.os_family)
        self.status.set_state("已连接" if alive else "连接已断开",
                              "ok" if alive else "err")
        self.pill_dev.set(dev.os_name or "已连接", "ok" if alive else "err")
        self.pill_proto.set(s.kind.upper(), "ok" if alive else "err")
        self._log_raw("meta", f"[切换] 当前设备 → {dev.hostname or dev.os_name}\n")
        try:
            self._term_refresh_heads()      # 所有终端页签的标签一起对齐（含「已断开」）
        except (AttributeError, tk.TclError):
            pass
        self._refresh_current_page()

    def _body(self):
        # ---- 顶部页签栏：主机资源 常驻，终端按需加，可拉出成独立窗口
        self.tabbar = TabBar(self, on_select=self._on_tab,
                             on_new=self._tab_new)
        self.tabbar.on_close = self._tab_close
        self.tabbar.pack(fill="x", padx=U.px(10), pady=(U.px(8), 0))
        self._term_panes: dict[str, object] = {}
        # 拉出去成独立窗口的终端：键与页签键一致（"term" / "term:<sid>"），
        # 这样一台设备一个窗口，嵌回时能回到自己那个页签。
        self._term_wins: dict[str, object] = {}

        # 外壳：左侧导航 + 页签内容在左，日志 / 助手在右。
        # 分栏容器必须挂在窗口这一层 —— 挂在「主机资源」页里面的话，终端一旦
        # 占满整页，右侧助手就被一起盖住，看不到「左边终端在跑、右边助手在说」。
        self.shell = U.wframe(self, "page")
        self.shell.pack(fill="both", expand=True)

        self.paned = tk.PanedWindow(self.shell, orient="horizontal", bg=U.T.page,
                                    bd=0, sashwidth=U.px(6), sashrelief="flat",
                                    showhandle=False)
        self.paned.pack(side="left", fill="both", expand=True,
                        padx=(U.px(6), U.px(8)), pady=(U.px(2), U.px(8)))

        # 底部日志面板的宿主（先不 pack，状态栏那个「日志」按钮点了才出现）
        self.log_dock_setup()

        # 左半：导航在最左，页签内容占它右边
        self.main = U.wframe(self.paned, "page")
        self.paned.add(self.main, stretch="always", minsize=U.px(620))

        # 所有页签的内容都 grid 在同一格，切页签就是 tkraise
        self.workspace = U.wframe(self.main, "page")
        self.workspace.pack(side="left", fill="both", expand=True)
        self.workspace.rowconfigure(0, weight=1)
        self.workspace.columnconfigure(0, weight=1)

        self.ws_hosts = U.wframe(self.workspace, "page")
        self.ws_hosts.grid(row=0, column=0, sticky="nsew")
        # 现在最上层的是哪块工作区。Tk 没有公开的 z 序查询接口，而
        # winfo_containing 在 Windows 上走 WindowFromPoint —— 窗口被别的程序
        # 盖住就返回 None，拿它做判断会时灵时不灵。所以在唯一抬窗的地方记一份。
        self._ws_top = self.ws_hosts

        # 左侧二级导航是「主机资源」这个页签自己的东西，不是窗口的东西。
        # 挂在这里，切到设置 / 终端页签时它会跟着整页一起被盖住 ——
        # 宝塔终端就是这样：每个页签自带宽窄不一的侧栏，而不是全局一条导航。
        # （之前挂在 self.main 上，导致「设置」页左边还杵着主机管理的菜单。）
        self.nav = U.Nav(self.ws_hosts, [
            # 上面一组是「有哪些机器、凭什么登、跑什么脚本」—— 资产。
            # 组名留空：顶部页签已经叫「主机资源」了，这里不再重复。
            ("group", "", [
                ("hosts", "主机管理"),
                ("proxy", "代理池"),
                ("cred", "凭证管理"),
                ("script", "脚本库"),
            ]),
            # 下面一组是「对机器做什么」—— 操作
            ("group", "运维工具", [
                ("tools", "网络工具"),
                ("rmt", "远程管理"),
                ("sys", "系统信息"),
                ("files", "文件管理"),
                ("routes", "路由表"),
                ("sec", "安全中心"),
                ("docker", "Docker"),
                ("web", "Web 服务"),
                ("db", "数据库"),
                ("cron", "计划任务"),
                ("vpn", "隧道服务管理"),
                ("api", "智能体接入"),
            ]),
            # 「日志管理」不再占导航位（用户要求）：它改成底部一条可开关的
            # 面板，入口在状态栏最右那个「日志」按钮上。
        ], on_change=self._show, width=176, alias=NAV_ALIAS)
        # 先 pack 导航、再 pack 内容：两个都是 side="left"，后来的会排在右边。
        # 顺序反了导航就跑到页面中间去了。
        self.nav.pack(side="left", fill="y", padx=(U.px(6), 0),
                      pady=(U.px(2), U.px(8)))

        body = U.wframe(self.ws_hosts, "page")
        body.pack(side="left", fill="both", expand=True, padx=U.px(10))
        body.pack_propagate(False)

        # 「操作目标」条：运维工具那组页面（网络工具 / 系统信息 / 文件管理 /
        # 路由表 / 安全中心 / Docker / Web / 数据库 / 计划任务 / 证书 / 智能体接入）
        # 打的命令全落在「当前活动设备」上，但页面本身一点都不显示是哪台 ——
        # 开了多台设备时根本分不清（用户反馈）。这里补一条常显的指示 + 切换器。
        # 默认不 pack：只在运维工具组出现，主机资源组（资产）跟设备无关。
        self.dev_strip = U.wframe(body, "page")
        self._build_devstrip()
        self._devstrip_on = False

        # 各页的内容容器（导航右侧）
        self.stack = U.wframe(body, "page")
        self.stack.pack(fill="both", expand=True)
        self.stack.grid_propagate(False)
        self.stack.rowconfigure(0, weight=1)
        self.stack.columnconfigure(0, weight=1)

        for key, builder in (("hosts", self.build_hosts),
                             ("proxy", self.build_proxy),
                             ("cred", self.build_cred),
                             ("script", self.build_script),
                             ("tools", self._build_tools),
                             ("rmt", self.build_remote),
                             ("sys", self._build_sys),
                             ("files", self.build_files),
                             ("routes", self.build_routes),
                             ("sec", self.build_sec),
                             ("docker", self.build_docker),
                             ("web", self.build_web),
                             ("db", self.build_db),
                             ("cron", self.build_cron),
                             ("vpn", self._build_vpn),
                             ("api", self.build_api)):
            # 每个页面套一层可滚宿主：内容比可视区高时出竖滚动条，装得下就收起。
            # fill=True 让内胆吃满可视高度 —— 表格页靠 rowconfigure(weight=1)
            # 撑满，内胆不给足高度的话，套上滚动层就会退回「固定 13 行 +
            # 下方一大片空白」。
            # shrink：主体是表格的页面只压缩、不加外层滚动条。表格自己有内滚动，
            # 再套一层就是双重滚动，滚一下不知道动的是哪一层。
            #
            # 但「压缩」有个下限：文件管理这种一页塞两张卡的页面，卡片头 +
            # 路径条 + 搜索框是固定高度，压狠了表格直接消失（实测日志升起时
            # 两栏各只剩 95 像素，连表头都露不全，用户报「显示不完整」）。
            # 给个 min_h 之后，压不下就让整页滚 —— 外层滚动条这时才真的有用。
            host = U.ScrollBox(self.stack, fill=True, auto_hide=True,
                               shrink=key in _TABLE_PAGES,
                               hscroll=key in _HSCROLL_PAGES,
                               min_h=U.px(_MIN_PAGE_H.get(key, 0)))
            if key == "sec":
                # 安全中心主体是两张表，表自己已有竖滚动条；外层再挂一条
                # 会出现同一页左右各一条竖条（用户实测截图），滚起来不知道
                # 动的是哪一层。这里直接关掉页面级竖滚动，只留表格的。
                host._auto_hide = False
                host.vs.pack_forget()

            # 页面容器不参与尺寸协商：16 个页面 grid 在 stack 的同一格里，
            # grid 会取「所有子页请求宽度的最大值」当列宽 —— 只要有一页里
            # 有张宽表（安全中心两张表列宽合计 1311），整个 stack 就被撑到
            # 1668，每页都跟着变宽，右边那一截被外框直接裁掉（用户看到的
            # 「撤销上一步按钮没了」就是这么来的）。请求宽度压到 1×1 之后，
            # 由 paned 的实际分配决定，各页自己在该宽度内排版。
            host.configure(width=1, height=1)
            host.grid_propagate(False)
            host.grid(row=0, column=0, sticky="nsew")
            page = host.inner
            self._pages[key] = page
            self._page_host[key] = host
            builder(page)
            # 建完立刻从布局里摘掉，只留当前页在场。
            # 16 个页面全 grid 在同一格里时，它们**都**处于 mapped 状态，
            # 拖动窗口边缘每改一像素就要重画 1100 多个控件 —— 实测一步
            # 1.5 秒，拖起来像卡死。摘掉之后其他页仍然存在（状态、滚动
            # 位置、输入框内容都不丢），只是不参与布局与重绘。
            host.grid_remove()

        # 右侧「命令日志」面板已撤（v1.0.6）：它和「日志管理」页记的是同一件事，
        # 两份记录只会让人纠结去哪查。命令与输出现在统一进「日志管理」，
        # 并且在那里做了口令脱敏。右边这一栏现在只留给智能运维助手。
        self.tabbar.add("hosts", "主机资源", closable=False)
        self.tabbar.select("hosts")
        # 所有页都 grid 在同一格，后建的在最上层 —— 必须显式选一页。
        # 但命令行 --page 已经选过的话就别覆盖（否则截图/调试永远停在第一页）。
        self.after(20, self._ensure_first_page)

    def _ensure_first_page(self) -> None:
        if not getattr(self.nav, "current", None):
            self.nav.select("hosts")

    def _statusbar(self):
        bar = U.wframe(self, "page")
        bar.pack(fill="x", padx=U.px(10), pady=(0, U.px(8)))
        self.status = StatusBar(bar, on_disconnect=self._disconnect,
                                on_log=self.log_dock_toggle)
        self.status.pack(fill="x")

    def _show(self, key: str):
        key = NAV_ALIAS.get(key, key)
        # 切页即写状态：新版↔经典版互切才能停在同一页。
        # 以前只在启动时写一次，运行中切页永远不同步（R-028 反馈）。
        uiswitch.write("classic", key,
                       active_sid=self.sessions.active_id if hasattr(self, "sessions") else "")
        # 日志不再是页签：--page log 或者旧脚本点「日志管理」都走这条
        if key == "log":
            self.log_dock_open()
            return
        # 左侧导航属于「主机资源」页签。人在终端页签时点了导航，要先把工作区切回来，
        # 否则会变成「导航高亮了但画面还是终端」。
        tb = getattr(self, "tabbar", None)
        if tb is not None and tb.current not in ("hosts", ""):
            tb.select("hosts")
        for k, page in self._pages.items():
            host = self._page_host.get(k, page)
            if k == key:
                # 只把当前页放回布局（其余页在创建时已 grid_remove）。
                # 曾经所有页都 grid 在同一格、靠 tkraise 分先后 —— 那样
                # 被盖住的页照样参与重绘，缩放窗口会明显卡顿。
                try:
                    host.grid()
                    # 切页回到顶部：页面级滚动位置留着的话，切过去看到的是
                    # 上次停在哪儿的中间一截，标题和第一个卡片都不在，
                    # 比「显示不全」更让人困惑。
                    host.cv.yview_moveto(0.0)
                except tk.TclError:
                    pass
                host.tkraise()
            elif host.winfo_manager() == "grid":
                try:
                    host.grid_remove()
                except tk.TclError:
                    pass
        # 运维工具那组页面要显示「操作目标」条；资产类页面收起来。
        # 放在 _no_probe 之前 —— 纯界面元素，截图时也得在。
        try:
            self._sync_devstrip(key)
        except (AttributeError, tk.TclError):
            pass
        # --no-probe：只画界面、不主动跑探测。截图与打包验收用得上 ——
        # 那几个探测会去调系统的 reg / schtasks，在某些受限环境里会卡住。
        if self._no_probe:
            return
        # 每次回到主机页都补一次自动探测：TTL 内不会重复探，但「上次没探成」
        # （页面还没映射、窗口刚建）的情况能在这里补上，不至于一直是「未检测」。
        if key == "hosts":
            self.after(200, self._maybe_auto_probe)
        # 页面懒加载：连上设备后再探测，免得开局就对着本机乱跑
        if key == "hosts" and not self._hosts_ready:
            self._hosts_ready = True
            self.after(80, self.host_refresh)
        elif key == "proxy" and not self._proxy_ready:
            self._proxy_ready = True
            self.after(80, self.proxy_refresh)
        elif key == "cred" and not self._cred_ready:
            self._cred_ready = True
            self.after(80, self.cred_refresh)
        elif key == "script" and not self._script_ready:
            self._script_ready = True
            self.after(80, self.script_refresh)
        elif key == "log" and not self._audit_ready:
            self._audit_ready = True
            self.after(80, self.audit_reload)
        elif key == "docker" and not self._dk_probed:
            self._dk_probed = True
            self.after(200, self.docker_probe)
        elif key == "api":
            self.after(80, self.api_refresh)
        elif key == "web" and not self._web_probed:
            self._web_probed = True
            self.after(200, self.web_probe)
        elif key == "files":
            self.after(120, self.files_sync)
        elif key == "vpn":
            self.after(150, self._vpn_boot)
        # 没连设备时也照样读 —— 和 Docker 一致，按本机读，别让页面空着
        elif key == "routes" and not self._routes_loaded:
            self._routes_loaded = True
            self.after(200, self.routes_refresh)
        elif key == "sec" and not self._sec_done:
            self._sec_done = True
            self.after(200, self.sec_scan)
            self._sec_fw_maybe_probe()
        elif key == "db" and not self._db_probed:
            self._db_probed = True
            self.after(200, self.db_probe)
        elif key == "cron" and not self._cron_loaded:
            self._cron_loaded = True
            self.after(200, self.cron_load)

    # ============================================================ 托盘
    def _refresh_current_page(self) -> None:
        """连上/断开设备后，把当前页的数据按新设备重取一遍。"""
        key = NAV_ALIAS.get(getattr(self.nav, "current", None) or "", "")
        if not key:
            key = getattr(self.nav, "current", None) or ""
        if self._no_probe:
            return
        if key == "hosts":
            self.after(120, self.host_refresh)
        elif key == "proxy":
            self.after(120, self.proxy_refresh)
        elif key == "cred":
            self.after(120, self.cred_refresh)
        elif key == "script":
            self.after(120, self.script_refresh)
        elif key == "log":
            self.after(120, self.audit_reload)
        elif key == "routes" and self.session:
            self._routes_loaded = True
            self.after(150, self.routes_refresh)
        elif key == "sec":
            self._sec_done = True
            self.after(150, self.sec_scan)
            self._sec_fw_maybe_probe()
        elif key == "db":
            self._db_probed = True
            self.after(150, self.db_probe)
        elif key == "cron":
            self._cron_loaded = True
            self.after(150, self.cron_load)
        elif key == "docker":
            self._dk_probed = True
            self.after(150, self.docker_probe)
        elif key == "web":
            self._web_probed = True
            self.after(150, self.web_probe)
        elif key == "files":
            self.after(150, self.files_sync)

    def _init_tray(self) -> None:
        try:
            self._tray = Tray(self, APP_NAME, str(ICON_ICO),
                              menu_factory=self._tray_menu,
                              on_show=self._show_from_tray,
                              post=self.post)
            if not self._tray.start():
                self._log_raw("meta", f"[托盘] 未能启动：{self._tray.last_error}\n")
        except Exception as e:  # noqa: BLE001
            self._tray = None
            self._log_raw("meta", f"[托盘] 初始化失败：{e}\n")

    def _tray_retry(self) -> None:
        """托盘首次起不来时后台重试。

        开机自启最容易踩：登录瞬间 explorer 还没建好任务栏，Shell_NotifyIcon
        必然失败，于是整个生命周期都没有图标 —— 用户点「隐藏到托盘」只会
        最小化，还以为功能坏了。这里每 5 秒试一次，最多 12 次（约 1 分钟）。
        """
        import time as _t
        if self._tray is not None and getattr(self._tray, "running", False):
            return
        # 只重试真正的 Tray；测试里塞的假托盘不该被换成真托盘
        if self._tray is not None and not isinstance(self._tray, Tray):
            return
        if self._tray_retry_n >= 12:
            return
        now = _t.monotonic()
        if now < self._tray_retry_at:
            return
        self._tray_retry_n += 1
        self._tray_retry_at = now + 5.0
        self._init_tray()

    def _tray_menu(self):
        m = tk.Menu(self, tearoff=0)
        m.add_command(label="显示主窗口", command=self._show_from_tray)
        m.add_separator()
        state = "已锁定" if self._lock_overlay is not None else "未锁定"
        m.add_command(label=f"状态：{state} · {self._conn_summary()}",
                      state="disabled")
        m.add_separator()
        if self._lock_overlay is None and self.lock.enabled():
            m.add_command(label="立即锁定", command=lambda: self._show_lock("已手动锁定"))
        m.add_command(label="应用锁设置…", command=self._open_lock_window)
        m.add_separator()
        api_on = bool(self.api_server and self.api_server.running)
        m.add_command(label=("停止 API 服务" if api_on else "启动 API 服务"),
                      command=self.api_toggle)
        m.add_separator()
        m.add_command(label="隐藏到托盘", command=self._hide_to_tray)
        m.add_command(label="退出", command=self._quit_app)
        return m

    def _conn_summary(self) -> str:
        if self.session and self.session.alive:
            return self.session.label or "已连接"
        return "未连接"

    def _hide_to_tray(self) -> None:
        # 先记几何再收起来：withdraw 之后 winfo_x/y 就不可信了
        self._win_state_save()
        if self._tray is None or not self._tray.running:
            self.iconify()
            self.toast("托盘不可用，已最小化到任务栏", "warn")
            return
        # 只有图标**真的**在任务栏上才允许隐藏窗口。
        # `running` 只说明当初 NIM_ADD 成功过 —— explorer 重启（远程桌面重连、
        # 改分辨率、explorer 崩溃）会把托盘区清空而标志位不变，这时候照旧
        # withdraw，用户看到的就是「提示已收进托盘，可托盘里什么都没有」，
        # 窗口也找不回来。所以先问 shell 要图标矩形，拿不到就补注册一次。
        if not self._tray_ready():
            self.iconify()
            self.toast("托盘图标没挂上，先最小化到任务栏", "warn")
            return
        self.withdraw()
        # 系统气泡在 Win11 上经常被「专注助手」吞掉，用户就以为程序没了。
        # 所以除了气泡，再自己画一个悬浮提示 —— 这个是自绘窗口，一定看得见。
        try:
            self._tray.notify(APP_NAME, "已收进托盘，双击图标恢复")
        except Exception:  # noqa: BLE001
            pass
        self._tray_hint()

    def _tray_ready(self) -> bool:
        """托盘图标此刻可用吗？不可用时试着重挂一次（explorer 重启后的补救）。"""
        tray = self._tray
        if tray is None or not getattr(tray, "running", False):
            return False
        check = getattr(tray, "visible", None)
        try:
            if check is not None and check():
                return True
            readd = getattr(tray, "_add_icon", None)
            if readd is not None and readd():
                if check is None or check():
                    return True
        except Exception:  # noqa: BLE001
            pass
        return False

    def _tray_hint(self) -> None:
        """收起后给一个自绘小提示：图标去哪了、怎么彻底退出。

        不能只靠 Shell_NotifyIcon 的气泡：Win11 默认把新图标塞进任务栏右下角
        的「︿」溢出区，气泡也常被专注助手压掉，用户找不到就以为进程残留。
        """
        self._hide_tray_hint()
        try:
            # 拿得到图标矩形就贴着图标弹 —— 用户能直接看到「就是这一个」，
            # 比在角落弹一句「图标在右下角」有用得多。拿不到（图标在溢出区
            # 里、或被系统隐藏）才退回右下角。
            area = self._usable_area()
            w, h = U.px(376), U.px(92)
            x = y = None
            try:
                rect = self._tray.icon_rect() if self._tray else None
            except Exception:  # noqa: BLE001
                rect = None
            if rect:
                ix, iy, iw, ih = rect
                # 图标上方居中；贴顶时改放下方
                x = ix + iw // 2 - w // 2
                y = iy - h - U.px(8)
                if y < area[1]:
                    y = iy + ih + U.px(8)
                # 夹回工作区，别让提示窗跑到屏幕外
                x = max(area[0] + U.px(8),
                        min(x, area[0] + area[2] - w - U.px(8)))
                y = max(area[1] + U.px(8),
                        min(y, area[1] + area[3] - h - U.px(8)))
            if x is None or y is None:
                x = area[0] + area[2] - w - U.px(16)
                y = area[1] + area[3] - h - U.px(16)
            win = tk.Toplevel(self)
            win.overrideredirect(True)
            win.attributes("-topmost", True)
            win.geometry(f"{w}x{h}+{x}+{y}")
            body = tk.Frame(win, bg=U.T.card, bd=0,
                            highlightthickness=1, highlightbackground=U.T.border)
            body.pack(fill="both", expand=True)
            U.wlabel(body, "已收进系统托盘", "card",
                     (U.FONT_FAMILY, 10, "bold")).pack(
                fill="x", padx=U.px(12), pady=(U.px(10), 0))
            # 定位到图标时就别说「右下角」，直接指它就是眼前这个
            where = ("就是下面这个图标，双击恢复。\n"
                     if rect else
                     "图标在任务栏右下角的「︿」里，双击恢复。\n")
            U.wlabel(body, where + "右键图标 → 退出，才是真正结束进程。",
                     "mute", U.FONT_XS, justify="left").pack(
                fill="x", padx=U.px(12), pady=(U.px(2), U.px(10)))
            win.bind("<Button-1>", lambda _e: self._hide_tray_hint())
            for child in body.winfo_children():
                child.bind("<Button-1>", lambda _e: self._hide_tray_hint())
            self._tray_hint_win = win
            self.after(9000, self._hide_tray_hint)
        except Exception:  # noqa: BLE001
            self._tray_hint_win = None

    def _hide_tray_hint(self) -> None:
        win, self._tray_hint_win = self._tray_hint_win, None
        if win is not None:
            try:
                win.destroy()
            except tk.TclError:
                pass

    def _show_from_tray(self) -> None:
        self._hide_tray_hint()
        try:
            self.deiconify()
            self.lift()
            self.focus_force()
        except tk.TclError:
            pass

    def _wake_poll(self) -> None:
        """有人又双击了一次程序图标 → 把自己叫到前台。

        「参考微信」：只允许一个进程，第二次双击就把已有窗口弹出来，
        而不是默默多开一份（多开会各自写一套 data，托盘里还两个图标）。
        """
        try:
            # key 必须和 main() 里 acquire 用的一致，否则测试实例（另一个
            # 命名空间）被人双击时，用户那个实例会收到跟自己无关的唤醒信号。
            if singleinstance.consume(singleinstance.key_from_argv(sys.argv)):
                self._show_from_tray()
                try:
                    self.status.set_state(
                        "已经有一个窗口在运行，给你叫到前面来了", "warn")
                except (AttributeError, tk.TclError):
                    pass
        except Exception:  # noqa: BLE001  单实例是锦上添花，不能拖垮主循环
            pass
        # 窗口藏在托盘里、图标却被 explorer 带走了（远程桌面重连 / 改分辨率 /
        # explorer 崩溃）：此时既没有窗口也没有图标，用户除了杀进程没别的办法。
        # 每秒查一次图标是否还在，不在就先补挂，补不上就把窗口放回来 ——
        # 「窗口回来」永远比「静默消失」好。
        try:
            self._tray_rescue()
        except Exception:  # noqa: BLE001
            pass
        # 托盘压根没起来（开机自启撞上 explorer 未就绪）→ 后台补几次
        try:
            self._tray_retry()
        except Exception:  # noqa: BLE001
            pass
        try:
            self.after(700, self._wake_poll)
        except tk.TclError:
            pass

    def _tray_rescue(self) -> None:
        """窗口已收起但托盘图标没了 → 补挂图标，补不上就恢复窗口。"""
        tray = getattr(self, "_tray", None)
        if tray is None or not getattr(tray, "running", False):
            return
        if self.state() != "withdrawn":
            return
        check = getattr(tray, "visible", None)
        try:
            if check is not None and check():
                return
            readd = getattr(tray, "_add_icon", None)
            if readd is not None and readd() and (check is None or check()):
                return
        except Exception:  # noqa: BLE001
            pass
        self._show_from_tray()
        try:
            self.status.set_state(
                "托盘图标丢失，已把窗口放回来（可再点一次隐藏）", "warn")
        except (AttributeError, tk.TclError):
            pass

    def _on_close(self) -> None:
        if self._close_to_tray and self._tray and self._tray.running:
            self._hide_to_tray()
            return
        self._quit_app()

    # ============================================================ 窗口几何
    def _usable_area(self, screen=None) -> tuple[int, int, int, int]:
        """屏幕尺寸与 SPI 工作区的交集才是真能摆窗口的区域。

        RDP 下实测 `winfo_screen*` 已经是 1707×960，而 `SPI_GETWORKAREA`
        还报 2560×1368；只看后者会把窗口按旧大屏恢复出来，标题栏和底部全跑到
        屏幕外。
        """
        if screen is None:
            try:
                screen = (0, 0, int(self.winfo_screenwidth()),
                          int(self.winfo_screenheight()))
            except (tk.TclError, ValueError):
                screen = (0, 0, 1280, 720)
        area = winstate.work_area(screen)
        x0, y0 = max(screen[0], area[0]), max(screen[1], area[1])
        x1 = min(screen[0] + screen[2], area[0] + area[2])
        y1 = min(screen[1] + screen[3], area[1] + area[3])
        return (x0, y0, max(240, x1 - x0), max(160, y1 - y0))

    def _apply_win_geometry(self) -> None:
        """开窗尺寸：先按工作区自适应，再套上次退出时的位置/大小/最大化。

        默认 1360×880 是**逻辑**像素，在 150% 缩放的笔记本上会算成
        2040×1320 物理像素 —— 比整块屏幕还高，一启动就被任务栏截掉、
        标题栏跑出屏幕。所以一律先压进 SPI_GETWORKAREA。
        """
        try:
            screen = (0, 0, self.winfo_screenwidth(), self.winfo_screenheight())
        except tk.TclError:
            screen = (0, 0, 1280, 720)
        area = self._usable_area(screen)
        box = winstate.restore_box(
            self._win_state.data, area, float(U.S),
            U.px(1360), U.px(880), U.px(900), U.px(560))
        self.geometry(box.geometry())
        self._win_normal = (box.x, box.y, box.w, box.h)
        # minsize 也得让位：屏幕比 minsize 还小时硬按 minsize 开，
        # 就是一个必然超屏的窗口 —— 跟默认高度过高是同一个坑。
        aw, ah = area[2], area[3]
        self.minsize(
            min(U.px(1150), max(U.px(760), aw - U.px(16))),
            min(U.px(720), max(U.px(460), ah - U.px(16))))
        if box.zoomed:
            # 最大化要等窗口真映射出来再设，太早会被 WM 忽略
            self.after(120, self._win_zoom)
        else:
            # 先按客户区摆一次，再按外框实测夹一次：Tk 的 geometry() 只说
            # 客户区，标题栏那三四十像素不在里面，光按客户区算窗口整体
            # 还是会把底部压到任务栏底下。
            self._win_fit_sync()

    def _win_fit_sync(self) -> None:
        """按 Win32 实测的**外框**把窗口重新夹进工作区。

        只在启动时做一次 —— 用户后面手动拉窗口/移动，那是他的事，
        再插一脚会变成跟用户抢方向盘。
        """
        try:
            if self.state() == "zoomed":
                return
            self.update_idletasks()
            hwnd = int(str(self.wm_frame()), 16)
            cw, ch = self.winfo_width(), self.winfo_height()
        except (tk.TclError, ValueError):
            return
        rect = winstate.window_rect(hwnd)
        if rect is None or cw <= 1 or ch <= 1:
            return
        try:
            screen = (0, 0, self.winfo_screenwidth(), self.winfo_screenheight())
        except tk.TclError:
            screen = (0, 0, 1280, 720)
        ax, ay, aw, ah = self._usable_area(screen)
        ox, oy, ow, oh = rect
        dw, dh = max(0, ow - cw), max(0, oh - ch)   # 标题栏 + 边框
        m = winstate.DEFAULT_MARGIN
        nw = min(cw, max(240, aw - m * 2 - dw))
        nh = min(ch, max(160, ah - m * 2 - dh))
        nx = min(max(ox, ax), ax + max(0, aw - (nw + dw)))
        ny = min(max(oy, ay), ay + max(0, ah - (nh + dh)))
        if (nw, nh, nx, ny) == (cw, ch, ox, oy):
            self._win_normal = (nx, ny, nw, nh)
            return
        try:
            self.geometry(f"{nw}x{nh}+{nx}+{ny}")
            self.update_idletasks()
        except tk.TclError:
            return
        self._win_normal = (nx, ny, nw, nh)

    def _win_zoom(self) -> None:
        try:
            self.state("zoomed")            # Windows / 部分 WM
        except tk.TclError:
            try:
                self.attributes("-zoomed", True)   # X11
            except tk.TclError:
                pass

    def _on_win_configure(self, event) -> None:
        """记住「普通状态」下的矩形（最大化时不算，否则恢复回来是个满屏窗口）。"""
        # 子控件的 Configure 也会落到 toplevel 的 bindtags 上，不筛的话
        # 每动一下分隔条都在记窗口位置
        if event.widget is not self:
            return
        try:
            if self.state() == "zoomed":
                return
        except tk.TclError:
            return
        if event.width < U.px(240) or event.height < U.px(160):
            return
        try:
            self._win_normal = (self.winfo_x(), self.winfo_y(),
                                event.width, event.height)
        except tk.TclError:
            pass

    # -------------------------------------------------- 运行中分辨率变化（RDP）
    def _display_snapshot(self):
        """当前屏幕 + 工作区。远程桌面改分辨率时这两个一起变。"""
        try:
            screen = (0, 0, int(self.winfo_screenwidth()),
                      int(self.winfo_screenheight()))
        except (tk.TclError, ValueError):
            screen = (0, 0, 1280, 720)
        return screen, self._usable_area(screen)

    def _watch_display(self) -> None:
        """Tk 收不到 RDP 的分辨率变更消息，只能轮询比对。

        只在快照真的变了才重排，用户自己拖窗口/拉分隔条不受影响。
        """
        try:
            snap = self._display_snapshot()
            if not hasattr(self, "_display_seen"):
                self._display_seen = snap
            elif snap != self._display_seen:
                self._display_seen = snap
                self._on_display_changed(snap[1])
        except Exception:  # noqa: BLE001  自适应是锦上添花，不能拖垮主循环
            pass
        try:
            self.after(1000, self._watch_display)
        except tk.TclError:
            pass

    @staticmethod
    def _fit_to_workarea(win, area) -> None:
        """把顶层窗口的**客户区**夹进当前工作区。

        `winfo_rootx/rooty` 给的已经是客户区的屏幕坐标，直接拿来算，
        不用像 `_win_fit_sync()` 那样猜标题栏宽度 —— 那是启动时用一次的，
        这里反复调用猜错了会让窗口每轮漂移几像素。
        """
        try:
            cw, ch = int(win.winfo_width()), int(win.winfo_height())
            cx, cy = int(win.winfo_rootx()), int(win.winfo_rooty())
            if cw <= 1 or ch <= 1:
                return
        except (tk.TclError, ValueError):
            return
        ax, ay, aw, ah = area
        m = winstate.DEFAULT_MARGIN
        nw = min(cw, max(240, aw - m * 2))
        nh = min(ch, max(160, ah - m * 2))
        nx = min(max(cx, ax + m), ax + max(m, aw - nw - m))
        ny = min(max(cy, ay + m), ay + max(m, ah - nh - m))
        if (nw, nh, nx, ny) == (cw, ch, cx, cy):
            return
        try:
            win.geometry(f"{nw}x{nh}+{nx}+{ny}")
        except tk.TclError:
            pass

    def _on_display_changed(self, area=None) -> None:
        """分辨率变化后重新收窗口、收日志、重排页面，终端才不会被挤成 0 高。"""
        if area is None:
            area = self._display_snapshot()[1]
        area = tuple(area)
        try:
            self.update_idletasks()
        except tk.TclError:
            pass
        try:
            if self.state() != "zoomed":
                # 关键是先降 minsize：启动时按大屏算出的 1725×1080 不降下来，
                # 后面 geometry() 再怎么塞小也会被 Windows 弹回最小尺寸（实测坑）。
                aw, ah = area[2], area[3]
                m = winstate.DEFAULT_MARGIN
                self.minsize(max(240, min(U.px(1150), aw - m * 2)),
                             max(160, min(U.px(720), ah - m * 2)))
                self._fit_to_workarea(self, area)
        except (tk.TclError, ValueError):
            pass
        # 拉出去的终端窗口也按当前工作区夹一遍，别留在旧屏幕外面。
        for w in list(getattr(self, "_term_wins", {}).values()):
            self._fit_to_workarea(w, area)
        # 底部日志面板还是旧高度的话，主区会被压没 —— 终端页签创建出来也看不见。
        if (getattr(self, "_log_dock_on", False)
                and getattr(self, "_log_dock_built", False)):
            top = self._log_dock_top()
            if top:
                try:
                    if int(self.log_dock_host.winfo_height()) > top:
                        self.log_dock_host.configure(height=top)
                        self._log_dock_h = top
                except (tk.TclError, ValueError):
                    pass
        # ScrollBox 的内胆高度是 itemconfigure 钉死的，屏幕变矮不会自己重算。
        try:
            self.update_idletasks()
            for host in list(getattr(self, "_page_host", {}).values()):
                if host.winfo_ismapped():
                    host._refit()
            tb = getattr(self, "tabbar", None)
            if tb is not None:
                tb._fit()
            top_widget = getattr(self, "_ws_top", None)
            if top_widget is not None and top_widget.winfo_exists():
                self._ws_raise(top_widget)
        except (tk.TclError, AttributeError):
            pass
        try:
            self.status.set_state("分辨率已变化 · 界面已重新适配", "warn")
        except (AttributeError, tk.TclError):
            pass

    def _win_state_save(self) -> None:
        """退出前记下窗口的样子。最小化时坐标是 -32000，绝不落盘。"""
        try:
            st = self.state()
        except tk.TclError:
            return
        if st == "iconic":
            return
        zoomed = (st == "zoomed")
        nx, ny, nw, nh = self._win_normal or (0, 0, 0, 0)
        if not zoomed:
            # 非最大化时以当前实际矩形为准：用户可能刚拖过窗口，
            # Configure 里那份还没跟上
            try:
                nx, ny = self.winfo_x(), self.winfo_y()
                nw, nh = self.winfo_width(), self.winfo_height()
            except tk.TclError:
                return
        if nw <= 0 or nh <= 0:
            return
        try:
            x, y = self.winfo_x(), self.winfo_y()
        except tk.TclError:
            x, y = nx, ny
        log_open = bool(getattr(self, "_log_dock_on", False))
        log_h = 0
        if getattr(self, "_log_dock_built", False):
            try:
                log_h = int(self.log_dock_host.winfo_height())
            except tk.TclError:
                log_h = 0
        if log_h <= 1:
            log_h = int(getattr(self, "_log_dock_h", 0) or 0)
        self._win_state.save({
            "x": int(x), "y": int(y),
            "w": int(nw), "h": int(nh),
            "nx": int(nx), "ny": int(ny), "nw": int(nw), "nh": int(nh),
            "zoomed": bool(zoomed), "scale": float(U.S),
            "log_open": log_open, "log_h": log_h,
            # 这个高度是「程序按默认值定的」还是「用户自己拖出来的」。
            # 只存数字的话，改默认值等于白改（老存档会一直把旧默认带下去，
            # v1.0.19 和 v1.0.22 都栽在这上面）；只靠数值区间猜则会误伤
            # 用户真的拖到那个高度的情况。存个标记最省事。
            "log_h_auto": bool(getattr(self, "_log_dock_auto", False)),
        })

    def _cancel_timers(self) -> None:
        """撤掉所有自我续期的定时器，否则窗口销毁后 Tcl 会反复报
        invalid command name ..._tick / ...tick。"""
        self._alive = False
        for name in ("_lock_after", "_sample_after", "_drain_after"):
            tid = getattr(self, name, None)
            if tid is None:
                continue
            try:
                self.after_cancel(tid)
            except Exception:  # noqa: BLE001
                pass
            setattr(self, name, None)
        # 还有一批一次性 after（toast 复位、密钥信息刷新、锁屏抖动动画…）
        # 各自挂着 python 回调，窗口没了就不该再跑。Tcl 的 after 队列挂在
        # 解释器上而不是控件上，漏掉一个，下个实例泵事件时就会冒
        # invalid command name。这里一并撤干净。
        try:
            rest = self.tk.call("after", "info")
        except Exception:  # noqa: BLE001
            return
        if isinstance(rest, str):
            rest = (rest,) if rest else ()
        for tid in rest:
            try:
                self.tk.call("after", "cancel", tid)
            except Exception:  # noqa: BLE001
                pass

    def destroy(self) -> None:
        self._cancel_timers()
        # 提权助手是**管理员进程**：主程序退了它还活着，用户在任务管理器里
        # 看到会慌，也是一条没人管的提权后门。必须跟着一起收。
        try:
            elev.shutdown()
        except Exception:  # noqa: BLE001
            pass
        super().destroy()

    def _quit_app(self) -> None:
        self._win_state_save()
        self._hide_tray_hint()
        self._cancel_timers()
        try:
            if self._tray:
                self._tray.stop()
        except Exception:  # noqa: BLE001
            pass
        try:
            # 退出时的停服不是用户的意思，别把 enabled 落成 false，
            # 否则下次启动 _boot_api() 不会自动恢复
            self.api_server.stop(keep_enabled=True)
        except Exception:  # noqa: BLE001
            pass
        # MCP 是本机起的子进程，退出得收干净，否则会留下一堆孤儿进程
        try:
            self.mcp_pool.stop_all()
        except Exception:  # noqa: BLE001
            pass
        self.destroy()

    # ============================================================ API
    def _boot_api(self) -> None:
        """上次退出前是开着的，就自动恢复。"""
        if self._api_inited:
            return
        self._api_inited = True
        if bool(self.api_cfg.data.get("enabled")):
            ok, msg = self.api_server.start()
            self._log_raw("meta", f"[API] {msg}\n")
        self.api_refresh()

    def _api_event(self, kind: str, text: str) -> None:
        """池里的事件（建连 / 关闭 / 重连）走日志与状态栏。

        除了内存流水，还要落一条操作审计 —— 「日志」底部面板读的是审计库，
        不落的话智能体自己建连、关连在日志里是空白（用户要求
        「日志也要显示智能体通过 API 的操作」）。
        """
        self.post(self._log_raw, kind, f"[API] {text}\n")
        if kind in ("ok", "warn", "bad"):
            self.post(self.status.set_state, text, kind)
        st = {"ok": "ok", "warn": "warn", "bad": "fail"}.get(kind, "info")
        self.post(self._audit, "ai.session", st, text, "", "智能体")

    def _api_log_line(self, kind: str, text: str) -> None:
        self._log_raw(kind, f"[API] {text}\n")

    # 给 api_page 用的别名
    def api_log_line(self, kind: str, text: str) -> None:
        self._api_log_line(kind, text)

    # ============================================================ 统一小件
    def _effective_device(self) -> DeviceInfo:
        """当前该按哪套系统方言办事：连着就是设备，没连就是本机。"""
        if self.session and self.session.alive and self.device.os_family:
            return self.device
        if self._local_dev is None:
            d = DeviceInfo()
            d.os_family = {"win32": "windows", "darwin": "darwin"}.get(
                sys.platform, "linux")
            names = {"windows": "Windows（本机）", "darwin": "macOS（本机）"}
            d.os_name = names.get(d.os_family, "Linux（本机）")
            d.shell = "powershell" if d.os_family == "windows" else "sh"
            d.user = self._local_user()
            d.is_root = self._local_is_root()
            self._local_dev = d
        return self._local_dev

    @staticmethod
    def _local_user() -> str:
        import os
        return os.environ.get("USERNAME") or os.environ.get("USER") or ""

    def _local_is_root(self) -> bool:
        if sys.platform != "win32":
            import os
            try:
                return os.geteuid() == 0
            except AttributeError:
                return False
        try:
            import ctypes
            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        except Exception:  # noqa: BLE001
            return False

    def copy_text(self, text: str, label: str = "") -> bool:
        """统一写剪贴板：写完立刻 update_idletasks，别等事件循环空闲。

        Tk 的剪贴板由本进程持有，所以内容只在程序活着的时候有效 —— 复制后
        该弹窗的还是要弹窗，别指望用户「复制了但看不见」。
        """
        if not text:
            self.toast("没有可复制的内容", "warn")
            return False
        try:
            self.clipboard_clear()
            self.clipboard_append(text)
            self.update_idletasks()
        except tk.TclError as e:
            self.toast(f"复制失败：{e}", "err")
            return False
        self.toast(f"{label}已复制到剪贴板 · {len(text)} 字" if label
                   else f"已复制到剪贴板 · {len(text)} 字", "ok")
        return True

    # ---------------- 操作审计
    @property
    def _os_family(self) -> str:
        """当前按哪套系统方言办事（脚本库要按它挑默认脚本类型）。"""
        try:
            return str(self._effective_device().os_family or "")
        except Exception:  # noqa: BLE001
            return ""

    def _audit(self, event: str, status: str = "ok", detail: str = "",
               device: str = "", actor: str = "用户") -> None:
        """记一条操作审计。

        写日志失败绝不能把业务动作带崩（磁盘满、权限不对都可能写不进），
        但也不吞得无声无息 —— 状态栏提一句，用户知道「这步没留痕」。
        """
        try:
            dev = device
            if not dev:
                sess = getattr(self, "session", None)
                dev = str(getattr(sess, "label", "") or "")
            self.audit.record(event, status, detail, dev, actor)
        except Exception as e:  # noqa: BLE001
            try:
                self.toast(f"操作日志没写进去：{e}", "warn")
            except Exception:  # noqa: BLE001
                pass

    def toast(self, text: str, tone: str = "ok", ms: int = 3200) -> None:
        """状态栏上的临时提示（比 messagebox 轻，不打断操作）。"""
        try:
            self.status.set_state(text, tone)
        except Exception:  # noqa: BLE001
            pass
        if self._toast_job:
            try:
                self.after_cancel(self._toast_job)
            except Exception:  # noqa: BLE001
                pass
        self._toast_job = self.after(ms, lambda: self.status.set_state("就绪"))

    def _toggle_theme(self):  # noqa: D401  设置中心里也可以直接切

        U.toggle_theme()
        self.configure(bg=U.T.page)
        self.status.paint_all()

    def open_electron(self):
        """切到 Electron 版：落状态 → 起新版 → 退出自己（任何时刻只有一个窗口）。

        当前页与助手会话都写到 data/ 共用文件，新版启动后据此恢复。
        """
        page = str(getattr(self.nav, "current", "") or "")
        ok, err = uiswitch.switch_to_electron(page)
        if not ok:
            self.toast(f"切换失败：{err}", "err")
            return
        try:
            singleinstance.release(singleinstance.key_from_argv(sys.argv))
        except Exception:  # noqa: BLE001
            pass
        self.after(300, self.destroy)

    # ============================================================ 线程与队列
    def post(self, fn, *a):
        self.q.put((fn, a))

    def bg(self, fn, ok=None, err=None, allow_elev: bool = True):
        def run():
            try:
                r = fn()
                if ok:
                    self.post(ok, r)
            except NeedElevation as e:
                # 缺 sudo / enable 密码：交给主线程弹窗问一次，问到就重跑这条任务。
                # 重跑时 allow_elev=False，避免密码一直错导致无限弹窗。
                if allow_elev:
                    self.post(self._ask_elevation, e, fn, ok, err)
                else:
                    self.post(self._fail_bg, str(e), err)
            except Exception as e:  # noqa: BLE001
                tb = traceback.format_exc()
                msg = str(e) or e.__class__.__name__
                self.post(self._fail_bg, msg, err, tb)
        threading.Thread(target=run, daemon=True).start()

    def _fail_bg(self, msg, err=None, tb: str = "") -> None:
        if err:
            try:
                err(msg)
            except Exception:  # noqa: BLE001
                traceback.print_exc()
        else:
            self.status.set_state(msg, "err")
        if tb:
            self._log_raw("bad", f"[异常] {msg}\n{tb}")

    def _ask_elevation(self, exc, fn, ok, err) -> None:
        """需要提权时的唯一入口：Windows 问要不要重启到管理员，其他问密码。

        用户的要求是「不勾选 sudo 密码时，需要提权就弹窗」——
        所以密码框不预填、不落盘，用完只在内存里留到本次会话结束。
        """
        s = self.session
        if exc.kind == "uac":
            if not messagebox.askyesno(
                    "需要管理员权限",
                    f"{exc}\n\n点「是」现在弹一次 UAC 授权，通过后自动重试这项操作。\n"
                    "**程序不会重启**，当前会话不受影响。",
                    parent=self):
                self.status.set_state("需要管理员权限", "warn")
                return

            def redo():
                self.bg(fn, ok, err, allow_elev=False)

            self._elevate_now(then=redo)
            return

        if s is None or not hasattr(s, "sudo_ok"):
            self.status.set_state(str(exc), "warn")
            return

        want_enable = exc.kind == "enable"
        data = forms.FormDialog.open(
            self,
            "进入特权模式" if want_enable else "需要 sudo 密码",
            [{"key": "pw",
              "label": "enable 密码" if want_enable else "sudo 密码",
              "kind": "password", "required": True, "width": 26,
              "hint": "只在内存里用到本次会话结束，不写进档案"}],
            subtitle=f"{exc}\n目标：{exc.target or '当前会话'}",
            submit="提权并继续")
        if not data:
            self.status.set_state("已取消提权", "warn")
            return
        pw = str(data.get("pw") or "")

        def work():
            return bool(s.sudo_ok(pw))

        def done(good):
            if good:
                self._log_raw("ok", "[提权] 密码通过，重试刚才的操作\n")
                self.bg(fn, ok=ok, err=err, allow_elev=False)
            else:
                self._log_raw("bad", "[提权] 密码没通过\n")
                messagebox.showwarning("提权失败", "密码没通过，操作已取消。",
                                       parent=self)
                self.status.set_state("提权失败", "warn")

        self.bg(work, ok=done,
                err=lambda m: self.status.set_state(m, "err"),
                allow_elev=False)

    def _safe_ask_sudo(self, s, slot=None, why="", attempt=0) -> None:
        """after 调度的薄壳：窗口在 120ms 内被关掉时别抛 TclError 出来。"""
        try:
            self._ask_sudo_after_connect(s, slot, why, attempt)
        except tk.TclError:
            pass

    def _ask_sudo_after_connect(self, s, slot=None, why="", attempt=0) -> None:
        """勾了「连接后自动提权」但密码留空 —— 连上之后问一次。

        为什么不在连接前问：
          · 连之前不知道对方是交换机（问 enable 密码）还是服务器（问 sudo）；
          · 也不知道它是不是免密 sudo（群晖 administrators 默认 NOPASSWD），
            免密的机器根本不该弹窗。
        所以顺序固定在：连上 → 探测出系统 → 免密试一次 → 真要密码才问。

        用户的原话是「不勾选 sudo 密码时，需要提权就弹窗」，界面上那句提示
        写的是「留空表示每次现问」—— 以前这条路径根本没实现，勾了提权、
        密码留空，结果只是状态栏一句「未提权：缺密码」。
        """
        if not self._alive or s is None:
            return
        try:
            if s is not self.session:
                return          # 期间又连了别的设备，这次弹窗已经没意义
        except Exception:  # noqa: BLE001
            return
        retry = bool(why)
        data = forms.FormDialog.open(
            self, "sudo 密码没通过" if retry else "需要 sudo 密码",
            [{"key": "pw", "label": "sudo 密码", "kind": "password",
              "required": True, "width": 26,
              "hint": ("档案里存的那个被拒了，输现在能用的那个"
                       if retry else
                       "这条档案没存密码，勾了「连接后自动提权」就得问一次")},
             # 「重新输一次」和「存下来」是一件事的两半：用户愿意再输一遍，
             # 就是不想下次还输。放在同一个框里勾，比让他回头去档案页改省事。
             {"key": "save", "kind": "check",
              "label": "把这条密码存进档案，下次不用再输",
              "default": True}],
            subtitle=(f"目标：{s.user}@{s.host}\n"
                      + (f"刚才失败：{str(why)[:120]}\n" if retry else "")
                      + "注意：有些系统（飞牛OS / 部分 NAS）sudo 要的是 root 密码，"
                        "不是你的登录密码 —— 两个都可以试。\n"
                        "密码只在内存里用到本次会话结束；勾了保存才写进档案。"),
            submit="提权")
        if not data:
            self.status.set_state("已连接（未提权）", "warn")
            self._log_raw("warn", "[提权] 取消了密码输入，本次以普通用户运行\n")
            return
        pw = str(data.get("pw") or "")

        def work():
            try:
                got = bool(s.elevate_root(pw))
            except Exception as e:  # noqa: BLE001
                return False, str(e)
            if not got:
                return False, (getattr(s, "elev_msg", "") or "密码没通过")
            try:
                return s.verify_root()
            except Exception as e:  # noqa: BLE001
                return False, str(e)

        def done(res):
            good, detail = res
            if not good:
                self._log_raw("bad", f"[提权] 没成功：{detail}\n")
                # 状态栏那一格很窄，只放结论（「密码不对」），原文留给弹窗和日志。
                short = str(detail).split("（")[0].strip()[:30] or "原因不明"
                self.status.set_state(f"已连接（提权未生效：{short}）", "warn")
                # 输错了再问一次，但只问一次：连续试错会被 passwd_tries /
                # faillock / fail2ban 计数，问到第三遍就不是帮忙，是害人。
                if attempt < 1 and _sudo_pw_maybe_wrong(detail):
                    self._log_raw("warn", "[提权] 第 1 次没通过，再问一次"
                                          "（两次都不过就停，避免把账号试锁）\n")
                    self.after(200, lambda: self._safe_ask_sudo(
                        s, slot, f"{detail}", attempt + 1))
                    return
                messagebox.showwarning(
                    "sudo 密码两次都没通过",
                    f"最后一次的原文：{detail}\n\n"
                    "已经停手了 —— 重复试错会被 passwd_tries / faillock 记账，"
                    "再试可能把账号锁住。请认真核对下面几件：\n\n"
                    "· 飞牛OS / 部分 NAS 的 sudo 要的是 root 密码，不是登录密码；\n"
                    "· 账户密码改过的话，档案里存的那条就是旧的；\n"
                    "· 用 ssh 进去手敲一次 sudo -i，看清它到底问的是谁的密码；\n"
                    "· 确认在不在 sudoers：`sudo -l`（会被拒就是不在）。\n\n"
                    "核对完在「主机管理」里把这条档案的 sudo 密码改对，再连接一次。",
                    parent=self)
                return
            label = {"sudo-i": "sudo -i", "percmd": "逐条 sudo",
                     "root": "root 登录"}.get(
                         getattr(s, "elev_method", ""), "root 权限")
            if slot is not None:
                slot.elev = label
            self._log_raw("ok", f"[提权] 已生效（{label}），并已实测 `id -u` = 0 "
                                 f"—— 终端里敲的命令与页面操作都以 root 身份执行\n")
            self.status.set_state(f"已连接（root · {label}）", "ok")
            self._term_elev_note()
            # 弹框里勾了「存进档案」就落盘。主表单那颗「保存」也算数 ——
            # 两处都是用户在界面上明确表达过「记住它」。
            if data.get("save") or self.v_save_sudo.get():
                self.v_sudopw.set(pw)
                if self.v_prof.get().strip():
                    self._autosave_creds()
                    self._log_raw("ok", "[提权] 这条密码已写进档案，下次连接直接用\n")

        self.bg(work, ok=done,
                err=lambda m: self.status.set_state(m, "err"),
                allow_elev=False)

    def _drain(self):
        if not self._alive:
            return
        try:
            while True:
                fn, a = self.q.get_nowait()
                try:
                    fn(*a)
                except Exception:  # noqa: BLE001
                    traceback.print_exc()
        except queue.Empty:
            pass
        if not self._alive:
            return
        try:
            self._drain_after = self.after(80, self._drain)
        except tk.TclError:
            self._drain_after = None

    # ============================================================ 日志
    # 脱敏规则统一放在 core/redact.py：日志、工具输出、系统信息、终端、
    # VPN 控制台共用一套，避免加一个面板就漏一个出口。
    SCRUB = redact.PEM

    def _scrub(self, text: str) -> str:
        return redact.scrub(text)

    def _log_raw(self, kind: str, text: str) -> None:
        """留一份内存流水（诊断、导出时用）。

        界面上不再有第二份「命令日志」面板 —— 能查的地方只有「日志管理」，
        两边都摆一份只会让人纠结去哪看。这里只是留底。
        """
        self.log_model.add(kind, text)

    def _audit_command(self, cmd: str, rc: int, out: str, err: str,
                       ms: int, by_api: bool = False,
                       device: str = "") -> None:
        """把一条命令执行记进操作审计（「日志管理」页读的就是它）。

        用户的要求是「日志里能看到执行了什么命令、输出了什么」，同时
        「涉及输入密码、口令的不要显示」。所以这里三件事必须做：

          1. 命令过 scrub_cmd：sshpass -p、mysql -pXXX、curl -u 用户:口令、
             URL 内嵌凭据、echo 口令 | sudo -S 全都打成 ******；
          2. 输出过 scrub：私钥正文整块换成一行说明，内容不上日志；
          3. 输出截断到 4000 字：一条几兆的记录会把日志页拖垮，
             定位问题也用不着那么多。

        by_api=True 表示这条命令是智能体通过本地 API 跑的：事件名用
        `ai.command`（分类「AI」），执行者是「智能体」而不是「用户」。
        混在一起的话，事后根本分不清那次改动是人点出来的还是模型跑出来的。
        """
        safe_cmd = redact.scrub_cmd(cmd or "")
        body = self._scrub(out or "")
        errs = self._scrub(err or "")
        detail = f"$ {safe_cmd}\nrc={rc} · {ms} ms"
        if body.strip():
            detail += "\n" + body[:4000]
            if len(body) > 4000:
                detail += "\n…（输出共 %d 字，已截断）" % len(body)
        if errs.strip():
            detail += "\n[stderr] " + errs[:1000]
        # 状态只能是 ok / fail / warn / info（audit.STATUS 里就这四个，
        # 传别的会被默默归一成 info —— 失败的命令就看不出来了）
        self._audit("ai.command" if by_api else "terminal.command",
                    "fail" if rc != 0 else "ok", detail,
                    device=device,
                    actor="智能体" if by_api else "用户")

    def _trace_cmd(self, display, rc, out, err, ms, device=""):
        cmd = str(display or "")
        # 会话池给智能体跑的每条命令都带这个前缀（见 api/pool.py::_trace）。
        # 有它才分得清「人敲的」和「智能体跑的」—— 审计里连 actor 都不一样。
        by_api = cmd.startswith(API_CMD_TAG)
        shown = cmd

        def render():
            self._log_raw("meta", time.strftime("[%H:%M:%S] "))
            self._log_raw("ok" if rc == 0 else "bad", f"rc={rc}  {ms}ms\n")
            self._log_raw("cmd", "$ " + redact.scrub_cmd(shown) + "\n")
            o, e = self._scrub(out), self._scrub(err)
            if o.strip():
                self._log_raw("out", o if o.endswith("\n") else o + "\n")
            if e.strip():
                self._log_raw("bad", e if e.endswith("\n") else e + "\n")
            self._log_raw("meta", "\n")
            # 落一条操作审计 —— 运维工具跑的每条命令都会出现在「日志管理」里
            self._audit_command(cmd, rc, out, err, ms, by_api=by_api,
                                device=device)
            # 终端开着就把同一条记录也送过去（终端自己敲的命令会被它标记跳过）
            # device 一定要带上：多开终端时按设备投递，不能串到别的那台的窗口里
            self._term_feed(shown, rc, out, err, ms, device=device)
        self.post(render)

    # ============================================================ 采样
    def _start_sampler(self):
        def tick():
            # 会话可能是半拆状态（关闭中 / 传输层已断），这里探活失败不该让
            # 状态栏定时器每秒抛一次异常刷屏。
            try:
                need = (not self._sampling and self.session is not None
                        and bool(getattr(self.session, "alive", False))
                        and self.sampler is not None)
            except Exception:  # noqa: BLE001
                need = False
            if need:
                self._sampling = True

                def work():
                    try:
                        s = self.sampler.sample(timeout=12)
                    except Exception as e:  # noqa: BLE001
                        from core.metrics import Sample
                        s = Sample(ok=False, error=str(e))
                    self.post(self._on_sample, s)
                threading.Thread(target=work, daemon=True).start()
            if not self._alive:
                return
            try:
                self._sample_after = self.after(SAMPLE_MS, tick)
            except tk.TclError:
                self._sample_after = None
        self._sample_after = self.after(600, tick)

    def _on_sample(self, s):
        self._sampling = False
        if self.sampler:
            self.status.update_sample(s, list(self.sampler.cpu_hist))
            if not s.ok and s.error:
                self.status.set_state(s.error[:80], "err")

    # ============================================================ 连接
    # 「目标系统」下拉的选项：值 → 显示。提权方式由它决定。
    # 目标系统可选值的唯一来源在 core/hosts.OS_PICK（主机表单也用它）
    OS_UI = list(hosts_core.OS_PICK)

    def _sync_ostype_ui(self) -> None:
        """把 v_ostype 的值反映到下拉框上（档案里存的是 key，界面显示中文）。"""
        cb = getattr(self, "cb_ostype", None)
        var = getattr(self, "v_ostype", None)
        if cb is None or var is None:
            return
        try:
            key = str(var.get() or "")
        except tk.TclError:
            return
        try:
            cb.set(dict(self.OS_UI).get(key, self.OS_UI[0][1]))
        except tk.TclError:
            pass

    def _build_conn(self, pg):
        pg.columnconfigure(0, weight=1)
        pg.rowconfigure(2, weight=1)

        # ---- 会话
        c = U.Card(pg, title="会话", hint="SSH / Telnet / COM / ADB / HDC / 本机")
        c.grid(row=0, column=0, sticky="we")
        b = c.body

        self.v_proto = tk.StringVar(value="ssh")
        r = U.wframe(b, "card")
        r.pack(fill="x")
        # 六种连接方式：三种远程协议 + console 串口 + 两个调试桥 + 本机
        for val, label in hosts_core.PROTO_PICK:
            ttk.Radiobutton(r, text=label.split("（")[0], value=val,
                            variable=self.v_proto,
                            style="Card.TRadiobutton",
                            command=self._proto_changed).pack(
                side="left", padx=(0, 13))

        # 目标系统：决定提权问的是 sudo 密码、enable 密码，还是根本不用密码。
        # 默认「自动」—— 连上后 detect() 会把真实系统写进档案，下次打开就是准的。
        self.v_ostype = tk.StringVar(value="")
        self.row_ostype = U.wframe(b, "card")
        self.row_ostype.pack(fill="x", pady=(8, 0))
        U.wlabel(self.row_ostype, "目标", "card", U.FONT_S).pack(side="left")
        _OS_KEY = {lab: k for k, lab in self.OS_UI}
        self.cb_ostype = ttk.Combobox(
            self.row_ostype, state="readonly", width=18, font=U.FONT_S,
            values=[lab for _, lab in self.OS_UI])
        self.cb_ostype.pack(side="left", padx=(8, 0))
        self._sync_ostype_ui()

        def _os_pick(_e=None, c=self.cb_ostype):
            try:
                self.v_ostype.set(_OS_KEY.get(c.get(), ""))
            except tk.TclError:
                return
            self._rebuild_elevation()

        self.cb_ostype.bind("<<ComboboxSelected>>", _os_pick)
        U.wlabel(self.row_ostype, "提权那一块跟着它变", "dim", U.FONT_XS).pack(
            side="left", padx=(10, 0))

        self.v_prof = tk.StringVar()
        # 每个口令各自一个「保存」开关：只勾私钥口令就只存私钥口令，
        # 不再用一个总开关去猜要存哪几项。
        self.v_save_keypw = tk.BooleanVar(value=False)
        self.v_save_pw = tk.BooleanVar(value=False)
        self.v_save_sudo = tk.BooleanVar(value=False)
        self.v_remember = tk.BooleanVar(value=False)   # 上面三项的汇总，只读
        self.v_host = tk.StringVar(value="192.168.3.12")
        self.v_port = tk.StringVar(value="22")
        self.v_user = tk.StringVar(value="")
        self.v_mode = tk.StringVar(value="key")
        self.v_key = tk.StringVar()
        self.v_keypw = tk.StringVar()
        self.v_pw = tk.StringVar()
        self.v_sudopw = tk.StringVar()
        # ---- 新增连接方式（v1.0.33）
        # COM：串口名 + 线路参数；ADB / HDC：组件来源 + 设备序列号
        self.v_com_port = tk.StringVar(value="COM1")
        self.v_baud = tk.StringVar(value="115200")
        self.v_databits = tk.StringVar(value="8")
        self.v_parity = tk.StringVar(value="none")
        self.v_stopbits = tk.StringVar(value="1")
        self.v_flow = tk.StringVar(value="none")
        self.v_tool_src = tk.StringVar(value="auto")
        self.v_device = tk.StringVar(value="")

        # 档案
        rowp = U.wframe(b, "card")
        self.row_prof = rowp
        rowp.pack(fill="x", pady=(10, 0))
        U.wlabel(rowp, "档案", "card", U.FONT_S).pack(side="left")
        self.cb_prof = ttk.Combobox(rowp, textvariable=self.v_prof,
                                    state="readonly", width=20)
        self.cb_prof.pack(side="left", padx=(8, 6))
        self.cb_prof.bind("<<ComboboxSelected>>", self._on_profile_pick)
        U.RoundButton(rowp, "保存", self._profile_save, variant="secondary",
                      font=U.FONT_S, height=27, padx=11).pack(side="left")
        U.RoundButton(rowp, "删除", self._profile_delete, variant="danger",
                      font=U.FONT_S, height=27, padx=11).pack(side="left", padx=5)
        U.RoundButton(rowp, "导入 ssh config", self._profile_import, variant="ghost",
                      font=U.FONT_S, height=27, padx=9).pack(side="right")

        # 地址行
        row = U.wframe(b, "card")
        self.row_addr = row
        row.pack(fill="x", pady=(9, 0))
        row.columnconfigure(1, weight=1)
        self.lbl_addr = U.wlabel(row, "地址", "card", U.FONT_S)
        self.lbl_addr.grid(row=0, column=0, sticky="w")
        self.e_host = ttk.Entry(row, textvariable=self.v_host)
        self.e_host.grid(row=0, column=1, sticky="we", padx=(10, 8))
        self.lbl_port = U.wlabel(row, "端口", "card", U.FONT_S)
        self.lbl_port.grid(row=0, column=2, sticky="w")
        self.e_port = ttk.Entry(row, textvariable=self.v_port, width=7)
        self.e_port.grid(row=0, column=3, sticky="w", padx=(8, 0))
        self.lbl_user = U.wlabel(row, "用户", "card", U.FONT_S)
        self.lbl_user.grid(row=1, column=0, sticky="w", pady=(7, 0))
        self.e_user = ttk.Entry(row, textvariable=self.v_user)
        self.e_user.grid(row=1, column=1, columnspan=3, sticky="we",
                         padx=(10, 0), pady=(7, 0))

        # ---- COM（console）参数：串口名 + 线路参数
        self.row_com = U.wframe(b, "card")
        rc = self.row_com
        rc.columnconfigure(1, weight=1)
        U.wlabel(rc, "串口", "card", U.FONT_S).grid(row=0, column=0, sticky="w")
        # 串口做成下拉：检测到的口直接点。仍允许直接敲 —— 设备没插、
        # 驱动没装、或者想先配好档案再插线，都得填得进去。
        self.cb_com = ttk.Combobox(rc, textvariable=self.v_com_port, width=26,
                                   state="normal", font=U.FONT_S)
        self.cb_com.grid(row=0, column=1, sticky="w", padx=(10, 6))
        U.RoundButton(rc, "刷新", self._com_scan, variant="secondary",
                      font=U.FONT_S, height=27, padx=10).grid(
            row=0, column=2, sticky="w")
        U.wlabel(rc, "波特率", "card", U.FONT_S).grid(
            row=0, column=3, sticky="w", padx=(22, 0))
        self.cb_baud = ttk.Combobox(
            rc, textvariable=self.v_baud, state="readonly", width=9,
            values=[str(x) for x in serial_core.BAUDS], font=U.FONT_S)
        self.cb_baud.grid(row=0, column=4, sticky="w", padx=(8, 0))
        U.wlabel(rc, "数据位", "card", U.FONT_S).grid(
            row=1, column=0, sticky="w", pady=(7, 0))
        ttk.Combobox(rc, textvariable=self.v_databits, state="readonly", width=5,
                     values=[str(x) for x in serial_core.DATABITS],
                     font=U.FONT_S).grid(row=1, column=1, sticky="w",
                                         pady=(7, 0))
        U.wlabel(rc, "校验", "card", U.FONT_S).grid(
            row=1, column=2, sticky="w", padx=(10, 0), pady=(7, 0))
        self.cb_parity = ttk.Combobox(
            rc, textvariable=self.v_parity, state="readonly", width=10,
            font=U.FONT_S, values=["none", "even", "odd", "mark", "space"])
        self.cb_parity.grid(row=1, column=3, sticky="w", padx=(8, 0), pady=(7, 0))
        U.wlabel(rc, "停止位", "card", U.FONT_S).grid(
            row=1, column=4, sticky="w", padx=(10, 0), pady=(7, 0))
        ttk.Combobox(rc, textvariable=self.v_stopbits, state="readonly", width=4,
                     values=list(serial_core.STOPBITS), font=U.FONT_S).grid(
            row=1, column=5, sticky="w", padx=(8, 0), pady=(7, 0))
        U.wlabel(rc, "流控", "card", U.FONT_S).grid(
            row=2, column=0, sticky="w", pady=(7, 0))
        self.cb_flow = ttk.Combobox(
            rc, textvariable=self.v_flow, state="readonly", width=12,
            font=U.FONT_S, values=["none", "rtscts", "xonxoff"])
        self.cb_flow.grid(row=2, column=1, columnspan=2, sticky="w",
                          padx=(0, 0), pady=(7, 0))
        self.lbl_com_hint = U.wlabel(rc, "", "dim", U.FONT_XS, justify="left")
        self.lbl_com_hint.grid(row=3, column=0, columnspan=6, sticky="w",
                               pady=(6, 0))

        # ---- ADB / HDC 参数：组件来源 + 设备序列号
        self.row_dbg = U.wframe(b, "card")
        rd = self.row_dbg
        rd.columnconfigure(1, weight=1)
        U.wlabel(rd, "组件", "card", U.FONT_S).grid(row=0, column=0, sticky="w")
        self._tool_src_ui = [(v, l) for v, l in
                             (("auto", "自动（环境变量优先，找不到用内置）"),
                              ("env", "环境变量（PATH）"),
                              ("bundled", "内置组件（应用目录 bin）"))]
        self._tool_src_key = {l: v for v, l in self._tool_src_ui}
        self.cb_tool_src = ttk.Combobox(
            rd, state="readonly", width=40, font=U.FONT_S,
            values=[l for _, l in self._tool_src_ui])
        self.cb_tool_src.grid(row=0, column=1, sticky="w", padx=(10, 6))
        self.cb_tool_src.set(self._tool_src_ui[0][1])
        self.cb_tool_src.bind("<<ComboboxSelected>>", self._tool_src_pick)
        U.wlabel(rd, "设备", "card", U.FONT_S).grid(
            row=1, column=0, sticky="w", pady=(7, 0))
        ttk.Entry(rd, textvariable=self.v_device).grid(
            row=1, column=1, sticky="we", padx=(10, 6), pady=(7, 0))
        U.RoundButton(rd, "扫描设备…", self._dbg_scan, variant="secondary",
                      font=U.FONT_S, height=27, padx=10).grid(
            row=1, column=2, sticky="w", pady=(7, 0))
        self.lbl_dbg_hint = U.wlabel(rd, "", "dim", U.FONT_XS, justify="left")
        self.lbl_dbg_hint.grid(row=2, column=0, columnspan=3, sticky="w",
                               pady=(6, 0))

        # 认证
        self.row_auth = U.wframe(b, "card")
        self.row_auth.pack(fill="x", pady=(9, 0))
        ra = U.wframe(self.row_auth, "card")
        ra.pack(fill="x")
        ttk.Radiobutton(ra, text="私钥", value="key", variable=self.v_mode,
                        style="Card.TRadiobutton",
                        command=self._mode_changed).pack(side="left")
        ttk.Radiobutton(ra, text="登录密码", value="password", variable=self.v_mode,
                        style="Card.TRadiobutton",
                        command=self._mode_changed).pack(side="left", padx=18)

        self.row_key = U.wframe(self.row_auth, "card")
        self.row_key.pack(fill="x", pady=(7, 0))
        self.row_key.columnconfigure(0, weight=1)
        self.e_key = ttk.Entry(self.row_key, textvariable=self.v_key)
        self.e_key.grid(row=0, column=0, sticky="we")
        self.e_key.bind("<FocusOut>", lambda e: self._refresh_key_info())
        U.RoundButton(self.row_key, "浏览…", self._pick_key, variant="secondary",
                      font=U.FONT_S, height=27, padx=10).grid(row=0, column=1, padx=(6, 0))
        U.RoundButton(self.row_key, "发现 ▾", self._key_menu, variant="secondary",
                      font=U.FONT_S, height=27, padx=10).grid(row=0, column=2, padx=(6, 0))
        self.lbl_key = U.wlabel(self.row_key, "未选择私钥", "dim", U.FONT_XS,
                                justify="left")
        self.lbl_key.grid(row=1, column=0, columnspan=3, sticky="w", pady=(5, 0))

        rk = U.wframe(self.row_auth, "card")
        rk.pack(fill="x", pady=(6, 0))
        self.row_keypw = rk
        U.wlabel(rk, "私钥口令", "card", U.FONT_S).pack(side="left")
        self.e_keypw = ttk.Entry(rk, textvariable=self.v_keypw, show="*", width=18)
        self.e_keypw.pack(side="left", padx=(8, 0))
        self.v_keypw.trace_add("write", self._on_keypw_changed)
        # 「保存口令」就地放在这个框后面：勾了才在档案里留下口令，
        # 每项自己管自己，不需要滚到下面再找一个总开关。
        U.Check(rk, "保存口令", self.v_save_keypw).pack(side="left", padx=(8, 0))
        self.btn_eye = U.RoundButton(rk, "👁", self._toggle_keypw_eye,
                                     variant="ghost", font=U.FONT_S,
                                     height=24, padx=7)
        self.btn_eye.pack(side="left", padx=(2, 0))

        self.row_pw = U.wframe(self.row_auth, "card")
        self.row_pw.pack(fill="x", pady=(6, 0))
        U.wlabel(self.row_pw, "登录密码", "card", U.FONT_S).pack(side="left")
        self.e_pw = ttk.Entry(self.row_pw, textvariable=self.v_pw, show="*", width=22)
        self.e_pw.pack(side="left", padx=(8, 0))
        U.RoundButton(self.row_pw, "👁", lambda: self._toggle_eye(self.e_pw),
                      variant="ghost", font=U.FONT_S, height=24,
                      padx=7).pack(side="left", padx=(2, 0))
        U.Check(self.row_pw, "保存口令", self.v_save_pw).pack(side="left",
                                                             padx=(8, 0))

        # 提权：内容随「协议 + 本机系统」变，见 _rebuild_elevation()
        self.v_elevate = tk.BooleanVar(value=False)
        self.v_admin = tk.BooleanVar(value=False)
        # 本机 Windows 的执行外壳：auto / powershell / cmd
        self.v_shell = tk.StringVar(value="")
        self.row_elev = U.wframe(b, "card")
        self.row_elev.pack(fill="x", pady=(9, 0))
        self.elev_holder = self.row_elev

        # 凭据保存不再有总开关：每个口令框后面各有一个「保存口令」。
        # 这里只留一行说明，告诉用户勾与不勾分别会落在哪里。
        self.row_cred = U.wframe(b, "card")
        self.row_cred.pack(fill="x", pady=(9, 0))
        self.lbl_cred = U.wlabel(self.row_cred, "", "dim", U.FONT_XS, anchor="w")
        self.lbl_cred.pack(side="left")

        act = U.wframe(b, "card")
        act.pack(fill="x", pady=(11, 0))
        self.btn_connect = U.RoundButton(act, "连接并探测", self.do_connect,
                                         variant="primary", height=34, padx=20)
        self.btn_connect.pack(side="left")
        U.RoundButton(act, "断开", self._disconnect, variant="ghost",
                      height=34, padx=14).pack(side="left", padx=(8, 0))

        # 任何一项口令开关变化都重算一次提示，用户不用猜勾选框管谁
        for var in (self.v_save_keypw, self.v_save_pw, self.v_save_sudo,
                    self.v_keypw, self.v_pw, self.v_sudopw):
            var.trace_add("write", lambda *_: self._remember_synced())
        self._refresh_cred_hint()

        # ---- 设备概览
        c2 = U.Card(pg, title="设备概览", hint="连接后自动探测")
        c2.grid(row=1, column=0, sticky="we", pady=(10, 0))
        self.kv_holder = c2.body
        self._kv_empty()

        # ---- 最近输出
        c3 = U.Card(pg, title="最近输出", hint="右侧日志保留完整历史")
        c3.grid(row=2, column=0, sticky="nsew", pady=(10, 0))
        self.txt_out = tk.Text(c3.body, bg=U.T.console_bg, fg=U.T.console_fg,
                               font=U.MONO_S, bd=0, relief="flat",
                               highlightthickness=0, wrap="none",
                               padx=U.px(10), pady=U.px(8), height=8)
        self.txt_out.pack(fill="both", expand=True)
        self.txt_out.configure(state="disabled")

        self._mode_changed()
        self._rebuild_elevation()

    def _kv_empty(self):
        for w in self.kv_holder.winfo_children():
            w.destroy()
        U.wlabel(self.kv_holder, "尚未连接。填好上面几项后点「连接并探测」。",
                 "dim", U.FONT_S).pack(anchor="w")

    def _kv(self, label: str, value: str, tone: str = "card"):
        row = U.wframe(self.kv_holder, "card")
        row.pack(fill="x", pady=2)
        row.columnconfigure(1, weight=1)
        U.wlabel(row, label, "dim", U.FONT_S).grid(row=0, column=0, sticky="nw")
        role = {"ok": "ok", "err": "err", "warn": "warn", "dim": "dim"}.get(tone, "card")
        U.wlabel(row, value or "—", role, U.FONT_S, justify="left",
                 wraplength=U.px(560)).grid(row=0, column=1, sticky="w", padx=(14, 0))

    # ---------------- 交互
    def _proto_changed(self):
        """协议切换时决定「哪些行该出现」。

        六种协议不是六套界面，而是同一套表单按需显隐：
          · 本机：没有档案 / 地址 / 认证；
          · SSH：地址 + 端口 + 用户 + 认证 + 提权；
          · Telnet / COM：地址（COM 换成串口参数）+ 用户 + 登录密码 + enable；
          · ADB / HDC：地址可空（USB）+ 组件来源 + 设备序列号，没有账号密码。
        """
        proto = self.v_proto.get()
        is_local = proto == "local"
        is_com = proto == "com"
        is_dbg = proto in hosts_core.DEBUG_PROTO

        # ---- 档案行
        if is_local:
            self.row_prof.pack_forget()
        elif not self.row_prof.winfo_manager():
            self.row_prof.pack(fill="x", pady=(10, 0), before=self.row_elev)

        # ---- 目标系统：本机与调试桥都不需要（它们的系统是确定的）
        if is_local or is_dbg:
            try:
                self.row_ostype.pack_forget()
            except (AttributeError, tk.TclError):
                pass
        else:
            try:
                if not self.row_ostype.winfo_manager():
                    self.row_ostype.pack(fill="x", pady=(8, 0),
                                         before=self.row_prof)
            except (AttributeError, tk.TclError):
                pass

        # ---- 地址行：COM 只留「用户」，USB 调试只留「地址 / 端口」
        if is_local:
            self.row_addr.pack_forget()
        else:
            if not self.row_addr.winfo_manager():
                self.row_addr.pack(fill="x", pady=(9, 0), before=self.row_elev)
            show_addr = not is_com
            for w in (self.lbl_addr, self.e_host, self.lbl_port, self.e_port):
                if show_addr:
                    w.grid()
                else:
                    w.grid_remove()
            for w in (self.lbl_user, self.e_user):
                if is_dbg:
                    w.grid_remove()
                else:
                    w.grid()
            self.e_host.configure(state="disabled" if is_com else "normal")
            if not is_com:
                # 端口默认值只在「明显是上一个协议的默认」时才改，
                # 用户自己填过的端口不许被悄悄覆盖。
                cur = self.v_port.get().strip()
                want = {"telnet": "23", "ssh": "22", "adb": "5555",
                        "hdc": "8710"}.get(proto)
                if want and cur in ("", "22", "23", "5555", "8710") and cur != want:
                    self.v_port.set(want)

        # ---- COM 参数行
        if is_com:
            if not self.row_com.winfo_manager():
                self.row_com.pack(fill="x", pady=(9, 0), before=self.row_elev)
            # 每次切到 COM 都重新枚举一次：插拔线之后不用重开程序
            self._com_refresh()
        else:
            self.row_com.pack_forget()

        # ---- ADB / HDC 参数行
        if is_dbg:
            if not self.row_dbg.winfo_manager():
                self.row_dbg.pack(fill="x", pady=(9, 0), before=self.row_elev)
            self._dbg_refresh_hint()
        else:
            self.row_dbg.pack_forget()

        # ---- 认证行：只有 SSH 有「私钥 / 登录密码」二选一
        if proto == "ssh":
            if not self.row_auth.winfo_manager():
                self.row_auth.pack(fill="x", pady=(9, 0), before=self.row_elev)
            self._mode_changed()
        else:
            self.row_auth.pack_forget()

        # ---- 凭证提示：本机 Windows / 调试桥没有要输的口令
        if (is_local and sys.platform == "win32") or is_dbg:
            self.row_cred.pack_forget()
        elif not self.row_cred.winfo_manager():
            self.row_cred.pack(fill="x", pady=(9, 0))
        self._rebuild_elevation()

    # ---------------- 新连接方式的辅助交互
    def _tool_src_value(self) -> str:
        """下拉框的中文标签 → 存储值（auto / env / bundled）。"""
        try:
            label = self.cb_tool_src.get()
        except (AttributeError, tk.TclError):
            return "auto"
        return (getattr(self, "_tool_src_key", {}) or {}).get(label, "auto")

    def _tool_src_pick(self, _e=None) -> None:
        self._dbg_refresh_hint()

    def _dbg_refresh_hint(self) -> None:
        """只做「找得到吗 / 用的哪一份」，**不跑版本命令**。

        版本要起子进程（`adb version` 首次还会拉起 server），放在切协议的
        回调里会让界面卡一下；设置页有专门的「重新检测」按钮干这件事。
        """
        lbl = getattr(self, "lbl_dbg_hint", None)
        if lbl is None:
            return
        bus = self.v_proto.get()
        if bus not in hosts_core.DEBUG_PROTO:
            return
        try:
            info = devtools.resolve_tool(bus, self._tool_src_value())
            if info.get("exists"):
                where = "环境变量" if info.get("src_used") == "env" else "内置 bin"
                lbl.configure(text=f"{where}：{info['path']}",
                              fg=U.T.text_dim)
            else:
                lbl.configure(text=info.get("error", "没找到组件").splitlines()[0],
                              fg=U.T.warn)
        except Exception:  # noqa: BLE001
            pass

    def _com_refresh(self) -> int:
        """把检测到的串口填进下拉，返回检测到几个。

        只调 `list_ports()`（读注册表，毫秒级）。**别在这里加
        `port_labels()`**：它要起 PowerShell 问 WMI，实测 8 秒才超时返回
        （而且是空 dict），放进「切到 COM 就刷新」的路径里就是把界面冻住
        8 秒。下拉里只有 COM3 这样的端口名，够用。
        """
        ports = serial_core.list_ports()
        try:
            self.cb_com["values"] = ports
        except (AttributeError, tk.TclError):
            pass
        try:
            self.lbl_com_hint.configure(
                text=("已检测到串口：" + "、".join(ports)) if ports
                else "没有检测到串口（设备没插也可以手填，例如 COM3）")
        except (AttributeError, tk.TclError):
            pass
        return len(ports)

    def _com_scan(self) -> None:
        """刷新下拉（插拔线后点一下）。"""
        if self._com_refresh():
            return
        messagebox.showinfo(
            "没有检测到串口",
            "系统里没有已注册的串口。\n\n"
            "· USB 转 console 线要先装驱动（CH340 / CP210x / FTDI）；\n"
            "· 也可以直接手填串口名，例如 COM3。",
            parent=self)

    def _dbg_scan(self) -> None:
        """扫描 ADB / HDC 设备：选一台填进「设备序列号」。"""
        bus = self.v_proto.get()
        if bus not in hosts_core.DEBUG_PROTO:
            self.toast("先选 ADB 或 HDC 协议", "warn")
            return
        src = self._tool_src_value()
        self.status.set_state("正在扫描设备…")
        label = devtools.BUS[bus]["label"]

        def work():
            # 先体检：组件缺失 / 端口被占，在这里就说清楚，
            # 而不是让 `list devices` 吐一串 adb 的英文错误。
            pf = devtools.preflight(bus, src)
            if not pf["tool"]["exists"]:
                return {"error": pf["tool"]["error"]}
            if pf["conflict"]:
                return {"conflict": pf}
            return {"rows": devtools.list_devices(bus, src)}

        def ok(res):
            if res.get("error"):
                self.btn_connect.set_enabled(True)
                messagebox.showerror(f"缺少 {label} 组件", res["error"], parent=self)
                self.status.set_state("缺少调试组件", "err")
                return
            if res.get("conflict"):
                act = self._ask_port_conflict(bus, res["conflict"])
                if act == "kill":
                    okk, msg = devtools.kill_pid(res["conflict"]["owner"]["pid"])
                    self._log_raw("warn" if okk else "bad",
                                  f"[{label}] 结束占用进程：{msg}\n")
                    if okk:
                        self.after(300, self._dbg_scan)
                self.status.set_state("已取消扫描", "warn")
                return
            rows = res.get("rows") or []
            if not rows:
                self.status.set_state("没有发现设备", "warn")
                messagebox.showinfo(
                    "没有发现设备",
                    f"{label} 没列出任何设备。\n\n"
                    "· USB：确认数据线、开发者选项、USB 调试已打开；\n"
                    "· 首次连接要在设备上点「允许 USB 调试」；\n"
                    f"· 远程：先在「地址」填 IP:端口再连接。",
                    parent=self)
                return
            opts = [(str(r["serial"]),
                     f"{r['serial']}  {r.get('model') or r.get('state') or ''}".strip())
                    for r in rows]
            data = forms.FormDialog.open(
                self, f"选择 {label} 设备",
                [{"key": "serial", "label": "设备", "kind": "select",
                  "options": opts, "default": opts[0][0]}],
                subtitle=f"当前 {len(rows)} 台；选中的序列号会填进「设备序列号」")
            if data and data.get("serial"):
                self.v_device.set(str(data["serial"]))
            self.status.set_state(f"扫描到 {len(rows)} 台设备", "ok")

        def err(msg):
            self.status.set_state(f"扫描失败：{msg}", "err")
            messagebox.showerror("扫描失败", msg, parent=self)

        self.bg(work, ok=ok, err=err)

    def _mode_changed(self):
        """选私钥就只露私钥相关两行，选登录密码就只露密码一行。

        以前两行一直摆着，私钥口令框空着也显示，看着像「还有东西没填」。
        """
        use_key = self.v_mode.get() == "key"
        # 先全部收起再按当前选择依次排，顺序不会错，也不用去猜 before/after
        for w in (self.row_key, self.row_keypw, self.row_pw):
            w.pack_forget()
        if use_key:
            self.row_key.pack(fill="x", pady=(7, 0))
            self.row_keypw.pack(fill="x", pady=(6, 0))
        else:
            self.row_pw.pack(fill="x", pady=(6, 0))
        self._refresh_cred_hint()

    # ---------------- 提权区（随平台与协议变形）
    def _is_admin(self) -> bool:
        """当前能不能跑管理员命令（Windows UAC / Unix root）。

        注意「能跑」不等于「本进程是管理员」：勾了「以管理员身份运行」之后，
        命令由提权助手代跑（core/elev.py），进程权限一点没变。界面上再说
        「当前是普通用户」就是在骗人，连接时还会重复弹 UAC。
        """
        if sys.platform == "win32":
            try:
                import ctypes
                if bool(ctypes.windll.shell32.IsUserAnAdmin()):
                    return True
            except Exception:  # noqa: BLE001
                pass
            return elev.current() is not None
        try:
            return os.geteuid() == 0
        except AttributeError:
            return False

    def _admin_ready(self) -> bool:
        """已经能以管理员身份执行命令（含提权助手通道）。"""
        return self._is_admin()

    def _elevate_now(self, then=None) -> bool:
        """弹一次 UAC 拿到管理员通道，**不重启应用**。

        返回 False = 这次没拿到（用户点了否 / 被策略拦 / 助手起不来），
        `then` 不会被调用。成功时先刷新界面上「已具备管理员权限」那行、
        提示符，再执行 `then`（通常是「把刚才失败的那次操作重跑一遍」）。
        """
        if self._admin_ready():
            if then:
                then()
            return True
        self.status.set_state("正在请求管理员授权…", "warn")

        def work():
            return elev.helper().start()

        def ok(got):
            if got:
                self._apply_elev()
                self.status.set_state("已获得管理员权限", "ok")
                self._log_raw("ok", "[提权] 已通过 UAC 拿到管理员通道（未重启程序）")
                if then:
                    then()
                return
            msg = elev.helper().last_error or "没拿到管理员权限"
            self.status.set_state("需要管理员权限", "warn")
            self._log_raw("warn", f"[提权] {msg}")
            messagebox.showwarning("需要管理员权限", msg, parent=self)
            # 用户要的是「先把连接建起来」，不是卡在未连接。降级普通权限
            # 继续一次；真正需要 root 的按钮再单独提示。
            self._admin_skip_once = True
            if then:
                then()

        def failed(msg):
            self.status.set_state("需要管理员权限", "warn")
            messagebox.showerror("提权失败", msg, parent=self)
            self._admin_skip_once = True
            if then:
                then()

        self.bg(work, ok, failed, allow_elev=False)
        return True

    def _apply_elev(self) -> None:
        """把「已提权」落到当前会话与界面上。"""
        s = self.session
        if s is not None and hasattr(s, "set_helper"):
            try:
                s.set_helper(True)
            except Exception:  # noqa: BLE001
                pass
        try:
            self._rebuild_elevation()
        except Exception:  # noqa: BLE001
            pass

    def _rebuild_elevation(self) -> None:
        """Windows 本机没有 sudo，说的是 UAC；类 Unix 才是 sudo 密码。

        用户的原话：「Windows 不适用 sudo 密码，终端得有管理员权限运行的勾选；
        只有本机是 Linux 才有勾选并输入 sudo 密码，进去后自动执行 sudo -i」。
        """
        holder = getattr(self, "elev_holder", None)
        if holder is None:
            return
        for w in holder.winfo_children():
            w.destroy()
        self.e_sudopw = None
        proto = self.v_proto.get()
        local_win = proto == "local" and sys.platform == "win32"

        if local_win:
            row = U.wframe(holder, "card")
            row.pack(fill="x")
            admin = self._is_admin()
            U.Check(row, "以管理员身份运行（UAC）", self.v_admin,
                    command=self._admin_toggled).pack(side="left")
            U.wlabel(row, "已具备管理员权限" if admin else "当前是普通用户",
                     "ok" if admin else "dim", U.FONT_XS).pack(
                side="left", padx=(12, 0))
            # Windows 端还有 cmd / PowerShell 两种情况 —— 用下拉，别让人猜
            sh = U.wframe(holder, "card")
            sh.pack(fill="x", pady=(6, 0))
            U.wlabel(sh, "外壳", "card", U.FONT_S).pack(side="left")
            cb = ttk.Combobox(sh, textvariable=self.v_shell, state="readonly",
                              width=14, font=U.FONT_S,
                              values=["自动（认命令前缀）", "PowerShell", "cmd"])
            cb.pack(side="left", padx=(8, 0))
            _SHELL_UI = {"": "自动（认命令前缀）", "powershell": "PowerShell",
                         "cmd": "cmd"}
            _SHELL_KEY = {v: k for k, v in _SHELL_UI.items()}
            try:
                cb.set(_SHELL_UI.get(self.v_shell.get(), "自动（认命令前缀）"))
            except tk.TclError:
                pass

            def _shell_pick(_e=None, c=cb):
                try:
                    self.v_shell.set(_SHELL_KEY.get(c.get(), ""))
                except tk.TclError:
                    pass

            cb.bind("<<ComboboxSelected>>", _shell_pick)
            U.wlabel(holder,
                     "本机 Windows 没有 sudo：改路由 / 防火墙、终端里的提权命令，"
                     "都要整个程序以管理员身份运行。没勾选时遇到这类操作会提示你。",
                     "dim", U.FONT_XS, justify="left").pack(
                anchor="w", pady=(6, 0))
            self._refresh_cred_hint()
            return

        if proto in hosts_core.DEBUG_PROTO:
            # 调试桥上没有 sudo / enable：adb shell 是设备给的受限 shell，
            # 摆一个密码框只会让人以为填了就能改系统分区。
            row = U.wframe(holder, "card")
            row.pack(fill="x")
            U.wlabel(row, "ADB / HDC 没有 sudo / enable 这一层", "card",
                     U.FONT_S).pack(side="left")
            U.wlabel(holder,
                     "命令以设备给的 shell 用户执行（通常是 uid 2000）。"
                     "能不能改系统目录取决于设备本身是否已 root / 已开调试授权，"
                     "本程序不会去改设备权限。",
                     "dim", U.FONT_XS, justify="left").pack(anchor="w", pady=(6, 0))
            self._refresh_cred_hint()
            return

        target = hosts_core.assume_os(
            {"proto": proto, "ostype": self.v_ostype.get()},
            sys.platform == "win32")
        if target == "windows":
            # 远程 Windows：SSH 进来也没有 sudo 这回事，别摆一个用不上的密码框
            row = U.wframe(holder, "card")
            row.pack(fill="x")
            U.wlabel(row, "目标系统是 Windows：没有 sudo，也不需要 sudo 密码",
                     "card", U.FONT_S).pack(side="left")
            U.wlabel(holder,
                     "提权靠管理员账户（runas / UAC）；「以管理员身份运行」只对"
                     "本机 Windows 有意义。",
                     "dim", U.FONT_XS, justify="left").pack(anchor="w", pady=(6, 0))
            self._refresh_cred_hint()
            return

        row = U.wframe(holder, "card")
        row.pack(fill="x")
        if target == "network":
            title = "连接后自动进特权模式（enable）"
            pw_label = "enable 密码"
            hint = ("交换机 / 路由器用 enable 密码，连上就执行 enable。"
                    "不勾选也能看，写操作时才会问你要密码。"
                    "密码留空则不提权。")
        elif proto == "local":
            title = "使用 sudo 提权（进入后自动 sudo -i）"
            pw_label = "sudo 密码"
            hint = ("本机的提权就是 sudo：勾选后终端与页面操作都以 root 执行；"
                    "不勾选也能用，需要 root 时会弹窗问你要密码。"
                    "密码留空则不提权。")
        else:
            title = "使用提权（登录后自动 sudo -i）"
            pw_label = "sudo 密码"
            hint = ("勾选后在连上时真的执行一次 sudo -i 进 root，"
                    "之后终端里敲的命令都是 root；不勾选也能用，"
                    "需要提权时会弹窗问你要密码。"
                    "sudo 密码留空则先试登录密码；sudo -i 被禁用时"
                    "自动退回「每条命令套 sudo」。")
        U.Check(row, title, self.v_elevate,
                command=self._elev_toggled).pack(side="left")
        U.wlabel(row, pw_label, "card", U.FONT_S).pack(side="left", padx=(14, 8))
        self.e_sudopw = ttk.Entry(row, textvariable=self.v_sudopw, show="*",
                                  width=18)
        self.e_sudopw.pack(side="left")
        U.RoundButton(row, "👁", lambda: self._toggle_eye(self.e_sudopw),
                      variant="ghost", font=U.FONT_S, height=24,
                      padx=7).pack(side="left", padx=(2, 0))
        U.Check(row, "保存口令", self.v_save_sudo).pack(side="left", padx=(8, 0))
        U.wlabel(holder, hint, "dim", U.FONT_XS, justify="left").pack(
            anchor="w", pady=(6, 0))
        self._elev_toggled()

    def _elev_toggled(self) -> None:
        on = bool(self.v_elevate.get())
        if self.e_sudopw is not None:
            try:
                self.e_sudopw.configure(state="normal" if on else "disabled")
            except tk.TclError:
                pass
        self._refresh_cred_hint()

    def _admin_toggled(self) -> None:
        """勾上「以管理员身份运行」就当场要一次 UAC —— **不重启程序**。

        以前这里问「要不要以管理员身份重新启动」，用户点「是」之后窗口
        直接消失（新进程在 `main()` 里抢不到单实例锁就退出了），表现就是
        「点了 UAC 通过，然后闪退」。现在改成拉一个管理员助手代跑命令，
        界面、终端、已经连着的会话全都留着。
        """
        if not self.v_admin.get() or self._admin_ready():
            return
        if messagebox.askyesno(
                "需要管理员权限",
                "点「是」现在弹出 UAC 授权，通过后即可用管理员权限执行命令，\n"
                "**程序不会重启**，当前窗口和已连接的会话都保留。\n\n"
                "（选「否」也行，真正需要管理员权限时再问你一次。）",
                parent=self):
            self._elevate_now()

    def _restart_as_admin(self) -> bool:
        """兜底：整个进程以管理员身份重启（提权助手起不来时才走）。

        两个坑都在这里：
          1. `ShellExecuteW` 返回时新进程已经在跑，而老进程还要活几百毫秒 ——
             新进程在 `main()` 里抢单实例锁会失败，然后 `return` 退出，
             用户看到的就是「点完 UAC 闪退」。所以**先放锁再拉起**。
          2. 新进程带 `--elev-restart`，`main()` 那边会等锁释放而不是一撞就退。
        """
        key = singleinstance.key_from_argv(sys.argv)
        try:
            import ctypes
            args = [a for a in sys.argv[1:] if a != "--elev-restart"]
            args.append("--elev-restart")
            if getattr(sys, "frozen", False):
                exe, params = sys.executable, subprocess.list2cmdline(args)
            else:
                exe = sys.executable
                params = subprocess.list2cmdline([str(Path(sys.argv[0]).resolve())] + args)
            singleinstance.release(key)      # 必须在新进程抢锁之前
            rc = ctypes.windll.shell32.ShellExecuteW(
                None, "runas", exe, params, str(Path.cwd()), 1)
            if rc > 32:
                self.after(600, self.destroy)
                return True
            # 没起来：把锁抢回来，否则这台机器从此可以多开
            singleinstance.acquire(key)
            messagebox.showerror("提权失败", elev.shell_err(rc), parent=self)
        except Exception as e:  # noqa: BLE001
            singleinstance.acquire(key)
            messagebox.showerror("提权失败", str(e), parent=self)
        return False

    def _on_keypw_changed(self, *_):
        if self._keypw_job:
            try:
                self.after_cancel(self._keypw_job)
            except Exception:  # noqa: BLE001
                pass
        self._keypw_job = self.after(450, self._refresh_key_info)

    # ---------------- 凭据保存
    def _toggle_eye(self, entry) -> None:
        """口令框的显示/隐藏。输错了看不见是最常见的「存不上」误判来源。"""
        try:
            entry.configure(show="" if entry.cget("show") else "*")
        except tk.TclError:
            pass

    def _toggle_keypw_eye(self) -> None:
        self._toggle_eye(self.e_keypw)

    def _remember_changed(self, *_):
        self._refresh_cred_hint()

    def _remember_synced(self, *_):
        """三个分项开关汇总成 v_remember（老代码与档案格式还在用它）。"""
        try:
            any_save = bool(self.v_save_keypw.get() or self.v_save_pw.get()
                            or self.v_save_sudo.get())
            if bool(self.v_remember.get()) != any_save:
                self.v_remember.set(any_save)
        except tk.TclError:
            pass
        self._refresh_cred_hint()

    def _refresh_cred_hint(self) -> None:
        """只说清「勾了的项会在点保存时落盘」，不再代替用户做决定。"""
        lbl = getattr(self, "lbl_cred", None)
        if lbl is None:
            return
        try:
            keep = []
            proto = self.v_proto.get()
            if self.v_save_keypw.get() and self.v_mode.get() == "key":
                keep.append("私钥口令")
            if self.v_save_pw.get() and self.v_mode.get() == "password":
                keep.append("登录密码")
            if self.v_save_sudo.get():
                target = hosts_core.assume_os(
                    {"proto": proto, "ostype": self.v_ostype.get()},
                    sys.platform == "win32")
                keep.append("enable 密码" if target == "network" else "sudo 密码")
            if not keep:
                lbl.configure(text="未勾选「保存口令」· 口令只留在本次运行的内存里",
                              fg=U.T.text_mute)
                return
            lbl.configure(text="将加密保存：" + "、".join(keep), fg=U.T.ok)
        except tk.TclError:
            pass

    def _pick_key(self):
        from tkinter import filedialog
        p = filedialog.askopenfilename(
            title="选择 SSH 私钥", parent=self,
            filetypes=[("私钥文件", "id_* *.pem *.key *"), ("所有文件", "*.*")])
        if p:
            self.v_key.set(norm_path(p))
            self._refresh_key_info()

    def _key_menu(self):
        keys = discover_keys()
        if not keys:
            return messagebox.showinfo("没有发现私钥",
                                       "在 ~/.ssh 下没找到可用的私钥文件，请用「浏览…」手动选择。",
                                       parent=self)
        m = tk.Menu(self, tearoff=0)
        for k in keys[:18]:
            m.add_command(label=f"{k['name']}    ({k['dir']})",
                          command=lambda p=k["path"]: self._use_key(p))
        m.tk_popup(self.winfo_pointerx(), self.winfo_pointery())

    def _use_key(self, path: str):
        self.v_key.set(norm_path(path))
        self._refresh_key_info()

    def _refresh_key_info(self):
        self._keypw_job = None
        path = norm_path(self.v_key.get())
        if not path:
            self.lbl_key.configure(text="未选择私钥", fg=U.T.text_mute)
            return
        self.lbl_key.configure(text="正在读取密钥信息…", fg=U.T.text_mute)
        pp = self.v_keypw.get() or None

        def done(info):
            if not info.get("ok"):
                if info.get("format") == "ppk":
                    self.lbl_key.configure(
                        text="⚠ PuTTY .ppk 无法直接读取 —— 用 PuTTYgen 导出 OpenSSH 私钥",
                        fg=U.T.err)
                elif info.get("encrypted") and not pp:
                    self.lbl_key.configure(text="🔑 " + info.get("error", ""),
                                           fg=U.T.warn)
                else:
                    self.lbl_key.configure(text="⚠ " + info.get("error", "无法读取"),
                                           fg=U.T.err)
                return
            txt = (f"{info['type']} {info['bits']} 位 · {info['fingerprint']}"
                   + ("  🔒 带口令" if info.get("encrypted") else ""))
            self.lbl_key.configure(text=txt, fg=U.T.text_dim)

        self.bg(lambda: inspect_key(path, pp), ok=done,
                err=lambda m: self.lbl_key.configure(text="⚠ " + m, fg=U.T.err))

    # ---------------- 档案
    def _collect_profile(self) -> dict:
        proto = self.v_proto.get()
        p = {
            "name": self.v_prof.get().strip(),
            "host": self.v_host.get().strip(),
            "port": self.v_port.get().strip() or (
                "8710" if proto == "hdc" else ("5555" if proto == "adb" else "22")),
            "user": self.v_user.get().strip(),
            "auth": self.v_mode.get(),
            "key_path": norm_path(self.v_key.get()),
            "remember": bool(self.v_remember.get()),
            "proto": proto,
            "ostype": str(self.v_ostype.get() or ""),
            # ---- COM / ADB / HDC（v1.0.33）
            "com_port": self.v_com_port.get().strip(),
            "baud": self.v_baud.get().strip(),
            "databits": self.v_databits.get().strip(),
            "parity": self.v_parity.get().strip(),
            "stopbits": self.v_stopbits.get().strip(),
            "flow": self.v_flow.get().strip(),
            "device_id": self.v_device.get().strip(),
            "tool_src": self._tool_src_value() if proto in hosts_core.DEBUG_PROTO else "",
        }
        # 提权那两个开关按**目标系统**存：Linux 有 sudo、交换机有 enable、
        # Windows 两者都没有（它要的是 UAC）。不这么分的话，一条远程档案
        # 拿到本机 Windows 上打开就会冒出一个用不上的 sudo 密码框。
        target = hosts_core.assume_os(p, sys.platform == "win32")
        p["sudo"] = (bool(self.v_elevate.get())
                     if (hosts_core.is_unix(target) or target == "network")
                     else False)
        p["elevate"] = bool(self.v_admin.get()) if target == "windows" else False
        p["shell"] = str(self.v_shell.get() or "") if p["proto"] == "local" else ""
        # 每一项单独决定存不存：勾了私钥口令就只存私钥口令，
        # 别把一个没勾的口令也顺手写进文件。
        if self.v_save_pw.get():
            p["password"] = self.v_pw.get()
        if self.v_save_keypw.get():
            p["key_passphrase"] = self.v_keypw.get()
        if self.v_save_sudo.get():
            p["sudo_password"] = self.v_sudopw.get()
        return p

    def _refresh_profile_list(self):
        names = self.profiles.names()
        self.cb_prof["values"] = names
        if self.v_prof.get() not in names:
            self.v_prof.set("")

    def _apply_profile(self, p: dict):
        self.v_prof.set(p.get("name", ""))
        self.v_host.set(p.get("host", ""))
        self.v_port.set(p.get("port", "22") or "22")
        self.v_user.set(p.get("user", ""))
        auth = p.get("auth", "key")
        self.v_mode.set(auth if auth in ("key", "password") else "key")
        self._mode_changed()
        self.v_ostype.set(hosts_core.os_of(p))
        self._sync_ostype_ui()
        self.v_key.set(norm_path(p.get("key_path")))
        self.v_keypw.set(p.get("key_passphrase", "") or "")
        self.v_pw.set(p.get("password", "") or "")
        self.v_sudopw.set(p.get("sudo_password", "") or "")
        # 本机档案里的两套提权（Linux sudo / Windows UAC）与外壳。
        # 自动提权勾只认 `sudo` 这一项：sudo_password 是独立存的口令，
        # 按需操作（Docker / 防火墙）也要用它，不代表「连上就 sudo -i」。
        # 以前写成 `sudo or sudo_password`：用户在表单里关掉 sudo 保存后，
        # 密码还在，再从清单连接时这里又把勾打上，于是「关掉无效」。
        self.v_elevate.set(bool(p.get("sudo")))
        self.v_admin.set(bool(p.get("elevate")))
        self.v_shell.set(str(p.get("shell") or ""))
        # 新增连接方式（v1.0.33）
        self.v_com_port.set(str(p.get("com_port") or "COM1"))
        self.v_baud.set(str(p.get("baud") or "115200"))
        self.v_databits.set(str(p.get("databits") or "8"))
        self.v_parity.set(str(p.get("parity") or "none"))
        self.v_stopbits.set(str(p.get("stopbits") or "1"))
        self.v_flow.set(str(p.get("flow") or "none"))
        self.v_device.set(str(p.get("device_id") or ""))
        src = str(p.get("tool_src") or "")
        if not src:
            # 档案里没写就跟随设置中心的默认值（用户可全局切「内置组件」）
            try:
                src = str(self.settings.data.get("debug_src") or "auto")
            except Exception:  # noqa: BLE001
                src = "auto"
        self.v_tool_src.set(devtools.norm_src(src))
        try:
            self.cb_tool_src.set(
                dict((v, l) for v, l in getattr(self, "_tool_src_ui", [])).get(
                    self.v_tool_src.get(), ""))
        except (AttributeError, tk.TclError):
            pass
        # 档案里真存了哪几项，就把对应开关打开，界面上如实反映
        self.v_save_keypw.set(bool(p.get("key_passphrase")))
        self.v_save_pw.set(bool(p.get("password")))
        self.v_save_sudo.set(bool(p.get("sudo_password")))
        self._remember_synced()
        self._mode_changed()
        if self.v_key.get():
            self._refresh_key_info()
        else:
            self.lbl_key.configure(text="未选择私钥", fg=U.T.text_mute)
        self._refresh_cred_hint()

    def _on_profile_pick(self, _e=None):
        p = self.profiles.get(self.v_prof.get())
        if p:
            self._apply_profile(p)

    def _profile_save(self, quiet: bool = False) -> bool:
        name = self.v_prof.get().strip()
        if not name:
            if quiet:
                return False
            from tkinter import simpledialog
            name = simpledialog.askstring("保存档案", "档案名：", parent=self) or ""
            if not name:
                return False
            self.v_prof.set(name)
        rec = self._collect_profile()
        try:
            self.profiles.upsert(rec)
        except ValueError as e:
            if quiet:
                return False
            messagebox.showwarning("无法保存", str(e), parent=self)
            return False
        self._refresh_profile_list()
        self._refresh_cred_hint()
        if rec.get("remember"):
            kept = [n for n, k in (("私钥口令", "key_passphrase"),
                                   ("登录密码", "password"),
                                   ("sudo 密码", "sudo_password"))
                    if rec.get(k)]
            tail = f" · 已加密保存 {'、'.join(kept)}" if kept else " · 未填口令"
            self.status.set_state(f"档案已保存：{name}{tail}", "ok")
        else:
            self.status.set_state(
                f"档案已保存：{name} · 未勾「记住凭据」，口令没有落盘", "warn")
        return True

    def _autosave_creds(self) -> None:
        """连接成功后静默落盘凭据。

        档案名为空时用 `user@host` 造一个 —— 用户勾了「记住凭据」，
        意思就是「下次别再问我」，不该因为没有档案名而失败。
        """
        name = self.v_prof.get().strip()
        if not name:
            host = self.v_host.get().strip()
            user = self.v_user.get().strip()
            if not host:
                return
            name = f"{user}@{host}" if user else host
            self.v_prof.set(name)
            try:
                self.cb_prof["values"] = self.profiles.names() + [name]
            except tk.TclError:
                pass
        try:
            self.profiles.upsert(self._collect_profile())
        except ValueError:
            return
        self._refresh_profile_list()
        self.v_prof.set(name)
        kept = [n for n, k in (("私钥口令", "key_passphrase"),
                               ("登录密码", "password"),
                               ("sudo 密码", "sudo_password"))
                if self._collect_profile().get(k)]
        if kept:
            self.toast(f"凭据已加密保存到档案「{name}」：{'、'.join(kept)}", "ok")

    def _profile_delete(self):
        name = self.v_prof.get().strip()
        if not name:
            return
        if not messagebox.askyesno("删除档案", f"删除「{name}」？", parent=self):
            return
        self.profiles.remove(name)
        self._refresh_profile_list()
        self.status.set_state("档案已删除")

    def _profile_import(self):
        added, skipped = self.profiles.import_from_ssh_config()
        self._refresh_profile_list()
        messagebox.showinfo("导入完成",
                            f"新增 {added} 个，跳过 {skipped} 个（同名已存在）。",
                            parent=self)

    def _load_last_profile(self):
        try:
            names = self.profiles.names()
            self.cb_prof["values"] = names
            last = self.profiles.last
            if last and last in names:
                self.v_prof.set(last)
                self._apply_profile(self.profiles.get(last))
            elif names:
                self.v_prof.set(names[0])
                self._apply_profile(self.profiles.get(names[0]))
        except Exception:  # noqa: BLE001
            pass

    # ---------------- 连接动作
    def _ask_keypw_then_retry(self, spec, tries: int = 0,
                              why: str = "") -> None:
        """私钥口令解不开 → 让用户重输，再连一次；手工输满两次就停手。

        为什么不让用户在档案表单里改：那份表单已经关掉了，他输入的其它内容
        全丢；而且「口令错」和「地址写错」不是一回事，没必要一起重来。

        为什么两次就停：私钥认证失败在 sshd 侧也算失败次数，
        `MaxAuthTries` 与 fail2ban 都会记账，连着刷会被封 IP —— 那比连不上
        更难解释。所以到点必须停，并告诉人该核对什么。
        """
        name = Path(spec.key_path).name if spec.key_path else "私钥"
        # 同一把私钥在别的档案里能解开 → 直接点名该抄哪一条。
        # 不点名的话人只会看到「口令不对」，然后去重新生成密钥（没用）。
        owner = passphrase_owner(self.profiles, spec.key_path, spec.key_passphrase)
        if tries >= 2:
            messagebox.showerror(
                "私钥口令两次都没通过",
                f"「{name}」的口令已经手工输错两次，停手了。\n"
                "再试下去 sshd 会按 MaxAuthTries / fail2ban 记账，可能把 IP 封掉。\n\n"
                + (f"同一把私钥在「{owner}」那条档案里用的是另一个口令，"
                   f"照抄那一串就能连上 —— 密钥文件本身没坏，不用重新生成。\n\n"
                   if owner else
                   "核对一下这把私钥当初生成时设的口令；真忘了就用\n"
                   "`ssh-keygen -p -f <私钥文件>` 重设，或者换一把新密钥。\n\n")
                + "核对完在「主机管理」里把这条档案的「私钥密码」改对，再连接一次。",
                parent=self)
            self.status.set_state("已取消连接（私钥口令没通过）", "warn")
            self._log_raw("bad", f"[连接] 私钥口令连续两次没通过，已停手：{name}\n")
            return
        data = forms.FormDialog.open(
            self, "私钥口令没通过" if why else "需要私钥口令",
            [{"key": "pw", "label": "私钥密码", "kind": "password",
              "required": True, "width": 26,
              "hint": f"「{name}」带口令保护；留空＝不改已存的，不是不用填"},
             {"key": "save", "kind": "check",
              "label": "把这个口令存进档案，下次不用再输", "default": True}],
            subtitle="\n".join(x for x in [
                f"私钥：{name}",
                (f"刚才失败：{why[:100]}" if why else "这条档案没填私钥密码"),
                (f"同一把私钥在「{owner}」那条档案里用的是另一个口令，"
                 f"照抄那一串就能连上" if owner else ""),
                "还剩 2 次机会：口令错满两次就停手，"
                "因为 sshd 会把私钥认证失败也计入 MaxAuthTries。",
            ] if x),
            submit="重试连接")
        if not data:
            self.status.set_state("已取消连接", "warn")
            self._log_raw("warn", "[连接] 取消了私钥口令输入\n")
            return
        pw = str(data.get("pw") or "")
        self.v_keypw.set(pw)
        if data.get("save") and self.v_prof.get().strip():
            self._autosave_creds()
            self._log_raw("ok", "[连接] 私钥口令已写进档案，下次连接直接用\n")
        self.status.set_state("正在连接…")
        self.do_connect(keypw_try=tries + 1)

    # ---------------- ADB / HDC 连接前的体检
    def _ask_port_conflict(self, bus: str, pf: dict) -> str:
        """端口被别的软件占住 → 让用户自己选。返回 kill / retry / cancel。

        这里**必须**把「杀了会断什么」写在选项上方，而不是塞进一句提醒：
        用户唯一能用来决策的信息就是这个。
        """
        owner = (pf or {}).get("owner") or {}
        text = devtools.conflict_text(bus, owner)
        label = devtools.BUS.get(bus, {}).get("label", bus)
        data = forms.FormDialog.open(
            self, f"{label} 端口被占用",
            [{"key": "act", "label": "怎么处理", "kind": "select",
              "options": [
                  ("kill", "由本程序结束占用进程（会断开上面列出的工具）"),
                  ("retry", "我自己去关掉它，然后重试连接"),
                  ("cancel", "取消这次连接"),
              ],
              "default": "kill"}],
            subtitle=text, submit="继续", width=640)
        if not data:
            return "cancel"
        return str(data.get("act") or "cancel")

    def _dbg_gate(self, proto: str) -> None:
        """连接 ADB / HDC 之前的三个问题：组件在哪、端口归谁、服务能不能起。

        全部通过后把 `_dbg_ready` 置真并重新进 `do_connect()` —— 这样
        「连接」按钮只走一条主路径，预检不通过时用户看到的是解释，
        而不是 adb 的英文原文。
        """
        label = devtools.BUS.get(proto, {}).get("label", proto)
        src = self._tool_src_value()
        try:
            port = int((self.v_port.get() or "").strip()
                       or devtools.BUS[proto]["port"])
        except ValueError:
            port = devtools.BUS[proto]["port"]
        self.btn_connect.set_enabled(False)
        self.status.set_state(f"正在检查 {label} 组件与端口…")

        def work():
            return devtools.preflight(proto, src, port)

        def ok(pf):
            if not pf.get("tool", {}).get("exists"):
                self.btn_connect.set_enabled(True)
                self.status.set_state(f"缺少 {label} 组件", "err")
                self._log_raw("bad", f"[{label}] {pf['tool'].get('error', '')}\n")
                messagebox.showerror(f"缺少 {label} 组件",
                                     pf["tool"].get("error", "没找到组件"),
                                     parent=self)
                return
            if pf.get("conflict"):
                owner = pf.get("owner") or {}
                self._log_raw("warn",
                              f"[{label}] 端口 {pf.get('port')} 被 "
                              f"{owner.get('name') or '未知进程'}"
                              f"(PID {owner.get('pid')}) 占用\n")
                act = self._ask_port_conflict(proto, pf)
                if act == "kill":
                    okk, msg = devtools.kill_pid(owner.get("pid"))
                    self._log_raw("warn" if okk else "bad",
                                  f"[{label}] 结束占用进程：{msg}\n")
                    if not okk:
                        self.btn_connect.set_enabled(True)
                        self.status.set_state("结束占用进程失败", "err")
                        messagebox.showerror(
                            "没能结束占用进程",
                            f"{msg}\n\n可以自己关掉 "
                            f"{owner.get('name') or '那个程序'} 后再点连接。",
                            parent=self)
                        return
                    # 别的软件可能立刻把服务抢回去，所以**重新体检**一遍，
                    # 而不是拿到 kill 成功就闷头去连。
                    self.after(400, self.do_connect)
                    return
                if act == "retry":
                    self.after(200, self.do_connect)
                    return
                self.btn_connect.set_enabled(True)
                self.status.set_state("已取消连接", "warn")
                return

            self.status.set_state(f"正在启动 {label} 服务…")

            def w2():
                return devtools.ensure_server(proto, src)

            def ok2(res):
                okk, text = res
                if not okk:
                    self.btn_connect.set_enabled(True)
                    self.status.set_state(f"{label} 服务起不来", "err")
                    self._log_raw("bad", f"[{label}] {text}\n")
                    messagebox.showerror(f"{label} 服务起不来", text, parent=self)
                    return
                self._log_raw("ok", f"[{label}] 服务已就绪（{src}）\n")
                self._dbg_ready = True
                self.status.set_state(f"{label} 服务已就绪，正在连接…")
                self.do_connect()

            def err2(msg):
                self.btn_connect.set_enabled(True)
                self.status.set_state(f"{label} 服务起不来：{msg}", "err")
                messagebox.showerror(f"{label} 服务起不来", str(msg), parent=self)

            self.bg(w2, ok=ok2, err=err2)

        def err(msg):
            self.btn_connect.set_enabled(True)
            self.status.set_state(f"体检失败：{msg}", "err")

        self.bg(work, ok=ok, err=err)

    def do_connect(self, keypw_try: int = 0):
        """连接（以及连接后的探测 / 提权）。

        `keypw_try` 只在「私钥口令解不开」这条路上自己递归时用：数手工重输
        了几次，满 2 次就停手并让用户去核对，别把私钥认证失败刷成封 IP。
        """
        proto = self.v_proto.get()
        # ADB / HDC 先过一道「组件在不在 + 端口有没有被别的软件占住」的体检。
        # 这一步必须发生在打开会话之前：端口被占时 open_session 只会得到一句
        # adb 的英文报错，用户既不知道是谁占的，也不知道点哪里能修。
        if proto in hosts_core.DEBUG_PROTO \
                and not getattr(self, "_dbg_ready", False):
            self._dbg_gate(proto)
            return
        self._dbg_ready = False

        self.btn_connect.set_enabled(False)
        self.status.set_state("正在连接…")

        is_local = proto == "local"
        local_win = is_local and sys.platform == "win32"
        # UAC 失败后允许降级连接一次，避免「点了是，状态仍停在未连接」。
        # 只跳过这一次管理员尝试，不改变用户勾选，重连时还会再提示。
        admin_skip = bool(getattr(self, "_admin_skip_once", False))
        self._admin_skip_once = False
        # 本机 Windows 走 UAC（提权助手代跑），类 Unix 与远程走 sudo / enable
        elevate = (bool(self.v_elevate.get()) or (local_win and self.v_admin.get())) and not admin_skip
        if local_win and self.v_admin.get() and not admin_skip and not self._admin_ready():
            self.btn_connect.set_enabled(True)
            if not messagebox.askyesno(
                    "需要管理员权限",
                    "勾了「以管理员身份运行」。点「是」会弹一次 UAC 授权，\n"
                    "通过后自动继续连接，**程序不会重启**。",
                    parent=self):
                return
            # 授权是异步的（UAC 可能要等十几秒），拿到后自己再进一次本函数
            self._elevate_now(then=self.do_connect)
            return

        # 端口 / 串口参数先归一：档案是能手改的，界面上也可能是旧值，
        # 直接 `int()` 会在点击连接时抛 ValueError，用户只看到一句 traceback。
        port = 0
        serial_prm = serial_core.norm_params()      # 只是拿一份默认值
        if not is_local and proto != "com":
            raw_port = (self.v_port.get() or "").strip()
            default_port = {"telnet": 23, "adb": 5555, "hdc": 8710}.get(proto, 22)
            try:
                port = int(raw_port or default_port)
            except ValueError:
                self.btn_connect.set_enabled(True)
                return messagebox.showwarning(
                    "端口不对", f"端口必须是数字，现在是「{raw_port}」", parent=self)
        if proto == "com":
            try:
                serial_prm = serial_core.norm_params(
                    self.v_baud.get(), self.v_databits.get(),
                    self.v_parity.get(), self.v_stopbits.get(), self.v_flow.get())
            except serial_core.SerialError as e:
                self.btn_connect.set_enabled(True)
                return messagebox.showwarning("串口参数不对", str(e), parent=self)
            if not serial_core.norm_port(self.v_com_port.get()):
                self.btn_connect.set_enabled(True)
                return messagebox.showwarning(
                    "缺少参数", "请填串口名（例如 COM3），或点「扫描串口」选一个。",
                    parent=self)

        spec = ConnSpec(proto=proto,
                        host="" if is_local or proto == "com" else self.v_host.get().strip(),
                        port=port,
                        user=self.v_user.get().strip(),
                        auth=self.v_mode.get(),
                        key_path=norm_path(self.v_key.get()),
                        password=self.v_pw.get(),
                        key_passphrase=self.v_keypw.get(),
                        # 本机 Windows 的执行外壳（cmd / powershell / 自动）
                        shell=(self.v_shell.get() if is_local else ""),
                        # 密码**总是**带上：勾了自动提权就用它进 root；没勾也留着，
                        # 页面上的按需操作（Docker / 防火墙 / 路由）要用时才有得用。
                        # 以前只在 elevate 时才传，于是「密码填了、框没勾」的用户
                        # 一点 Docker 就报「无权访问 / 未安装」，白填一次密码。
                        sudo_password=self.v_sudopw.get().strip(),
                        elevate=elevate,
                        # ---- COM（console）
                        com_port=serial_core.norm_port(self.v_com_port.get()),
                        baud=serial_prm["baud"], databits=serial_prm["databits"],
                        parity=serial_prm["parity"],
                        stopbits=serial_prm["stopbits"], flow=serial_prm["flow"],
                        # ---- ADB / HDC
                        device_id=self.v_device.get().strip(),
                        tool_src=self._tool_src_value())

        if proto == "ssh":
            if spec.auth == "key":
                if not spec.key_path:
                    self.btn_connect.set_enabled(True)
                    return messagebox.showwarning("缺少参数", "请选择私钥文件", parent=self)
                info = inspect_key(spec.key_path, spec.key_passphrase or None)
                if not info.get("ok"):
                    self.btn_connect.set_enabled(True)
                    if info.get("format") == "ppk":
                        return messagebox.showerror(
                            "私钥格式不支持",
                            "PuTTY 的 .ppk 无法直接读取。\n"
                            "用 PuTTYgen → Conversions → Export OpenSSH key 导出后再选。",
                            parent=self)
                    if info.get("encrypted"):
                        # 口令解不开（或者压根没填）：**在这里就让用户重输**，
                        # 而不是打一句「私钥密码不对」把表单里填的其它东西一起丢掉。
                        return self._ask_keypw_then_retry(
                            spec, keypw_try,
                            str(info.get("error") or "") if spec.key_passphrase else "")
                    return messagebox.showerror("私钥不可用",
                                                info.get("error", "无法读取"), parent=self)
            elif not spec.password:
                self.btn_connect.set_enabled(True)
                return messagebox.showwarning("缺少参数", "请填登录密码", parent=self)

        def work():
            # 多设备并存：不再无条件关闭当前会话。单设备时代「换连接先关旧的」
            # 会在连第二台时把第一台掐断 —— 槽位还在、会话却死了，设备标签变
            # 「离线」、终端页签变成打不开的空壳。关闭旧会话的职责现在归两处：
            # sessions.add() 在重连同一台（key 相同）时替换并 close（core/
            # sessionmgr.py），以及用户主动断开（_disconnect / _close_device）。
            s = open_session(spec)
            s.tracer = self._trace_cmd
            # 先探测出「对方到底是什么」，再决定提权怎么提：
            # 交换机 / 路由器是 enable，Linux / Unix 是 sudo —— 同一个密码框。
            dev = detect(s)
            # ADB / HDC 的 uname 只能告诉我们是 Linux，真正有用的是「什么手机 /
            # 什么鸿蒙版本」。这里再问一次设备自己（getprop / param get），
            # 失败就保留 detect 的结果 —— 不能因为读不到型号就连接失败。
            if spec.proto in hosts_core.DEBUG_PROTO:
                try:
                    extra = s.probe_info()
                    model = str(extra.get("model") or "").strip()
                    ver = str(extra.get("version") or "").strip()
                    dev.os_name = " · ".join(x for x in (ver, model) if x) or \
                        ("Android" if spec.proto == "adb" else "HarmonyOS")
                    dev.device_type = "phone"
                    dev.hostname = model or getattr(s, "serial", "") or dev.hostname
                    dev.is_root = False
                except Exception:  # noqa: BLE001
                    pass
            try:
                s.bind_device(dev)
            except Exception:  # noqa: BLE001
                pass
            # 没勾「自动提权」也把 sudo 密码挂到会话上：页面上的按需操作
            # （Docker、防火墙、路由表）本来就要 root，有这个密码就能直接过，
            # 不用每次弹窗问。注意**只设密码、不设 elevated** —— 提权与否
            # 是另一件事，终端该不该整条走 root 由 elevate_root 决定。
            if not spec.elevate and spec.sudo_password and \
                    getattr(dev, "os_family", "") != "network":
                try:
                    s.sudo_pw = spec.sudo_password
                except Exception:  # noqa: BLE001
                    pass
            elev = ""
            elev_why = ""
            used_login_pw = False
            if spec.elevate:
                # 提权密码留空时用登录密码兜底 —— 服务器上两者绝大多数是同一个。
                # 不兜底的话，用户勾了框、填了登录密码，就被判成「缺密码、没提权」，
                # 界面上只留一句警告，很容易被当成「已经提权了但没生效」。
                # 交换机不兜底：enable 密码和登录密码是两回事，试错还会锁账号。
                pw = (spec.sudo_password or "").strip()
                if not pw and spec.password and \
                        getattr(dev, "os_family", "") != "network":
                    pw = spec.password
                    used_login_pw = True
                net_dev = getattr(dev, "os_family", "") == "network"
                okadm = False
                if pw:
                    try:
                        # 真的进去：类 Unix 开一条持久 shell 执行 sudo -i，
                        # 交换机 / 路由器走 enable。不是只验一下密码就算数 ——
                        # 光验密码的话终端里手敲的命令仍然不带提权。
                        okadm = bool(s.elevate_root(pw))
                    except Exception:  # noqa: BLE001
                        okadm = False
                elif not net_dev:
                    # 密码留空也进去试一次：elevate_root("") 内部会先探
                    # 「免密 sudo」（群晖 administrators 默认 NOPASSWD）。
                    # 以前这里 pw 空就整个跳过，于是「勾了自动提权 + 密码留空」
                    # 的免密机器被判成「缺密码、没提权」。
                    # 交换机不试空密码：enable 试错会锁账号。
                    try:
                        okadm = bool(s.elevate_root(""))
                    except Exception:  # noqa: BLE001
                        okadm = False
                # 提权那步返回 True 还不算完：终端里真正跑的通道是另一条
                # （root shell / 逐条 sudo），通不通得实测。这一步把
                # 「提示符已经是 # 了、敲命令却还是普通用户」彻底堵死。
                if okadm:
                    try:
                        okadm, detail = s.verify_root()
                    except Exception as e:  # noqa: BLE001
                        okadm, detail = False, str(e)
                    if okadm:
                        elev = {"sudo-i": "sudo -i", "percmd": "逐条 sudo",
                                "enable": "enable", "root": "root 登录"
                                }.get(getattr(s, "elev_method", ""), "root 权限")
                        if used_login_pw:
                            elev += "（用的是登录密码）"
                    else:
                        # 提权那步说成了、实测却不是 root —— 也是「换个密码再试」的范畴
                        elev, elev_why = ("ask", detail) \
                            if _sudo_pw_maybe_wrong(detail) else ("failed", detail)
                elif not pw and not net_dev:
                    # 勾了提权、密码留空、这台机器又不免密 —— 交给主线程问一次。
                    # 「留空表示每次现问」必须真的问，否则界面上只剩一句
                    # 「未提权：缺密码」，用户以为勾了就有 root。
                    elev = "ask"
                elif net_dev:
                    elev = "failed"
                    elev_why = (getattr(s, "elev_msg", "") or "").strip()
                else:
                    # 档案里存着密码，但机器不认。**这才是最常见的一条**：
                    # 飞牛OS / 群晖这类 NAS 的 sudo 密码常常不是登录密码，
                    # 用户两年前填的那条早就是旧的。以前这里只写一行
                    # 「提权未生效：密码不对」就算了，用户看到的是
                    # 「勾了提权、还是普通用户」，而窗口里根本没出现过密码框。
                    # 只要还有救（是密码问题），就必须弹一次让他自己输。
                    why = (getattr(s, "elev_msg", "") or "").strip()
                    elev, elev_why = ("ask", why) if _sudo_pw_maybe_wrong(why) \
                        else ("failed", why)
            return s, dev, elev, elev_why

        def ok(res):
            s, dev, elev, elev_why = res
            # 多设备：连上就加一个槽位，顶部标签栏多一个；同一台重连则替换。
            # 重连同一台会换新 sid、close 旧会话 —— 旧 sid 那条终端页签若留着，
            # 就成了「标题还像连着、会话却是 None」的孤儿页签，点进去没会话可用，
            # 用户看到的就是「终端再点不开」。这里按 sid 差集把被替换掉的清掉。
            before = {sl.sid for sl in self.sessions}
            slot = self.sessions.add(s, dev)
            for gone in before - {sl.sid for sl in self.sessions}:
                self._term_forget(gone)     # 连同页签/独立窗口一起清，不影响别的设备
            slot.elev = elev
            self._rebuild_devtabs()
            self.btn_connect.set_enabled(True)
            self._render_device(dev, s)
            self.status.set_device(dev.hostname or dev.os_name or s.label, dev.os_family)
            self.status.set_state("已连接", "ok")
            self.pill_dev.set(dev.os_name or "已连接", "ok")
            self.pill_proto.set(s.kind.upper(), "ok")
            # 探测到的才是真的：把目标系统写回档案，下次表单 / 提权区就跟着准
            self._remember_detected_os(dev)
            # 换了设备：页面上的旧数据全部作废，重新按新设备探测
            self._local_dev = None
            self._routes_loaded = False
            self._fw_probed = False
            self._dk_probed = False
            self._web_probed = False
            self.fw_backend = None
            self._log_raw("meta", f"[设备] {dev.os_name or dev.os_family} · "
                                  f"{dev.kernel or ''} · {dev.arch or ''}\n")
            if dev.os_family == "network":
                self._log_raw("meta", f"[厂商] {dev.vendor or '未知'} · "
                                      f"{dev.device_type} · 命令按厂商 CLI 生成\n")
            if elev == "failed":
                # 原因原文照抄：密码错、不在 sudoers、sudo -i 被关掉……
                # 只写「提权未生效」等于让用户去猜。
                self._log_raw("bad", f"[提权] 没成功：{elev_why or '原因不明'}\n")
                short = str(elev_why or "").split("（")[0].strip()[:30]
                self.status.set_state(
                    f"已连接（提权未生效：{short}）" if short
                    else "已连接（提权未生效）", "warn")
            elif elev == "ask":
                if elev_why:
                    self._log_raw("warn", f"[提权] 档案里存的 sudo 密码没通过"
                                          f"（{elev_why}）—— 弹框让你重新输一次\n")
                else:
                    self._log_raw("warn", "[提权] 勾了「连接后自动提权」，但 sudo "
                                          "密码留空、这台机器又不免密 —— 弹一次密码框\n")
                self.status.set_state("已连接（待输入 sudo 密码）", "warn")
                self.after(120, lambda: self._safe_ask_sudo(s, slot, elev_why))
            elif elev:
                self._log_raw("ok", f"[提权] 已生效（{elev}），并已实测 "
                                     f"`id -u` = 0 —— 终端里敲的命令与页面操作"
                                     f"都以 root / 特权身份执行\n")
                self.status.set_state(f"已连接（root · {elev}）", "ok")
            # 勾了「记住凭据」就顺手把档案落盘 —— 口令要真的进文件，
            # 不能指望用户连通之后还想起来点一次「保存」。
            if self.v_remember.get() and self.v_prof.get().strip():
                self._autosave_creds()
            self._refresh_current_page()
            # 终端已经开着的话，把新会话的提权状态补一行进去（否则还显示旧提示符）
            self._term_elev_note()

        def err(msg):
            self.btn_connect.set_enabled(True)
            self.status.set_state(msg, "err")
            messagebox.showerror("连接失败", msg, parent=self)

        self.bg(work, ok=ok, err=err)

    def _remember_detected_os(self, dev) -> None:
        """把探测到的目标系统写回档案。

        光靠本机平台猜提权方式是不对的：SSH 打到一台 Windows 上，
        那边根本没有 sudo。连上认准之后把系统写进档案，
        下次打开表单、下次连接，提权区就是对的。

        本机连接一律不动：这台机器的系统不是「目标系统」，写进下拉里会让
        下次切回 SSH 时目标还停在 Windows —— 于是 sudo 密码框整个不出现。
        """
        if self.v_proto.get() == "local":
            return
        fam = str(getattr(dev, "os_family", "") or "").strip().lower()
        # 认准了是什么系统就记什么 —— 以前 darwin / freebsd 一律写成 linux，
        # 于是 macOS 和 FreeBSD 的机器在档案里都变成「Linux」，用户改不动也看不出来。
        if fam in ("windows", "network"):
            key = fam
        elif fam in ("darwin", "macos", "mac", "osx"):
            key = "macos"
        elif fam in ("freebsd", "openbsd", "netbsd", "bsd"):
            key = "freebsd"
        elif fam in ("linux", "posix"):
            key = "linux"
        else:
            return
        try:
            if str(self.v_ostype.get()) != key:
                self.v_ostype.set(key)
                self._sync_ostype_ui()
                self._rebuild_elevation()
        except (AttributeError, tk.TclError):
            pass
        name = str(getattr(dev, "os_name", "") or "")
        pname = self.v_prof.get().strip()
        if not pname:
            return
        rec = self.profiles.get(pname)
        if rec is None:
            return
        # 连的地址跟档案里记的不是同一台，也别写 —— 手动改过地址时尤其容易错。
        host = str(self.v_host.get() or "").strip().lower()
        if host and str(rec.get("host") or "").strip().lower() != host:
            return
        if rec.get("ostype") == key and str(rec.get("os_name") or "") == name:
            return
        rec = dict(rec)
        rec["ostype"] = key
        if name:
            rec["os_name"] = name
        try:
            self.profiles.upsert(rec)
        except (ValueError, OSError):
            return
        try:
            self.host_refresh()
        except Exception:  # noqa: BLE001  页面还没建好也不该影响连接
            pass

    def _disconnect(self):
        """只断当前这一台；关掉后自动切到剩下的上一台（没有就回本机）。"""
        sid = self.sessions.active_id
        if sid:
            self.sessions.close(sid)
            self._term_forget(sid)      # 这台的终端页签一起关掉
        else:
            s = self.sessions.session
            if s is not None:
                try:
                    s.close()
                except Exception:  # noqa: BLE001
                    pass
        self._local_device = DeviceInfo()
        self._after_switch()

    # ============================================================ 终端（每台设备一个页签）
    # 页签键 = "term"（本机 / 未连接）或 "term:<sid>"（某台设备）。
    # 以前所有设备共用一个 "term" 键，于是「第二台设备的终端」只能是同一个面板
    # 换了个目标 —— 用户看到的就是「终端点不开、也不能开两个」。
    TERM_TAB = "term"
    TERM_PREFIX = "term:"

    def _term_key(self, sid: str = "") -> str:
        sid = str(sid or "")
        return f"{self.TERM_PREFIX}{sid}" if sid else self.TERM_TAB

    def _term_key_sid(self, key: str) -> str:
        key = str(key or "")
        return key[len(self.TERM_PREFIX):] if key.startswith(self.TERM_PREFIX) else ""

    def _term_cur_key(self) -> str:
        return self._term_key(self.sessions.active_id)

    def _term_pane(self, key: str):
        pane = self._term_panes.get(key)
        if pane is not None:
            try:
                if pane.winfo_exists():
                    return pane
            except tk.TclError:
                pass
            self._term_panes.pop(key, None)
        return None

    def _term_win(self, key: str):
        w = self._term_wins.get(key)
        if w is not None:
            try:
                if w.winfo_exists():
                    return w
            except tk.TclError:
                pass
            self._term_wins.pop(key, None)
        return None

    def _term_live(self, key: str = ""):
        """这个页签键对应的活终端：嵌着的优先，其次是拉出去的独立窗口。

        `key` 省略时取「当前这台设备」的键（老的调用点都走这条）。
        一台设备同一时间只留一个视图 —— 页签和窗口同时显示会让「命令打到哪」变糊。
        """
        key = key or self._term_cur_key()
        pane = self._term_pane(key)
        if pane is not None:
            return pane
        return self._term_win(key)

    def _term_label(self, sid: str = "") -> str:
        try:
            d = self.term_describe(sid)
        except Exception:  # noqa: BLE001
            d = ""
        return f"终端 · {d}" if d else "终端"

    def _term_add_tab(self, key: str = ""):
        """在工作区里新建一个终端页签（绑定到该页签对应的设备）。"""
        key = key or self._term_cur_key()
        sid = self._term_key_sid(key)
        if key in self.tabbar.tabs:      # 页签还在但面板丢了：先清干净再建
            self.tabbar.remove(key)
        # 分辨率刚变过、或日志面板刚收放完，几何可能还没落实；先刷一次再建，
        # 否则 holder 拿到 0 高，看起来就是「点了终端没反应」。
        try:
            self.update_idletasks()
        except tk.TclError:
            pass
        holder = U.wframe(self.workspace, "page")
        holder.grid(row=0, column=0, sticky="nsew")
        pane = TerminalPane(holder, _TermCtl(self, sid))
        pane.pack(fill="both", expand=True)
        self._term_panes[key] = pane
        self.tabbar.add(key, self._term_label(sid), closable=True,
                        on_popout=lambda k=key: self.term_popout(k))
        self.tabbar.select(key)
        return pane

    def open_terminal(self):
        """打开**当前这台设备**的终端。每台设备各一个页签，互不覆盖。

        需要双屏时点页签上的 ⧉ 拉出成独立窗口；独立窗口也各自属于一台设备。
        """
        key = self._term_cur_key()
        sid = self._term_key_sid(key)
        live = self._term_live(key)
        if live is not None:
            if key in self._term_panes:
                self.tabbar.select(key)
            else:
                # 独立窗口还活着：只拉到前台，绝不能 term_embed() ——
                # 那会 destroy() 窗口，用户看到的就是「点终端→窗口一闪就没了」。
                # 收回页签是页签上 ⧉ 的显式动作，不是 open_terminal 的职责。
                try:
                    live.lift()
                    live.focus_force()
                except Exception:  # noqa: BLE001  窗口正在销毁时忽略
                    self._term_forget(key)
        else:
            self._term_add_tab(key)
        if sid:
            self.status.set_state(
                f"终端已打开 · {self.term_describe(sid)} · 命令跑在这台上", "ok")
        else:
            self.status.set_state("终端已打开 · 命令跑在当前会话上", "ok")

    def _term_elev_note(self, sid: str = "") -> None:
        """连上 / 重连之后，让已经开着的终端立刻反映新的提权状态。

        终端是「每次执行时重画提示符」的，所以重连之后老的 `$` 提示符会一直
        挂在屏幕上，直到用户敲下一条命令才更新 —— 这中间的空档正好是最容易
        被当成「没提权」的时候。这里主动重画一次。
        用户正在输入时不打断（会把人家敲的字一起换掉）。
        """
        key = self._term_key(sid) if sid else self._term_cur_key()
        pane = self._term_live(key)
        if pane is None:
            return
        try:
            if getattr(pane, "mode", "") == "inline":
                typed = pane.text.get("input_start", "end-1c")
                if typed.strip():
                    return
            pane._refresh_head()
        except Exception:  # noqa: BLE001
            pass

    def term_popout(self, key: str = "") -> None:
        """页签 → 独立窗口。正文与命令历史一起搬过去，不丢上下文。"""
        key = key or self._term_cur_key()
        sid = self._term_key_sid(key)
        pane = self._term_panes.pop(key, None)
        text, hist = "", []
        if pane is not None:
            try:
                text = pane.text.get("1.0", "end-1c")
                hist = list(pane._hist)
            except (tk.TclError, AttributeError):
                pass
            holder = pane.master
            try:
                pane.destroy()
                holder.destroy()
            except tk.TclError:
                pass
        self.tabbar.remove(key)
        w = TerminalWindow(self, _TermCtl(self, sid),
                          title=f"终端 · {self.term_describe(sid)}")
        w._term_key = key          # 嵌回 / 关闭时按这个键找回自己的页签
        self._term_wins[key] = w
        self._term = w             # 兼容：最近拉出去的那个
        if text.strip():
            w.write(text.rstrip("\n") + "\n", "out")
        if hist:
            w._hist = hist
            w._hist_at = len(hist)
        w.lift()
        w.focus_force()
        self.status.set_state("终端已拉出为独立窗口 · 想收回点窗口里的「嵌回」", "ok")

    def term_embed(self, w=None) -> None:
        """独立窗口 → 页签（回到它自己那台设备的页签，不串台）。"""
        w = w or self._term
        key = getattr(w, "_term_key", "") or self._term_cur_key()
        text, hist = "", []
        if w is not None:
            try:
                text = w.text.get("1.0", "end-1c")
                hist = list(w._hist)
            except (tk.TclError, AttributeError):
                pass
        self._term_wins.pop(key, None)
        if self._term is w:
            self._term = None
        if w is not None:
            try:
                w.destroy()
            except tk.TclError:
                pass
        if key in self.tabbar.tabs:
            self.tabbar.remove(key)
        pane = self._term_add_tab(key)
        if text.strip():
            pane.write(text.rstrip("\n") + "\n", "out")
        if hist:
            pane._hist = hist
            pane._hist_at = len(hist)
        self.status.set_state("终端已嵌回主界面", "ok")

    def term_closed(self, w) -> None:
        """独立窗口被关掉（点 × 或调 close）。"""
        key = getattr(w, "_term_key", "")
        if key:
            self._term_wins.pop(key, None)
        if self._term is w:
            self._term = None

    def _term_forget(self, sid: str) -> None:
        """设备断开时清掉它的终端（页签 + 独立窗口）。

        不清的话页签会留在那里，标题还写着那台设备，点进去敲命令只能得到
        「未连接」——用户会以为是新 bug（v1.0.30 截图里的第二个问题就是这个）。
        """
        key = self._term_key(sid)
        pane = self._term_panes.pop(key, None)
        if pane is not None:
            holder = pane.master
            try:
                pane.destroy()
                holder.destroy()
            except tk.TclError:
                pass
        w = self._term_wins.pop(key, None)
        if w is not None:
            if self._term is w:
                self._term = None
            try:
                w.destroy()
            except tk.TclError:
                pass
        if key in self.tabbar.tabs:
            self.tabbar.remove(key)

    def _term_refresh_heads(self, key: str = "") -> None:
        """刷新终端标题 / 标签。`key` 省略时把**所有**终端页签的标签都对齐。

        标签上要能看出「这台已离线」—— 只刷当前那个的话，断开的设备页签
        会一直顶着旧名字，看起来还挺好。
        """
        keys = [key] if key else list(self._term_panes)
        for k in keys:
            t = self._term_live(k)
            if t is not None:
                try:
                    t._refresh_head()
                except (tk.TclError, AttributeError):
                    pass
            if k in self.tabbar.tabs:
                self.tabbar.set_label(k, self._term_label(self._term_key_sid(k)))
        # 页签没了但独立窗口还在（拉出去的状态）：标题也要跟着变
        for k, w in list(self._term_wins.items()):
            try:
                w._refresh_head()
            except (tk.TclError, AttributeError):
                pass

    def _term_refresh_head(self) -> None:
        """老的调用点：只管当前这台。"""
        self._term_refresh_heads(self._term_cur_key())

    def _term_key_for_device(self, device: str) -> str:
        """按 tracer 报上来的设备名找回它对应的终端页签键。"""
        name = str(device or "").strip()
        if not name:
            return self._term_cur_key()
        for slot in self.sessions:
            cands = (slot.label,
                     getattr(getattr(slot, "device", None), "hostname", ""),
                     getattr(getattr(slot, "session", None), "host", ""),
                     getattr(getattr(slot, "session", None), "label", ""))
            if name in [str(c) for c in cands if c]:
                return self._term_key(slot.sid)
        return self._term_cur_key()

    def _term_feed(self, display, rc, out, err, ms, device: str = "") -> None:
        """tracer 的旁路：终端开着就把同一条命令推过去。

        助手执行的命令不走这条路 —— 它自己会写一份更完整的（带主机名、
        执行前就写、输出与 rc 分明），再喂一遍就成了双份。

        `device` 有值时按设备投递：多开几个终端时，A 上跑的 `docker ps`
        不能跑到 B 的终端里去（用户会拿它当「我连的是哪台」的唯一依据）。
        """
        if self._ai_owns_cmd(display):
            return
        key = self._term_key_for_device(device) if device \
            else self._term_cur_key()
        t = self._term_live(key)
        if t is None:
            return
        # 智能体经 API 发的命令带 [API] 前缀，单独受「同步 API」开关管
        by_api = str(display or "").startswith(API_CMD_TAG)
        try:
            t.feed(display, rc, out, err, ms, by_api=by_api)
        except tk.TclError:
            pass

    # ------------------------------------------------------------ AI 活动流
    # 用户的要求：AI 执行的命令要实时出现在终端里，连调模型的输入输出也要看得见。
    # 所以这里给助手开了一条专用通道，写进去的行比「主程序命令」更详细：
    #   AI ⇢ 请求 ／ AI ⇠ 响应 ／ AI ▶ 命令 ／ 输出 ／ AI ■ rc
    def _ai_owns_cmd(self, display: str) -> bool:
        """这条命令是不是助手刚发出去的（助手自己已经写过，别重复）。"""
        key = (display or "").strip()
        if not key:
            return False
        at = self._ai_live_cmds.get(key)
        if at is None:
            return False
        # 同一秒里清理一次，避免这张表越攒越大
        now = time.monotonic()
        for k, v in list(self._ai_live_cmds.items()):
            if now - v > 120:
                self._ai_live_cmds.pop(k, None)
        return key in self._ai_live_cmds

    def _ai_mark_cmd(self, cmd: str) -> None:
        key = (cmd or "").strip()
        if key:
            self._ai_live_cmds[key] = time.monotonic()

    def _ai_open_term(self) -> None:
        """助手要用终端时把它叫出来，并切到那个页签。

        不这么做的话，AI 在后台跑完一串命令，终端里什么都不留 ——
        用户的原话就是「AI 执行的命令会实时显示在终端」。只在还没终端时
        才自动开，用户自己关掉的不会被反复弹出（那是下一次点了才开）。
        """
        key = self._term_cur_key()
        if self._term_live(key) is None:
            try:
                self.open_terminal()
            except Exception:  # noqa: BLE001
                return
        try:
            if key in self._term_panes:
                self.tabbar.select(key)
        except Exception:  # noqa: BLE001
            pass

    def ai_trace(self, lines, ensure: bool = False) -> None:
        """把核心层拼好的 (文本, 标签) 行写进终端。线程安全。

        ensure=True 表示这行很重要（比如 AI 要开始执行命令了），
        终端没开就先开一个 —— 其余装饰性日志不主动弹窗。
        """
        rows = list(lines or [])
        if not rows:
            return

        def go():
            try:
                if ensure:
                    self._ai_open_term()
                t = self._term_live()
                if t is None:
                    return
                t.ai_feed(rows)
            except tk.TclError:
                pass

        try:
            if threading.current_thread() is threading.main_thread():
                go()
            else:
                self.post(go)
        except Exception:  # noqa: BLE001
            pass

    def _ai_api_trace(self, kind: str, info: dict) -> None:
        """core.aiops 的引擎回调：模型请求 / 响应各写一段。"""
        try:
            if kind == "req":
                self.ai_trace(aitrace.api_request(
                    base=info.get("base", ""), model=info.get("model", ""),
                    messages=info.get("messages"), provider=info.get("provider", "")))
            elif kind == "resp":
                self.ai_trace(aitrace.api_response(
                    ok=bool(info.get("ok")), ms=info.get("ms"),
                    code=info.get("code", ""), tokens=info.get("tokens"),
                    text=info.get("text", ""), err=info.get("err", "")))
        except Exception:  # noqa: BLE001
            pass

    # ------------------------------------------------------------ 页签
    def _ws_raise(self, widget) -> None:
        """把一块工作区显出来，并把其它几块**从布局里摘掉**。

        以前只做 tkraise：谁在上面全靠 z 序。z 序有两个坑 ——
          · 被 raise 的那块如果此刻不在布局里（grid_remove 过），
            tkraise 什么也不做，于是「点了页签画面不动」；
          · 新建的容器天然在最上层，和老容器交错 raise 之后，
            谁在上面取决于操作顺序，偶尔会出现「页签是设置、画面是主机资源」。
        改成显式的「留一块、摘其余」：结论只由这一行决定，不看历史。
        摘掉不等于销毁 —— 状态、滚动位置、输入内容都还在。
        """
        try:
            # 必须用 winfo_children() 而不是 grid_slaves()：被 grid_remove 掉的
            # 那块不在 slaves 名单里，用它找目标会「找不到要显示的那块」，
            # 结果把所有块都摘了、一个都没放回来（白屏）。
            for w in self.workspace.winfo_children():
                if w is widget:
                    if w.winfo_manager() != "grid":
                        w.grid()
                elif w.winfo_manager() == "grid":
                    w.grid_remove()
            widget.tkraise()
        except tk.TclError:
            return
        self._ws_top = widget

    def _on_tab(self, key: str) -> None:
        if key == "hosts":
            self._ws_raise(self.ws_hosts)
            # 从终端 / 设置那些页签切回来时，运维工具条要按当前页重新收放
            try:
                self._sync_devstrip(getattr(self.nav, "current", "") or "hosts")
            except (AttributeError, tk.TclError):
                pass
            return
        pane = self._tab_pane(key)
        if pane is not None:
            try:
                self._ws_raise(pane.master)
            except tk.TclError:
                pass
            # 终端页签：切回来时必须把焦点交还输入框，否则 ↑ 翻历史 / Tab
            # 补全的按键落在旧焦点（比如刚才点的页签按钮）上，表现为「上键
            # 不显示上次命令」。grid() 之后控件才真正映射，聚焦要延后一拍。
            focus = getattr(pane, "_focus_input", None)
            if callable(focus):
                self.after_idle(self._term_refocus, focus)

    def _term_refocus(self, focus) -> None:
        try:
            focus()
        except tk.TclError:
            pass

    def _tab_pane(self, key: str):
        """按页签键找它对应的面板。终端和设置各有一张登记表。"""
        pane = self._term_panes.get(key)
        if pane is not None:
            return pane
        return getattr(self, "_settings_panes", {}).get(key)

    def _tab_new(self) -> None:
        """页签栏的「+」：开一个终端。"""
        self.open_terminal()

    def _tab_close(self, key: str) -> None:
        """页签关闭回调。返回 False 表示拒绝关闭。"""
        # 两张登记表都查一遍：同一个键只会落在其中一张里。
        for reg in (self._term_panes, getattr(self, "_settings_panes", {})):
            pane = reg.pop(key, None)
            if pane is None:
                continue
            holder = pane.master
            try:
                pane.destroy()
                holder.destroy()
            except tk.TclError:
                pass
            break
        return None

    # ---- 终端要的接口（都带 sid：每台设备的终端只认自己那台会话）
    def _sid_session(self, sid: str = ""):
        """按 sid 取会话。sid 为空 = 「当前这台」；sid 已失效 = None（别串台）。"""
        sid = str(sid or "")
        if not sid:
            return self.session
        slot = self.sessions.get(sid)
        return slot.session if slot is not None else None

    def _sid_device(self, sid: str = "") -> DeviceInfo:
        sid = str(sid or "")
        if sid:
            slot = self.sessions.get(sid)
            if slot is not None and slot.device is not None:
                return slot.device
            return DeviceInfo()
        return self.device

    def _sid_family(self, sid: str = "") -> str:
        fam = str(getattr(self._sid_device(sid), "os_family", "") or "")
        return fam or self._effective_device().os_family

    def term_ready(self, sid: str = "") -> bool:
        s = self._sid_session(sid)
        try:
            return s is not None and bool(s.alive)
        except Exception:  # noqa: BLE001
            return s is not None

    def term_describe(self, sid: str = "") -> str:
        s = self._sid_session(sid)
        sid = str(sid or "")
        if s is None:
            if sid:                      # 页签还挂着但这台已经断了
                slot = self.sessions.get(sid)
                name = getattr(slot, "label", "") if slot is not None else ""
                return f"{name} · 已断开" if name else "已断开"
            return "未连接"
        dev = self._sid_device(sid) if sid else self._effective_device()
        name = dev.hostname or dev.os_name or s.label or "设备"
        desc = f"{name} · {s.kind.upper()}"
        if bool(getattr(s, "is_root", False)) or bool(getattr(s, "elevated", False)):
            desc += " · root"
        return desc

    # ---- 当前目录：每台设备各自记（以前一个全局值，切换设备会串）
    # sid 为空 = 「当前这台」，与 term_* 系列的口径保持一致；
    # `_term_cwd_val` 是老的全局写法，映射到当前那台的槽位（自测仍在用它）。
    def _cwd_key(self, sid: str = "") -> str:
        return str(sid or "") or str(self.sessions.active_id or "")

    @property
    def _term_cwd_val(self) -> str:
        return self._term_cwds.get(self._cwd_key(), "")

    @_term_cwd_val.setter
    def _term_cwd_val(self, v) -> None:
        self._term_cwds[self._cwd_key()] = str(v or "")

    def _cwd_get(self, sid: str = "") -> str:
        return self._term_cwds.get(self._cwd_key(sid), "")

    def _cwd_set(self, sid: str, v: str) -> None:
        self._term_cwds[self._cwd_key(sid)] = str(v or "")

    def term_cwd(self, sid: str = "") -> str:
        return self._cwd_get(sid) or self._term_probe_cwd(sid)

    def _term_probe_cwd(self, sid: str = "") -> str:
        s = self._sid_session(sid)
        win = self._sid_family(sid) == "windows"
        fallback = "C:\\" if win else "/"
        if s is None:
            return fallback
        # console（交换机 / 防火墙）与调试桥（Android / 鸿蒙）没有「当前目录」，
        # 跑 `pwd` 只会得到一句 CLI 错误，还会拖慢提示符刷新。
        if getattr(s, "host_kind", "") == "network" \
                or str(getattr(s, "kind", "")) in ("com", "adb", "hdc"):
            return fallback
        try:
            rc, out, err = s.run("pwd", timeout=8)
            lines = [x.strip() for x in (out or "").splitlines() if x.strip()]
            got = lines[-1] if lines else ""
        except Exception:  # noqa: BLE001
            got = ""
        self._cwd_set(sid, got or fallback)
        return self._cwd_get(sid)

    def term_prompt(self, sid: str = "") -> str:
        """终端提示符。**必须反映真实身份**，否则用户没法判断提权到底成没成。

        以前只用 `is_root`（= 登录用户本身就是 root），而 `sudo -i` 之后
        我们刻意不动 `is_root`（exec 通道还是原用户，run_admin 仍要套 sudo）。
        结果是：明明已经提权、命令确实是 root 跑的，提示符却还顶着 `$`，
        用户一看就断定「没提权成功」—— 这条提示符本身就是错的。
        现在按 `is_root or elevated` 判，提权后显示 `root@host …#`。
        """
        s = self._sid_session(sid)
        if s is None:
            return "$ "
        cwd = self.term_cwd(sid)
        win = self._sid_family(sid) == "windows"
        if s.kind == "local":
            return f"{cwd}> " if win else f"{cwd}$ "
        if s.kind == "com":
            # console 没有「用户@主机」这层概念，设备提示符由设备自己回显；
            # 这里用串口名当提示，至少能一眼看出命令发到哪根线上。
            return f"{getattr(s, 'host', '') or 'console'}> "
        if s.kind in ("adb", "hdc"):
            serial = str(getattr(s, "serial", "") or "device")
            return f"{serial}$ "
        user = getattr(s, "user", "") or "user"
        host = getattr(s, "host", "") or self._sid_device(sid).hostname or "host"
        rooted = bool(getattr(s, "is_root", False)) or \
            bool(getattr(s, "elevated", False))
        mark = "#" if rooted else "$"
        # 提权后命令确实以 root 身份跑，就照实写 root@host；
        # 藏着原用户名会让人以为 sudo 没生效。
        who = "root" if rooted else user
        return f"{who}@{host} {cwd}{mark} "

    def term_chdir(self, path: str, sid: str = "") -> tuple[bool, str]:
        s = self._sid_session(sid)
        if s is None:
            return False, "未连接"
        win = self._sid_family(sid) == "windows"
        if win:
            cmd = f"Set-Location -LiteralPath '{path}' -ErrorAction Stop; pwd"
        else:
            cmd = f"cd -- {shlex.quote(path)} 2>/dev/null && pwd"
        try:
            rc, out, err = s.run(cmd, timeout=10)
        except Exception as e:  # noqa: BLE001
            return False, str(e)
        lines = [x.strip() for x in (out or "").splitlines() if x.strip()]
        if rc != 0 or not lines:
            return False, (err or "目录不存在").strip().splitlines()[-1]
        self._cwd_set(sid, lines[-1])
        return True, lines[-1]

    def term_run(self, cmd: str, done, sid: str = "") -> None:
        """在后台跑，结果回投到 Tk 线程。拼上当前目录，但终端只回显用户敲的那行。

        `sid` 决定这条命令落到哪台设备上 —— 每个终端页签带着自己那台，
        用户开三个终端并在其中两个里敲命令时不会打到同一台机器上。
        """
        s = self._sid_session(sid)
        if s is None:
            done(1, "", "未连接", 0)
            return
        cwd = self.term_cwd(sid)
        win = self._sid_family(sid) == "windows"
        # 网络设备 / console / 调试桥没有 shell 的 `cd` 语义：
        # 拼上去只会让每条命令都先报一句错（交换机直接回 % Invalid input）。
        if getattr(s, "host_kind", "") == "network" \
                or str(getattr(s, "kind", "")) in ("com", "adb", "hdc"):
            full = cmd
        elif win:
            full = f"Set-Location -LiteralPath '{cwd}' -ErrorAction SilentlyContinue; {cmd}"
        else:
            full = f"cd -- {shlex.quote(cwd)} 2>/dev/null; {cmd}"

        def work():
            t0 = time.time()
            try:
                # 提权生效了就走提权通道（root shell / sudo / 设备 enable），
                # 否则与以前一样普通执行。见 core.session.term_exec。
                rc, out, err = term_exec(s, full, timeout=180)
            except Exception as e:  # noqa: BLE001
                rc, out, err = 1, "", str(e)
            done(rc, out, err, int((time.time() - t0) * 1000))

        threading.Thread(target=work, daemon=True).start()

    def term_host_kind(self, sid: str = "") -> str:
        s = self._sid_session(sid)
        return str(getattr(s, "host_kind", "") or "") if s is not None else ""

    def term_capture(self, cmd: str, sid: str = "",
                     timeout: int = 8) -> tuple[int, str, str]:
        """同步执行一条命令，给「问一句就回」的场景用（Tab 补全查目录）。

        与 `term_run` 的差别只有同步：补全要在工作线程里拿到结果之后
        再去对齐用户当前输入，异步回调会把这段逻辑拆成三段互相传状态。
        """
        s = self._sid_session(sid)
        if s is None:
            return 1, "", "未连接"
        cwd = self.term_cwd(sid)
        if (getattr(s, "host_kind", "") == "network"
                or str(getattr(s, "kind", "")) in ("com", "adb", "hdc")):
            full = cmd
        elif self._sid_family(sid) == "windows":
            full = (f"Set-Location -LiteralPath '{cwd}' "
                    f"-ErrorAction SilentlyContinue; {cmd}")
        else:
            full = f"cd -- {shlex.quote(cwd)} 2>/dev/null; {cmd}"
        try:
            return term_exec(s, full, timeout=timeout)
        except Exception as e:  # noqa: BLE001  补全失败只需「查不到」
            return 1, "", str(e)

    def _render_device(self, dev: DeviceInfo, s):
        for w in self.kv_holder.winfo_children():
            w.destroy()
        self._kv("连接", f"{s.kind.upper()} · {s.label}", "ok")
        self._kv("操作系统", dev.os_name)
        self._kv("内核", dev.kernel)
        self._kv("架构", dev.arch)
        self._kv("主机名", dev.hostname)
        self._kv("设备类型", dev.device_type)
        self._kv("Shell", dev.shell)
        self._kv("当前用户", dev.user + ("（root）" if dev.is_root else ""))
        caps = capabilities(dev)
        if caps:
            self._kv("可用能力", " · ".join(caps), "ok")

    # ============================================================ 网络工具
    def _build_tools(self, pg):
        pg.columnconfigure(0, weight=1)
        pg.rowconfigure(1, weight=1)

        c = U.Card(pg, title="目标", hint="留空则对本机执行")
        c.grid(row=0, column=0, sticky="we")
        b = c.body
        self.v_target = tk.StringVar()
        row = U.wframe(b, "card")
        row.pack(fill="x")
        U.wlabel(row, "主机 / IP", "card", U.FONT_S).pack(side="left")
        ttk.Entry(row, textvariable=self.v_target, width=30).pack(
            side="left", padx=(10, 0))
        self.lbl_tool_os = U.wlabel(row, "未连接 · 将使用本机命令", "dim", U.FONT_XS)
        self.lbl_tool_os.pack(side="right")

        grid = U.wframe(b, "card")
        grid.pack(fill="x", pady=(U.px(10), 0))
        tools = [
            ("Ping 测试", "ping"), ("路由追踪", "trace"),
            ("IP 地址", "ip"), ("路由表", "route"),
            ("监听端口", "ports"), ("DNS 配置", "dns"),
        ]
        for i, (label, key) in enumerate(tools):
            U.RoundButton(grid, label, lambda k=key: self.do_tool(k),
                          variant="secondary", font=U.FONT_S,
                          height=30, padx=14).grid(
                row=0, column=i, padx=(0, 8), pady=2, sticky="w")

        c3 = U.Card(pg, title="输出", hint="表格是解析后的视图，原始回显随时可切回")
        c3.grid(row=1, column=0, sticky="nsew", pady=(10, 0))
        head = U.wframe(c3.body, "card")
        head.pack(fill="x")
        self.seg_tool = Segmented(head, [("table", "表格"), ("raw", "原始输出")],
                                  command=self._tool_view)
        self.seg_tool.pack(side="left")
        self.lbl_ping = U.wlabel(head, "", "dim", U.FONT_XS, justify="right",
                                 wraplength=U.px(420))
        self.lbl_ping.pack(side="right", padx=(U.px(10), 0))

        holder = U.wframe(c3.body, "card")
        holder.pack(fill="both", expand=True, pady=(U.px(8), 0))
        holder.rowconfigure(0, weight=1)
        holder.columnconfigure(0, weight=1)

        self.tbl_tool = DataTable(
            holder, TOOL_COLS["ip"], height=9, searchable=True,
            empty_title="还没有执行工具",
            empty_hint="上面选一个工具跑一下，结果会以表格显示。")
        self.tbl_tool.grid(row=0, column=0, sticky="nsew")

        self.raw_tool = tk.Frame(holder, bg=U.T.card, bd=0)
        self.raw_tool.grid(row=0, column=0, sticky="nsew")
        self.txt_tool = tk.Text(self.raw_tool, bg=U.T.console_bg, fg=U.T.console_fg,
                                font=U.MONO_S, bd=0, relief="flat",
                                highlightthickness=0, wrap="none",
                                padx=U.px(10), pady=U.px(8))
        sb = tk.Scrollbar(self.raw_tool, command=self.txt_tool.yview,
                          width=U.px(11))
        self.txt_tool.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.txt_tool.pack(side="left", fill="both", expand=True)
        self.txt_tool.configure(state="disabled")
        self.raw_tool.grid_remove()

    def _tool_view(self, key: str):
        if key == "raw":
            self.raw_tool.grid()
            self.tbl_tool.grid_remove()
            self.raw_tool.tkraise()
        else:
            self.tbl_tool.grid()
            self.raw_tool.grid_remove()
            self.tbl_tool.tkraise()

    # ============================================================ 当前设备视图
    # 这四个属性都不存状态，一律指向「当前活动的那台」。多设备切换靠改
    # SessionManager.active_id，页面里读的还是这同一套名字，改动面最小。
    @property
    def session(self):
        return self.sessions.session

    @session.setter
    def session(self, s):
        # 兼容直接赋值的旧写法（外部脚本/自测会这么干）：塞给「当前这台」，
        # 没有当前台就新建一个槽位。正常连接流程走 sessions.add()。
        if s is None:
            self.sessions.active_id = ""
            return
        slot = self.sessions.active
        if slot is None:
            self.sessions.add(s, self._local_device)
        else:
            slot.session = s
            slot.reset_sampler()

    @property
    def device(self) -> DeviceInfo:
        return self.sessions.device or self._local_device

    @property
    def dialect(self):
        return self.sessions.dialect

    @property
    def sampler(self):
        return self.sessions.sampler

    def _active_session(self):
        """工具默认跑在当前会话上；没连接就跑本机。"""
        if self.session and self.session.alive:
            return self.session
        if not getattr(self, "_local", None):
            self._local = LocalSession()
            self._local.tracer = self._trace_cmd
        return self._local

    def _active_dialect(self):
        if self.dialect:
            return self.dialect
        # 本机
        from core.detect import WindowsDialect, DarwinDialect
        if sys.platform == "win32":
            return WindowsDialect()
        if sys.platform == "darwin":
            return DarwinDialect()
        from core.detect import Dialect
        return Dialect()

    def do_tool(self, key: str):
        s = self._active_session()
        d = self._active_dialect()
        target = self.v_target.get().strip()
        if key in ("ping", "trace") and not target:
            return messagebox.showwarning("缺少目标", "请填一个主机名或 IP", parent=self)

        cmds = {
            "ping": d.ping_cmd(target, 4),
            "trace": d.traceroute_cmd(target),
            "ip": d.ip_cmd(),
            "route": d.route_cmd(),
            "ports": d.listen_ports_cmd(),
            "dns": d.dns_cmd(),
        }
        cmd = cmds[key]
        self.lbl_ping.configure(text=f"正在执行…", fg=U.T.text_dim)
        self.status.set_state("执行中…")

        def work():
            # ping / traceroute / 监听端口都要原始套接字；SSH 侧即使终端里
            # 手敲了 sudo -i，普通 exec 通道仍是登录用户，必须走 run_admin。
            # run_admin 会优先复用已提权的 root shell，其次 sudo -n，
            # 再退化到询问 sudo 密码。
            if key in ("ping", "trace", "ports"):
                rc, out, err = s.run_admin_traced(cmd, timeout=60)
            else:
                rc, out, err = s.run_traced(cmd, timeout=60)
            return key, rc, out, err

        def done(res):
            k, rc, out, err = res
            self._set_tool_out(out + (("\n[stderr]\n" + err) if err.strip() else ""))
            rows, cols, summary = self._tool_rows(k, out, rc)
            self.tbl_tool.set_columns(cols)
            self.tbl_tool.set_rows(rows)
            self.tbl_tool.set_empty(
                "这条命令没有可结构化的内容",
                f"{cmd} 的输出无法解析成表格，切到「原始输出」看原文。")
            self.lbl_ping.configure(
                text=summary, fg=U.T.text if rc == 0 else U.T.warn)
            if rows:
                self.seg_tool.select("table", fire=False)
                self._tool_view("table")
            else:
                self.seg_tool.select("raw", fire=False)
                self._tool_view("raw")
            self.status.set_state("完成" if rc == 0 else f"rc={rc}",
                                  "ok" if rc == 0 else "warn")

        self.bg(work, ok=done, err=lambda m: (
            self.lbl_ping.configure(text="失败：" + m, fg=U.T.err),
            self.status.set_state(m, "err")))

    def _set_tool_out(self, text: str) -> None:
        self.txt_tool.configure(state="normal")
        self.txt_tool.delete("1.0", "end")
        self.txt_tool.insert("1.0", self._scrub(text))
        self.txt_tool.configure(state="disabled")

    def _tool_rows(self, key: str, out: str, rc: int):
        """返回 (rows, columns, 一句话摘要)。解析不出来就回退到原始输出。"""
        cols = TOOL_COLS.get(key, TOOL_COLS["ip"])
        rows: list[dict] = []
        summary = ""
        if key == "ip":
            rows = parsers.ip_table("", out)
            summary = f"{len(rows)} 个地址"
        elif key == "route":
            rows = parsers.route_table(out)
            for r in rows:
                r["kind"] = "默认" if routes.is_default(r) else (
                    "直连" if not r.get("gateway") else "静态")
            summary = f"{len(rows)} 条路由"
        elif key == "ports":
            rows = parsers.port_table(out)
            summary = f"{len(rows)} 个监听端口"
        elif key == "dns":
            rows = parsers.dns_rows(out)
            summary = f"{len(rows)} 条 DNS 配置"
        elif key == "ping":
            series = parsers.ping_series(out)
            rows = [{"seq": x["seq"],
                     "rtt": "" if x["rtt"] is None else f"{x['rtt']:.1f}",
                     "note": "超时 / 不可达" if x["rtt"] is None else "响应",
                     "_tone": "err" if x["rtt"] is None else "ok"}
                    for x in series]
            summary = self._ping_summary(out)
        elif key == "trace":
            rows = parsers.traceroute_rows(out)
            summary = f"{len(rows)} 跳"
        if rc != 0:
            summary = (summary + " · " if summary else "") + f"rc={rc}"
        return rows, cols, summary

    @staticmethod
    def _ping_summary(out: str) -> str:
        """把 ping 回显压成一行人话。

        三种格式都要认：
          Linux     4 packets transmitted, 4 received, 0% packet loss
          Win 英文  Sent = 4, Received = 4, Lost = 0 (0% loss)
          Win 中文  已发送 = 4，已接收 = 4，丢失 = 0 (0% 丢失)
        """
        if not out.strip():
            return "无输出"
        sent = recv = loss = None
        rtt = ""
        avg = mn = mx = None

        # ---- 包数
        m = re.search(r"(\d+)\s+packets transmitted,\s*(\d+)\s+(?:packets\s+)?received",
                      out)
        if m:
            sent, recv = int(m.group(1)), int(m.group(2))
            loss = 0 if sent == 0 else round((sent - recv) * 100 / sent)
        if sent is None:
            m = re.search(r"Sent\s*=\s*(\d+)\s*[,，]\s*Received\s*=\s*(\d+)"
                          r"\s*[,，]\s*Lost\s*=\s*(\d+)", out)
            if m:
                sent, recv, loss = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if sent is None:
            m = re.search(r"已发送\s*=\s*(\d+)\s*[，,]\s*已接收\s*=\s*(\d+)"
                          r"\s*[，,]\s*丢失\s*=\s*(\d+)", out)
            if m:
                sent, recv, loss = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if sent is None:
            # 兜底：从「X% 丢失 / X% loss」反推
            m = re.search(r"(\d+)%\s*(?:丢失|loss)", out)
            if m:
                loss = int(m.group(1))
                sent = 4
                recv = round(sent * (100 - loss) / 100)

        # ---- 往返时间
        m = re.search(r"=\s*[\d.]+/([\d.]+)/([\d.]+)/[\d.]+\s*ms", out)
        if m:
            avg, mx = m.group(1), m.group(2)
            mn = re.search(r"=\s*([\d.]+)/", out)
            mn = mn.group(1) if mn else avg
        if avg is None:
            m = re.search(r"Minimum\s*=\s*(\d+)ms\s*[,，]\s*Maximum\s*=\s*(\d+)ms"
                          r"\s*[,，]\s*Average\s*=\s*(\d+)ms", out)
            if m:
                mn, mx, avg = m.group(1), m.group(2), m.group(3)
        if avg is None:
            m = re.search(r"最短\s*=\s*(\d+)ms\s*[，,]\s*最长\s*=\s*(\d+)ms"
                          r"\s*[，,]\s*平均\s*=\s*(\d+)ms", out)
            if m:
                mn, mx, avg = m.group(1), m.group(2), m.group(3)
        if avg is not None:
            rtt = f" · 平均 {avg} ms（最小/最大 {mn}/{mx}）"

        if sent is None:
            # 连不上时 Windows 只给一句人话，没有统计
            for hint in ("请求超时", "无法访问目标主机", "找不到主机",
                         "could not find host", "Request timed out",
                         "Destination host unreachable", "100% packet loss"):
                if hint.lower() in out.lower():
                    return f"目标无响应（{hint}）"
            return "已执行（输出格式未识别）"
        return f"发送 {sent} · 接收 {recv} · 丢包 {loss}%{rtt}"

    # ============================================================ 系统信息
    def _build_sys(self, pg):
        pg.columnconfigure(0, weight=1)
        pg.rowconfigure(2, weight=1)

        c = U.Card(pg, title="系统概览", hint="按探测到的系统生成命令")
        c.grid(row=0, column=0, sticky="we")
        b = c.body
        row = U.wframe(b, "card")
        row.pack(fill="x")
        for label, key in (("版本信息", "os"), ("负载", "uptime"),
                           ("磁盘", "disk"), ("进程 TOP", "top")):
            U.RoundButton(row, label, lambda k=key: self.do_sys(k),
                          variant="secondary", font=U.FONT_S,
                          height=30, padx=14).pack(side="left", padx=(0, 8))
        U.RoundButton(row, "重新探测设备", self._redetect, variant="ghost",
                      font=U.FONT_S, height=30, padx=12).pack(side="right")

        self.kk_sys = KVGrid(b, columns=3)
        self.kk_sys.pack(fill="x", pady=(U.px(12), 0))
        self.kk_sys.set_items([("系统", "尚未读取", None), ("内核", "—", None),
                               ("架构", "—", None)])

        head = U.wframe(pg, "page")
        head.grid(row=1, column=0, sticky="we", pady=(U.px(10), 0))
        self.seg_sys = Segmented(head, [("disk", "磁盘"), ("proc", "进程"),
                                        ("raw", "原始输出")],
                                 command=self._sys_view)
        self.seg_sys.pack(side="left")
        self.lbl_sys = U.wlabel(head, "", "pagedim", U.FONT_XS)
        self.lbl_sys.pack(side="right")

        c2 = U.Card(pg, title="明细")
        c2.grid(row=2, column=0, sticky="nsew", pady=(U.px(8), 0))
        holder = U.wframe(c2.body, "card")
        holder.pack(fill="both", expand=True)
        holder.rowconfigure(0, weight=1)
        holder.columnconfigure(0, weight=1)

        self.tbl_disk = DataTable(holder, SYS_COLS["disk"], height=8,
                                  searchable=False,
                                  empty_title="还没有读取磁盘",
                                  empty_hint="点上面的「磁盘」。")
        self.tbl_proc = DataTable(holder, SYS_COLS["proc"], height=8,
                                  searchable=True,
                                  empty_title="还没有读取进程",
                                  empty_hint="点上面的「进程 TOP」。")
        self.raw_sys = tk.Frame(holder, bg=U.T.card, bd=0)
        self.txt_sys = tk.Text(self.raw_sys, bg=U.T.console_bg, fg=U.T.console_fg,
                               font=U.MONO_S, bd=0, relief="flat",
                               highlightthickness=0, wrap="none",
                               padx=U.px(10), pady=U.px(8))
        sb = tk.Scrollbar(self.raw_sys, command=self.txt_sys.yview, width=U.px(11))
        self.txt_sys.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.txt_sys.pack(side="left", fill="both", expand=True)
        self.txt_sys.configure(state="disabled")

        for w in (self.tbl_disk, self.tbl_proc, self.raw_sys):
            w.grid(row=0, column=0, sticky="nsew")
        self._sys_views = {"disk": self.tbl_disk, "proc": self.tbl_proc,
                           "raw": self.raw_sys}
        self._sys_view("disk")

    def _sys_view(self, key: str):
        for k, w in self._sys_views.items():
            if k == key:
                w.grid()
                w.tkraise()
            else:
                w.grid_remove()

    def do_sys(self, key: str):
        s = self._active_session()
        d = self._active_dialect()
        cmd = {"os": d.os_info_cmd(), "uptime": d.uptime_cmd(),
               "disk": d.disk_cmd(), "top": d.top_cmd()}[key]
        self.status.set_state("执行中…")

        def work():
            return key, s.run_traced(cmd, timeout=60)

        def done(res):
            k, (rc, out, err) = res
            body = out or err
            self.txt_sys.configure(state="normal")
            self.txt_sys.delete("1.0", "end")
            self.txt_sys.insert("1.0", self._scrub(body))
            self.txt_sys.configure(state="disabled")
            if k == "os":
                self.kk_sys.set_items(self._os_overview(body))
                self._sys_view("raw")
                self.seg_sys.select("raw", fire=False)
                self.lbl_sys.configure(text="版本信息已解析到上方概览")
            elif k == "uptime":
                rows = self._uptime_rows(body)
                self.kk_sys.set_items(rows[:3] + self.kk_sys_items_keep())
                self._sys_view("raw")
                self.seg_sys.select("raw", fire=False)
                self.lbl_sys.configure(text=body.strip().splitlines()[0][:80]
                                       if body.strip() else "")
            elif k == "disk":
                rows = parsers.disk_table(body)
                self.tbl_disk.set_rows(rows)
                self._sys_view("disk")
                self.seg_sys.select("disk", fire=False)
                self.lbl_sys.configure(text=f"{len(rows)} 个分区")
            elif k == "top":
                rows = parsers.proc_table(body)
                fam = self._effective_device().os_family
                self.tbl_proc.set_columns(
                    SYS_COLS["proc_win"] if fam == "windows" else SYS_COLS["proc"])
                self.tbl_proc.set_rows(rows)
                self._sys_view("proc")
                self.seg_sys.select("proc", fire=False)
                self.lbl_sys.configure(text=f"{len(rows)} 个进程")
            self.status.set_state("完成" if rc == 0 else f"rc={rc}",
                                  "ok" if rc == 0 else "warn")

        self.bg(work, ok=done, err=lambda m: self.status.set_state(m, "err"))

    def kk_sys_items_keep(self):
        """切换概览内容时保留「系统 / 内核 / 架构」这三项。"""
        d = self.device if self.device.os_family else self._effective_device()
        return [("系统", d.os_name or d.os_family, "brand"),
                ("内核", d.kernel or "—", None),
                ("架构", d.arch or "—", None)]

    def _os_overview(self, text: str) -> list[tuple]:
        d = self.device if self.device.os_family else self._effective_device()
        items = [("系统", d.os_name or d.os_family, "brand"),
                 ("内核", d.kernel or "—", None),
                 ("架构", d.arch or "—", None)]
        pairs = []
        for ln in text.splitlines():
            if ":" in ln:
                k, _, v = ln.partition(":")
                if v.strip():
                    pairs.append((k.strip(), v.strip().strip('"')))
        want = ("PRETTY_NAME", "VERSION", "NAME", "ID", "OS 名称", "OS 版本",
                "系统型号", "系统类型", "处理器", "物理内存总量", "OS Name",
                "OS Version", "System Model", "Processor", "Total Physical Memory")
        seen = set()
        for k, v in pairs:
            if k in want and k not in seen:
                seen.add(k)
                label = {"PRETTY_NAME": "发行版", "VERSION": "版本",
                         "NAME": "名称", "ID": "ID"}.get(k, k)
                items.append((label, v[:52], None))
        # uname 行
        m = re.search(r"^(Linux|Darwin|FreeBSD)\s+(\S+)\s+(\S+)", text, re.M)
        if m:
            items.append(("主机名", m.group(2), None))
        if len(items) < 5:
            items.append(("提示", "未识别到发行版信息，原始输出里有完整内容", "warn"))
        return items[:9]

    def _uptime_rows(self, text: str) -> list[tuple]:
        out = []
        m = re.search(r"up\s+([^,]+)", text)
        if m:
            out.append(("已运行", m.group(1).strip(), "brand"))
        m = re.search(r"load averages?:\s*([\d.]+)[,\s]+([\d.]+)[,\s]+([\d.]+)",
                      text)
        if m:
            out.append(("负载 (1/5/15)", "/".join(m.groups()), None))
        m = re.search(r"\busers?,\s*|(\d+)\s+users?", text)
        if m and m.group(1):
            out.append(("登录用户", m.group(1), None))
        if not out:
            out.append(("负载", text.strip().splitlines()[0][:60] if text.strip() else "—", None))
        return out

    def _redetect(self):
        s = self._active_session()

        def work():
            return detect(s)

        def ok(dev):
            slot = self.sessions.active
            if slot is not None:
                slot.device = dev
                slot.dialect = dialect_for(dev)
                slot.reset_sampler()
                self._render_device(dev, slot.session)
            else:
                self._local_device = dev
            self.status.set_device(dev.hostname or dev.os_name, dev.os_family)
            self.pill_dev.set(dev.os_name or "已连接", "ok")
            messagebox.showinfo("探测完成",
                                f"{dev.os_name}\n{dev.kernel}\n{dev.device_type}",
                                parent=self)

        self.bg(work, ok=ok, err=lambda m: messagebox.showerror("探测失败", m, parent=self))

    # ============================================================ VPN 模块
    def _build_vpn(self, pg):
        """证书控制台直接长在这一页里（不再是独立进程）。

        它本身就是个 tk.Frame，这里只负责挂上去 + 首次进入时才读磁盘。
        """
        pg.columnconfigure(0, weight=1)
        pg.rowconfigure(0, weight=1)
        from vpncert_gui import App as VpnConsole
        self.vpn_console = VpnConsole(pg, embedded=True,
                                      on_status=self._vpn_status,
                                      on_quit=self._quit_app)
        self.vpn_console.grid(row=0, column=0, sticky="nsew")

    def _vpn_status(self, text: str) -> None:
        """控制台内部的状态文案转发到主程序状态栏。"""
        try:
            tone = "err" if str(text).startswith("✗") else \
                "ok" if str(text).startswith("✓") else None
            self.status.set_state(str(text)[:110], tone)
        except Exception:  # noqa: BLE001
            pass

    def _vpn_boot(self) -> None:
        if getattr(self, "_vpn_booted", True):
            return
        self._vpn_booted = True
        try:
            self.vpn_console.boot()
        except Exception as e:  # noqa: BLE001
            self.status.set_state(f"隧道服务管理初始化失败：{e}", "err")

    # ============================================================ 防火墙模块
    # ============================================================ 应用锁
    def _lock_btn_text(self) -> str:
        return "🔒 锁定" if self.lock.enabled() else "设置锁"

    def _watch_activity(self):
        for seq in ("<Any-KeyPress>", "<Any-ButtonPress>", "<MouseWheel>"):
            self.bind_all(seq, self._touch, add="+")
        self._lock_tick()

    def _touch(self, _e=None):
        self._last_active = time.time()

    def _lock_tick(self):
        try:
            if self._lock_overlay is None and self.lock.enabled():
                t = self.lock.timeout()
                if t and time.time() - self._last_active > t:
                    self._show_lock("闲置超时，已自动锁定")
        except Exception:  # noqa: BLE001
            pass
        if not self._alive:
            return
        try:
            self._lock_after = self.after(5000, self._lock_tick)
        except tk.TclError:
            self._lock_after = None

    def _maybe_lock_on_start(self):
        if not self.lock.enabled():
            return
        if self.lock.auto_login():
            ok, _ = self.lock.unlock_with_remembered()
            if ok:
                return
        self._show_lock("启动需要解锁")

    def _show_lock(self, reason: str = ""):
        """锁屏：紧凑卡片 + 明确的解锁按钮。

        之前用 `U.Card` 自适应高度，在部分 DPI / ttk 环境下输入框和按钮会被
        算成 0 高而看不见 —— 这里改成固定宽度 + 逐项显式 pack，并保留抖动反馈。
        """
        if self._lock_overlay is not None:
            return
        try:
            self._disconnect()
        except Exception:  # noqa: BLE001
            pass
        self.lock.forget()

        ov = tk.Frame(self, bg=U.T.page, bd=0, highlightthickness=0)
        ov.place(x=0, y=0, relwidth=1, relheight=1)
        ov.lift()
        wrap = tk.Frame(ov, bg=U.T.page, bd=0)
        wrap.place(relx=0.5, rely=0.42, anchor="center")

        card = tk.Frame(wrap, bg=U.T.card, bd=0, highlightthickness=1,
                        highlightbackground=U.T.border)
        card.pack()
        body = tk.Frame(card, bg=U.T.card, bd=0)
        body.pack(padx=U.px(26), pady=U.px(22))

        # 一把锁的小图标（Canvas 自绘，不依赖图片资源）
        icon = tk.Canvas(body, width=U.px(46), height=U.px(46),
                         bg=U.T.card, highlightthickness=0, bd=0)
        icon.pack()
        icon.create_arc(U.px(11), U.px(4), U.px(35), U.px(28), start=0,
                        extent=180, style="arc", outline=U.T.brand,
                        width=max(2, U.px(2.2)))
        icon.create_rectangle(U.px(8), U.px(18), U.px(38), U.px(42),
                              outline=U.T.brand, width=max(2, U.px(2.2)),
                              fill=U.T.brand_soft)
        icon.create_oval(U.px(21), U.px(26), U.px(25), U.px(30),
                         outline="", fill=U.T.brand)
        icon.create_line(U.px(23), U.px(30), U.px(23), U.px(35),
                         fill=U.T.brand, width=max(2, U.px(2)))

        tk.Label(body, text="应用已锁定", bg=U.T.card, fg=U.T.text,
                 font=U.FONT_T).pack(pady=(U.px(10), 0))
        tk.Label(body, text=reason or "输入密码解锁", bg=U.T.card,
                 fg=U.T.text_dim, font=U.FONT_XS).pack(pady=(U.px(3), 0))

        v = tk.StringVar()
        e = ttk.Entry(body, textvariable=v, show="*", width=26, font=U.FONT)
        e.pack(fill="x", pady=(U.px(14), 0), ipady=U.px(2))
        msg = tk.Label(body, text="", bg=U.T.card, fg=U.T.err, font=U.FONT_XS)
        msg.pack(pady=(U.px(6), 0))

        btn = U.RoundButton(body, "解 锁", None, variant="primary",
                            height=34, padx=18, font=U.FONT_B)
        btn.pack(fill="x", pady=(U.px(8), 0))
        quit_btn = U.RoundButton(body, "退出程序", lambda: self._quit_app(),
                                 variant="ghost", height=30, padx=12,
                                 font=U.FONT_S)
        quit_btn.pack(pady=(U.px(6), 0))

        def shake(i: int = 0):
            if i >= 6:
                try:
                    wrap.place_configure(x=0)
                except tk.TclError:
                    pass
                return
            try:
                wrap.place_configure(x=U.px(9 if i % 2 == 0 else -9))
            except tk.TclError:
                return
            self.after(45, shake, i + 1)

        def unlock(_e=None):
            if self.lock.check(v.get()):
                self.lock.adopt(v.get())
                self._last_active = time.time()
                ov.destroy()
                self._lock_overlay = None
                self.status.set_state("已解锁", "ok")
                return
            msg.configure(text="密码不对，再试一次")
            v.set("")
            e.focus_set()
            shake()

        btn.command = unlock
        e.bind("<Return>", unlock)
        self._lock_overlay = ov
        self.after(60, lambda: (e.focus_force(), e.icursor("end")))

    def _lock_dialog(self):
        if not self.lock.enabled():
            self._open_lock_window()
            return
        m = tk.Menu(self, tearoff=0)
        m.add_command(label="立即锁定", command=lambda: self._show_lock("已手动锁定"))
        m.add_command(label="锁设置…", command=self._open_lock_window)
        m.add_separator()
        m.add_command(label="关闭应用锁", command=self._open_lock_window)
        m.tk_popup(self.winfo_pointerx(), self.winfo_pointery())

    def _open_lock_window(self):
        """锁设置。已启用时必须先输当前密码才能改 / 关 —— 否则锁没意义。"""
        enabled = self.lock.enabled()
        dlg = tk.Toplevel(self)
        dlg.title("应用锁")
        dlg.configure(bg=U.T.page)
        dlg.transient(self)
        dlg.resizable(False, False)

        card = U.Card(dlg, pad=20)
        card.pack(fill="both", expand=True, padx=U.px(12), pady=U.px(12))
        b = card.body
        U.wlabel(b, "应用锁", "card", U.FONT_H).pack(anchor="w")
        U.wlabel(b, self.lock.describe(), "dim", U.FONT_S).pack(
            anchor="w", pady=(U.px(3), U.px(12)))

        v_old = tk.StringVar()
        v_pw, v_pw2 = tk.StringVar(), tk.StringVar()
        v_min = tk.StringVar(value=str(max(0, self.lock.timeout() // 60)))
        v_rem = tk.BooleanVar(value=self.lock.auto_login())

        def field(label: str, var: tk.StringVar, hint: str = ""):
            U.wlabel(b, label, "card", U.FONT_S).pack(anchor="w")
            ent = ttk.Entry(b, textvariable=var, show="*", width=32)
            ent.pack(fill="x", pady=(U.px(3), U.px(8)))
            if hint:
                U.wlabel(b, hint, "mute", U.FONT_XS).pack(
                    anchor="w", pady=(0, U.px(8)))
            return ent

        e_old = None
        if enabled:
            e_old = field("当前密码（修改必须验证）", v_old,
                          "已启用应用锁，改密码或关闭都要先输对当前密码。")
        field("新密码（至少 6 位）", v_pw)
        field("再输一次", v_pw2)

        r = U.wframe(b, "card")
        r.pack(fill="x", pady=(U.px(2), 0))
        U.wlabel(r, "闲置", "card", U.FONT_S).pack(side="left")
        ttk.Entry(r, textvariable=v_min, width=6).pack(side="left", padx=(6, 4))
        U.wlabel(r, "分钟后锁定（0 = 永不）", "card", U.FONT_S).pack(side="left")
        U.Check(b, "记住密码（本机加密保存，启动自动解锁）", v_rem).pack(
            anchor="w", pady=(U.px(10), 0))

        msg = U.wlabel(b, "", "err", U.FONT_XS, justify="left",
                       wraplength=U.px(400))
        msg.pack(anchor="w", pady=(U.px(8), 0))
        act = U.wframe(b, "card")
        act.pack(fill="x", pady=(U.px(12), 0))

        def apply_pw(close_lock: bool = False):
            old = v_old.get() if enabled else None
            if v_pw.get() != v_pw2.get():
                return msg.configure(text="两次输入不一致")
            try:
                mins = int(v_min.get() or "30")
            except ValueError:
                return msg.configure(text="分钟数必须是数字")
            if close_lock:
                ok, text = self.lock.clear_password(old_password=old)
                if not ok:
                    return msg.configure(text=text)
                self._settings_sync()
                self.toast(text, "ok")
                dlg.destroy()
                return
            ok, text = self.lock.set_password(
                v_pw.get(), timeout=0 if mins <= 0 else mins * 60,
                remember=v_rem.get(), old_password=old)
            if not ok:
                return msg.configure(text=text)
            self._settings_sync()
            self.toast(text, "ok")
            dlg.destroy()

        U.RoundButton(act, "保存" if enabled else "启用", apply_pw,
                      variant="primary", height=32, padx=18).pack(side="left")
        if enabled:
            U.RoundButton(act, "关闭应用锁",
                          lambda: apply_pw(close_lock=True),
                          variant="danger", height=32, padx=14).pack(
                side="left", padx=(U.px(8), 0))
        U.RoundButton(act, "取消", dlg.destroy, variant="ghost",
                      height=32, padx=14).pack(side="right")

        w = U.px(470)
        dlg.update_idletasks()
        h = dlg.winfo_reqheight()
        x = self.winfo_rootx() + max(0, (self.winfo_width() - w) // 2)
        y = self.winfo_rooty() + max(0, (self.winfo_height() - h) // 3)
        dlg.geometry(f"{w}x{h}+{x}+{y}")
        if e_old is not None:
            e_old.focus_set()
        else:
            dlg.focus_set()
        dlg.grab_set()

def _emit_console(text: str) -> bool:
    """把一段文本写到 stdout，写成功返回 True。

    windowed 的 onefile exe（PyInstaller `console=False`）在**既没有控制台、也没有
    重定向**时 `sys.stdout` 是 None —— 直接 print 会 AttributeError，被吞掉之后
    表现就是「敲了 --version 什么也没发生」。所以顺序是：
    现成的 stdout → 挂到父进程控制台（ATTACH_PARENT_PROCESS）→ 都不行返回 False。
    """
    out = sys.stdout
    if out is None and os.name == "nt":
        try:
            import ctypes
            # ATTACH_PARENT_PROCESS = -1，父进程有控制台才返回非 0
            if ctypes.windll.kernel32.AttachConsole(-1):
                out = open("CONOUT$", "w", encoding="utf-8", errors="replace")
        except OSError:
            out = None
    if out is None:
        return False
    try:
        out.write(text)
        out.flush()
        return True
    except (OSError, ValueError, AttributeError):
        return False


def _emit_version() -> bool:
    return _emit_console(f"{APP_NAME} v{APP_VER}\n")


def _tools_report() -> str:
    """`--check-tools` 的输出：ADB / HDC 到底用的是哪一份、端口归谁。

    为什么要有：用户报「ADB 连不上」时，第一件要确认的事就是
    「你用的是 PATH 里那份旧的，还是程序 bin 里那份」。让他在命令行跑一下
    就能把答案贴回来，比来回猜十轮快。
    """
    from core import devtools
    lines = [f"{APP_NAME} v{APP_VER}",
             f"应用目录：{devtools.app_dir()}",
             f"内置 bin ：{devtools.bin_dir()}",
             ""]
    for bus in ("adb", "hdc"):
        label = devtools.BUS[bus]["label"]
        port = devtools.BUS[bus]["port"]
        info = devtools.resolve_tool(bus, "auto")
        if info.get("exists"):
            ver = devtools.tool_version(bus, "auto") or "版本未知"
            where = "环境变量" if info.get("src_used") == "env" else "内置 bin"
            lines.append(f"{label}: {info['path']}  ({where})")
            lines.append(f"      {ver}")
        else:
            lines.append(f"{label}: 未找到")
            for ln in str(info.get("error") or "").splitlines():
                lines.append(f"      {ln}")
        owner = devtools.port_owner(port)
        if owner:
            lines.append(f"      端口 {port}: {owner.get('name') or '未知进程'}"
                         f"（PID {owner.get('pid')}） {owner.get('path') or ''}")
        else:
            lines.append(f"      端口 {port}: 空闲")
        lines.append("")
    return "\n".join(lines)


def main():
    # 一次性 UAC 提权助手（由「以管理员身份运行」拉起）：**不开窗口、不建 Tk**，
    # 只从指定目录里领命令、把结果写回去，主程序退出时它自己退出。
    # 必须排在单实例检查和 Tk 之前，否则提权进程会去抢互斥量、再建一个窗口。
    if "--elev-serve" in sys.argv:
        i = sys.argv.index("--elev-serve")
        path = sys.argv[i + 1] if i + 1 < len(sys.argv) else ""
        parent = 0
        if "--parent" in sys.argv:
            j = sys.argv.index("--parent")
            try:
                parent = int(sys.argv[j + 1])
            except (IndexError, ValueError):
                parent = 0
        raise SystemExit(elev.serve(path, parent))

    # `--version`：只打一行就退，**不建 Tk、不碰 data/**。
    # 以前它只挂在 `_NO_SINGLETON` 名单里、没有处理分支 → 敲了会照常起 GUI，
    # windowed 下又没有 stdout，看起来就是「无输出 + 卡住」。发版自检要用它。
    if "--version" in sys.argv:
        if not _emit_version():
            # 双击运行（无控制台、无可重定向流）才走弹窗；自动化调用一定有
            # stdout，不会弹 —— 弹窗会卡死自测脚本。
            try:
                messagebox.showinfo(f"{APP_NAME} 版本", f"v{APP_VER}")
            except tk.TclError:
                pass
        return

    # `--check-tools`：打印 ADB / HDC 的解析结果与端口占用，只读、不建 Tk。
    # 排障时让用户跑一下把输出贴回来，能省掉「你 PATH 里是不是有个旧 adb」的猜谜。
    if "--check-tools" in sys.argv:
        report = _tools_report()
        if not _emit_console(report + "\n"):
            try:
                messagebox.showinfo("调试组件检查", report)
            except tk.TclError:
                pass
        return

    DATA_DIR.mkdir(parents=True, exist_ok=True)

    # 启动界面偏好：单一入口按设置拉起经典 / 新版。Electron 切回经典时由
    # Explorer 启动（不带参数），用一次性标记告诉这里别再弹回 Electron。
    _from_electron = "--ui=classic" in sys.argv
    _marker = DATA_DIR / "switch_to_classic.json"
    if _marker.is_file():
        _from_electron = True
        try:
            _marker.unlink()
        except OSError:
            pass
    if not _from_electron:
        try:
            import json
            _pref = json.loads((DATA_DIR / "settings.json").read_text(
                encoding="utf-8")).get("startup_ui", "classic")
        except (OSError, ValueError, TypeError):
            _pref = "classic"
        if _pref == "electron":
            _ok, _err = uiswitch.switch_to_electron()
            if _ok:
                return

    # 任务栏图标身份必须**早于第一个 Tk 窗口**设置：AppUserModelID 一旦在窗口
    # 建好之后才调，explorer 已把这个进程归到 python.exe / 默认组，任务栏就顶着
    # Tk 羽毛图标 —— 哪怕标题栏、托盘都是对的（用户截图就是这个现象）。
    # ToolboxApp.__init__ 里那次是兜底（测试脚本直接 new App 不走 main）。
    set_app_id("TerminalToolbox.App.1")

    # 隧道控制台已经内嵌在「隧道服务管理」页里，不再有 --vpncert 子进程形态。
    # 想单独调它可以直接 `python vpncert_gui.py`（它自己能独立跑）。

    # 单实例（参考微信）：已经有一套在跑，就把那个窗口叫到前台，自己退出。
    #
    # 早先的做法是「带 --page / --no-probe / --dark 就整个跳过单实例」，
    # 因为 _texe 要连着起好几次窗口。代价是测试实例能和用户那个并存 ——
    # 托盘里堆出两三个图标，用户分不清哪个是自己开的。
    # 现在只让 `--smoke` / `--version`（根本不出窗口的那种）跳过，
    # 其余情况一律走单实例；测试脚本改用 `--instance-key <名字>` 换命名空间，
    # 例如 `--instance-key exe`，各测各的，谁也不挡谁。
    _NO_SINGLETON = ("--smoke", "--version", "--check-tools", "--elev-serve")
    if not any(a in sys.argv for a in _NO_SINGLETON):
        key = singleinstance.key_from_argv(sys.argv)
        # 「把已有那个窗口叫到前台」这条兜底是按**窗口标题**找的，不认命名空间。
        # 测试实例（--instance-key exeN）被拦时要是也走这条路，就会把用户正在
        # 用的那个窗口拉到前面来 —— 测试不该碰用户的东西。
        is_default = key == singleinstance.DEFAULT_KEY
        # `--elev-restart` 是新进程的标记：老进程刚放锁、还要几百毫秒才退，
        # 这里必须**等一会儿**再抢。一撞就退正是「点完 UAC 闪退」的那条路。
        if "--elev-restart" in sys.argv:
            got = singleinstance.wait_acquire(key, timeout=25.0)
        else:
            got = singleinstance.acquire(key)
        if not got:
            singleinstance.wake(key)        # 叫醒它（本版本起会自己弹到前台）
            if is_default:
                # 老版本收不到事件，兜底直接动它的窗口，然后自己退出。
                singleinstance.bring_to_front(APP_NAME)
            return

    if "--dark" in sys.argv:
        U.T = U.DARK
    app = ToolboxApp()
    # 界面切换：标记当前为经典版；若上次从 Electron 切回，恢复当时的页面
    _prev_ui = uiswitch.read()
    _want_page = uiswitch.to_classic_page(_prev_ui.get("page", ""))
    uiswitch.write("classic", _want_page, active_sid=_prev_ui.get("active_sid", ""))
    if _want_page in app._pages:
        app.after(200, lambda p=_want_page: app.nav.select(p))
    if "--page" in sys.argv:
        i = sys.argv.index("--page")
        if i + 1 < len(sys.argv):
            want = NAV_ALIAS.get(sys.argv[i + 1], sys.argv[i + 1])
            if want == "ai":
                # 助手已经不占选项卡了，但 --page ai 还得能用
                app.after(200, app.ai_dock_open)
                want = "hosts"
            if want in app._pages:
                app.nav.select(want)
    if "--smoke" in sys.argv:
        app.after(1500, app.destroy)
    app.mainloop()


if __name__ == "__main__":
    main()
