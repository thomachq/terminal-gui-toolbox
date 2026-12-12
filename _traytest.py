# -*- coding: utf-8 -*-
"""托盘与退出机制自检。

用户 2026-10-23 报的问题：关掉窗口后进程还在，任务栏右下角也找不到图标。
根因是 `close_to_tray` 默认 True —— 点 × 只是藏进托盘，而 Win11 默认把新
图标塞进「︿」溢出区，用户看不见就只能去任务管理器强杀。

本测试锁死三件事：
  1. 托盘底层（Shell_NotifyIconW）在本机真能起来；
  2. 默认**不**驻留托盘 —— 点 × 直接退；
  3. 真要收进托盘时，会画一个自己的提示窗（不依赖系统气泡）。

跑法：<系统 Python，需带 tkinter> _traytest.py
"""
from __future__ import annotations

import sys
import tkinter as tk
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

PASS, FAIL = 0, 0
RESULTS: list[tuple[bool, str, str]] = []


def chk(ok, name: str, detail: str = "") -> bool:
    global PASS, FAIL
    if ok:
        PASS += 1
    else:
        FAIL += 1
    RESULTS.append((bool(ok), name, str(detail)))
    print(("  [PASS] " if ok else "  [FAIL] ") + name
          + (f"  —— {detail}" if detail and not ok else ""))
    return bool(ok)


def pump(win, seconds: float = 0.2) -> None:
    import time
    end = time.time() + seconds
    while time.time() < end:
        try:
            win.update()
        except tk.TclError:
            return
        time.sleep(0.02)


class FakeTray:
    """假托盘：只提供 app 用到的几个接口，避免测试时真去弹气泡。

    `visible` / `_add_icon` 是 v1.0.42 起 app 收起前必问的两个接口：
    图标真在任务栏上才允许 withdraw（见 `ToolboxApp._tray_ready`）。
    """

    def __init__(self, running: bool = True, visible: bool = True,
                 readd_ok: bool = True, rect: tuple[int, int, int, int] | None = None):
        self.running = running
        self._visible = bool(visible)
        self._readd_ok = bool(readd_ok)
        self._rect = rect
        self.readd_calls = 0
        self.notes: list[tuple[str, str]] = []
        self.stopped = False

    def notify(self, title: str, text: str) -> None:
        self.notes.append((title, text))

    def visible(self) -> bool:
        return self._visible

    def icon_rect(self):
        return self._rect

    def _add_icon(self) -> bool:
        self.readd_calls += 1
        if self._readd_ok:
            self._visible = True
        return self._readd_ok

    def stop(self) -> None:
        self.stopped = True
        self.running = False


# ============================================================ 1. 托盘底层
def test_tray_low_level() -> None:
    print("\n[1] ui.tray —— Shell_NotifyIconW 这条路")
    from ui.tray import Tray

    if sys.platform != "win32":
        chk(True, "非 Windows 跳过托盘底层检查")
        return
    root = tk.Tk()
    root.withdraw()
    t = Tray(root, "托盘自检", "", menu_factory=lambda: tk.Menu(root, tearoff=0))
    started = t.start()
    chk(started, "Tray.start() 起得来", t.last_error)
    chk(t.running, "running 为 True")
    chk(bool(t._hwnd), "拿到隐藏宿主窗口句柄", t._hwnd)
    t.stop()
    pump(root, 0.1)
    root.destroy()


# ============================================================ 2. 可见性探测
def test_tray_visibility() -> None:
    print("\n[2] 图标真的在任务栏上吗 —— Shell_NotifyIconGetRect")
    if sys.platform != "win32":
        chk(True, "非 Windows 跳过可见性检查")
        return
    import ctypes
    from ui.tray import Tray

    root = tk.Tk()
    root.withdraw()
    t = Tray(root, "可见性自检", "", menu_factory=lambda: tk.Menu(root, tearoff=0))
    try:
        chk(t.start(), "托盘起来", t.last_error)
        pump(root, 0.2)
        chk(t.visible(), "刚挂上时 visible() 为 True")
        # 主动删掉图标，模拟 explorer 重启把托盘区清空
        nid = t._make_nid(0)
        ctypes.windll.shell32.Shell_NotifyIconW(2, ctypes.byref(nid))
        pump(root, 0.2)
        chk(not t.visible(), "图标被移除后 visible() 变 False（不再被 running 骗）")
        chk(t._add_icon(), "能够重新挂上")
        pump(root, 0.2)
        chk(t.visible(), "重挂后 visible() 恢复 True")
    finally:
        try:
            t.stop()
        except Exception:  # noqa: BLE001
            pass
        pump(root, 0.1)
        try:
            root.destroy()
        except tk.TclError:
            pass


