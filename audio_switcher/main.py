"""程序启动：初始化日志和系统设置，然后打开窗口。"""

from __future__ import annotations

import ctypes
import logging
import sys
from logging.handlers import RotatingFileHandler

from . import __version__
from .app import run
from .audio_core import AudioBackend, AudioBackendError
from .config import ConfigStore, app_data_dir

log = logging.getLogger(__name__)


def setup_logging() -> None:
    """日志写到配置目录，用于排查问题（打包后的程序没有控制台，看不到输出）。"""
    try:
        directory = app_data_dir()
        directory.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(
            directory / "app.log", maxBytes=256 * 1024, backupCount=2, encoding="utf-8"
        )
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        root = logging.getLogger()
        root.setLevel(logging.INFO)
        root.addHandler(handler)
    except Exception:
        # 写不了日志不影响程序运行
        pass


def enable_sharp_text() -> None:
    """告诉 Windows 本程序支持高分辨率屏幕，避免界面模糊。"""
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def show_startup_error(message: str) -> None:
    """窗口还没有打开时，用系统提示框显示错误。"""
    try:
        import tkinter.messagebox as messagebox

        messagebox.showerror("音频设备切换器", message)
    except Exception:
        pass


def main() -> int:
    setup_logging()
    log.info("音频设备切换器 %s 启动", __version__)
    enable_sharp_text()
    try:
        backend = AudioBackend()
    except AudioBackendError as exc:
        log.exception("无法访问 Windows 音频接口")
        show_startup_error(f"无法访问 Windows 音频接口：{exc}")
        return 1
    try:
        run(backend, ConfigStore())
    except Exception:
        log.exception("程序运行出错")
        show_startup_error(
            "程序运行出错，详细信息已记录到日志文件：\n" f"{app_data_dir() / 'app.log'}"
        )
        return 1
    log.info("程序已退出")
    return 0


if __name__ == "__main__":
    sys.exit(main())
