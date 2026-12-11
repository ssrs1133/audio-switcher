"""独立耳机音量逻辑的测试：用假的后端模拟各应用的音量。"""

import pytest

from audio_switcher.models import AudioSession
from audio_switcher.session_volume import SessionVolume, representative_level


class FakeSessionBackend:
    """记录每个会话的音量；master 用来确认系统音量从未被改动。"""

    def __init__(self, sessions):
        self.sessions = {s.id: s for s in sessions if s.id is not None}
        self.writes = []          # (会话标识, 音量)
        self.master_writes = []   # 对设备主音量的写入（必须始终为空）
        self.fail_ids = set()

    def list_sessions(self, device_id):
        return list(self.sessions.values())

    def set_session_volume(self, device_id, session_id, percent):
        if session_id in self.fail_ids:
            raise RuntimeError("会话已结束")
        session = self.sessions[session_id]
        self.sessions[session_id] = AudioSession(
            id=session.id, level=percent, active=session.active,
            is_system_sounds=session.is_system_sounds,
        )
        self.writes.append((session_id, percent))
        return percent


def sess(id, level=100, active=True, system=False):
    return AudioSession(id=id, level=level, active=active, is_system_sounds=system)


@pytest.fixture
def backend():
    return FakeSessionBackend([sess("music", 100), sess("video", 100), sess("sys", 100, system=True)])


@pytest.fixture
def volume(backend):
    return SessionVolume(backend, "hp")


# ---------- 用户拖动滑块 ----------

def test_dragging_sets_every_active_app_but_not_system_sounds(volume, backend):
    volume.set_level(60)
    assert backend.sessions["music"].level == 60
    assert backend.sessions["video"].level == 60
    assert backend.sessions["sys"].level == 100  # 系统提示音不参与
    assert backend.master_writes == []           # 从不改动设备主音量


def test_dragging_does_not_touch_apps_that_are_not_playing(backend):
    backend.sessions["silent"] = sess("silent", 100, active=False)
    SessionVolume(backend, "hp").set_level(40)
    assert backend.sessions["silent"].level == 100


def test_level_is_clamped_to_0_100(volume):
    assert volume.set_level(150) == 100
    assert volume.set_level(-5) == 0


# ---------- 新出现的应用 ----------

def test_new_app_is_adjusted_on_the_next_poll(volume, backend):
    volume.set_level(70)
    backend.sessions["new"] = sess("new", 100)   # 新打开的应用，默认 100%
    volume.poll()
    assert backend.sessions["new"].level == 70


def test_new_app_is_left_alone_before_the_user_drags(backend):
    volume = SessionVolume(backend, "hp")
    backend.sessions["new"] = sess("new", 100)
    volume.poll()
    assert backend.sessions["new"].level == 100   # 用户没拖过滑块，程序不主动改


def test_inactive_apps_are_not_adjusted_by_polling(volume, backend):
    volume.set_level(70)
    backend.sessions["paused"] = sess("paused", 100, active=False)
    volume.poll()
    assert backend.sessions["paused"].level == 100


def test_app_edited_in_the_system_mixer_is_pulled_back(volume, backend):
    """已启用后，如果在音量合成器里把某个应用调走了，程序会把它拉回滑块位置。"""
    volume.set_level(70)
    backend.sessions["music"] = sess("music", 30)
    volume.poll()
    assert backend.sessions["music"].level == 70


# ---------- 滑块显示的数值 ----------

def test_slider_shows_the_smallest_level_among_active_apps(volume, backend):
    backend.sessions["music"] = sess("music", 55)
    assert volume.poll() == 55


def test_slider_shows_the_largest_level_when_nothing_is_playing(backend):
    backend.sessions["music"] = sess("music", 55, active=False)
    backend.sessions["video"] = sess("video", 100, active=False)
    assert SessionVolume(backend, "hp").poll() == 100


def test_slider_follows_apps_before_the_user_drags(backend):
    """未启用时，滑块如实显示：在音量合成器里改了应用音量，滑块跟着变。"""
    volume = SessionVolume(backend, "hp")
    assert volume.poll() == 100
    backend.sessions["music"] = sess("music", 42)
    assert volume.poll() == 42
    assert volume.enabled is False


def test_poll_returns_none_when_the_device_is_gone():
    class Gone:
        def list_sessions(self, device_id):
            raise RuntimeError("设备已断开")

    assert SessionVolume(Gone(), "hp").poll() is None


def test_system_sounds_and_id_less_sessions_are_ignored():
    sessions = [sess("a", 30), sess("sys", 5, system=True), sess(None, 99)]
    assert representative_level(sessions) == 30
    assert representative_level([]) is None


# ---------- 关闭程序时 ----------

def test_closing_restores_only_the_apps_the_program_changed(volume, backend):
    backend.sessions["user"] = sess("user", 25)  # 用户自己在音量合成器里调的
    volume.set_level(70)
    assert backend.sessions["user"].level == 70  # 拖动时所有出声的应用一起调
    volume.restore()
    assert backend.sessions["music"].level == 100
    assert backend.sessions["video"].level == 100
    assert backend.sessions["user"].level == 25   # 关闭时恢复成用户原来调的数值


def test_closing_without_having_dragged_changes_nothing(backend):
    SessionVolume(backend, "hp").restore()
    assert backend.writes == []


def test_closing_restores_an_app_that_stopped_playing(volume, backend):
    volume.set_level(70)
    backend.sessions["music"] = sess("music", 70, active=False)
    volume.restore()
    assert backend.sessions["music"].level == 100


def test_restore_survives_a_session_that_ended(volume, backend):
    volume.set_level(70)
    backend.fail_ids.add("music")
    volume.restore()  # 不应抛出异常
    assert backend.sessions["video"].level == 100


# ---------- 切换到另一台耳机 ----------

def test_a_new_instance_starts_fresh_and_does_not_inherit_the_old_level(backend):
    first = SessionVolume(backend, "hp-old")
    first.set_level(30)
    second = SessionVolume(backend, "hp-new")
    assert second.enabled is False
    assert second.poll() == 30   # 新设备上还没有被改过，如实显示


def test_a_failed_write_is_retried_on_the_next_poll(volume, backend):
    backend.fail_ids.add("video")
    volume.set_level(70)
    assert backend.sessions["video"].level == 100
    backend.fail_ids.clear()
    volume.poll()
    assert backend.sessions["video"].level == 70