# ============================================================ 3. 退出语义
def test_quit_semantics() -> None:
    print("\n[3] 退出语义 —— 点 × 该不该退")
    import app as A

    src = (HERE / "app.py").read_text(encoding="utf-8")
    chk('"close_to_tray", False' in src,
        "默认不驻留托盘（源码里的默认值就是 False）")

    a = A.ToolboxApp()
    try:
        pump(a, 0.4)
        # 有的机器上 settings.json 已经存了这个键，按存的走；没存必须是 False
        raw = a.settings.data.get("close_to_tray", None)
        expect = False if raw is None else bool(raw)
        chk(a._close_to_tray == expect,
            "关闭行为按设置生效",
            f"settings={raw!r} 实际={a._close_to_tray}")

        hits: list[str] = []
        real_quit = a._quit_app
        a._quit_app = lambda: hits.append("quit")
        a._tray = FakeTray(True)

        a._close_to_tray = False
        a._on_close()
        chk(hits == ["quit"], "托盘可用但开关关着 —— 点 × 直接退出", hits)

        hits.clear()
        a._close_to_tray = True
        a._on_close()
        chk(hits == [], "开关打开 —— 点 × 不退出（收进托盘）", hits)
        chk(a.state() == "withdrawn", "开关打开时窗口确实收起来了", a.state())

        hits.clear()
        a._close_to_tray = False
        a._tray = FakeTray(False)          # 托盘没起来
        a._on_close()
        chk(hits == ["quit"], "托盘起不来时 —— 点 × 必须退出，不能变幽灵进程", hits)

        # v1.0.42：线程活着但图标已被 explorer 带走（远程桌面重连 / 改分辨率后
        # 的典型状态）—— 不能再 withdraw，否则窗口和图标一起消失。
        hits.clear()
        a._close_to_tray = True
        a._tray = FakeTray(True, visible=False, readd_ok=False)
        a._on_close()
        chk(hits == [], "图标丢了也不退出（能救就救）", hits)
        chk(a.state() != "withdrawn",
            "图标丢了且重挂不上时不许藏窗口（否则彻底找不回）", a.state())

        # 反过来：图标丢了但补挂成功 → 可以正常收进托盘
        hits.clear()
        a._tray = FakeTray(True, visible=False, readd_ok=True)
        a._on_close()
        chk(a.state() == "withdrawn",
            "补挂成功后照常收进托盘", a.state())
        chk(a._tray.readd_calls >= 1, "收起前确实补挂过", a._tray.readd_calls)

        a._tray = FakeTray(True)
        a._quit_app = real_quit
    finally:
        try:
            a._hide_tray_hint()
            a.destroy()
        except tk.TclError:
            pass


