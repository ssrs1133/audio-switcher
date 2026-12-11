"""Windows Core Audio 接口的薄封装。

只使用 pycaw 的底层 COM 接口定义，不使用它的高层辅助函数
（pycaw 各版本之间高层函数的名称和参数变动较大）。
"""

from __future__ import annotations

import logging
from typing import List, Optional

import comtypes
from comtypes import GUID

from pycaw.api.audioclient import ISimpleAudioVolume
from pycaw.api.audiopolicy import IAudioSessionControl2, IAudioSessionManager2
from pycaw.api.endpointvolume import IAudioEndpointVolume
from pycaw.api.mmdeviceapi import IMMDeviceEnumerator
from pycaw.api.mmdeviceapi.depend import PROPERTYKEY
from pycaw.api.policyconfig import IPolicyConfig
from pycaw.constants import (
    CLSID_CPolicyConfigClient,
    CLSID_MMDeviceEnumerator,
    DEVICE_STATE,
    EDataFlow,
    ERole,
)

from .models import AudioEndpoint, AudioSession

log = logging.getLogger(__name__)

# Windows 标注的设备外形（PKEY_Device_FormFactor 的取值）
FORM_FACTORS = {
    0: "Other",
    1: "Headphones",
    2: "Handset",
    3: "Microphone",
    4: "Headset",
    5: "Speakers",
    6: "DigitalAudioDisplayDevice",
    7: "Unknown",
}
FORM_HEADPHONES = 1
FORM_HEADSET = 4
FORM_MICROPHONE = 3
FORM_SPEAKERS = 5

# 属性存储里用到的几个属性键
PKEY_DEVICE_FRIENDLY_NAME = PROPERTYKEY(
    GUID("{a45c254e-df1c-4efd-8020-67d146a850e0}"), 14
)
PKEY_DEVICE_FORM_FACTOR = PROPERTYKEY(
    GUID("{1da5d803-d492-4edd-8c23-e0c0ffee7f0e}"), 0
)
PKEY_INTERFACE_FRIENDLY_NAME = PROPERTYKEY(
    GUID("{b3f8fa53-0004-438e-9003-51a46e139bfc}"), 6
)

STGM_READ = 0
CLSCTX_ALL = 23


class AudioBackendError(RuntimeError):
    """调用 Windows 音频接口失败。"""


