"""全局快捷键：按键名的解析 / 格式化（纯函数），以及设置时的按键轮询（不真的读键盘）。"""

import ctypes
import queue
import time

from audio_switcher.hotkeys import (
    MOD_ALT,
    MOD_CONTROL,
    MOD_SHIFT,
    SUPPORTED_VKS,
    VK_SPACE,
    KeyPoller,
    format_hotkey,
    normalize_hotkey,
    parse_hotkey,
    read_pressed,
)


def test_parse_letters_and_modifiers():
    assert parse_hotkey("Ctrl+Alt+O") == (MOD_CONTROL | MOD_ALT, ord("O"))


def test_parse_supports_the_space_key():
    assert parse_hotkey("Ctrl+Space") == (MOD_CONTROL, VK_SPACE)
    assert parse_hotkey("ctrl+空格") == (MOD_CONTROL, VK_SPACE)
    assert parse_hotkey("Ctrl+Alt+Space") == (MOD_CONTROL | MOD_ALT, VK_SPACE)
    assert parse_hotkey("Space") is None            # 单独的空格键同样要带修饰键


def test_format_space_key():
    assert format_hotkey(MOD_CONTROL | MOD_ALT, VK_SPACE) == "Ctrl+Alt+Space"
    assert normalize_hotkey("alt+ctrl+space") == "Ctrl+Alt+Space"


def test_parse_accepts_spaces_and_lowercase():
    assert parse_hotkey(" ctrl + shift + f5 ") == (MOD_CONTROL | MOD_SHIFT, 0x74)


def test_parse_supports_digits():
    assert parse_hotkey("Ctrl+9") == (MOD_CONTROL, ord("9"))


def test_parse_requires_a_modifier():
    assert parse_hotkey("O") is None
    assert parse_hotkey("") is None


def test_parse_rejects_unknown_keys():
    assert parse_hotkey("Ctrl+Alt+中") is None
    assert parse_hotkey("Ctrl+F13") is None
    assert parse_hotkey("Ctrl+O+Shift") is None      # 键名只能在最后


def test_format_is_canonical():
    assert format_hotkey(MOD_ALT | MOD_CONTROL, ord("O")) == "Ctrl+Alt+O"
    assert format_hotkey(MOD_SHIFT | MOD_CONTROL, 0x70) == "Ctrl+Shift+F1"
    assert format_hotkey(0, ord("O")) == ""


def test_normalize_roundtrip():
    assert normalize_hotkey("alt+ctrl+o") == "Ctrl+Alt+O"
    assert normalize_hotkey("o") == ""


def test_supported_keys():
    """快捷键的最后一个键：空格、0-9、A-Z、F1-F12。"""
    assert VK_SPACE in SUPPORTED_VKS
    assert ord("B") in SUPPORTED_VKS and ord("5") in SUPPORTED_VKS
    assert 0x7B in SUPPORTED_VKS                      # F12
    assert 229 not in SUPPORTED_VKS                   # 「已由输入法处理」不是真实的键
    assert 0x7C not in SUPPORTED_VKS                  # F13


# ---------- 设置快捷键时的按键轮询 ----------

def feed(states):
    """按顺序返回给定的按键状态；用完后一直停在最后一个。"""
    step = {"index": 0}

    def read(_owner_thread):
        index = min(step["index"], len(states) - 1)
        step["index"] += 1
        return states[index]

    return read


def collect(poller, wanted, timeout=2.0):
    got = []
    deadline = time.monotonic() + timeout
    while len(got) < wanted and time.monotonic() < deadline:
        item = poller.take()
        if item is not None:
            got.append(item)
        else:
            time.sleep(0.005)
    return got


def test_poller_reports_a_new_key_press_with_its_modifiers():
    poller = KeyPoller(interval=0.001, read=feed([
        (MOD_CONTROL | MOD_SHIFT, {ord("F")}),
        (MOD_CONTROL | MOD_SHIFT, {ord("F")}),      # 一直按着：不算新按下
    ]))
    poller.start()
    try:
        assert collect(poller, 1) == [(MOD_CONTROL | MOD_SHIFT, ord("F"))]
        time.sleep(0.03)
        assert poller.take() is None
    finally:
        poller.stop()


def test_modifier_key_variants_are_not_reported_as_keys():
    """按下 Ctrl 时系统会同时报告 VK_LCONTROL：不能把它当成「按了一个键」。

    真机上的教训：不忽略它，用户一按 Ctrl 就被提示「这个键不支持」。
    """
    poller = KeyPoller(interval=0.001, read=feed([
        (MOD_CONTROL, {0x11, 0xA2}),                # 刚按下左 Ctrl
        (MOD_CONTROL, {0x11, 0xA2}),                # 还按着
        (MOD_CONTROL, {0x11, 0xA2, VK_SPACE}),      # 再按空格
    ]))
    poller.start()
    try:
        assert collect(poller, 1) == [(MOD_CONTROL, VK_SPACE)]
        time.sleep(0.03)
        assert poller.take() is None                # 0xA2 没有被当成按键报上来
    finally:
        poller.stop()


def test_pressing_again_after_release_is_a_new_press():
    poller = KeyPoller(interval=0.001, read=feed([
        (MOD_CONTROL, {VK_SPACE}),
        (MOD_CONTROL, set()),
        (MOD_CONTROL, {VK_SPACE}),
    ]))
    poller.start()
    try:
        assert collect(poller, 2) == [(MOD_CONTROL, VK_SPACE), (MOD_CONTROL, VK_SPACE)]
    finally:
        poller.stop()


def test_poller_ignores_keys_typed_in_another_program():
    """本程序的窗口不在最前时不读按键；回来之后按着的键要重新按一次才算。"""
    poller = KeyPoller(interval=0.001, read=feed([
        (MOD_CONTROL, {VK_SPACE}),
        None,                                        # 用户切到了别的程序
        None,
        (MOD_ALT, {VK_SPACE}),                       # 回来了，但键是一直按着的
        (MOD_ALT, {VK_SPACE}),
    ]))
    poller.start()
    try:
        assert collect(poller, 1) == [(MOD_CONTROL, VK_SPACE)]
        time.sleep(0.03)
        assert poller.take() is None                 # 切走期间按下的键不会漏进来
    finally:
        poller.stop()


def test_poller_compares_against_the_thread_it_was_created_on():
    """轮询跑在自己的线程里；「本程序窗口是否在最前」要拿界面线程的号去比。

    真机上的教训：拿轮询线程自己的号去比，永远不相等，结果一个键都读不到。
    """
    current = ctypes.windll.kernel32.GetCurrentThreadId()
    assert KeyPoller(interval=0.001)._owner_thread == current
    assert read_pressed(current) is None or isinstance(read_pressed(current), tuple)
    assert read_pressed(current + 1) is None         # 别的线程的窗口：不读