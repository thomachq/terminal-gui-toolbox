# -*- coding: utf-8 -*-
"""系统托盘（Windows，纯 ctypes，不引第三方库）。

为什么不用 pystray：多一个依赖就多一份打包风险（它要 Pillow + 后台线程模型
与 Tk 不太合拍）。这里直接调 Shell_NotifyIconW，几百行搞定，打包零负担。

线程模型：
  · 托盘窗口与消息循环跑在**独立线程**（必须，否则阻塞 Tk 主循环）
  · 菜单、显示窗口这些动作**投递回 Tk 线程**执行（tkinter 非线程安全）
  · 通过构造时传入的 `post`（就是 app.post）投递

非 Windows 平台 start() 直接返回 False，调用方当没托盘处理。
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import sys
import threading
import time

WM_USER = 0x0400                   # wintypes 里没有这个常量，自己定
WM_TRAY = WM_USER + 20             # 自定义回调消息
NIM_ADD, NIM_MODIFY, NIM_DELETE = 0, 1, 2
NIF_MESSAGE, NIF_ICON, NIF_TIP, NIF_INFO = 0x1, 0x2, 0x4, 0x10
IMAGE_ICON = 1
LR_LOADFROMFILE, LR_DEFAULTSIZE = 0x10, 0x40
WM_LBUTTONUP, WM_LBUTTONDBLCLK, WM_RBUTTONUP = 0x0202, 0x0203, 0x0205
WM_CLOSE, WM_DESTROY, WM_COMMAND = 0x0010, 0x0002, 0x0111


class NOTIFYICONDATAW(ctypes.Structure):
    """Windows 的 NOTIFYICONDATAW（Vista+ 尺寸）。

    字段顺序与对齐必须与 windows.h 一致，否则 Shell_NotifyIcon 静默失败。
    """
    _fields_ = [
        ("cbSize", wt.DWORD),
        ("hWnd", wt.HWND),
        ("uID", wt.UINT),
        ("uFlags", wt.UINT),
        ("uCallbackMessage", wt.UINT),
        ("hIcon", wt.HICON),
        ("szTip", wt.WCHAR * 128),
        ("dwState", wt.DWORD),
        ("dwStateMask", wt.DWORD),
        ("szInfo", wt.WCHAR * 256),
        ("uVersion", wt.UINT),
        ("szInfoTitle", wt.WCHAR * 64),
        ("dwInfoFlags", wt.DWORD),
        ("guidItem", ctypes.c_byte * 16),
        ("hBalloonIcon", wt.HICON),
    ]


class NOTIFYICONIDENTIFIER(ctypes.Structure):
    """Shell_NotifyIconGetRect 的入参：用 (hWnd, uID) 定位我们那一个图标。"""
    _fields_ = [
        ("cbSize", wt.DWORD),
        ("hWnd", wt.HWND),
        ("uID", wt.UINT),
        ("guidItem", ctypes.c_byte * 16),
    ]


class _RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


# ---------------------------------------------------------------- 窗口类（进程级）
# 为什么放在模块级只注册一次：
#   窗口类名在全进程唯一，第二次 `RegisterClassW` 必然失败，但**窗口过程指针
#   仍是第一次注册的那个**。原来每个 Tray 实例各注册一次、各持一个回调对象，
#   一旦前一个对象被回收，类里存的就是悬空指针 —— 消息一到就 ACCESS_VIOLATION
#   （实测：同一进程先后建两个托盘，100% 崩，只是有时崩在退出阶段没被发现）。
#   改成：类只注册一次，回调对象存模块级永不释放，用 hwnd 查真实实例。
_CLASS_NAME = "TerminalToolboxTrayWnd"
_TASKBAR_MSG = 0
_WNDPROC_REF = None
_CLASS_READY = False
_CLASS_LOCK = threading.Lock()
_TRAYS: dict[int, "Tray"] = {}
_RECT_FN_READY = False


def _ensure_class() -> bool:
    """注册（或确认已注册）托盘隐藏窗口的窗口类。

    进程内可能有多个 Tray 先后 start（测试、重启托盘），而 RegisterClassW
    不是线程安全的：两个线程同时进来会有一个拿到 ERROR_CLASS_ALREADY_EXISTS，
    但此时类还没注册完，窗口过程指针可能是空的。加锁串行化。
    """
    global _TASKBAR_MSG, _WNDPROC_REF, _CLASS_READY
    if _CLASS_READY:
        return True
    with _CLASS_LOCK:
        if _CLASS_READY:
            return True
        return _ensure_class_locked()


def _ensure_class_locked() -> bool:
    global _TASKBAR_MSG, _WNDPROC_REF, _CLASS_READY
    try:
        u = ctypes.windll.user32
        k = ctypes.windll.kernel32

        u.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
        u.DefWindowProcW.restype = ctypes.c_longlong
        u.RegisterWindowMessageW.restype = wt.UINT
        u.RegisterWindowMessageW.argtypes = [wt.LPCWSTR]
        u.CreateWindowExW.restype = wt.HWND
        u.CreateWindowExW.argtypes = [
            wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD,
            ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
            wt.HWND, wt.HMENU, wt.HINSTANCE, ctypes.c_void_p]
        u.DestroyWindow.argtypes = [wt.HWND]

        # explorer 重启（远程桌面重连 / 改分辨率 / explorer 崩溃）后广播这个
        # 消息。不处理的话，图标跟着旧任务栏一起消失，再也注册不回来。
        try:
            _TASKBAR_MSG = int(u.RegisterWindowMessageW("TaskbarCreated") or 0)
        except Exception:  # noqa: BLE001
            _TASKBAR_MSG = 0

        WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_longlong, wt.HWND, wt.UINT,
                                     wt.WPARAM, wt.LPARAM)

        def wndproc(hwnd, msg, wparam, lparam):
            tray = _TRAYS.get(int(hwnd))
            if _TASKBAR_MSG and msg == _TASKBAR_MSG:
                # 图标已经跟旧任务栏一起没了：重加一次。
                if tray is not None:
                    tray._add_icon()
                return 0
            if msg == WM_TRAY:
                if tray is not None:
                    low = int(lparam) & 0xFFFF
                    if low == WM_RBUTTONUP:
                        tray._post(tray._show_menu)
                    elif low == WM_LBUTTONDBLCLK and tray.on_show:
                        tray._post(tray.on_show)
                return 0
            if msg == WM_CLOSE:
                u.DestroyWindow(hwnd)
                return 0
            if msg == WM_DESTROY:
                u.PostQuitMessage(0)
                return 0
            return u.DefWindowProcW(hwnd, msg, wparam, lparam)

        _WNDPROC_REF = WNDPROC(wndproc)

        class WNDCLASSW(ctypes.Structure):
            _fields_ = [
                ("style", wt.UINT), ("lpfnWndProc", WNDPROC),
                ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
                ("hInstance", wt.HINSTANCE), ("hIcon", wt.HICON),
                ("hCursor", wt.HANDLE), ("hbrBackground", wt.HBRUSH),
                ("lpszMenuName", wt.LPCWSTR), ("lpszClassName", wt.LPCWSTR),
            ]

        wc = WNDCLASSW()
        wc.lpfnWndProc = _WNDPROC_REF
        wc.hInstance = k.GetModuleHandleW(None)
        wc.lpszClassName = _CLASS_NAME
        u.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
        u.RegisterClassW.restype = ctypes.c_ushort
        u.RegisterClassW(ctypes.byref(wc))
        # 注册失败（ERROR_CLASS_ALREADY_EXISTS = 1410）也算就绪：类已经在了，
        # 而且回调是同一个模块级对象，不存在悬空指针。
        _CLASS_READY = True
        return True
    except Exception:  # noqa: BLE001
        return False


class Tray:
    """一个托盘图标 + 右键菜单 + 双击显示主窗。"""

    def __init__(self, root, title: str, ico_path: str, menu_factory,
                 on_show=None, post=None, on_quit=None):
        """
        menu_factory() 应返回一个 tk.Menu（每次右键重新生成，状态才最新）
        on_show()      双击图标时调用
        post(fn, *a)   线程安全投递到 Tk 线程
        on_quit()      菜单「退出」时调用
        """
        self.root = root
        self.title = title or "Terminal GUI Toolbox"
        self.ico_path = ico_path
        self.menu_factory = menu_factory
        self.on_show = on_show
        self.on_quit = on_quit
        self._post = post or (lambda fn, *a: fn(*a))
        self._thread: threading.Thread | None = None
        self._hwnd = None
        self._icon = None
        self._running = False
        self._wndproc_ref = None
        # TaskbarCreated：explorer 重启后广播的自定义消息。收到就必须重新
        # Shell_NotifyIcon(NIM_ADD)，否则图标永远回不来（远程桌面重连 /
        # 改分辨率 / explorer 崩溃都会触发）。
        self._taskbar_msg = 0
        self.last_error = ""

    # ------------------------------------------------------------ 生命周期
    @property
    def running(self) -> bool:
        return self._running

    def start(self) -> bool:
        if sys.platform != "win32":
            self.last_error = "仅 Windows 支持托盘"
            return False
        if self._running:
            return True
        ready = threading.Event()
        self._thread = threading.Thread(target=self._run, args=(ready,),
                                        daemon=True, name="tray")
        self._thread.start()
        ready.wait(3.0)
        return self._running

    def stop(self) -> None:
        if not self._running or not self._hwnd:
            return
        try:
            # 先摘图标再销毁窗口：窗口没了之后 hwnd 已失效，这时候再
            # NIM_DELETE 是拿野句柄问 shell 要图标，行为没有保证（实测会
            # 在托盘线程里抛 access violation）。
            nid = self._make_nid(0)
            ctypes.windll.shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid))
        except Exception:  # noqa: BLE001
            pass
        try:
            u = ctypes.windll.user32
            u.PostMessageW(self._hwnd, WM_CLOSE, 0, 0)
        except Exception:  # noqa: BLE001
            pass
        self._running = False

    def notify(self, title: str, text: str) -> None:
        """气泡提示。失败不影响主流程。"""
        if not self._running or not self._hwnd:
            return
        try:
            nid = self._make_nid(NIF_INFO)
            nid.szInfo = text[:255]
            nid.szInfoTitle = title[:63]
            nid.dwInfoFlags = 0x1
            ctypes.windll.shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid))
        except Exception:  # noqa: BLE001
            pass

    def visible(self) -> bool:
        """图标此刻真的在任务栏上吗？

        `running` 只代表「线程起来时 NIM_ADD 成功过」，explorer 重启后会清空
        托盘区而我们的标志位还是 True —— 用户看到的就是「提示收进托盘，但
        托盘里什么都没有」。这里直接问 shell 要图标矩形：拿得到才算在。
        explorer 没起来 / 系统不支持时返回 False，宁可让调用方退化成最小化。
        """
        return self.icon_rect() is not None

    def icon_rect(self) -> tuple[int, int, int, int] | None:
        """图标在屏幕上的矩形 (x, y, w, h)；不在任务栏上返回 None。

        提示窗要贴着图标弹，用户才一眼看出「就是它，藏在︿里」。
        """
        if not self._running or not self._hwnd:
            return None
        try:
            global _RECT_FN_READY
            fn = ctypes.windll.shell32.Shell_NotifyIconGetRect
            if not _RECT_FN_READY:
                # 声明一次即可。不声明时 64 位下把结构体指针按 c_int 传，
                # 有概率触发 access violation（实测存在）。
                fn.argtypes = [ctypes.POINTER(NOTIFYICONIDENTIFIER),
                               ctypes.POINTER(_RECT)]
                fn.restype = ctypes.c_long
                _RECT_FN_READY = True
            nid = NOTIFYICONIDENTIFIER()
            nid.cbSize = ctypes.sizeof(NOTIFYICONIDENTIFIER)
            nid.hWnd = self._hwnd
            nid.uID = 1
            rect = _RECT()
            if fn(ctypes.byref(nid), ctypes.byref(rect)) != 0:
                return None
            return (rect.left, rect.top,
                    rect.right - rect.left, rect.bottom - rect.top)
        except (AttributeError, OSError, ValueError):
            return None

    # ------------------------------------------------------------ 内部
    def _make_nid(self, flags: int) -> NOTIFYICONDATAW:
        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = self._hwnd
        nid.uID = 1
        nid.uFlags = flags
        return nid

    def _add_icon(self) -> bool:
        """向 shell 登记我们这一个图标（首次 + explorer 重启后都要走）。"""
        try:
            nid = self._make_nid(NIF_MESSAGE | NIF_ICON | NIF_TIP)
            nid.uCallbackMessage = WM_TRAY
            nid.hIcon = self._icon or 0
            nid.szTip = self.title[:127]
            return bool(ctypes.windll.shell32.Shell_NotifyIconW(
                NIM_ADD, ctypes.byref(nid)))
        except Exception:  # noqa: BLE001
            return False

    def _readd_with_retry(self, tries: int = 4, delay: float = 0.5) -> bool:
        """重试登记图标（开机自启时 explorer 还没就绪的兜底）。

        只在托盘线程里跑，不能在这里 sleep 等太久 —— 但要等 explorer 把
        任务栏建出来，所以按固定间隔试几次。失败也不报错：TaskbarCreated
        广播迟早会来，那时还会再补一次。
        """
        for i in range(max(1, tries)):
            if self._add_icon():
                return True
            if i + 1 < tries:
                time.sleep(delay)
        return False

    def _run(self, ready: threading.Event) -> None:
        try:
            u = ctypes.windll.user32
            k = ctypes.windll.kernel32
            shell = ctypes.windll.shell32
            hinst = k.GetModuleHandleW(None)

            if not _ensure_class():
                self.last_error = "托盘窗口类注册失败"
                ready.set()
                return

            # ---- 消息循环需要的 argtypes（窗口类的在 _ensure_class 里设过）
            u.GetMessageW.argtypes = [ctypes.POINTER(wt.MSG), wt.HWND,
                                      wt.UINT, wt.UINT]
            u.GetMessageW.restype = ctypes.c_int
            u.TranslateMessage.argtypes = [ctypes.POINTER(wt.MSG)]
            u.DispatchMessageW.argtypes = [ctypes.POINTER(wt.MSG)]
            u.DispatchMessageW.restype = ctypes.c_longlong
            u.PostQuitMessage.argtypes = [ctypes.c_int]
            u.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
            u.SetForegroundWindow.argtypes = [wt.HWND]
            shell.Shell_NotifyIconW.argtypes = [wt.DWORD,
                                                ctypes.POINTER(NOTIFYICONDATAW)]
            shell.Shell_NotifyIconW.restype = wt.BOOL
            self._taskbar_msg = _TASKBAR_MSG

            hwnd = u.CreateWindowExW(0, _CLASS_NAME, _CLASS_NAME, 0,
                                     0, 0, 0, 0, None, None, hinst, None)
            if not hwnd:
                self.last_error = f"CreateWindowEx 失败 (err={k.GetLastError()})"
                ready.set()
                return
            self._hwnd = hwnd
            # 窗口过程靠这张表找回实例（类只注册一次，不能靠闭包抓 self）
            _TRAYS[int(hwnd)] = self

            # 图标：优先用程序自带的 .ico，退回落系统默认应用图标
            hicon = 0
            try:
                u.LoadImageW.restype = wt.HANDLE
                u.LoadImageW.argtypes = [wt.HINSTANCE, wt.LPCWSTR, wt.UINT,
                                         ctypes.c_int, ctypes.c_int, wt.UINT]
                hicon = u.LoadImageW(None, self.ico_path, IMAGE_ICON, 0, 0,
                                     LR_LOADFROMFILE | LR_DEFAULTSIZE) or 0
            except Exception:  # noqa: BLE001
                hicon = 0
            if not hicon:
                try:
                    u.LoadIconW.restype = wt.HANDLE
                    u.LoadIconW.argtypes = [wt.HINSTANCE, ctypes.c_void_p]
                    hicon = u.LoadIconW(None, ctypes.c_void_p(32512)) or 0
                except Exception:  # noqa: BLE001
                    hicon = 0
            self._icon = hicon

            if not self._add_icon():
                # 开机自启时 explorer 可能还没完全就绪，NIM_ADD 会失败。
                # 这里重试几次：都不成也**不拆窗口** —— 留着宿主窗口，
                # 等 explorer 起来广播 TaskbarCreated 时还能补挂回来。
                self.last_error = "Shell_NotifyIcon 失败"
                self._readd_with_retry()

            self._running = True
            ready.set()

            msg = wt.MSG()
            while u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                u.TranslateMessage(ctypes.byref(msg))
                u.DispatchMessageW(ctypes.byref(msg))
        except Exception as e:  # noqa: BLE001
            self.last_error = str(e)
            self._running = False
            try:
                ready.set()
            except Exception:  # noqa: BLE001
                pass
        finally:
            try:
                if self._hwnd:
                    _TRAYS.pop(int(self._hwnd), None)
                    nid = self._make_nid(0)
                    ctypes.windll.shell32.Shell_NotifyIconW(
                        NIM_DELETE, ctypes.byref(nid))
            except Exception:  # noqa: BLE001
                pass
            self._running = False
            self._hwnd = None

    def _show_menu(self) -> None:
        """在 Tk 线程里弹菜单。"""
        try:
            pt = wt.POINT()
            ctypes.windll.user32.GetCursorPos(ctypes.byref(pt))
            menu = self.menu_factory()
            menu.tk_popup(pt.x, pt.y)
        except Exception:  # noqa: BLE001
            pass
