"""右下角托盘图标。

托盘菜单的回调运行在另一个线程里，不能直接操作 tkinter 控件，
所以这里只把「用户点了什么」放进队列，由界面线程定时取出执行。
"""

from __future__ import annotations

import logging
import queue
import threading
from typing import Callable, Optional, Tuple

log = logging.getLogger(__name__)

TITLE = "音频设备切换器"

# 队列里的动作
ACTION_SHOW = "show"
ACTION_QUIT = "quit"
ACTION_OUTPUT = "output"  # 附带输出角色（扬声器 / 耳机）


def make_icon_image(size: int = 64):
    """画一个耳机图标（不依赖外部图片文件，便于打包成单文件）。"""
    from PIL import Image, ImageDraw

    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    stroke = max(2, size // 16)
    scale = size / 64.0

    def box(*values) -> Tuple[int, ...]:
        return tuple(int(round(v * scale)) for v in values)

    # 头梁：一段圆弧
    draw.arc(box(12, 12, 52, 52), start=180, end=360, fill=(17, 24, 39, 255), width=stroke)
    # 左右耳罩
    draw.rounded_rectangle(box(9, 30, 21, 50), radius=int(5 * scale), fill=(17, 24, 39, 255))
    draw.rounded_rectangle(box(43, 30, 55, 50), radius=int(5 * scale), fill=(17, 24, 39, 255))
    return image


class Tray:
    """托盘图标；创建失败时（例如系统不支持）不影响主界面使用。"""

    def __init__(self, output_labels: Optional[dict] = None) -> None:
        self.actions: "queue.Queue[Tuple[str, Optional[str]]]" = queue.Queue()
        self._output_labels = dict(output_labels or {})
        self._output: Optional[str] = None
        self._output_enabled = {role: True for role in self._output_labels}
        self._icon = None
        self._thread: Optional[threading.Thread] = None

    # ---------- 生命周期 ----------

    def start(self) -> bool:
        try:
            import pystray
        except Exception:
            log.exception("托盘组件不可用，改为在任务栏显示")
            return False
        try:
            items = [
                pystray.MenuItem("打开面板", self._on_show, default=True),
                pystray.Menu.SEPARATOR,
            ]
            if self._output_labels:
                items.append(
                    pystray.MenuItem(
                        "声音输出",
                        pystray.Menu(
                            *[
                                pystray.MenuItem(
                                    label,
                                    self._make_output_handler(role),
                                    checked=lambda item, r=role: self._output == r,
                                    radio=True,
                                    enabled=lambda item, r=role: self._output_enabled.get(r, True),
                                )
                                for role, label in self._output_labels.items()
                            ]
                        ),
                    )
                )
                items.append(pystray.Menu.SEPARATOR)
            items.append(pystray.MenuItem("退出程序", self._on_quit))
            menu = pystray.Menu(*items)
            self._icon = pystray.Icon(
                "audio_switcher", make_icon_image(), TITLE, menu,
            )
        except Exception:
            log.exception("托盘图标创建失败")
            return False
        self._thread = threading.Thread(target=self._run, name="tray", daemon=True)
        self._thread.start()
        return True

    def _run(self) -> None:
        try:
            self._icon.run()
        except Exception:
            log.exception("托盘图标运行失败")

    def stop(self) -> None:
        icon, self._icon = self._icon, None
        if icon is not None:
            try:
                icon.stop()
            except Exception:
                log.debug("停止托盘图标失败", exc_info=True)

    def set_output(self, role: Optional[str]) -> None:
        """同步「声音输出」当前用的是扬声器还是耳机。"""
        if role == self._output:
            return
        self._output = role
        self._refresh_menu()

    def set_output_available(self, available: dict) -> None:
        """哪些输出角色当前有设备；不可用的菜单项置灰。"""
        available = {role: bool(flag) for role, flag in available.items()}
        if available == self._output_enabled:
            return
        self._output_enabled = available
        self._refresh_menu()

    def _refresh_menu(self) -> None:
        if self._icon is not None:
            try:
                self._icon.update_menu()
            except Exception:
                log.debug("刷新托盘菜单失败", exc_info=True)

    def notify(self, message: str) -> None:
        """冒一个小气泡提示（系统关闭通知时不会显示，属正常）。"""
        if self._icon is not None:
            try:
                self._icon.notify(message, TITLE)
            except Exception:
                log.debug("托盘气泡提示失败", exc_info=True)

    def take(self) -> Optional[Tuple[str, Optional[str]]]:
        try:
            return self.actions.get_nowait()
        except queue.Empty:
            return None

    # ---------- 菜单回调（另一个线程） ----------

    def _on_show(self, _icon=None, _item=None) -> None:
        self.actions.put((ACTION_SHOW, None))

    def _on_quit(self, _icon=None, _item=None) -> None:
        self.actions.put((ACTION_QUIT, None))

    def _make_output_handler(self, role: str) -> Callable:
        def handler(_icon=None, _item=None) -> None:
            self.actions.put((ACTION_OUTPUT, role))

        return handler