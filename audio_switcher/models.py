"""与 Windows 接口无关的纯数据结构，便于单独测试。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional

# 四个角色
ROLE_SPEAKER = "speaker"        # 输出：扬声器
ROLE_HEADPHONE = "headphone"   # 输出：耳机
ROLE_MIC_BUILTIN = "mic_builtin"    # 输入：自带麦克风
ROLE_MIC_HEADSET = "mic_headset"   # 输入：耳机麦克风

ALL_ROLES = (ROLE_SPEAKER, ROLE_HEADPHONE, ROLE_MIC_BUILTIN, ROLE_MIC_HEADSET)
OUTPUT_ROLES = (ROLE_SPEAKER, ROLE_HEADPHONE)
INPUT_ROLES = (ROLE_MIC_BUILTIN, ROLE_MIC_HEADSET)

ROLE_LABELS = {
    ROLE_SPEAKER: "扬声器",
    ROLE_HEADPHONE: "耳机",
    ROLE_MIC_BUILTIN: "自带麦克风",
    ROLE_MIC_HEADSET: "耳机麦克风",
}


def role_is_input(role: str) -> bool:
    """该角色对应的是输入设备（麦克风）还是输出设备（扬声器 / 耳机）。"""
    return role in INPUT_ROLES


@dataclass(frozen=True)
class AudioEndpoint:
    """一个声音设备端点。"""

    id: str
    name: str
    adapter: str          # 所属声卡 / 适配器的名称
    is_input: bool        # True 表示输入（麦克风），False 表示输出
    form_factor: int = -1  # Windows 标注的设备外形，-1 表示读不到；实测经常标错，只作辅助


@dataclass(frozen=True)
class AudioSession:
    """某台输出设备上的一个声音会话（通常对应一个正在播放声音的应用）。"""

    id: Optional[str]     # 会话标识；极少数情况下读不到，为 None
    level: float          # 这个应用在这台设备上的音量百分比（0-100，保留两位小数）
    active: bool          # 是否正在出声
    is_system_sounds: bool = False  # 是否为「系统声音」（Windows 提示音）


@dataclass(frozen=True)
class RoleAssignment:
    """角色到设备的对应结果。"""

    devices: Dict[str, Optional[AudioEndpoint]]                # 角色 → 设备（可能为空）
    unassigned: List[AudioEndpoint] = field(default_factory=list)  # 没有归入任何角色的设备

    def get(self, role: str) -> Optional[AudioEndpoint]:
        return self.devices.get(role)
