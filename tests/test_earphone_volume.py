"""「按系统音量百分比」音量控制的测试：实际大小 = 系统音量 × 百分比。"""

import pytest

from audio_switcher.earphone_volume import RelativeVolume
from audio_switcher.models import AudioSession


class FakeBackend:
    """同时记录设备主音量与应用音量的假后端。"""

    def __init__(self, master=100, sessions=None):
        self.master = master
        self.sessions = {s.id: s for s in (sessions or [])}
        self.master_writes = []
        self.session_writes = []

    def get_volume(self, device_id):
        return self.master

    def set_volume(self, device_id, percent):
        self.master = percent
        self.master_writes.append(percent)
        return percent

    def list_sessions(self, device_id):
        return list(self.sessions.values())

    def set_session_volume(self, device_id, session_id, percent):
        session = self.sessions[session_id]
        self.sessions[session_id] = AudioSession(
            id=session.id, level=percent, active=session.active,
            is_system_sounds=session.is_system_sounds,
        )
        self.session_writes.append((session_id, percent))
        return percent


def sess(id="music", level=100, active=True):
    return AudioSession(id=id, level=level, active=active)


# ---------- 系统 10% × 60% = 实际 6% ----------

def test_relative_mode_multiplies_the_system_volume_instead_of_replacing_it():
    backend = FakeBackend(master=10, sessions=[sess()])
    volume = RelativeVolume(backend, "hp")
    assert volume.set_level(60) == 60
    assert backend.master_writes == []              # 系统音量条一动不动
    assert backend.master == 10
    assert backend.sessions["music"].level == 60    # 10% 的六成
    assert volume.poll() == 60                      # 滑块显示百分比本身


def test_relative_note_shows_the_arithmetic():
    """系统 10% × 60% = 6%；33% 的一半是 16.5%，不能被取整成 17%。"""
    backend = FakeBackend(master=10, sessions=[sess()])
    volume = RelativeVolume(backend, "hp")
    volume.set_level(60)
    note = volume.note()
    assert "10%" in note and "60.00%" in note and "6.00%" in note

    backend.master = 33
    volume.set_level(50)
    assert "33% × 本程序 50.00% = 实际 16.50%" in volume.note()


def test_relative_mode_keeps_two_decimals():
    """0.37% 这种细调要原样写进应用音量，不能被取整。"""
    backend = FakeBackend(master=100, sessions=[sess()])
    volume = RelativeVolume(backend, "hp")
    assert volume.set_level(0.37) == pytest.approx(0.37)
    assert backend.sessions["music"].level == pytest.approx(0.37)
    assert volume.poll() == pytest.approx(0.37)
    assert "0.37%" in volume.note()


def test_relative_mode_has_no_artificial_ceiling():
    backend = FakeBackend(master=50, sessions=[sess()])
    volume = RelativeVolume(backend, "hp")
    assert volume.set_level(100) == 100
    assert volume.poll() == 100
    assert backend.sessions["music"].level == 100   # 50% × 100% = 50%


def test_relative_mode_catches_up_with_a_new_app():
    backend = FakeBackend(master=20, sessions=[sess("music")])
    volume = RelativeVolume(backend, "hp")
    volume.set_level(50)
    backend.sessions["new"] = sess("new", 100)      # 新应用默认 100%
    assert volume.poll() == 50
    assert backend.sessions["new"].level == 50


def test_relative_mode_shows_full_percentage_when_nothing_is_known():
    assert RelativeVolume(FakeBackend(master=10, sessions=[]), "hp").poll() == 100


def test_relative_mode_restores_app_volumes_on_exit():
    backend = FakeBackend(master=10, sessions=[sess("music")])
    volume = RelativeVolume(backend, "hp")
    volume.set_level(30)
    volume.restore()
    assert backend.sessions["music"].level == 100


def test_relative_mode_survives_a_missing_device():
    class Gone:
        def get_volume(self, device_id):
            raise RuntimeError("设备已断开")

        def list_sessions(self, device_id):
            raise RuntimeError("设备已断开")

    volume = RelativeVolume(Gone(), "hp")
    assert volume.poll() == 100
    assert "系统音量" in volume.note()
    volume.restore()          # 不应抛出异常