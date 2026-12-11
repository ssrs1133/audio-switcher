"""根据设备名称等信息，判断每个设备是哪个「角色」。

规则以设备名称中的关键词为主，Windows 标注的「设备外形」只作辅助：
实测中外形经常标错（扬声器被标成耳机、耳机被标成麦克风）。
"""

from __future__ import annotations

from typing import Callable, Dict, Iterable, List, Optional, Sequence

from .models import (
    ALL_ROLES,
    ROLE_HEADPHONE,
    ROLE_MIC_BUILTIN,
    ROLE_MIC_HEADSET,
    ROLE_SPEAKER,
    AudioEndpoint,
    RoleAssignment,
    role_is_input,
)
from .audio_core import (
    FORM_HEADPHONES,
    FORM_HEADSET,
    FORM_MICROPHONE,
    FORM_SPEAKERS,
)

# 名称中出现这些词，认为是耳机类设备
HEADPHONE_WORDS = (
    "耳机", "耳麦", "headphone", "headset", "earphone", "earbud",
    "buds", "airpods", "耳機",
)
# 蓝牙耳机的通话（免提）输出，音质差，同时存在立体声输出时不选它
HANDSFREE_WORDS = ("hands-free", "handsfree", "hand free", "免提")
SPEAKER_PREFIXES = ("扬声器", "喇叭", "speaker")
BUILTIN_MIC_PREFIXES = ("麦克风", "话筒", "microphone", "mic")
BUILTIN_MIC_WORDS = ("内置", "internal", "array", "built-in")
EXTERNAL_WORDS = ("外部", "external")
# 回声消除用的混音设备，不是真实的麦克风
MIX_WORDS = ("立体声混音", "stereo mix", "stereo-mix", "混音器")
# 虚拟声卡和显卡的 HDMI 输出，不参与自动识别
VIRTUAL_WORDS = (
    "nvidia", "virtual", "nahimic", "voicemeeter", "vb-audio", "steam streaming",
)
# 常见的内置声卡厂商
BUILTIN_ADAPTER_WORDS = (
    "realtek", "intel", "amd", "idt", "conexant", "sigmatel", "sunplus", "via hd",
)


def _text(endpoint: AudioEndpoint) -> str:
    return (endpoint.name + " " + endpoint.adapter).lower()


def _has_any(text: str, words: Iterable[str]) -> bool:
    return any(word in text for word in words)


def _is_virtual(endpoint: AudioEndpoint) -> bool:
    return _has_any(_text(endpoint), VIRTUAL_WORDS)


def _is_handsfree(endpoint: AudioEndpoint) -> bool:
    return _has_any(_text(endpoint), HANDSFREE_WORDS)


def _is_mix(endpoint: AudioEndpoint) -> bool:
    return _has_any(endpoint.name.lower(), MIX_WORDS)


def _is_builtin_adapter(endpoint: AudioEndpoint) -> bool:
    return _has_any(endpoint.adapter.lower(), BUILTIN_ADAPTER_WORDS)


# ---------- 打分：返回 -1 表示不是这个角色 ----------

def _headphone_score(e: AudioEndpoint) -> int:
    if not _has_any(e.name.lower(), HEADPHONE_WORDS):
        return -1
    score = 10
    if e.form_factor in (FORM_HEADPHONES, FORM_HEADSET):
        score += 2
    if _is_handsfree(e):
        score -= 5
    return score


def _speaker_score(e: AudioEndpoint) -> int:
    name = e.name.lower()
    if not name.startswith(SPEAKER_PREFIXES):
        return -1
    score = 10
    if e.form_factor == FORM_SPEAKERS:
        score += 2
    if _is_builtin_adapter(e):
        score += 3
    if _has_any(name, HEADPHONE_WORDS):
        score -= 5
    return score


def _builtin_mic_score(e: AudioEndpoint) -> int:
    name = e.name.lower()
    if _is_mix(e) or _has_any(name, HEADPHONE_WORDS + EXTERNAL_WORDS):
        return -1
    if name.startswith(BUILTIN_MIC_PREFIXES) or _has_any(name, BUILTIN_MIC_WORDS):
        score = 10
        if e.form_factor == FORM_MICROPHONE:
            score += 2
        if _is_builtin_adapter(e):
            score += 3
        return score
    return -1


def _headset_mic_score(e: AudioEndpoint) -> int:
    name = e.name.lower()
    if _is_mix(e) or name.startswith(BUILTIN_MIC_PREFIXES):
        return -1
    if _has_any(name, HEADPHONE_WORDS):
        return 12
    if _has_any(name, EXTERNAL_WORDS):
        return 8
    return -1