# ============================================================ 4. 去处提示
def test_tray_hint() -> None:
    print("\n[4] 收进托盘时的自绘提示")
    import app as A

    a = A.ToolboxApp()
    try:
        pump(a, 0.4)
        a._tray = FakeTray(True)
        a._close_to_tray = True
        a._hide_to_tray()
        pump(a, 0.2)

        win = a._tray_hint_win
        chk(win is not None, "画出了提示窗")
        chk(win is not None and bool(win.winfo_exists()), "提示窗真的存在")
        chk(isinstance(a._tray, FakeTray) and a._tray.notes != [],
            "同时发了系统气泡（有就用，没有也不影响）")

        a._hide_tray_hint()
        pump(a, 0.1)
        chk(a._tray_hint_win is None, "点掉后引用清空")
        chk(win is None or not win.winfo_exists(), "提示窗已销毁")

        # 提示窗关掉再收起，不应该残留上一条
        a._hide_to_tray()
        pump(a, 0.1)
        w1 = a._tray_hint_win
        a._hide_to_tray()
        pump(a, 0.1)
        w2 = a._tray_hint_win
        chk(w1 is not w2 and w2 is not None, "重复收起只保留一个提示窗")
        chk(w1 is None or not w1.winfo_exists(), "上一只提示窗已销毁")

        a._show_from_tray()
        pump(a, 0.1)
        chk(a.state() == "normal", "双击托盘能恢复窗口", a.state())
        chk(a._tray_hint_win is None, "恢复时顺手收掉提示窗")

        # 能拿到图标矩形 → 提示窗要贴着图标，而不是老实在右下角
        # 图标放中间：贴屏幕边缘时窗口会被夹回工作区，那是另一条（正确的）行为
        ax, ay, aw, ah = a._usable_area()
        iw = 24
        icon_x = ax + aw // 2
        icon_y = ay + ah - 60
        a._tray = FakeTray(True, rect=(icon_x, icon_y, iw, iw))
        a._tray_hint()
        pump(a, 0.15)
        win = a._tray_hint_win
        ok = win is not None
        geo = win.winfo_geometry() if ok else ""
        chk(ok and geo, "拿得到图标矩形时提示窗照样能画出来", geo)
        if ok:
            center = win.winfo_rootx() + win.winfo_width() // 2
            chk(abs(center - (icon_x + iw // 2)) <= 8,
                "提示窗水平对齐图标中心",
                f"center={center} icon_center={icon_x + iw // 2}")
            bottom = win.winfo_rooty() + win.winfo_height()
            chk(win.winfo_rooty() < icon_y and bottom <= icon_y + 2,
                "提示窗在图标上方（不挡住任务栏）",
                f"y={win.winfo_rooty()} bottom={bottom} icon_y={icon_y}")
        a._hide_tray_hint()
        pump(a, 0.1)

        # 图标贴着右边缘（真实托盘就在那里）→ 窗口被夹回工作区，不能溢出屏幕
        a._tray = FakeTray(True, rect=(ax + aw - 60, icon_y, iw, iw))
        a._tray_hint()
        pump(a, 0.15)
        we = a._tray_hint_win
        if we is not None:
            right = we.winfo_rootx() + we.winfo_width()
            chk(right <= ax + aw, "贴边图标不会把提示窗顶出屏幕",
                f"right={right} limit={ax + aw}")
        else:
            chk(False, "贴边图标不会把提示窗顶出屏幕", "没画出来")
        a._hide_tray_hint()
        pump(a, 0.1)

        # 拿不到矩形 → 退回右下角，仍然要画出来
        a._tray = FakeTray(True, rect=None)
        a._tray_hint()
        pump(a, 0.15)
        w2 = a._tray_hint_win
        chk(w2 is not None, "拿不到图标矩形时退回右下角", "")
        a._hide_tray_hint()
    finally:
        try:
            a._hide_tray_hint()
            a.destroy()
        except tk.TclError:
            pass


# ============================================================ 5. 自救
def test_tray_rescue() -> None:
    print("\n[5] 图标丢失后能自己救回来")
    import app as A

    a = A.ToolboxApp()
    try:
        pump(a, 0.4)

        # 情形一：图标丢了但能重挂 → 补挂，窗口保持隐藏
        a._tray = FakeTray(True, visible=False, readd_ok=True)
        a.withdraw()
        pump(a, 0.1)
        a._tray_rescue()
        pump(a, 0.1)
        chk(a._tray.readd_calls >= 1, "探测到图标丢失后尝试重挂",
            a._tray.readd_calls)
        chk(a.state() == "withdrawn",
            "重挂成功就继续待在托盘里，不打扰用户", a.state())
        # 情形二：重挂不上（explorer 没起来）→ 把窗口放回来
        a._tray = FakeTray(True, visible=False, readd_ok=False)
        a.withdraw()
        pump(a, 0.1)
        a._tray_rescue()
        pump(a, 0.2)
        chk(a._tray.readd_calls >= 1, "尝试过重挂", a._tray.readd_calls)
        chk(a.state() != "withdrawn",
            "救不回来就把窗口恢复，不能变成无窗无图标", a.state())

        # 情形三：图标正常 → 什么都不做
        a._tray = FakeTray(True, visible=True)
        a.withdraw()
        pump(a, 0.1)
        a._tray_rescue()
        pump(a, 0.1)
        chk(a._tray.readd_calls == 0, "图标还在时不去动它", a._tray.readd_calls)
        chk(a.state() == "withdrawn", "图标还在就该安静待在托盘", a.state())
    finally:
        try:
            a._hide_tray_hint()
            a.destroy()
        except tk.TclError:
            pass


def main() -> int:
    print("== 托盘 / 退出机制自检 ==")
    try:
        test_tray_low_level()
        test_tray_visibility()
        test_quit_semantics()
        test_tray_hint()
        test_tray_rescue()
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        return 2
    print(f"\n合计 {PASS} 项通过，{FAIL} 项失败")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
