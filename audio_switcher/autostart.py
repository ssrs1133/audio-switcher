"""开机自启动：写当前用户的 Run 注册表项（HKCU，不需要管理员权限）。

打包成 exe 后，开机执行的就是 exe 本身；直接跑源码时执行 pythonw + run_app.py。
关闭时只删自己这一项，不碰注册表里的其他内容。
"""

from __future__ import annotations

import sys
from pathlib import Path

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE_NAME = "AudioSwitcher"


def startup_command() -> str:
    """开机时执行的命令行。"""
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"'
    project = Path(__file__).resolve().parent.parent
    interpreter = Path(sys.executable)
    windowless = interpreter.with_name("pythonw.exe")
    if windowless.exists():
        interpreter = windowless
    return f'"{interpreter}" "{project / "run_app.py"}"'


def is_enabled() -> bool:
    """当前用户的开机自启动项是否指向本程序。"""
    try:
        import winreg
    except ImportError:      # 非 Windows 环境，等同于未开启
        return False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            value, _ = winreg.QueryValueEx(key, VALUE_NAME)
            return bool(value)
    except OSError:
        return False


def set_enabled(enabled: bool) -> None:
    """打开 / 关闭开机自启动。失败时抛 OSError，由界面提示用户。"""
    import winreg

    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
        if enabled:
            winreg.SetValueEx(key, VALUE_NAME, 0, winreg.REG_SZ, startup_command())
            return
        try:
            winreg.DeleteValue(key, VALUE_NAME)
        except FileNotFoundError:
            pass