def _best(
    candidates: List[AudioEndpoint],
    score: Callable[[AudioEndpoint], int],
    fallback_score: Optional[int] = None,
) -> Optional[AudioEndpoint]:
    """挑出得分最高的设备。没有命中规则时，如果允许兜底，就把剩余设备按兜底分处理。"""
    scored = [(score(e), e) for e in candidates]
    if fallback_score is not None:
        scored = [(s if s >= 0 else fallback_score, e) for s, e in scored]
    scored = [(s, e) for s, e in scored if s >= 0]
    if not scored:
        return None
    scored.sort(key=lambda item: -item[0])
    return scored[0][1]


def classify(
    endpoints: Sequence[AudioEndpoint],
    overrides: Optional[Dict[str, Optional[str]]] = None,
) -> RoleAssignment:
    """把设备分配到四个角色上。

    overrides：用户手动指定的「角色 → 设备 ID」，优先级最高。
    """
    endpoints = list(endpoints)
    by_id = {e.id: e for e in endpoints}
    overrides = overrides or {}
    devices: Dict[str, Optional[AudioEndpoint]] = {role: None for role in ALL_ROLES}
    used: set = set()

    # 1. 用户手动指定的优先
    for role in ALL_ROLES:
        endpoint = by_id.get(overrides.get(role) or "")
        if endpoint is not None and endpoint.is_input == role_is_input(role):
            devices[role] = endpoint
            used.add(endpoint.id)

    pool = [e for e in endpoints if e.id not in used and not _is_virtual(e)]
    outputs = [e for e in pool if not e.is_input]
    inputs = [e for e in pool if e.is_input]

    # 2. 输出：先认扬声器，再认耳机
    if devices[ROLE_SPEAKER] is None:
        picked = _best(outputs, _speaker_score)
        if picked is not None:
            devices[ROLE_SPEAKER] = picked
            outputs.remove(picked)

    if devices[ROLE_HEADPHONE] is None:
        picked = _best(outputs, _headphone_score)
        if picked is None and len(outputs) == 1:
            # 只剩一个其他输出设备，那就只能是它
            picked = outputs[0]
        if picked is not None:
            devices[ROLE_HEADPHONE] = picked
            outputs.remove(picked)

    if devices[ROLE_SPEAKER] is None and len(outputs) == 1:
        # 认不出扬声器，但只剩一个输出设备，那就只能是它
        devices[ROLE_SPEAKER] = outputs[0]
        outputs.remove(outputs[0])

    # 3. 输入：先认自带麦克风，再认耳机麦克风
    if devices[ROLE_MIC_BUILTIN] is None:
        picked = _best(inputs, _builtin_mic_score)
        if picked is not None:
            devices[ROLE_MIC_BUILTIN] = picked
            inputs.remove(picked)

    if devices[ROLE_MIC_HEADSET] is None:
        # 兜底：剩下的任何其他麦克风都算作耳机麦克风，但回声消除用的混音设备除外
        picked = _best(
            [e for e in inputs if not _is_mix(e)], _headset_mic_score, fallback_score=1
        )
        if picked is not None:
            devices[ROLE_MIC_HEADSET] = picked
            inputs.remove(picked)

    assigned = {e.id for e in devices.values() if e is not None}
    return RoleAssignment(
        devices=devices,
        unassigned=[e for e in endpoints if e.id not in assigned],
    )


def same_headset(first: AudioEndpoint, second: AudioEndpoint) -> bool:
    """两个输出端点是否属于同一副耳机（蓝牙耳机的立体声输出和通话输出）。

    判断依据：其中一个是通话（免提）输出、另一个不是，并且名称或所属适配器的名称前者以后者开头，
    例如「耳机 (Buds V Hands-Free)」与「耳机 (Buds V)」。
    """
    if first.is_input or second.is_input:
        return False
    if _is_handsfree(first) == _is_handsfree(second):
        return False
    stereo, handsfree = (second, first) if _is_handsfree(first) else (first, second)
    name = stereo.name.lower().rstrip(")").strip()
    adapter = stereo.adapter.lower().strip()
    handsfree_name = handsfree.name.lower()
    handsfree_adapter = handsfree.adapter.lower()
    if adapter and handsfree_adapter.startswith(adapter):
        return True
    return bool(name) and handsfree_name.startswith(name)
