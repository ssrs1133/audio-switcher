import pytest

from audio_switcher.models import (
    ROLE_HEADPHONE,
    ROLE_MIC_BUILTIN,
    ROLE_MIC_HEADSET,
    ROLE_SPEAKER,
)
from audio_switcher.switcher import Switcher

from helpers import ep
from test_classifier import BUILTIN_MIC, EXTERNAL_MIC, SPEAKER, WIRED_HP


class FakeBackend:
    """记录所有修改操作的假后端。"""

    def __init__(self, outputs=(), inputs=()):
        self.endpoints = {False: list(outputs), True: list(inputs)}
        self.defaults = {False: None, True: None}
        self.calls = []
        self.failing = set()
        self.sessions = {}         # 设备 ID → {会话标识: AudioSession}
        self.session_writes = []   # (设备 ID, 会话标识, 音量)

    def list_endpoints(self, is_input):
        return list(self.endpoints[is_input])

    def get_default(self, is_input):
        return self.defaults[is_input]

    def set_default(self, device_id):
        if device_id in self.failing:
            raise RuntimeError("simulated failure")
        for is_input in (False, True):
            if any(e.id == device_id for e in self.endpoints[is_input]):
                self.defaults[is_input] = device_id
        self.calls.append(device_id)

    # ---------- 应用音量（独立耳机音量用） ----------

    def list_sessions(self, device_id):
        import dataclasses

        return [dataclasses.replace(s) for s in self.sessions.get(device_id, {}).values()]

    def set_session_volume(self, device_id, session_id, percent):
        import dataclasses

        session = self.sessions[device_id][session_id]
        self.sessions[device_id][session_id] = dataclasses.replace(session, level=percent)
        self.session_writes.append((device_id, session_id, percent))
        return percent


@pytest.fixture
def built_in_only():
    backend = FakeBackend([SPEAKER], [BUILTIN_MIC])
    backend.defaults = {False: "spk", True: "mic"}
    return backend


def test_startup_without_headphone_leaves_system_untouched(built_in_only):
    switcher = Switcher(built_in_only)
    switcher.refresh()
    assert built_in_only.calls == []
    assert switcher.want_output == ROLE_SPEAKER
    assert switcher.want_input == ROLE_MIC_BUILTIN


def test_startup_with_headphone_connected(built_in_only):
    built_in_only.endpoints[False].append(WIRED_HP)
    built_in_only.endpoints[True].append(EXTERNAL_MIC)
    switcher = Switcher(built_in_only)
    switcher.refresh()
    assert built_in_only.defaults == {False: "hp", True: "emic"}
    assert switcher.want_output == ROLE_HEADPHONE
    assert switcher.want_input == ROLE_MIC_HEADSET


def test_startup_output_preference_wins_over_a_connected_headphone(built_in_only):
    """设置里选了「启动时使用扬声器」：即使耳机已插着，启动也切到扬声器。"""
    built_in_only.endpoints[False].append(WIRED_HP)
    built_in_only.defaults = {False: "hp", True: "mic"}
    switcher = Switcher(built_in_only)
    switcher.startup_output = ROLE_SPEAKER
    switcher.refresh()
    assert built_in_only.defaults[False] == "spk"
    assert switcher.want_output == ROLE_SPEAKER


def test_startup_output_falls_back_to_headphone_when_speaker_is_missing():
    backend = FakeBackend([WIRED_HP], [BUILTIN_MIC])
    backend.defaults = {False: None, True: "mic"}
    switcher = Switcher(backend)
    switcher.startup_output = ROLE_SPEAKER
    switcher.refresh()
    assert backend.defaults[False] == "hp"


def test_plug_in_then_unplug(built_in_only):
    switcher = Switcher(built_in_only)
    switcher.refresh()
    assert built_in_only.calls == []

    built_in_only.endpoints[False].append(WIRED_HP)
    built_in_only.endpoints[True].append(EXTERNAL_MIC)
    switcher.refresh()
    assert built_in_only.defaults == {False: "hp", True: "emic"}
    assert any("已连接" in e for e in switcher.events)

    built_in_only.endpoints[False].remove(WIRED_HP)
    built_in_only.endpoints[True].remove(EXTERNAL_MIC)
    switcher.refresh()
    assert built_in_only.defaults == {False: "spk", True: "mic"}
    assert switcher.want_output == ROLE_SPEAKER
    assert switcher.want_input == ROLE_MIC_BUILTIN
    assert any("已断开" in e for e in switcher.events)


def test_headphone_without_microphone_only_switches_output(built_in_only):
    built_in_only.endpoints[False].append(WIRED_HP)
    switcher = Switcher(built_in_only)
    switcher.refresh()
    assert built_in_only.defaults == {False: "hp", True: "mic"}


