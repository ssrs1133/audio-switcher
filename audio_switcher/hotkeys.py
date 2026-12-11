"""全局快捷键：按键名的解析 / 格式化，以及 Win32 RegisterHotKey 的封装。

按键解析是纯计算，可以单独测试；真正注册热键的部分必须在一个自带消息循环的
线程里完成（RegisterHotKey 注册的热键只属于注册它的那个线程，WM_HOTKEY 也只投递
给该线程的消息队列），所以这里起一个后台线程：注册 → GetMessage 收消息 → 把编号
放进队列，由界面线程定时取出执行。

改绑定时整个线程重建：先 PostThreadMessage(WM_QUIT) 结束旧线程（它退出时注销自己
注册的热键），再起新线程注册新的组合。注册失败（被别的程序占用）时返回原因，
并恢复原来的绑定。
"""

from __future__ import annotations

import ctypes
import logging
import queue
import threading
import time
from typing import Dict, Optional, Tuple

log = logging.getLogger(__name__)

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

WM_QUIT = 0x0012
WM_HOTKEY = 0x0312

VK_F1 = 0x70
VK_SPACE = 0x20

MODIFIER_FLAGS = (
    (MOD_CONTROL, "Ctrl"),
    (MOD_ALT, "Alt"),
    (MOD_SHIFT, "Shift"),
    (MOD_WIN, "Win"),
)
MODIFIER_NAMES = {
    "ctrl": MOD_CONTROL,
    "control": MOD_CONTROL,
    "alt": MOD_ALT,
    "shift": MOD_SHIFT,
    "win": MOD_WIN,
    "super": MOD_WIN,
}

# 可以用作快捷键最后一个键的虚拟键码：空格、0-9、A-Z、F1-F12
SUPPORTED_VKS = (
    (VK_SPACE,)
    + tuple(range(0x30, 0x3A))            # 0-9
    + tuple(range(0x41, 0x5B))            # A-Z
    + tuple(range(VK_F1, VK_F1 + 12))     # F1-F12
)


def _key_to_vk(name: str) -> Optional[int]:
    """按键名 → 虚拟键码。支持 A-Z、0-9、F1-F12 和空格键。"""
    token = name.strip().upper()
    if token in ("SPACE", "空格"):
        return VK_SPACE
    if len(token) == 1 and (token.isalpha() or token.isdigit()) and token.isascii():
        return ord(token)
    if token.startswith("F") and token[1:].isdigit():
        number = int(token[1:])
        if 1 <= number <= 12:
            return VK_F1 + number - 1
    return None


def _vk_to_key(vk: int) -> Optional[str]:
    if vk == VK_SPACE:
        return "Space"
    if 0x30 <= vk <= 0x39 or 0x41 <= vk <= 0x5A:      # 0-9 / A-Z
        return chr(vk)
    if VK_F1 <= vk <= VK_F1 + 11:
        return f"F{vk - VK_F1 + 1}"
    return None


def parse_hotkey(text: str) -> Optional[Tuple[int, int]]:
    """把 "Ctrl+Alt+O" 解析成 (修饰键掩码, 虚拟键码)；不合法返回 None。

    必须至少带一个修饰键，避免把单独的字母注册成全局热键（那样会抢掉正常打字）。
    键位支持字母、数字、F1-F12 和空格键（例如 Ctrl+Space）。
    """
    if not text:
        return None
    tokens = str(text).replace("+", " ").split()
    if len(tokens) < 2:
        return None

    modifiers = 0
    for token in tokens[:-1]:
        flag = MODIFIER_NAMES.get(token.lower())
        if flag is None:
            return None
        modifiers |= flag
    if modifiers == 0:
        return None

    vk = _key_to_vk(tokens[-1])
    if vk is None:
        return None
    return modifiers, vk


def format_hotkey(modifiers: int, vk: int) -> str:
    """(修饰键掩码, 虚拟键码) → 规范写法，例如 "Ctrl+Alt+O"。"""
    key = _vk_to_key(vk)
    if key is None:
        return ""
    parts = [name for flag, name in MODIFIER_FLAGS if modifiers & flag]
    if not parts:
        return ""
    parts.append(key)
    return "+".join(parts)


def normalize_hotkey(text: str) -> str:
    """把用户写的组合键转成规范写法；不合法返回空字符串。"""
    parsed = parse_hotkey(text)
    if parsed is None:
        return ""
    return format_hotkey(*parsed)


