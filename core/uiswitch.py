# -*- coding: utf-8 -*-
"""经典版 ↔ Electron 版切换：单窗口 + 状态保留。

两边共用 data/ui_state.json：
  {"ui": "classic"|"electron", "page": "<当前页>", "ts": <秒>}

切换方向只有两条，且**任何时刻只保留一个窗口**：
  Electron --(点「经典版」)--> 写 ui=classic + page → 起经典版 → Electron 退出
  经典版  --(点「新版界面」)--> 写 ui=electron + page → 起 Electron → 经典版退出

状态保留的范围：
  · 当前页：ui_state.page，两边启动时恢复
  · 助手会话：data/agent_sessions（本来就共用，见 core/aisession）
  · 主机档案 / 凭证 / 脚本 / 模型：data/ 下同一份，本来就共用
"""
from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path


def data_dir() -> Path:
    env = str(os.environ.get("TB_DATA_DIR") or "").strip()
    if env:
        return Path(env).expanduser().resolve()
    # 与 app.py 的 APP_DIR 一致：PyInstaller 下 __file__ 指向 _MEIPASS，
    # 必须用 sys.executable 的父目录才是 exe 旁的 data。
    import sys
    app_dir = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) \
        else Path(__file__).resolve().parents[1]
    return app_dir / "data"


def ui_state_path() -> Path:
    return data_dir() / "ui_state.json"


def read() -> dict:
    try:
        obj = json.loads(ui_state_path().read_text(encoding="utf-8"))
        return obj if isinstance(obj, dict) else {}
    except (OSError, ValueError):
        return {}


#: 页 ID 映射：经典版用英文 key，Electron 用中文页名。
#: ui_state.page 统一存**经典 key**，两边各自转成本端的页 ID。
PAGE_TO_CLASSIC = {
    "连接": "conn", "终端": "term", "主机管理": "hosts", "代理池": "proxy",
    "凭证管理": "cred", "脚本库": "script", "网络工具": "tools",
    "远程管理": "rmt", "系统信息": "sys", "文件管理": "files",
    "路由表": "routes", "安全中心": "sec", "Docker": "docker",
    "Web 服务": "web", "数据库": "db", "计划任务": "cron",
    "隧道服务": "vpn", "智能体接入": "api",
}
CLASSIC_TO_PAGE = {v: k for k, v in PAGE_TO_CLASSIC.items()}
CLASSIC_TO_PAGE.update({"net": "tools", "firewall": "sec", "settings": "api"})


def to_classic_page(page: str) -> str:
    """任意一端的页 ID → 经典 key（存盘统一格式）。"""
    s = str(page or "").strip()
    return PAGE_TO_CLASSIC.get(s, s)


def to_electron_page(key: str) -> str:
    """经典 key → Electron 中文页名。"""
    s = str(key or "").strip()
    return CLASSIC_TO_PAGE.get(s, s)


def write(ui: str, page: str = "", **extra) -> None:
    try:
        ui_state_path().parent.mkdir(parents=True, exist_ok=True)
        payload = {"ui": ui, "page": to_classic_page(page), "ts": time.time()}
        payload.update({k: v for k, v in extra.items() if v is not None})
        ui_state_path().write_text(
            json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def electron_exe() -> str:
    """Electron 启动器：优先部署目录，其次仓库里的 node_modules。"""
    root = Path(__file__).resolve().parents[1]
    candidates = [
        Path(r"D:\Tools\Terminal-GUI-Toolbox-Electron\runtime\electron.exe"),
        root / "electron" / "node_modules" / "electron" / "dist" / "electron.exe",
    ]
    for p in candidates:
        if p.is_file():
            return str(p)
    return ""


def switch_to_electron(page: str = "") -> tuple[bool, str]:
    """从经典版切到 Electron：写状态 → 唤醒/起 Electron → 本进程随后退出。

    新→经典时 Electron 不退出，只隐藏成无窗口宿主（见 main/index.ts）。
    这时不能再起第二个实例（桥端口会冲突），只写 show_electron.json 唤醒它。
    """
    d = data_dir()
    hidden = d / "electron_hidden.json"
    write("electron", page)
    try:
        if hidden.is_file():
            (d / "show_electron.json").write_text(
                json.dumps({"ts": time.time()}), encoding="utf-8")
            return True, ""
        exe = electron_exe()
        if not exe:
            return False, "找不到 Electron 运行时（runtime\\electron.exe）"
        cwd = str(Path(exe).parents[1])  # runtime\electron.exe → 部署根
        subprocess.Popen([exe, "."], cwd=cwd, close_fds=True)
        return True, ""
    except OSError as e:
        return False, str(e)
