"""耳机音量控制：按系统音量的百分比（不依赖界面，便于单独测试）。

对外提供这套接口，界面只认它：

    control.set_level(percent)  -> 实际生效的百分比
    control.poll()              -> 当前应显示的百分比（读不到时为 None）
    control.restore()           -> 退出程序时还原
    control.note()              -> 界面上那行小字提示

做法：只改耳机设备上各应用的「应用音量」，实际音量 = 系统音量 × 百分比。
滑块 / 输入框支持两位小数（例如 0.37%），系统音量条一动不动，退出时还原。
"""

from __future__ import annotations

import logging
from typing import Optional

from .session_volume import SessionVolume

log = logging.getLogger(__name__)


def _clamp(percent) -> float:
    try:
        value = float(percent)
    except (TypeError, ValueError):
        return 100.0
    return round(max(0.0, min(100.0, value)), 2)


class RelativeVolume:
    """按系统音量的百分比单独调节耳机。

    滑块数字是「占系统音量的百分比」：系统 10%、滑块 60%，实际就是 6%。
    只改耳机设备上各应用的「应用音量」，系统音量条不动，退出时还原。
    百分比的基准是**当前**系统音量，用户之后改系统音量，实际音量会跟着变。
    """

    def __init__(self, backend, device_id: str) -> None:
        self._backend = backend
        self._device_id = device_id
        self._inner = SessionVolume(backend, device_id)

    # ---------- 对外 ----------

    def set_level(self, percent) -> float:
        level = _clamp(percent)
        self._inner.set_level(level)
        return level

    def poll(self) -> Optional[float]:
        shown = self._inner.poll()             # 先让内层把新应用追上来
        if self._inner.enabled:
            return self._inner.level           # 调过之后，数字就是用户设的百分比
        # 还没调过：100% 表示与系统音量相同（不改变）
        return 100.0 if shown is None else shown

    def restore(self) -> None:
        self._inner.restore()

    def note(self) -> str:
        device = self._read_device()
        percent = self.poll()
        if device is None or percent is None:
            return "按系统音量的百分比调耳机；两者相乘，系统音量条不动"
        actual = percent * device / 100
        return f"系统 {device}% × 本程序 {percent:.2f}% = 实际 {actual:.2f}%；系统音量条不动"

    # ---------- 内部 ----------

    def _read_device(self) -> Optional[int]:
        try:
            return int(self._backend.get_volume(self._device_id))
        except Exception:
            return None