def disable_ime(hwnd: int) -> Optional[int]:
    """给窗口摘掉输入法，返回原来的输入法上下文（本来就没有时返回 None）。

    本程序唯一的文字输入是数字框，用不到输入法。中文输入法开着时，字母会被它
    拿去组词、回车变成「上屏」，Ctrl+Space 也会被它当成中英文切换，所以摘掉。
    这一步只是为了让数字框输入更顺畅；设置快捷键时并不依赖它（见 KeyPoller）。
    """
    try:
        imm32 = ctypes.windll.imm32
        imm32.ImmGetContext.restype = ctypes.c_void_p
        imm32.ImmGetContext.argtypes = [ctypes.c_void_p]
        imm32.ImmReleaseContext.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        imm32.ImmAssociateContext.restype = ctypes.c_void_p
        imm32.ImmAssociateContext.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        context = imm32.ImmGetContext(hwnd)
        imm32.ImmReleaseContext(hwnd, context)
        imm32.ImmAssociateContext(hwnd, None)
        return context or None
    except Exception:
        log.debug("暂时关闭输入法失败", exc_info=True)
        return None


def read_pressed(owner_thread: int) -> Optional[Tuple[int, set]]:
    """读一次系统当前的按键状态：(修饰键掩码, 此刻按着的键的虚拟键码)。

    只在本程序自己的窗口位于最前时才读：用户切到别的程序里打字时不去偷看，
    这时返回 None。owner_thread 是界面线程的线程号（轮询在另一个线程里跑，
    所以前台窗口不属于「当前线程」，要用界面线程的号来比）。
    """
    user32 = ctypes.windll.user32
    foreground = user32.GetForegroundWindow()
    if user32.GetWindowThreadProcessId(foreground, None) != owner_thread:
        return None
    modifiers = 0
    for flag, vk in KeyPoller.MODIFIER_FLAGS:
        if user32.GetAsyncKeyState(vk) & 0x8000:
            modifiers |= flag
    pressed = {
        vk for vk in range(0x08, 0xFF)
        if user32.GetAsyncKeyState(vk) & 0x8000
    }
    return modifiers, pressed


class KeyPoller:
    """设置快捷键时用的按键轮询：直接读系统的实时按键状态，不经过输入法。

    捕获组合键不能靠窗口的键盘事件：中文输入法会先截走 Ctrl+Space（它自己的
    中英文切换键），窗口要么收不到这次按键，要么只剩一个「已由输入法处理」的
    键码。系统的实时按键状态（GetAsyncKeyState）反映的是实际按下的键，不受影响。
    这里每 20 毫秒读一次，发现有新按下的键，就把 (修饰键掩码, 虚拟键码) 放进队列。

    不用键盘钩子：钩子容易被杀毒软件当成记录键盘的程序，而且要及时返回。
    """

    # 修饰键（含左右键变体）：Ctrl / Alt / Shift。Windows 在按下 Ctrl 时会把
    # VK_CONTROL 和 VK_LCONTROL 一起报告，这两个键码都要当作「还在按修饰键」忽略掉，
    # 否则用户一按 Ctrl 就会被提示「这个键不支持」。
    MODIFIER_VKS = (0x10, 0x11, 0x12, 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5)
    MODIFIER_FLAGS = ((MOD_CONTROL, 0x11), (MOD_ALT, 0x12), (MOD_SHIFT, 0x10))

    def __init__(self, interval: float = 0.02, read=None) -> None:
        self._interval = interval
        self._read = read or read_pressed
        # 必须在界面线程里创建：记下界面线程的线程号，用来判断本程序的窗口是否在最前
        self._owner_thread = ctypes.windll.kernel32.GetCurrentThreadId()
        self._queue: "queue.Queue[Tuple[int, int]]" = queue.Queue()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._down = set()                 # 上一轮已经按下的键，用来只报告「新按下」的
        self._away = False                 # 本程序的窗口不在最前：回来后先记下现状，不报告按着的键

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="key-poller", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._thread = None

    def take(self) -> Optional[Tuple[int, int]]:
        """界面线程取一个新按下的键；没有就返回 None。"""
        try:
            return self._queue.get_nowait()
        except queue.Empty:
            return None

    def _run(self) -> None:
        try:
            while not self._stop.is_set():
                time.sleep(self._interval)
                state = self._read(self._owner_thread)
                if state is None:
                    self._away = True
                    continue
                modifiers, pressed = state
                pressed = {vk for vk in pressed if vk not in self.MODIFIER_VKS}
                if self._away:
                    # 刚从别的程序切回来：此刻已经按着的键不算新按下，松开再按才算
                    self._away = False
                else:
                    for vk in sorted(pressed - self._down):
                        self._queue.put((modifiers, vk))
                self._down = pressed
        except Exception:
            log.exception("按键轮询线程异常")


