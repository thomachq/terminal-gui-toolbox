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


def write(ui: str, page: str = "") -> None:
    try:
        ui_state_path().parent.mkdir(parents=True, exist_ok=True)
        ui_state_path().write_text(
            json.dumps({"ui": ui, "page": page or "", "ts": time.time()},
                       ensure_ascii=False), encoding="utf-8")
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
    """从经典版切到 Electron：写状态 → 起 Electron → 本进程随后退出。"""
    exe = electron_exe()
    if not exe:
        return False, "找不到 Electron 运行时（runtime\\electron.exe）"
    write("electron", page)
    try:
        cwd = str(Path(exe).parents[1])  # runtime\electron.exe → 部署根
        subprocess.Popen([exe, "."], cwd=cwd, close_fds=True)
        return True, ""
    except OSError as e:
        return False, str(e)
