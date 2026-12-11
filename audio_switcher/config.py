"""配置的保存与读取。"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Dict, Optional

from .hotkeys import normalize_hotkey
from .models import ALL_ROLES, OUTPUT_ROLES, ROLE_HEADPHONE

log = logging.getLogger(__name__)

APP_DIR_NAME = "AudioSwitcher"

# 点关闭按钮时的行为
CLOSE_ASK = "ask"        # 每次询问
CLOSE_TRAY = "tray"      # 最小化到托盘
CLOSE_QUIT = "quit"      # 直接退出
CLOSE_CHOICES = (CLOSE_ASK, CLOSE_TRAY, CLOSE_QUIT)
DEFAULT_CLOSE_ACTION = CLOSE_ASK

# 程序启动时默认使用哪一路输出
DEFAULT_STARTUP_OUTPUT = ROLE_HEADPHONE

# 全局快捷键：动作 → 组合键（空字符串表示没设置）
HOTKEY_ACTIONS = ("output", "input")
DEFAULT_HOTKEYS = {action: "" for action in HOTKEY_ACTIONS}


def app_data_dir() -> Path:
    """配置和日志所在的目录：当前用户的 %APPDATA%\\AudioSwitcher。"""
    base = os.environ.get("APPDATA") or str(Path.home())
    return Path(base) / APP_DIR_NAME


class ConfigStore:
    """只负责读写 config.json，不理解配置内容的含义。"""

    def __init__(self, path: Optional[Path] = None) -> None:
        self.path = Path(path) if path is not None else app_data_dir() / "config.json"

    def load(self) -> Dict[str, object]:
        """返回 overrides / close_action / startup_output / hotkeys。"""
        try:
            with open(self.path, "r", encoding="utf-8") as handle:
                data = json.load(handle)
        except FileNotFoundError:
            return _empty()
        except (OSError, ValueError) as exc:
            log.warning("配置文件无法读取，改用默认配置：%s", exc)
            return _empty()
        return _sanitize(data)

    def save(
        self,
        overrides: Dict[str, str],
        close_action: str = DEFAULT_CLOSE_ACTION,
        startup_output: str = DEFAULT_STARTUP_OUTPUT,
        hotkeys: Optional[Dict[str, str]] = None,
    ) -> None:
        data = _sanitize(
            {
                "overrides": overrides,
                "close_action": close_action,
                "startup_output": startup_output,
                "hotkeys": hotkeys or {},
            }
        )
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".json.tmp")
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
        os.replace(tmp, self.path)


def _empty() -> Dict[str, object]:
    return {
        "overrides": {},
        "close_action": DEFAULT_CLOSE_ACTION,
        "startup_output": DEFAULT_STARTUP_OUTPUT,
        "hotkeys": dict(DEFAULT_HOTKEYS),
    }


def _sanitize(data) -> Dict[str, object]:
    """只保留认识的内容，其余丢弃并回到默认值。"""
    result = _empty()
    if not isinstance(data, dict):
        return result

    raw = data.get("overrides")
    if isinstance(raw, dict):
        overrides = {}
        for role in ALL_ROLES:
            value = raw.get(role)
            if isinstance(value, str) and value:
                overrides[role] = value
        result["overrides"] = overrides

    action = data.get("close_action")
    if action in CLOSE_CHOICES:
        result["close_action"] = action

    startup = data.get("startup_output")
    if startup in OUTPUT_ROLES:
        result["startup_output"] = startup

    raw_hotkeys = data.get("hotkeys")
    if isinstance(raw_hotkeys, dict):
        hotkeys = dict(DEFAULT_HOTKEYS)
        for action in HOTKEY_ACTIONS:
            value = raw_hotkeys.get(action)
            if isinstance(value, str) and value:
                normalized = normalize_hotkey(value)
                if normalized:
                    hotkeys[action] = normalized
        result["hotkeys"] = hotkeys

    return result