class AudioBackend:
    """程序用到的全部系统音频操作。界面和切换逻辑只通过这个类访问系统。"""

    def __init__(self) -> None:
        try:
            self._enumerator = comtypes.CoCreateInstance(
                CLSID_MMDeviceEnumerator,
                IMMDeviceEnumerator,
                comtypes.CLSCTX_INPROC_SERVER,
            )
        except OSError as exc:  # COM 初始化失败时 comtypes 抛出的是 OSError
            raise AudioBackendError(f"无法初始化 Windows 音频接口：{exc}") from exc

    # ---------- 枚举 ----------

    def list_endpoints(self, is_input: bool) -> List[AudioEndpoint]:
        """列出当前处于连接状态的输出或输入设备。"""
        flow = EDataFlow.eCapture.value if is_input else EDataFlow.eRender.value
        try:
            collection = self._enumerator.EnumAudioEndpoints(
                flow, DEVICE_STATE.ACTIVE.value
            )
            count = collection.GetCount() if collection is not None else 0
            result = []
            for index in range(count):
                device = collection.Item(index)
                if device is not None:
                    result.append(self._describe(device, is_input))
            return result
        except Exception as exc:  # comtypes 抛出的 COMError 派生自 OSError / Exception
            raise AudioBackendError(f"枚举{'输入' if is_input else '输出'}设备失败：{exc}") from exc

    def _describe(self, device, is_input: bool) -> AudioEndpoint:
        store = device.OpenPropertyStore(STGM_READ)
        return AudioEndpoint(
            id=device.GetId(),
            name=str(self._read(store, PKEY_DEVICE_FRIENDLY_NAME) or ""),
            adapter=str(self._read(store, PKEY_INTERFACE_FRIENDLY_NAME) or ""),
            is_input=is_input,
            form_factor=self._read_form_factor(store),
        )

    @staticmethod
    def _read(store, key):
        try:
            value = store.GetValue(key)
            result = value.GetValue()
            value.clear()
            return result
        except Exception:
            # 尚未连接过的设备部分属性读不出来，属正常情况
            return None

    def _read_form_factor(self, store) -> int:
        value = self._read(store, PKEY_DEVICE_FORM_FACTOR)
        try:
            return int(value)
        except (TypeError, ValueError):
            return -1

    # ---------- 默认设备 ----------

    def get_default(self, is_input: bool) -> Optional[str]:
        """读取系统当前的默认输出或输入设备的 ID；没有默认设备时返回 None。"""
        flow = EDataFlow.eCapture.value if is_input else EDataFlow.eRender.value
        try:
            device = self._enumerator.GetDefaultAudioEndpoint(flow, ERole.eConsole.value)
        except Exception:
            return None
        return device.GetId() if device is not None else None

    def set_default(self, device_id: str) -> None:
        """把设备设为系统默认（控制台、多媒体、通信三种用途一起设置）。"""
        try:
            policy = comtypes.CoCreateInstance(
                CLSID_CPolicyConfigClient, IPolicyConfig, comtypes.CLSCTX_ALL
            )
        except OSError as exc:
            raise AudioBackendError(f"无法打开默认设备设置接口：{exc}") from exc
        for role in (ERole.eConsole, ERole.eMultimedia, ERole.eCommunications):
            try:
                hr = policy.SetDefaultEndpoint(device_id, role.value)
            except Exception as exc:
                raise AudioBackendError(f"切换默认设备失败：{exc}") from exc
            if hr != 0:
                raise AudioBackendError(f"切换默认设备失败（代码 0x{hr & 0xFFFFFFFF:08X}）")

    # ---------- 音量 ----------

    def _endpoint_volume(self, device_id: str):
        try:
            device = self._enumerator.GetDevice(device_id)
            interface = device.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
            return interface.QueryInterface(IAudioEndpointVolume)
        except AudioBackendError:
            raise
        except Exception as exc:
            raise AudioBackendError(f"无法访问设备音量（设备可能已断开）：{exc}") from exc

    def get_volume(self, device_id: str) -> int:
        """读取设备的主音量百分比（0-100）。"""
        scalar = self._endpoint_volume(device_id).GetMasterVolumeLevelScalar()
        return int(round(scalar * 100))

    def set_volume(self, device_id: str, percent: int) -> int:
        """设置设备的主音量百分比（0-100），返回实际写入的取整数值。"""
        percent = max(0, min(100, int(round(percent))))
        self._endpoint_volume(device_id).SetMasterVolumeLevelScalar(percent / 100.0, None)
        return percent

    # ---------- 应用音量 ----------
    #
    # 每个正在播放声音的应用，在每台输出设备上各有一个「应用音量」（音量合成器里的那一项）。
    # 它乘在设备主音量之上，两者互不影响。

    SESSION_ACTIVE = 1  # IAudioSessionControl::GetState 的 AudioSessionActive

    def _sessions(self, device_id: str):
        try:
            device = self._enumerator.GetDevice(device_id)
            interface = device.Activate(
                IAudioSessionManager2._iid_, CLSCTX_ALL, None
            )
            manager = interface.QueryInterface(IAudioSessionManager2)
            enumerator = manager.GetSessionEnumerator()
            count = enumerator.GetCount() if enumerator is not None else 0
            return [enumerator.GetSession(i) for i in range(count)]
        except AudioBackendError:
            raise
        except Exception as exc:
            raise AudioBackendError(f"无法访问设备的应用音量（设备可能已断开）：{exc}") from exc

    @staticmethod
    def _session_id(control) -> Optional[str]:
        """会话的标识；读不到时返回 None。"""
        try:
            return control.QueryInterface(IAudioSessionControl2).GetSessionInstanceIdentifier()
        except Exception:
            return None

    @staticmethod
    def _is_system_sounds(control) -> bool:
        """是不是「系统声音」会话（Windows 提示音）。"""
        try:
            return control.QueryInterface(IAudioSessionControl2).IsSystemSoundsSession() == 0
        except Exception:
            return False

    def list_sessions(self, device_id: str) -> List[AudioSession]:
        """列出某台输出设备上所有的声音会话（应用）。"""
        result = []
        for control in self._sessions(device_id):
            try:
                level = control.QueryInterface(ISimpleAudioVolume).GetMasterVolume()
            except Exception:
                continue  # 会话在枚举的过程中结束了
            result.append(
                AudioSession(
                    id=self._session_id(control),
                    level=round(level * 100, 2),
                    active=control.GetState() == self.SESSION_ACTIVE,
                    is_system_sounds=self._is_system_sounds(control),
                )
            )
        return result

    def set_session_volume(self, device_id: str, session_id: str, percent: float) -> float:
        """设置某一个应用在某台设备上的音量百分比，返回实际写入的数值。

        百分比允许两位小数（例如 0.37%），这样「按系统音量百分比」可以细调。
        """
        percent = round(max(0.0, min(100.0, float(percent))), 2)
        for control in self._sessions(device_id):
            if self._session_id(control) != session_id:
                continue
            control.QueryInterface(ISimpleAudioVolume).SetMasterVolume(percent / 100.0, None)
            return percent
        raise AudioBackendError("这个应用已经停止播放，无法设置音量")