def test_manual_choice_is_kept_while_plugged(built_in_only):
    built_in_only.endpoints[False].append(WIRED_HP)
    switcher = Switcher(built_in_only)
    switcher.refresh()
    assert built_in_only.defaults[False] == "hp"

    switcher.choose(ROLE_SPEAKER)
    assert built_in_only.defaults[False] == "spk"
    calls_after_choice = list(built_in_only.calls)

    switcher.refresh()
    switcher.refresh()
    assert built_in_only.calls == calls_after_choice
    assert built_in_only.defaults[False] == "spk"

    # 拔出：本来就在用扬声器，不需要再切换
    built_in_only.endpoints[False].remove(WIRED_HP)
    switcher.refresh()
    assert built_in_only.calls == calls_after_choice


def test_replugging_switches_to_headphone_again(built_in_only):
    built_in_only.endpoints[False].append(WIRED_HP)
    switcher = Switcher(built_in_only)
    switcher.refresh()
    switcher.choose(ROLE_SPEAKER)
    built_in_only.endpoints[False].remove(WIRED_HP)
    switcher.refresh()

    built_in_only.endpoints[False].append(WIRED_HP)
    switcher.refresh()
    assert built_in_only.defaults[False] == "hp"


def test_external_default_change_is_not_reverted(built_in_only):
    switcher = Switcher(built_in_only)
    switcher.refresh()
    built_in_only.defaults[False] = "some-hdmi-device"
    switcher.refresh()
    assert built_in_only.calls == []


def test_bluetooth_switches_to_handsfree_endpoint_during_call(built_in_only):
    handsfree = ep("bt-hf", "耳机 (Buds Hands-Free)", adapter="Buds Hands-Free")
    stereo = ep("bt", "耳机 (Buds)", adapter="Buds")
    built_in_only.endpoints[False].append(stereo)
    switcher = Switcher(built_in_only)
    switcher.refresh()
    assert built_in_only.defaults[False] == "bt"

    # 通话开始：系统把默认设备换成通话输出，立体声输出消失
    built_in_only.endpoints[False].remove(stereo)
    built_in_only.endpoints[False].append(handsfree)
    built_in_only.defaults[False] = "bt-hf"
    switcher.refresh()
    assert built_in_only.defaults[False] == "bt-hf"
    assert switcher.want_output == ROLE_HEADPHONE
    assert built_in_only.calls == ["bt"]


def test_choose_switches_default(built_in_only):
    built_in_only.endpoints[False].append(WIRED_HP)
    switcher = Switcher(built_in_only)
    switcher.refresh()
    switcher.choose(ROLE_SPEAKER)
    assert built_in_only.defaults[False] == "spk"
    switcher.choose(ROLE_HEADPHONE)
    assert built_in_only.defaults[False] == "hp"
    with pytest.raises(ValueError):
        switcher.choose("no-such-role")


def test_choose_without_available_device_does_nothing(built_in_only):
    switcher = Switcher(built_in_only)
    switcher.choose(ROLE_HEADPHONE)
    assert built_in_only.calls == []
    assert built_in_only.defaults == {False: "spk", True: "mic"}


def test_failed_switch_is_retried(built_in_only):
    built_in_only.endpoints[False].append(WIRED_HP)
    built_in_only.failing.add("hp")
    switcher = Switcher(built_in_only)
    switcher.refresh()
    assert built_in_only.defaults[False] == "spk"
    assert any("失败" in e for e in switcher.events)

    built_in_only.failing.clear()
    switcher.refresh()
    assert built_in_only.defaults[False] == "hp"


def test_overrides_follow_user_choice(built_in_only):
    other = ep("x", "线路输出 (USB Audio Device)", adapter="USB Audio Device")
    built_in_only.endpoints[False].append(other)
    built_in_only.endpoints[False].append(WIRED_HP)
    switcher = Switcher(built_in_only)
    switcher.refresh()
    assert switcher.snapshot.roles.get(ROLE_HEADPHONE).id == "hp"
    assert built_in_only.defaults[False] == "hp"

    switcher.set_override(ROLE_HEADPHONE, "x")
    assert built_in_only.defaults[False] == "x"
    assert switcher.overrides == {ROLE_HEADPHONE: "x"}

    switcher.clear_overrides()
    assert switcher.overrides == {}
    assert built_in_only.defaults[False] == "hp"


def test_events_are_cleared_each_refresh(built_in_only):
    switcher = Switcher(built_in_only)
    switcher.refresh()
    built_in_only.endpoints[False].append(WIRED_HP)
    switcher.refresh()
    assert switcher.events
    switcher.refresh()
    assert switcher.events == []
