"""自动切换逻辑（不依赖界面，也不直接调用系统接口，便于单独测试）。

约定：
- 程序只在这几种情况下改动系统默认设备：启动时耳机已连接、耳机插入或拔出、
  用户点击按钮、用户修改设备对应关系。
- 其他软件或系统自己改了默认设备时，这里只如实记录，不会去改回来。
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

from .classifier import classify, same_headset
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

MAX_RETRIES = 3


@dataclass(frozen=True)
class Snapshot:
    """某一次刷新得到的完整状态，界面只根据它来显示。"""

    outputs: List[AudioEndpoint]
    inputs: List[AudioEndpoint]
    roles: RoleAssignment
    default_output: Optional[str]
    default_input: Optional[str]
    want_output: str
    want_input: str


class Switcher:
    def __init__(self, backend) -> None:
        self._backend = backend
        self.overrides: Dict[str, str] = {}
        self.want_output = ROLE_SPEAKER
        self.want_input = ROLE_MIC_BUILTIN
        self.startup_output = ROLE_HEADPHONE  # 程序启动时优先使用哪一路输出
        self.snapshot: Optional[Snapshot] = None
        self.events: List[str] = []  # 最近一次刷新时发生的、需要提示用户的事情
        self._started = False
        self._prev_headphone: Optional[str] = None
        self._prev_headset_mic: Optional[str] = None
        self._pending: List[Tuple[str, int]] = []  # (角色, 剩余重试次数)

    # ---------- 对外操作 ----------

    def choose(self, role: str) -> Snapshot:
        """用户点击「扬声器 / 耳机 / 自带麦克风 / 耳机麦克风」按钮。"""
        if role not in ALL_ROLES:
            raise ValueError(f"未知角色：{role}")
        snapshot = self.refresh()
        if role_is_input(role):
            self.want_input = role
        else:
            self.want_output = role
        if not self._apply(snapshot.roles, role, snapshot.outputs):
            if snapshot.roles.get(role) is None:
                self.events.append("没有找到对应的设备，请在「设备对应关系」中手动指定")
        # 重新读取系统当前状态，界面才能立刻反映出这次切换
        self.snapshot = dataclasses.replace(
            snapshot,
            default_output=self._backend.get_default(False),
            default_input=self._backend.get_default(True),
            want_output=self.want_output,
            want_input=self.want_input,
        )
        return self.snapshot

    def set_override(self, role: str, device_id: Optional[str]) -> Snapshot:
        """用户手动指定某个角色对应的设备；device_id 为空表示清除该角色的手动指定。"""
        if device_id:
            self.overrides[role] = device_id
        else:
            self.overrides.pop(role, None)
        return self.refresh(force=True)

    def clear_overrides(self) -> Snapshot:
        self.overrides.clear()
        return self.refresh(force=True)

    # ---------- 刷新 ----------

    def refresh(self, force: bool = False) -> Snapshot:
        """读取当前设备状态；如果有插拔事件或被要求（force），就相应地切换默认设备。"""
        self.events = []
        outputs = self._backend.list_endpoints(False)
        inputs = self._backend.list_endpoints(True)
        roles = classify(outputs + inputs, self.overrides)

        headphone_now = _id_of(roles, ROLE_HEADPHONE)
        headset_mic_now = _id_of(roles, ROLE_MIC_HEADSET)

        if not self._started:
            # 启动：优先切到「启动时使用」那一路输出；它不在线时退回耳机，再没有就不动
            self._started = True
            preferred = self.startup_output
            if roles.get(preferred) is not None:
                self.want_output = preferred
                self._apply(roles, preferred, outputs)
            elif headphone_now:
                self.want_output = ROLE_HEADPHONE
                self._apply(roles, ROLE_HEADPHONE, outputs)
            if headset_mic_now:
                self.want_input = ROLE_MIC_HEADSET
                self._apply(roles, ROLE_MIC_HEADSET, outputs)
        else:
            self._on_endpoint_change(
                previous=self._prev_headphone,
                current=headphone_now,
                role_here=ROLE_HEADPHONE,
                role_gone=ROLE_SPEAKER,
                want_attr="want_output",
                roles=roles,
                outputs=outputs,
                noun="耳机",
            )
            self._on_endpoint_change(
                previous=self._prev_headset_mic,
                current=headset_mic_now,
                role_here=ROLE_MIC_HEADSET,
                role_gone=ROLE_MIC_BUILTIN,
                want_attr="want_input",
                roles=roles,
                outputs=outputs,
                noun="耳机麦克风",
            )

        if force:
            # 让系统符合当前的选择（直接切到最终设备）
            self._apply(roles, self.want_output, outputs)
            self._apply(roles, self.want_input, outputs)

        # 上一次切换失败的，在这里补试几次（刚插入的设备可能还没准备好）
        if self._pending:
            still_pending = []
            for role, attempts in self._pending:
                ok = self._apply(roles, role, outputs)
                if not ok and attempts - 1 > 0 and roles.get(role) is not None:
                    still_pending.append((role, attempts - 1))
            self._pending = still_pending

        self._prev_headphone = headphone_now
        self._prev_headset_mic = headset_mic_now
        self.snapshot = Snapshot(
            outputs=outputs,
            inputs=inputs,
            roles=roles,
            default_output=self._backend.get_default(False),
            default_input=self._backend.get_default(True),
            want_output=self.want_output,
            want_input=self.want_input,
        )
        return self.snapshot

    def _on_endpoint_change(
        self,
        previous: Optional[str],
        current: Optional[str],
        role_here: str,
        role_gone: str,
        want_attr: str,
        roles: RoleAssignment,
        outputs: Sequence[AudioEndpoint],
        noun: str,
    ) -> None:
        if current == previous:
            return
        want = getattr(self, want_attr)
        if current is not None and previous is None:
            # 插入
            setattr(self, want_attr, role_here)
            self.events.append(f"检测到{noun}已连接，已切换到{noun}")
            self._apply(roles, role_here, outputs)
        elif current is None:
            # 拔出
            if want == role_here:
                setattr(self, want_attr, role_gone)
                self.events.append(f"{noun}已断开，已切回{'扬声器' if role_gone == ROLE_SPEAKER else '自带麦克风'}")
                self._apply(roles, role_gone, outputs)
        elif want == role_here:
            # 同一类耳机的端点换了（例如蓝牙耳机在立体声和通话模式之间切换）
            self._apply(roles, role_here, outputs)

    def _apply(self, roles: RoleAssignment, role: str, outputs: Sequence[AudioEndpoint]) -> bool:
        """让系统的默认设备符合 role 的选择。返回是否已经符合。"""
        is_input = role_is_input(role)
        target = roles.get(role)
        if target is None:
            # 这个角色没有可用设备，退回到另一个角色
            role = next(r for r in ALL_ROLES if role_is_input(r) == is_input and r != role)
            setattr(self, "want_input" if is_input else "want_output", role)
            target = roles.get(role)
            if target is None:
                return False
        try:
            if self._backend.get_default(is_input) in _satisfying_ids(role, target, outputs):
                return True
            self._backend.set_default(target.id)
            self.events.append(f"已切换{'输入' if is_input else '输出'}到：{target.name}")
            return True
        except Exception as exc:
            self.events.append(f"切换失败：{exc}")
            if not any(pending_role == role for pending_role, _ in self._pending):
                self._pending.append((role, MAX_RETRIES))
            return False


def _id_of(roles: RoleAssignment, role: str) -> Optional[str]:
    endpoint = roles.get(role)
    return endpoint.id if endpoint is not None else None


def _satisfying_ids(
    role: str, target: AudioEndpoint, outputs: Sequence[AudioEndpoint]
) -> List[str]:
    """哪些「当前默认设备」算作已经符合选择。

    蓝牙耳机通话时，系统会临时改用它的通话（免提）输出，这仍然算是在用这副耳机。
    """
    if role != ROLE_HEADPHONE:
        return [target.id]
    return [target.id] + [e.id for e in outputs if same_headset(target, e)]
