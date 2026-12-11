import json

import pytest

from audio_switcher.config import (
    CLOSE_ASK,
    CLOSE_QUIT,
    CLOSE_TRAY,
    ConfigStore,
)
from audio_switcher.models import ROLE_HEADPHONE, ROLE_SPEAKER


@pytest.fixture
def path(tmp_path):
    return tmp_path / "config.json"


def test_missing_file_gives_defaults(path):
    assert ConfigStore(path).load() == {
        "overrides": {},
        "close_action": CLOSE_ASK,
        "startup_output": ROLE_HEADPHONE,
        "hotkeys": {"output": "", "input": ""},
    }


def test_save_and_load_roundtrip(path):
    store = ConfigStore(path)
    store.save({ROLE_HEADPHONE: "{0.0.0.00000000}.{abc}", ROLE_SPEAKER: "{0.0.0.00000000}.{def}"})
    assert ConfigStore(path).load()["overrides"] == {
        ROLE_HEADPHONE: "{0.0.0.00000000}.{abc}",
        ROLE_SPEAKER: "{0.0.0.00000000}.{def}",
    }


def test_close_action_is_remembered(path):
    ConfigStore(path).save({}, close_action=CLOSE_TRAY)
    assert ConfigStore(path).load()["close_action"] == CLOSE_TRAY


def test_corrupted_file_gives_defaults(path):
    path.write_text("{not json", encoding="utf-8")
    assert ConfigStore(path).load()["overrides"] == {}
    ConfigStore(path).save({ROLE_HEADPHONE: "x"})
    assert ConfigStore(path).load()["overrides"] == {ROLE_HEADPHONE: "x"}


@pytest.mark.parametrize("content", [
    "[]",
    "{}",
    '{"overrides": "bad"}',
    '{"overrides": {"unknown-role": "x", "headphone": 12, "speaker": ""}}',
])
def test_unknown_content_is_dropped(path, content):
    path.write_text(content, encoding="utf-8")
    assert ConfigStore(path).load()["overrides"] == {}


def test_unknown_close_action_falls_back_to_asking(path):
    path.write_text('{"close_action": "nonsense"}', encoding="utf-8")
    assert ConfigStore(path).load()["close_action"] == CLOSE_ASK


def test_old_volume_mode_key_is_ignored(path):
    """v1.7 起只有「按系统音量百分比」一种模式，旧配置里的音量模式不再使用。"""
    path.write_text('{"volume_mode": "direct"}', encoding="utf-8")
    loaded = ConfigStore(path).load()
    assert "volume_mode" not in loaded


def test_old_remember_key_is_ignored(path):
    """旧版本用「记住我的选择」固化关闭行为；现在改由设置里的选项决定。"""
    path.write_text('{"remember": true, "close_action": "tray"}', encoding="utf-8")
    loaded = ConfigStore(path).load()
    assert "remember" not in loaded
    assert loaded["close_action"] == CLOSE_TRAY


def test_file_is_utf8(path):
    ConfigStore(path).save({ROLE_SPEAKER: "扬声器"})
    assert json.loads(path.read_text(encoding="utf-8"))["overrides"][ROLE_SPEAKER] == "扬声器"


def test_quit_is_a_valid_close_action(path):
    ConfigStore(path).save({}, close_action=CLOSE_QUIT)
    assert ConfigStore(path).load()["close_action"] == CLOSE_QUIT


def test_startup_output_is_saved(path):
    ConfigStore(path).save({}, startup_output=ROLE_SPEAKER)
    assert ConfigStore(path).load()["startup_output"] == ROLE_SPEAKER


def test_unknown_startup_output_falls_back_to_headphone(path):
    path.write_text('{"startup_output": "mic"}', encoding="utf-8")
    assert ConfigStore(path).load()["startup_output"] == ROLE_HEADPHONE


def test_hotkeys_are_saved_and_normalized(path):
    ConfigStore(path).save({}, hotkeys={"output": "alt+ctrl+o", "input": "Ctrl+Shift+F5"})
    assert ConfigStore(path).load()["hotkeys"] == {
        "output": "Ctrl+Alt+O",
        "input": "Ctrl+Shift+F5",
    }


def test_space_hotkey_is_normalized(path):
    ConfigStore(path).save({}, hotkeys={"output": "ctrl+space"})
    assert ConfigStore(path).load()["hotkeys"]["output"] == "Ctrl+Space"


def test_bad_hotkeys_are_dropped(path):
    path.write_text('{"hotkeys": {"output": "O", "input": "Ctrl+Alt+中"}}', encoding="utf-8")
    assert ConfigStore(path).load()["hotkeys"] == {"output": "", "input": ""}