class _MSG(ctypes.Structure):
    _fields_ = [
        ("hwnd", ctypes.c_void_p),
        ("message", ctypes.c_uint),
        ("wParam", ctypes.c_void_p),
        ("lParam", ctypes.c_void_p),
        ("time", ctypes.c_uint),
        ("pt_x", ctypes.c_long),
        ("pt_y", ctypes.c_long),
    ]


class HotkeyManager:
    """在后台线程里注册 / 注销全局热键，触发时把编号放进队列。"""

    def __init__(self) -> None:
        self.actions: "queue.Queue[int]" = queue.Queue()
        self._bindings: Dict[int, Tuple[str, int, int]] = {}
        self._thread: Optional[threading.Thread] = None
        self._thread_id: Optional[int] = None
        self._ready = threading.Event()
        self._error: Optional[str] = None

    # ---------- 对外 ----------

    def apply(self, bindings: Dict[int, str]) -> Optional[str]:
        """整组重新注册：bindings 是 {编号: "Ctrl+Alt+O"}，空字符串表示不绑定。

        成功返回 None；失败返回原因，并保留原来的绑定。
        """
        parsed: Dict[int, Tuple[str, int, int]] = {}
        for hotkey_id, text in bindings.items():
            if not text:
                continue
            spec = parse_hotkey(text)
            if spec is None:
                continue
            parsed[hotkey_id] = (format_hotkey(*spec), spec[0], spec[1])

        error = self._restart(parsed)
        if error is None:
            self._bindings = parsed
            return None
        self._restart(self._bindings)      # 恢复原来能用的组合
        return error

    def take(self) -> Optional[int]:
        """界面线程取一个被按下的热键编号。"""
        try:
            return self.actions.get_nowait()
        except queue.Empty:
            return None

    def stop(self) -> None:
        self._stop_thread()
        self._bindings = {}

    def current(self) -> Dict[int, str]:
        """当前实际注册成功的组合键（编号 → 规范写法）。"""
        return {hotkey_id: spec[0] for hotkey_id, spec in self._bindings.items()}

    # ---------- 线程管理 ----------

    def _restart(self, specs: Dict[int, Tuple[str, int, int]]) -> Optional[str]:
        self._stop_thread()
        if not specs:
            return None

        self._ready = threading.Event()
        self._error = None
        self._thread = threading.Thread(
            target=self._run, args=(dict(specs),), name="hotkeys", daemon=True
        )
        self._thread.start()
        if not self._ready.wait(timeout=3.0):
            self._stop_thread()
            return "注册超时"
        if self._error:
            error = self._error
            self._stop_thread()
            return error
        return None

    def _stop_thread(self) -> None:
        thread, thread_id = self._thread, self._thread_id
        self._thread = None
        self._thread_id = None
        if thread is None:
            return
        if thread_id is not None:
            try:
                ctypes.windll.user32.PostThreadMessageW(thread_id, WM_QUIT, 0, 0)
            except Exception:
                log.debug("结束热键线程失败", exc_info=True)
        thread.join(timeout=1.5)

    # ---------- 工作线程 ----------

    def _run(self, specs: Dict[int, Tuple[str, int, int]]) -> None:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        self._thread_id = int(kernel32.GetCurrentThreadId())
        registered = []
        try:
            for hotkey_id, (name, modifiers, vk) in specs.items():
                if not user32.RegisterHotKey(None, hotkey_id, modifiers | MOD_NOREPEAT, vk):
                    self._error = f"{name} 已被其他程序占用"
                    break
                registered.append(hotkey_id)
            if self._error:
                for hotkey_id in registered:
                    user32.UnregisterHotKey(None, hotkey_id)
                return

            self._ready.set()
            message = _MSG()
            while user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
                if message.message == WM_HOTKEY:
                    self.actions.put(int(message.wParam or 0))
        except Exception:
            log.exception("热键线程异常")
            self._error = self._error or "热键线程异常"
        finally:
            for hotkey_id in registered:
                try:
                    user32.UnregisterHotKey(None, hotkey_id)
                except Exception:
                    pass
            self._ready.set()