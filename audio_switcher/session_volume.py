"""独立耳机音量的核心逻辑（不依赖界面，也不直接调用系统接口，便于单独测试）。

Windows 给每个正在播放声音的应用，在每台输出设备上各保留一个「应用音量」，
它乘在设备主音量（任务栏音量）之上，两者互不影响。这里把耳机设备上所有应用的
应用音量统一成滑块指定的数值，效果相当于一层独立的音量。
"""

from __future__ import annotations

from typing import Dict, List, Optional

from .models import AudioSession

FULL = 100.0


class SessionVolume:
    """一台耳机设备上的独立音量。

    状态分两种：
    - 未启用：程序还没有改过任何应用的音量，滑块只是如实显示各应用的音量。
    - 已启用：用户拖动过滑块，程序会把各应用的音量维持在滑块位置。

    音量允许两位小数（0.37% 这种细调），读写都按两位小数对齐，避免反复重写。
    """

    def __init__(self, backend, device_id: str) -> None:
        self._backend = backend
        self._device_id = device_id
        self.enabled = False       # 用户是否拖动过滑块
        self.level = FULL          # 用户设定的音量（0-100）
        self._original: Dict[str, float] = {}  # 程序改动之前，各应用原本的音量

    # ---------- 对外操作 ----------

    def set_level(self, percent: float) -> float:
        """用户拖动滑块：把所有正在出声的应用调到这个音量，并进入「已启用」状态。"""
        self.level = _clamp(percent)
        self.enabled = True
        self._apply_to_active(self.level)
        return self.level

    def poll(self) -> Optional[float]:
        """每轮检查。返回滑块当前应显示的数值（0-100），读不到时返回 None。"""
        try:
            sessions = self._backend.list_sessions(self._device_id)
        except Exception:
            return None  # 设备可能刚被拔掉，下一轮再试
        if self.enabled:
            self._catch_up(sessions)
        return representative_level(sessions)

    def restore(self) -> None:
        """程序关闭时调用：把**程序自己改过的**应用恢复到改动之前的音量。

        只恢复程序动过的会话，并恢复成它原本的数值（不一定是 100%）。
        用户自己在系统的音量合成器里调过的应用不受影响。
        """
        if not self._original:
            return
        try:
            sessions = self._backend.list_sessions(self._device_id)
        except Exception:
            return
        for session in sessions:
            original = self._original.get(session.id)
            if original is not None and not _same_level(session.level, original):
                self._safe_write(session, original)
        self._original.clear()

    # ---------- 内部 ----------

    def _catch_up(self, sessions: List[AudioSession]) -> None:
        """已启用时，把音量不对的、正在出声的应用调到滑块位置（新打开的应用会走到这里）。"""
        for session in sessions:
            if session.active and not _same_level(session.level, self.level):
                self._write(session, self.level)

    def _apply_to_active(self, percent: float) -> None:
        try:
            sessions = self._backend.list_sessions(self._device_id)
        except Exception:
            return
        for session in sessions:
            if session.active:
                self._write(session, percent)

    def _write(self, session: AudioSession, percent: float) -> None:
        if session.id is None or session.is_system_sounds:
            return
        if session.id not in self._original:
            # 第一次改动这个应用之前，记住它原本的音量，关闭程序时据此恢复
            self._original[session.id] = session.level
        try:
            self._backend.set_session_volume(self._device_id, session.id, percent)
        except Exception:
            self._original.pop(session.id, None)  # 没改成，下一轮再处理

    def _safe_write(self, session: AudioSession, percent: float) -> None:
        """恢复时用的写入：即使失败也不记为「改过」。"""
        if session.id is None or session.is_system_sounds:
            return
        try:
            self._backend.set_session_volume(self._device_id, session.id, percent)
        except Exception:
            pass


def representative_level(sessions: List[AudioSession]) -> Optional[float]:
    """滑块应显示的数值：多个应用的音量不一致时，取一个有代表性的值。

    1. 有应用正在出声：取其中最小的（最保守，不会显示一个没人用到的值）。
    2. 没有应用在出声：取所有应用中最大的（新应用默认 100%，取最大值等于「还没调过」）。
    """
    candidates = [s for s in sessions if not s.is_system_sounds and s.id is not None]
    if not candidates:
        return None
    active = [s.level for s in candidates if s.active]
    return min(active) if active else max(s.level for s in candidates)


LEVEL_EPS = 0.005


def _same_level(first: float, second: float) -> bool:
    """两个音量是否算同一个值（按两位小数对齐，避免浮点抖动导致反复重写）。"""
    return abs(float(first) - float(second)) < LEVEL_EPS


def _clamp(percent: float) -> float:
    try:
        value = float(percent)
    except (TypeError, ValueError):
        return FULL
    return round(max(0.0, min(FULL, value)), 2)
