"""开机自启动的测试：用假的 winreg 搭一个「注册表征」，不碰真实注册表。"""

import sys
import types

import pytest

from audio_switcher import autostart


class _FakeKey:
    def __init__(self, fake):
        self._fake = fake

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False


class FakeWinreg(types.ModuleType):
    HKEY_CURRENT_USER = "HKCU"
    REG_SZ = 1

    def __init__(self):
        super().__init__("winreg")
        self.values = {}

    def OpenKey(self, root, path):
        if not self.values:
            raise FileNotFoundError(path)
        return _FakeKey(self)

    def CreateKey(self, root, path):
        return _FakeKey(self)

    def QueryValueEx(self, key, name):
        if name not in self.values:
            raise FileNotFoundError(name)
        return self.values[name], self.REG_SZ

    def SetValueEx(self, key, name, reserved, kind, value):
        self.values[name] = value

    def DeleteValue(self, key, name):
        if name not in self.values:
            raise FileNotFoundError(name)
        del self.values[name]


@pytest.fixture
def fake_registry(monkeypatch):
    fake = FakeWinreg()
    monkeypatch.setitem(sys.modules, "winreg", fake)
    return fake


def test_disabled_by_default(fake_registry):
    assert autostart.is_enabled() is False


def test_enable_then_disable(fake_registry):
    autostart.set_enabled(True)
    assert autostart.is_enabled() is True
    assert "run_app.py" in fake_registry.values[autostart.VALUE_NAME]

    autostart.set_enabled(False)
    assert autostart.is_enabled() is False


def test_disabling_twice_is_harmless(fake_registry):
    autostart.set_enabled(False)
    assert autostart.is_enabled() is False


def test_packaged_build_starts_the_exe_itself(monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", r"D:\apps\音频切换器.exe")
    assert autostart.startup_command() == r'"D:\apps\音频切换器.exe"'


def test_source_run_uses_python_and_the_script():
    command = autostart.startup_command()
    assert "run_app.py" in command
    assert command.startswith('"')