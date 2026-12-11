from audio_switcher.classifier import classify, same_headset
from audio_switcher.models import (
    ROLE_HEADPHONE,
    ROLE_MIC_BUILTIN,
    ROLE_MIC_HEADSET,
    ROLE_SPEAKER,
)

from helpers import ep

# 本机上出现过的真实设备名（Windows 标注的外形值是错的，正好用来验证「外形只作辅助」）
SPEAKER = ep("spk", "扬声器 (Realtek(R) Audio)", form_factor=1)
WIRED_HP = ep("hp", "耳机 (Realtek(R) Audio)", form_factor=3)
BUILTIN_MIC = ep("mic", "麦克风 (Realtek(R) Audio)", is_input=True, form_factor=4)
EXTERNAL_MIC = ep("emic", "外部麦克风 (Realtek(R) Audio)", is_input=True, form_factor=4)

BT_STEREO = ep("bt1", "耳机 (Buds V)", adapter="Buds V", form_factor=3)
BT_STEREO_2 = ep("bt2", "耳机 (2- Buds V)", adapter="Buds V", form_factor=3)
BT_HANDSFREE_OUT = ep(
    "bt3", "耳机 (Buds V Hands-Free)", adapter="Buds V Hands-Free", form_factor=5
)
BT_MIC = ep(
    "btm", "耳机 (Buds V Hands-Free)", adapter="Buds V Hands-Free",
    is_input=True, form_factor=5,
)
BT_MIC_2 = ep(
    "btm2", "耳机 (Buds V)", adapter="Buds V", is_input=True, form_factor=3
)
STEREO_MIX = ep("mix", "立体声混音 (Realtek(R) Audio)", is_input=True, form_factor=10)
NAHIMIC = ep("nah", "扬声器 (Nahimic mirroring device)", adapter="Nahimic mirroring device", form_factor=1)
NVIDIA = ep("nv", "NVIDIA Output (NVIDIA High Definition Audio)", adapter="NVIDIA High Definition Audio")


def ids(result):
    return {role: (e.id if e else None) for role, e in result.devices.items()}


def test_builtin_devices_only():
    result = classify([SPEAKER, BUILTIN_MIC])
    assert ids(result) == {
        ROLE_SPEAKER: "spk", ROLE_HEADPHONE: None, ROLE_MIC_BUILTIN: "mic", ROLE_MIC_HEADSET: None,
    }


def test_wired_headset_on_realtek():
    result = classify([SPEAKER, WIRED_HP, BUILTIN_MIC, EXTERNAL_MIC])
    assert ids(result) == {
        ROLE_SPEAKER: "spk", ROLE_HEADPHONE: "hp", ROLE_MIC_BUILTIN: "mic", ROLE_MIC_HEADSET: "emic",
    }


def test_bluetooth_prefers_stereo_over_handsfree():
    result = classify([SPEAKER, BT_STEREO, BT_STEREO_2, BT_HANDSFREE_OUT, BUILTIN_MIC, BT_MIC, BT_MIC_2])
    d = ids(result)
    assert d[ROLE_SPEAKER] == "spk"
    assert d[ROLE_HEADPHONE] in ("bt1", "bt2")
    assert d[ROLE_HEADPHONE] != "bt3"
    assert d[ROLE_MIC_BUILTIN] == "mic"
    assert d[ROLE_MIC_HEADSET] in ("btm", "btm2")
    assert d[ROLE_MIC_HEADSET] != d[ROLE_MIC_BUILTIN]


def test_bluetooth_during_call_uses_handsfree_output():
    result = classify([SPEAKER, BT_HANDSFREE_OUT, BUILTIN_MIC, BT_MIC])
    assert ids(result)[ROLE_HEADPHONE] == "bt3"


def test_virtual_and_hdmi_devices_are_not_selected():
    result = classify([SPEAKER, NAHIMIC, NVIDIA, BUILTIN_MIC, STEREO_MIX])
    d = ids(result)
    assert d[ROLE_SPEAKER] == "spk"
    assert d[ROLE_HEADPHONE] is None
    assert d[ROLE_MIC_HEADSET] is None
    assert {e.id for e in result.unassigned} == {"nah", "nv", "mix"}


def test_usb_headset_without_headphone_keyword():
    usb_out = ep("u1", "扬声器 (USB Audio Device)", adapter="USB Audio Device")
    usb_mic = ep("u2", "麦克风 (USB Audio Device)", adapter="USB Audio Device", is_input=True)
    result = classify([SPEAKER, usb_out, BUILTIN_MIC, usb_mic])
    assert ids(result) == {
        ROLE_SPEAKER: "spk", ROLE_HEADPHONE: "u1", ROLE_MIC_BUILTIN: "mic", ROLE_MIC_HEADSET: "u2",
    }


def test_english_names():
    result = classify([
        ep("s", "Speakers (Realtek Audio)"),
        ep("h", "Headphones (WH-1000XM4 Stereo)", adapter="WH-1000XM4 Stereo"),
        ep("m", "Microphone Array (Intel Smart Sound Technology)", adapter="Intel", is_input=True),
        ep("hm", "Headset Microphone (WH-1000XM4 Hands-Free)", adapter="WH-1000XM4", is_input=True),
    ])
    assert ids(result) == {
        ROLE_SPEAKER: "s", ROLE_HEADPHONE: "h", ROLE_MIC_BUILTIN: "m", ROLE_MIC_HEADSET: "hm",
    }


def test_override_wins_and_remaining_role_takes_the_rest():
    other = ep("x", "线路输出 (USB Audio Device)", adapter="USB Audio Device")
    result = classify([SPEAKER, WIRED_HP, BUILTIN_MIC], {"headphone": "spk", "mic_headset": "mic"})
    assert ids(result) == {
        ROLE_SPEAKER: "hp",  # 扬声器被手动拿去当耳机后，剩下的有线耳机归为扬声器
        ROLE_HEADPHONE: "spk",
        ROLE_MIC_BUILTIN: None,
        ROLE_MIC_HEADSET: "mic",
    }
    assert [e.id for e in classify([SPEAKER, other], {"headphone": "x"}).unassigned] == []


def test_override_for_missing_device_is_ignored():
    result = classify([SPEAKER, WIRED_HP], {"headphone": "gone", "speaker": "gone"})
    assert ids(result)[ROLE_HEADPHONE] == "hp"
    assert ids(result)[ROLE_SPEAKER] == "spk"


def test_same_headset_matches_stereo_and_handsfree_of_one_earbuds():
    assert same_headset(BT_HANDSFREE_OUT, BT_STEREO)
    assert same_headset(BT_STEREO, BT_HANDSFREE_OUT)
    ace2_handsfree = ep("a3", "耳机 (Buds Ace 2 Hands-Free)", adapter="Buds Ace 2 Hands-Free")
    assert not same_headset(ace2_handsfree, BT_STEREO)  # 另一副耳机
    assert not same_headset(BT_STEREO, BT_STEREO_2)
    assert not same_headset(BT_HANDSFREE_OUT, BT_HANDSFREE_OUT)
    assert not same_headset(WIRED_HP, BT_STEREO)        # 两个都不是通话输出
    assert not same_headset(BT_HANDSFREE_OUT, BUILTIN_MIC)


def test_ace2_names_seen_on_this_machine():
    stereo = ep("a1", "耳机 (Buds Ace 2)", adapter="Buds Ace 2")
    handsfree = ep("a2", "耳机 (Buds Ace 2 Hands-Free)", adapter="Buds Ace 2 Hands-Free")
    assert same_headset(stereo, handsfree)
