"""窗口界面（tkinter）。界面只根据 Switcher 给出的状态来显示。"""

from __future__ import annotations

import logging
import tkinter as tk
from tkinter import ttk
from typing import Dict, List, Optional

from . import __version__, autostart
from .classifier import same_headset
from .config import (
    CLOSE_ASK,
    CLOSE_CHOICES,
    CLOSE_QUIT,
    CLOSE_TRAY,
    DEFAULT_STARTUP_OUTPUT,
    HOTKEY_ACTIONS,
    ConfigStore,
)
from .earphone_volume import RelativeVolume
from .hotkeys import (
    HotkeyManager,
    KeyPoller,
    SUPPORTED_VKS,
    disable_ime,
    format_hotkey,
    normalize_hotkey,
)
from .models import (
    OUTPUT_ROLES,
    ROLE_HEADPHONE,
    ROLE_LABELS,
    ROLE_MIC_BUILTIN,
    ROLE_MIC_HEADSET,
    ROLE_SPEAKER,
    AudioEndpoint,
    role_is_input,
)
from .switcher import Switcher
from .tray import ACTION_OUTPUT, ACTION_QUIT, ACTION_SHOW, Tray

log = logging.getLogger(__name__)

POLL_MS = 500            # 设备状态刷新间隔
DEVICE_POLL_EVERY = 2    # 每隔几个刷新周期检查一次设备插拔（即 1 秒）
VOLUME_POLL_MS = 200     # 检查是否有新应用开始出声的间隔
TRAY_POLL_MS = 100       # 处理托盘菜单点击的间隔
HOTKEY_POLL_MS = 100     # 处理全局快捷键触发的间隔

CHOICE_BUTTONS = {
    ROLE_SPEAKER: "扬声器",
    ROLE_HEADPHONE: "耳机",
    ROLE_MIC_BUILTIN: "自带麦克风",
    ROLE_MIC_HEADSET: "耳机麦克风",
}
MAPPING_ORDER = (ROLE_SPEAKER, ROLE_HEADPHONE, ROLE_MIC_BUILTIN, ROLE_MIC_HEADSET)
NO_DEVICE_TEXT = "未识别到设备（可手动选择）"
CLOSE_BUTTONS = {
    CLOSE_ASK: "每次询问",
    CLOSE_TRAY: "收进托盘",
    CLOSE_QUIT: "彻底退出",
}
# 托盘菜单、设置里的输出选择
OUTPUT_LABELS = {
    ROLE_SPEAKER: "扬声器",
    ROLE_HEADPHONE: "耳机",
}
# 全局快捷键
HOTKEY_OUTPUT = 1
HOTKEY_INPUT = 2
HOTKEY_IDS = {"output": HOTKEY_OUTPUT, "input": HOTKEY_INPUT}
HOTKEY_LABELS = {"output": "切换输出", "input": "切换输入"}

# 配色：浅灰底 + 白色卡片
BG = "#F2F4F7"
CARD = "#FFFFFF"
CARD_BORDER = "#E3E7ED"
TEXT = "#111827"
MUTED = "#6B7280"
ACCENT = "#2563EB"
ACCENT_HOVER = "#1D4ED8"
ACCENT_FG = "#FFFFFF"
CHIP_BG = "#F1F3F6"
CHIP_HOVER = "#E4E8EE"
CHIP_FG = "#1F2937"
DISABLED_BG = "#F7F8FA"
DISABLED_FG = "#A6ADB8"
SCALE_TROUGH = "#C3CBD8"   # 滑块的槽比卡片深一档，衬托蓝色的滑键

FAMILY = "Microsoft YaHei UI"


class App:
    def __init__(self, root: tk.Tk, backend, store: ConfigStore, with_tray: bool = True) -> None:
        self.root = root
        self.backend = backend
        self.store = store
        self.with_tray = with_tray
        self.switcher = Switcher(backend)
        saved = store.load()
        self.switcher.overrides = dict(saved["overrides"])
        self._tick_count = 0
        self._syncing_volume = False
        self._entry_editing = False
        self._signature = None  # 设备列表是否变化过
        self._volume = None                            # 当前耳机设备的音量控制
        self._volume_device: Optional[str] = None      # 它对应的设备 ID
        self._close_action: str = saved["close_action"]
        self._startup_output: str = saved["startup_output"] or DEFAULT_STARTUP_OUTPUT
        self.switcher.startup_output = self._startup_output
        self._hotkeys: Dict[str, str] = dict(saved["hotkeys"])
        self._hotkeys_manager: Optional[HotkeyManager] = None
        self._capturing: Optional[str] = None
        self._poller: Optional[KeyPoller] = None        # 设置快捷键时读按键的线程
        self._autostart_on = autostart.is_enabled()
        self._quitting = False
        self._tray: Optional[Tray] = None
        # 设备显示名称 → ID，以及反向的 ID → 显示名称
        self._labels: Dict[bool, Dict[str, str]] = {False: {}, True: {}}
        self._label_of: Dict[bool, Dict[str, str]] = {False: {}, True: {}}
        self._build()
        hotkeys_ok = self._apply_hotkeys()
        if self.with_tray:
            # 托盘常驻：窗口开着也能从右下角快捷切换输出
            self._start_tray()
        self._refresh()
        if not hotkeys_ok:
            self.message_var.set("快捷键未能注册（可能被其他程序占用），可在「设置」里换一个组合")
        self._after_id = self.root.after(POLL_MS, self._tick)
        self._after_volume_id = self.root.after(VOLUME_POLL_MS, self._volume_tick)
        self._after_tray_id = self.root.after(TRAY_POLL_MS, self._tray_tick)
        self._after_hotkey_id = self.root.after(HOTKEY_POLL_MS, self._hotkey_tick)

    # ---------- 构建界面 ----------

    def _build(self) -> None:
        root = self.root
        root.title("音频设备切换器")
        root.resizable(False, False)
        root.configure(bg=BG)
        scale = max(1.0, root.winfo_fpixels("1i") / 96.0)
        self.px = lambda value: int(round(value * scale))  # type: ignore[assignment]

        self.font_app = (FAMILY, 13, "bold")
        self.font_title = (FAMILY, 10, "bold")
        self.font_body = (FAMILY, 10)
        self.font_small = (FAMILY, 9)

        outer = tk.Frame(root, bg=BG)
        outer.grid(row=0, column=0, padx=self.px(14), pady=self.px(12), sticky="nsew")

        row = 0
        header = tk.Frame(outer, bg=BG)
        header.grid(row=row, column=0, sticky="ew", pady=(0, self.px(10)))
        tk.Label(header, text="音频设备切换器", bg=BG, fg=TEXT,
                 font=self.font_app).pack(side="left")
        tk.Label(header, text=f"v{__version__}", bg=BG, fg=DISABLED_FG,
                 font=self.font_small).pack(side="right", pady=(self.px(5), 0))
        row += 1

        # ---- 设备切换 ----
        card, body = self._card(outer)
        card.grid(row=row, column=0, sticky="ew", pady=(0, self.px(8)))
        row += 1

        self.choice_buttons: Dict[str, tk.Button] = {}
        for block, (title, roles) in enumerate((
            ("声音输出", (ROLE_SPEAKER, ROLE_HEADPHONE)),
            ("声音输入", (ROLE_MIC_BUILTIN, ROLE_MIC_HEADSET)),
        )):
            tk.Label(body, text=title, bg=CARD, fg=MUTED, font=self.font_small).grid(
                row=block * 2, column=0, columnspan=2, sticky="w",
                pady=(0 if block == 0 else self.px(10), self.px(5)),
            )
            for column, role in enumerate(roles):
                button = self._chip(
                    body, CHOICE_BUTTONS[role],
                    lambda r=role: self._on_choose(r),
                    font=self.font_body, padx=10, pady=8,
                )
                button.grid(row=block * 2 + 1, column=column, sticky="ew",
                            padx=(0 if column == 0 else self.px(8), 0))
                body.columnconfigure(column, weight=1, uniform="choice")
                self.choice_buttons[role] = button

        # ---- 当前设备 ----
        card, body = self._card(outer, pady=9)
        card.grid(row=row, column=0, sticky="ew", pady=(0, self.px(8)))
        row += 1
        self.current_var = tk.StringVar()
        tk.Label(body, textvariable=self.current_var, bg=CARD, fg=MUTED,
                 font=self.font_small, justify="left", anchor="w").grid(row=0, column=0, sticky="w")

        # ---- 耳机音量 ----
        card, body = self._card(outer)
        card.grid(row=row, column=0, sticky="ew", pady=(0, self.px(8)))
        row += 1

        tk.Label(body, text="耳机音量（占系统音量的百分比）", bg=CARD, fg=TEXT,
                 font=self.font_title).grid(row=0, column=0, sticky="w")

        slider_row = tk.Frame(body, bg=CARD)
        slider_row.grid(row=1, column=0, sticky="ew", pady=(self.px(9), 0))
        slider_row.columnconfigure(0, weight=1)
        self.volume_var = tk.DoubleVar(value=0.0)
        # 滑键要一眼能看见：纯蓝的扁平大滑键，配深一档的槽（白色滑键太不显眼）
        self.volume_scale = tk.Scale(
            slider_row, from_=0, to=100, orient="horizontal", showvalue=False,
            variable=self.volume_var, command=self._on_volume, bg=ACCENT, fg=TEXT,
            troughcolor=SCALE_TROUGH, highlightthickness=0, length=self.px(240),
            resolution=0.01, sliderrelief="flat", width=self.px(16), bd=0,
            sliderlength=self.px(26), activebackground=ACCENT_HOVER,
        )
        self.volume_scale.grid(row=0, column=0, sticky="ew")

        self.volume_entry_var = tk.StringVar(value="100")
        self.volume_entry = tk.Entry(
            slider_row, textvariable=self.volume_entry_var, width=5, justify="right",
            font=self.font_body, relief="flat", bg=CARD, fg=TEXT, insertbackground=TEXT,
            highlightthickness=1, highlightbackground=CARD_BORDER, highlightcolor=ACCENT,
            disabledbackground=CARD, disabledforeground=DISABLED_FG,
        )
        self.volume_entry.grid(row=0, column=1, padx=(self.px(8), self.px(2)), ipady=self.px(2))
        self.volume_entry.bind("<Return>", self._on_entry_apply)
        self.volume_entry.bind("<KP_Enter>", self._on_entry_apply)
        self.volume_entry.bind("<FocusIn>", self._on_entry_focus_in)
        self.volume_entry.bind("<FocusOut>", self._on_entry_blur)
        self.volume_entry.bind("<Key>", self._on_entry_key)
        self.volume_entry.bind("<Button-1>", self._on_entry_press)
        self.volume_entry.bind("<ButtonRelease-1>", self._on_entry_release)
        tk.Label(slider_row, text="%", bg=CARD, fg=MUTED,
                 font=self.font_body).grid(row=0, column=2)

        self.volume_hint = tk.StringVar()
        tk.Label(body, textvariable=self.volume_hint, bg=CARD, fg=MUTED, font=self.font_small,
                 justify="left", anchor="w").grid(row=2, column=0, sticky="w",
                                                  pady=(self.px(7), 0))

        # ---- 设备对应关系 ----
        card, body = self._card(outer)
        card.grid(row=row, column=0, sticky="ew", pady=(0, self.px(8)))
        row += 1

        mapping_header = tk.Frame(body, bg=CARD)
        mapping_header.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, self.px(6)))
        tk.Label(mapping_header, text="设备对应关系", bg=CARD, fg=TEXT,
                 font=self.font_title).pack(side="left")
        self.mapping_note = tk.Label(mapping_header, text="", bg=CARD, fg=MUTED,
                                     font=self.font_small)
        self.mapping_note.pack(side="left", padx=(self.px(8), 0))
        self.reset_button = self._chip(
            mapping_header, "恢复自动识别", self._on_reset_overrides,
            font=self.font_small, padx=8, pady=4,
        )
        self.reset_button.pack(side="right")

        self.mapping_boxes: Dict[str, ttk.Combobox] = {}
        for index, role in enumerate(MAPPING_ORDER):
            tk.Label(body, text=ROLE_LABELS[role], bg=CARD, fg=TEXT, font=self.font_body,
                     width=9, anchor="w").grid(row=index + 1, column=0, sticky="w",
                                              pady=self.px(2))
            box = ttk.Combobox(body, state="readonly", font=self.font_body, width=30)
            box.grid(row=index + 1, column=1, sticky="ew", pady=self.px(2))
            box.bind("<<ComboboxSelected>>", lambda _event, r=role: self._on_mapping_chosen(r))
            self.mapping_boxes[role] = box

        # ---- 设置 ----
        card, body = self._card(outer)
        card.grid(row=row, column=0, sticky="ew")
        row += 1
        tk.Label(body, text="设置", bg=CARD, fg=TEXT, font=self.font_title).grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(0, self.px(8)))

        tk.Label(body, text="关闭窗口时", bg=CARD, fg=MUTED, font=self.font_small).grid(
            row=1, column=0, sticky="w", pady=(0, self.px(7)))
        close_row = tk.Frame(body, bg=CARD)
        close_row.grid(row=1, column=1, sticky="w", pady=(0, self.px(7)))
        self.close_buttons: Dict[str, tk.Button] = {}
        for action, label in CLOSE_BUTTONS.items():
            button = self._chip(close_row, label,
                                lambda a=action: self._on_close_action(a),
                                font=self.font_small, padx=8, pady=4)
            button.pack(side="left", padx=(0, self.px(5)))
            self.close_buttons[action] = button

        tk.Label(body, text="启动时使用", bg=CARD, fg=MUTED, font=self.font_small).grid(
            row=2, column=0, sticky="w", pady=(0, self.px(7)))
        startup_row = tk.Frame(body, bg=CARD)
        startup_row.grid(row=2, column=1, sticky="w", pady=(0, self.px(7)))
        self.startup_buttons: Dict[str, tk.Button] = {}
        for role, label in OUTPUT_LABELS.items():
            button = self._chip(startup_row, label,
                                lambda r=role: self._on_startup_output(r),
                                font=self.font_small, padx=8, pady=4)
            button.pack(side="left", padx=(0, self.px(5)))
            self.startup_buttons[role] = button
        tk.Label(startup_row, text="下次启动生效", bg=CARD, fg=DISABLED_FG,
                 font=self.font_small).pack(side="left", padx=(self.px(6), 0))

        tk.Label(body, text="快捷键", bg=CARD, fg=MUTED, font=self.font_small).grid(
            row=3, column=0, sticky="w", pady=(0, self.px(7)))
        self.hotkey_buttons: Dict[str, tk.Button] = {}
        for index, action in enumerate(HOTKEY_ACTIONS):
            holder = tk.Frame(body, bg=CARD)
            holder.grid(row=3 + index, column=1, sticky="w",
                        pady=(0, self.px(7) if index == 0 else self.px(9)))
            button = self._chip(
                holder, "", lambda a=action: self._begin_hotkey_capture(a),
                font=self.font_small, padx=8, pady=4,
            )
            button.pack(side="left")
            self.hotkey_buttons[action] = button

        self.autostart_var = tk.BooleanVar(value=self._autostart_on)
        autostart_row = tk.Frame(body, bg=CARD)
        autostart_row.grid(row=5, column=0, columnspan=2, sticky="w", pady=(0, 0))
        self.autostart_button = self._chip(
            autostart_row, "开机时自动运行", self._toggle_autostart,
            font=self.font_small, padx=10, pady=5,
        )
        self.autostart_button.pack(side="left")
        self._paint_chip(self.autostart_button, active=self._autostart_on)

        self.message_var = tk.StringVar()
        tk.Label(outer, textvariable=self.message_var, bg=BG, fg=MUTED,
                 font=self.font_small, justify="left", anchor="w", wraplength=self.px(420)
                 ).grid(row=row, column=0, sticky="w", pady=(self.px(4), 0))

        self._paint_close_buttons()
        self._paint_startup_buttons()
        self._paint_hotkey_buttons()

        # 本程序唯一的文字输入是音量数字框，用不到输入法，而中文输入法会添乱：
        # 字母被拿去组词、回车变成「上屏」、Ctrl+Space 被当成中英文切换。
        # Tk 的键盘焦点始终落在主窗口上（再由 Tk 分发给控件），所以关在主窗口上才有效。
        disable_ime(self._hwnd(root))
        # 系统可能在窗口获得焦点时把输入法重新挂回来：每次获得焦点都再确认一次
        root.bind("<FocusIn>", self._keep_ime_off, add="+")

    def _keep_ime_off(self, _event=None) -> None:
        disable_ime(self._hwnd(self.root))

    # ---------- 小部件 ----------

    def _card(self, parent, padx: float = 14, pady: float = 12):
        card = tk.Frame(parent, bg=CARD, highlightbackground=CARD_BORDER,
                        highlightthickness=1)
        inner = tk.Frame(card, bg=CARD)
        inner.pack(fill="both", expand=True, padx=self.px(padx), pady=self.px(pady))
        return card, inner

    def _chip(self, parent, text: str, command, font=None, padx: float = 10, pady: float = 7):
        """扁平的小按钮，带悬停变色；选中/置灰状态由 _paint_chip 统一上色。"""
        button = tk.Button(
            parent, text=text, command=command, relief="flat", bd=0,
            padx=self.px(padx), pady=self.px(pady), cursor="hand2",
            font=font or self.font_body, highlightthickness=0,
        )
        button.normal_bg = CHIP_BG
        button.hover_bg = CHIP_HOVER
        button.bind("<Enter>", lambda _event, b=button: self._hover(b, True))
        button.bind("<Leave>", lambda _event, b=button: self._hover(b, False))
        self._paint_chip(button, active=False)
        return button

    @staticmethod
    def _hover(button: tk.Button, inside: bool) -> None:
        if str(button.cget("state")) == str(tk.DISABLED):
            return
        button.configure(bg=button.hover_bg if inside else button.normal_bg)

    def _paint_chip(self, button: tk.Button, active: bool, enabled: bool = True) -> None:
        if not enabled:
            bg, fg, hover = DISABLED_BG, DISABLED_FG, DISABLED_BG
        elif active:
            bg, fg, hover = ACCENT, ACCENT_FG, ACCENT_HOVER
        else:
            bg, fg, hover = CHIP_BG, CHIP_FG, CHIP_HOVER
        button.normal_bg = bg
        button.hover_bg = hover
        button.configure(
            bg=bg, fg=fg, activebackground=hover, activeforeground=fg,
            disabledforeground=DISABLED_FG, state=tk.NORMAL if enabled else tk.DISABLED,
        )

    # ---------- 事件 ----------

    def _on_choose(self, role: str) -> None:
        try:
            self.switcher.choose(role)
        except Exception as exc:  # 界面不能因为一次失败而退出
            log.exception("切换失败")
            self.message_var.set(f"切换失败：{exc}")
        self._refresh(reload=False)

    def _on_volume(self, value: str) -> None:
        if self._syncing_volume:
            return
        headphone = self._headphone()
        if headphone is None:
            return
        try:
            level = self._parse_level(value)
            control = self._volume_for(headphone.id)
            self._entry_editing = False             # 在拖滑块：输入框跟着滑块走
            actual = control.set_level(level)
            self._show_level(actual)
        except Exception:
            log.warning("设置耳机音量失败", exc_info=True)

    def _on_entry_focus_in(self, _event=None) -> None:
        """点进 / Tab 进输入框：进入编辑状态，整段选中。"""
        self._entry_editing = True
        try:
            self._select_entry_text()
        except tk.TclError:
            pass

    def _on_entry_key(self, _event=None) -> None:
        """输入框里敲键也算编辑状态（焦点不离开时不再被定时刷新覆盖）。"""
        self._entry_editing = True

    def _on_entry_press(self, _event=None) -> None:
        self._entry_editing = True

    def _on_entry_release(self, _event=None) -> None:
        """点一下输入框就整段选中，直接输入新数字即可；拖选文字时不动。"""
        self._entry_editing = True
        try:
            if not self.volume_entry.selection_present():
                self._select_entry_text()
        except tk.TclError:
            pass

    def _on_entry_apply(self, _event=None) -> None:
        """回车生效；焦点还留在输入框里，继续保持编辑状态并整段选中，
        这样紧接着再输入一个数就是替换，而不是接在旧数字后面。"""
        self._entry_editing = True
        self._apply_entry_text()
        try:
            self._select_entry_text()
        except tk.TclError:
            pass

    def _on_entry_blur(self, _event=None) -> None:
        """焦点离开输入框：退出编辑状态、同步显示，并取消选中。"""
        self._entry_editing = False
        self._apply_entry_text()
        try:
            self.volume_entry.select_clear()
        except tk.TclError:
            pass

    def _select_entry_text(self) -> None:
        self.volume_entry.select_range(0, tk.END)
        self.volume_entry.icursor(tk.END)

    def _apply_entry_text(self) -> None:
        if self._quitting:
            return
        headphone = self._headphone()
        if headphone is None:
            self._render_volume()
            return
        control = self._volume_for(headphone.id)
        try:
            level = self._parse_level(self.volume_entry_var.get())
        except (TypeError, ValueError):
            self._reset_entry_text(control)
            return
        try:
            actual = control.set_level(level)
        except Exception:
            log.warning("设置耳机音量失败", exc_info=True)
            self._reset_entry_text(control)
            return
        self._show_level(actual)
        self.volume_entry_var.set(self._format_level(actual))  # 立刻显示两位小数
        self._render_volume()                                  # 刷新下面的算式提示

    def _reset_entry_text(self, control) -> None:
        """输入无效或设置失败：数字改回当前生效的百分比。"""
        percent = control.poll()
        if percent is not None:
            self.volume_entry_var.set(self._format_level(percent))

    def _on_close_action(self, action: str) -> None:
        """用户改了「关闭窗口时」的行为：立即保存，下次点关闭就按它执行。"""
        if action not in CLOSE_CHOICES:
            return
        self._close_action = action
        self._paint_close_buttons()
        self._save_config()
        self.message_var.set(f"关闭窗口时：{CLOSE_BUTTONS[action]}")

    def _paint_close_buttons(self) -> None:
        for action, button in self.close_buttons.items():
            self._paint_chip(button, active=action == self._close_action)

    def _on_startup_output(self, role: str) -> None:
        """记住启动时默认用哪一路输出，下次启动生效。"""
        if role not in OUTPUT_LABELS:
            return
        self._startup_output = role
        self.switcher.startup_output = role
        self._paint_startup_buttons()
        self._save_config()
        self.message_var.set(f"启动时使用{OUTPUT_LABELS[role]}（下次启动生效）")

    def _paint_startup_buttons(self) -> None:
        for role, button in self.startup_buttons.items():
            self._paint_chip(button, active=role == self._startup_output)

    def _toggle_autostart(self) -> None:
        self.autostart_var.set(not self._autostart_on)
        self._on_autostart()

    def _on_autostart(self) -> None:
        """开 / 关开机自启动；写注册表失败时把按钮状态还原。"""
        want = bool(self.autostart_var.get())
        try:
            autostart.set_enabled(want)
        except Exception as exc:
            log.exception("设置开机自启动失败")
            self.autostart_var.set(self._autostart_on)
            self._paint_chip(self.autostart_button, active=self._autostart_on)
            self.message_var.set(f"设置开机自启动失败：{exc}")
            return
        self._autostart_on = want
        self._paint_chip(self.autostart_button, active=want)
        self.message_var.set("已开启开机自启动" if want else "已关闭开机自启动")

    # ---------- 全局快捷键 ----------

    def _apply_hotkeys(self) -> bool:
        """按配置注册全局快捷键；没有设置任何快捷键时什么都不做。"""
        ok = self._apply_bindings(self._hotkeys)
        if not ok:
            log.warning("快捷键未能注册")
        return ok

    def _apply_bindings(self, hotkeys: Dict[str, str]) -> bool:
        bindings = {HOTKEY_IDS[action]: hotkeys.get(action, "") for action in HOTKEY_ACTIONS}
        if not any(bindings.values()):
            if self._hotkeys_manager is not None:
                self._hotkeys_manager.stop()
            return True
        if self._hotkeys_manager is None:
            self._hotkeys_manager = HotkeyManager()
        error = self._hotkeys_manager.apply(bindings)
        if error:
            self.message_var.set(f"快捷键注册失败：{error}")
            return False
        return True

    def _begin_hotkey_capture(self, action: str) -> None:
        """点快捷键按钮后进入捕获状态：下一次按键就是新的组合键。"""
        self._capturing = action
        self._paint_hotkey_buttons()
        self.message_var.set("请按下组合键（Ctrl / Alt / Shift + 字母、数字、空格或 F1-F12）；Esc 取消，Backspace 清除")
        try:
            self.root.focus_force()
            # 组合键由 KeyPoller 直接读系统的按键状态，不经过输入法（否则 Ctrl+Space
            # 会被中文输入法当成中英文切换截走）。这里顺手关掉输入法，免得它真的切换。
            self._keep_ime_off()
            self._poller = KeyPoller()
            self._poller.start()
            self.root.bind("<KeyPress>", self._on_hotkey_key)
        except tk.TclError:
            pass

    @staticmethod
    def _hwnd(widget) -> int:
        """tkinter 窗口在 Windows 上的句柄（关输入法时要用）。"""
        window_id = widget.winfo_id()
        return int(window_id, 16) if isinstance(window_id, str) else int(window_id)

    def _cancel_hotkey_capture(self) -> None:
        self._capturing = None
        if self._poller is not None:
            self._poller.stop()
            self._poller = None
        try:
            self.root.unbind("<KeyPress>")
        except tk.TclError:
            pass
        self._paint_hotkey_buttons()

    def _on_hotkey_key(self, event) -> None:
        """捕获期间窗口自己还能看到的按键：只用来取消和清除。

        组合键本身不从这里拿（输入法可能把它截走），而是由 _accept_hotkey 处理
        KeyPoller 读到的按键。
        """
        action = self._capturing
        if action is None:
            return
        if event.keysym == "Escape":
            self._cancel_hotkey_capture()
            self.message_var.set("已取消设置快捷键")
        elif event.keysym in ("BackSpace", "Delete"):
            self._cancel_hotkey_capture()
            self._set_hotkey(action, "")

    def _accept_hotkey(self, modifiers: int, vk: int) -> None:
        """捕获状态下用户按下了一个键：是可用的组合键就采用，否则提示原因。"""
        action = self._capturing
        if action is None:
            return
        if vk not in SUPPORTED_VKS:
            self.message_var.set("这个键不支持，请用 Ctrl / Alt / Shift + 字母、数字、空格或 F1-F12")
            return
        text = format_hotkey(modifiers, vk)
        if not text:
            self.message_var.set("快捷键要同时按住 Ctrl / Alt / Shift 再加一个字母、数字、空格或 F1-F12")
            return
        self._cancel_hotkey_capture()
        self._set_hotkey(action, text)

    def _set_hotkey(self, action: str, text: str) -> None:
        normalized = normalize_hotkey(text) if text else ""
        if text and not normalized:
            self.message_var.set("这个组合不支持，请用 Ctrl / Alt / Shift + 字母、数字、空格或 F1-F12")
            return

        candidate = dict(self._hotkeys)
        candidate[action] = normalized
        if not self._apply_bindings(candidate):
            return                      # 注册失败：保留原来的组合，不写配置
        self._hotkeys = candidate
        self._paint_hotkey_buttons()
        self._save_config()
        label = HOTKEY_LABELS[action]
        self.message_var.set(
            f"{label}快捷键：{normalized}" if normalized else f"{label}快捷键已清除"
        )

    def _paint_hotkey_buttons(self) -> None:
        for action, button in self.hotkey_buttons.items():
            label = HOTKEY_LABELS[action]
            if self._capturing == action:
                button.configure(text=f"{label}：按键中…")
                self._paint_chip(button, active=True)
                continue
            text = self._hotkeys.get(action) or ""
            button.configure(text=f"{label}：{text}" if text else f"{label}：未设置")
            self._paint_chip(button, active=False)

    def _hotkey_tick(self) -> None:
        """界面线程里处理全局快捷键的触发，以及设置快捷键时读到的按键。"""
        try:
            if self._hotkeys_manager is not None:
                while True:
                    hotkey_id = self._hotkeys_manager.take()
                    if hotkey_id is None:
                        break
                    if hotkey_id == HOTKEY_OUTPUT:
                        self._toggle_output()
                    elif hotkey_id == HOTKEY_INPUT:
                        self._toggle_input()
            if self._capturing is not None and self._poller is not None:
                pressed = self._poller.take()
                if pressed is not None:
                    self._accept_hotkey(*pressed)
        except Exception:
            log.exception("处理快捷键失败")
        self._after_hotkey_id = self.root.after(HOTKEY_POLL_MS, self._hotkey_tick)

    def _toggle_output(self) -> None:
        """快捷键：在扬声器 / 耳机之间切换。"""
        snapshot = self._snapshot()
        if snapshot is None:
            return
        current = self._active_role(snapshot, False)
        target = ROLE_SPEAKER if current == ROLE_HEADPHONE else ROLE_HEADPHONE
        label = OUTPUT_LABELS[target]
        if snapshot.roles.get(target) is None:
            self.message_var.set(f"没有可用的{label}，快捷键未切换")
            if self._tray is not None:
                self._tray.notify(f"没有可用的{label}")
            return
        self._on_choose(target)
        if self._tray is not None:
            self._tray.notify(f"已切换到{label}")

    def _toggle_input(self) -> None:
        """快捷键：在自带麦克风 / 耳机麦克风之间切换。"""
        snapshot = self._snapshot()
        if snapshot is None:
            return
        current = self._active_role(snapshot, True)
        target = ROLE_MIC_BUILTIN if current == ROLE_MIC_HEADSET else ROLE_MIC_HEADSET
        label = CHOICE_BUTTONS[target]
        if snapshot.roles.get(target) is None:
            self.message_var.set(f"没有可用的{label}，快捷键未切换")
            if self._tray is not None:
                self._tray.notify(f"没有可用的{label}")
            return
        self._on_choose(target)
        if self._tray is not None:
            self._tray.notify(f"已切换到{label}")

    def _on_mapping_chosen(self, role: str) -> None:
        label = self.mapping_boxes[role].get()
        endpoint_id = self._labels[role_is_input(role)].get(label)
        try:
            self.switcher.set_override(role, endpoint_id)
            self._save_config()
        except Exception as exc:
            log.exception("修改设备对应关系失败")
            self.message_var.set(f"修改失败：{exc}")
        self._refresh(reload=False)

    def _on_reset_overrides(self) -> None:
        try:
            self.switcher.clear_overrides()
            self._save_config()
            self.message_var.set("已恢复自动识别")
        except Exception as exc:
            log.exception("恢复自动识别失败")
            self.message_var.set(f"操作失败：{exc}")
        self._refresh(reload=False)

    def _save_config(self) -> None:
        try:
            self.store.save(
                self.switcher.overrides,
                close_action=self._close_action,
                startup_output=self._startup_output,
                hotkeys=self._hotkeys,
            )
        except Exception:
            log.exception("保存配置失败")

    # ---------- 关闭 / 托盘 ----------

    def request_close(self) -> None:
        """点了窗口的关闭按钮：按「设置」里的选择处理。"""
        if self._quitting:
            return
        action = self._close_action
        if action == CLOSE_ASK:
            action = self._ask_close_action()
            if action is None:      # 用户取消
                return
        if action == CLOSE_TRAY:
            self.hide_to_tray()
        else:
            self.quit()

    def _ask_close_action(self) -> Optional[str]:
        """弹窗询问；返回动作，取消时返回 None。"""
        return CloseDialog(self.root).ask()

    def hide_to_tray(self) -> None:
        """把窗口藏起来，程序继续在后台刷新设备状态。"""
        if self._tray is None:
            self._start_tray()
        self.root.withdraw()
        if self._tray is None:
            # 没有托盘可用时不能把窗口藏起来，否则用户就找不到了
            self.root.deiconify()
            self.message_var.set("系统不支持托盘图标，窗口保持显示")

    def show_window(self) -> None:
        self.root.deiconify()
        self.root.lift()
        try:
            self.root.focus_force()
        except tk.TclError:
            pass

    def _start_tray(self) -> None:
        if self._tray is not None:
            return
        tray = Tray(OUTPUT_LABELS)
        if tray.start():
            self._tray = tray
            snapshot = self._snapshot()
            if snapshot is not None:
                self._sync_tray_output(snapshot)

    def _tray_tick(self) -> None:
        """界面线程里处理托盘菜单的点击。"""
        try:
            if self._tray is not None:
                while True:
                    action = self._tray.take()
                    if action is None:
                        break
                    kind, payload = action
                    if kind == ACTION_SHOW:
                        self.show_window()
                    elif kind == ACTION_QUIT:
                        self.quit()
                        return
                    elif kind == ACTION_OUTPUT and payload:
                        self._on_choose(payload)
                        if self._tray is not None:
                            self._tray.notify(
                                f"已切换到{OUTPUT_LABELS.get(payload, payload)}"
                            )
        except Exception:
            log.exception("处理托盘操作失败")
        self._after_tray_id = self.root.after(TRAY_POLL_MS, self._tray_tick)

    def _sync_tray_output(self, snapshot) -> None:
        """把当前输出角色告诉托盘菜单，让「声音输出」的选中项与界面一致。"""
        if self._tray is None:
            return
        try:
            self._tray.set_output(self._active_role(snapshot, False))
            self._tray.set_output_available(
                {role: snapshot.roles.get(role) is not None for role in OUTPUT_ROLES}
            )
        except Exception:
            log.debug("同步托盘输出菜单失败", exc_info=True)

    def quit(self) -> None:
        """完全退出：还原音量、停掉托盘与热键、销毁窗口。"""
        if self._quitting:
            return
        self._quitting = True
        self.close()
        if self._hotkeys_manager is not None:
            self._hotkeys_manager.stop()
            self._hotkeys_manager = None
        if self._tray is not None:
            self._tray.stop()
            self._tray = None
        self.root.destroy()

    def close(self) -> None:
        """停止后台刷新，并把音量恢复原状。"""
        for name in ("_after_id", "_after_volume_id", "_after_tray_id", "_after_hotkey_id"):
            after_id = getattr(self, name, None)
            if after_id is None:
                continue
            try:
                self.root.after_cancel(after_id)
            except Exception:
                pass
            setattr(self, name, None)
        if self._capturing is not None:
            self._cancel_hotkey_capture()
        self._release_volume()

    def _release_volume(self) -> None:
        if self._volume is not None:
            try:
                self._volume.restore()
            except Exception:
                log.exception("恢复耳机音量失败")

    # ---------- 定时任务 ----------

    def _tick(self) -> None:
        self._tick_count += 1
        if self._tick_count % DEVICE_POLL_EVERY == 0:
            self._refresh()
        else:
            self._render_volume()
        self._after_id = self.root.after(POLL_MS, self._tick)

    def _volume_tick(self) -> None:
        """经常运行的小任务：检查是否有新应用开始出声，并同步滑块显示。"""
        try:
            self._render_volume()
        except Exception:
            log.exception("刷新耳机音量失败")
        self._after_volume_id = self.root.after(VOLUME_POLL_MS, self._volume_tick)

    # ---------- 刷新与显示 ----------

    def _refresh(self, reload: bool = True) -> None:
        try:
            if reload:
                self.switcher.refresh()
            self._render()
        except Exception as exc:
            log.exception("刷新设备状态失败")
            self.message_var.set(f"读取设备失败：{exc}")
            self._render()

    def _snapshot(self):
        return self.switcher.snapshot

    def _headphone(self) -> Optional[AudioEndpoint]:
        snapshot = self._snapshot()
        if snapshot is None:
            return None
        return snapshot.roles.get(ROLE_HEADPHONE)

    def _render(self) -> None:
        snapshot = self._snapshot()
        if snapshot is None:
            return
        roles = snapshot.roles

        # 1. 切换按钮：以系统当前实际使用的设备为准
        for role, button in self.choice_buttons.items():
            endpoint = roles.get(role)
            self._paint_chip(
                button,
                active=self._active_role(snapshot, role_is_input(role)) == role,
                enabled=endpoint is not None,
            )
        self.current_var.set(
            "当前输出：" + self._describe_default(snapshot.default_output, snapshot.outputs)
            + "\n当前输入：" + self._describe_default(snapshot.default_input, snapshot.inputs)
        )
        self._sync_tray_output(snapshot)

        # 2. 设备对应关系：设备列表变化时才重建下拉框，避免打断正在展开的下拉列表
        signature = (
            tuple(e.id for e in snapshot.outputs),
            tuple(e.id for e in snapshot.inputs),
        )
        if signature != self._signature:
            self._signature = signature
            self._labels[False] = self._unique_labels(snapshot.outputs)
            self._labels[True] = self._unique_labels(snapshot.inputs)
            self._label_of[False] = {v: k for k, v in self._labels[False].items()}
            self._label_of[True] = {v: k for k, v in self._labels[True].items()}
            for role, box in self.mapping_boxes.items():
                labels = self._labels[role_is_input(role)]
                box["values"] = list(labels) if labels else [""]
        for role, box in self.mapping_boxes.items():
            endpoint = roles.get(role)
            label = self._label_of[role_is_input(role)].get(endpoint.id) if endpoint else None
            box.set(label or NO_DEVICE_TEXT)
        self.mapping_note.configure(text="含手动指定" if self.switcher.overrides else "自动识别")
        self._paint_chip(self.reset_button, active=False,
                         enabled=bool(self.switcher.overrides))

        if self.switcher.events:
            self.message_var.set(self.switcher.events[-1])

        self._render_volume()

    def _volume_for(self, device_id: str):
        """取得某台耳机设备对应的音量控制；换了设备就重新开始。"""
        if self._volume is None or self._volume_device != device_id:
            self._release_volume()
            self._volume = RelativeVolume(self.backend, device_id)
            self._volume_device = device_id
        return self._volume

    def _format_level(self, value: float) -> str:
        return f"{float(value):.2f}"

    def _parse_level(self, text) -> float:
        value = float(
            str(text).strip().replace("%", "").replace("％", "").replace("。", ".")
        )
        return round(max(0.0, min(100.0, value)), 2)

    def _show_level(self, level: float) -> None:
        """把生效后的数值同步到滑块和输入框（不触发写入）。"""
        self._syncing_volume = True
        try:
            self.volume_var.set(float(level))
            if not self._entry_editing:
                self.volume_entry_var.set(self._format_level(level))
        finally:
            self._syncing_volume = False

    def _render_volume(self) -> None:
        headphone = self._headphone()
        if headphone is None:
            self._entry_editing = False
            self.volume_scale.configure(state=tk.DISABLED)
            self.volume_entry.configure(state=tk.DISABLED)
            self.volume_entry_var.set("—")
            self.volume_hint.set("耳机未连接")
            return
        self.volume_scale.configure(state=tk.NORMAL)
        self.volume_entry.configure(state=tk.NORMAL)
        try:
            control = self._volume_for(headphone.id)
            percent = control.poll()
        except Exception:
            log.exception("读取耳机音量失败")
            self.volume_hint.set("耳机音量暂时读不到，稍后自动重试")
            return
        if percent is None:
            self.volume_hint.set("耳机音量暂时读不到，稍后自动重试")
            return

        self.volume_hint.set(control.note())

        self._syncing_volume = True
        try:
            if abs(float(percent) - self.volume_var.get()) > 0.005:
                self.volume_var.set(float(percent))
            if not self._entry_editing:
                self.volume_entry_var.set(self._format_level(percent))
        finally:
            self._syncing_volume = False

    def _active_role(self, snapshot, is_input: bool) -> Optional[str]:
        """系统当前默认设备对应的是哪个角色；对不上时退回到用户的选择。"""
        default = snapshot.default_input if is_input else snapshot.default_output
        roles = snapshot.roles
        default_endpoint = next((e for e in snapshot.outputs if e.id == default), None)
        for role in CHOICE_BUTTONS:
            if role_is_input(role) != is_input:
                continue
            endpoint = roles.get(role)
            if endpoint is not None and endpoint.id == default:
                return role
        # 蓝牙耳机通话时系统会临时改用它的通话输出，仍然算是在用耳机
        headphone = roles.get(ROLE_HEADPHONE)
        if (
            not is_input
            and headphone is not None
            and default_endpoint is not None
            and same_headset(headphone, default_endpoint)
        ):
            return ROLE_HEADPHONE
        return snapshot.want_input if is_input else snapshot.want_output

    @staticmethod
    def _describe_default(default: Optional[str], endpoints: List[AudioEndpoint]) -> str:
        for endpoint in endpoints:
            if endpoint.id == default:
                return endpoint.name
        return "未识别的设备" if default else "无"

    @staticmethod
    def _unique_labels(endpoints: List[AudioEndpoint]) -> Dict[str, str]:
        """生成不重复的显示名称 → 设备 ID。同名设备在名称后加序号。"""
        labels: Dict[str, str] = {}
        seen: Dict[str, int] = {}
        for endpoint in endpoints:
            count = seen.get(endpoint.name, 0) + 1
            seen[endpoint.name] = count
            label = endpoint.name if count == 1 else f"{endpoint.name}（{count}）"
            labels[label] = endpoint.id
        return labels


class CloseDialog:
    """点关闭按钮时的询问框：收进托盘 / 彻底退出 / 取消。

    这里不做「记住选择」：要固定成某一种行为，请到主界面的「设置」里选，
    那里随时能改回来，不会因为点过一次就再也找不到入口。
    """

    def __init__(self, root: tk.Tk) -> None:
        self.result: Optional[str] = None      # 动作，取消为 None
        self._root = root

        self.top = tk.Toplevel(root)
        self.top.title("关闭窗口")
        self.top.configure(bg=CARD)
        self.top.resizable(False, False)
        self.top.transient(root)
        self.top.protocol("WM_DELETE_WINDOW", self._cancel)

        body = tk.Frame(self.top, bg=CARD)
        body.grid(row=0, column=0, padx=22, pady=18, sticky="nsew")
        tk.Label(
            body, text="要关掉窗口，还是让它继续在后台工作？", bg=CARD, fg=TEXT,
            font=(FAMILY, 10, "bold"), anchor="w",
        ).grid(row=0, column=0, columnspan=2, sticky="w")
        tk.Label(
            body,
            text="收进托盘后程序仍在后台监测设备、维持耳机音量；\n"
                 "彻底退出会把耳机音量恢复原状，下次需要重新打开程序。\n"
                 "想以后固定用某一种，可在主界面的「设置」里改。",
            bg=CARD, fg=MUTED, font=(FAMILY, 9), justify="left", anchor="w",
        ).grid(row=1, column=0, columnspan=2, sticky="w", pady=(8, 14))

        buttons = tk.Frame(body, bg=CARD)
        buttons.grid(row=2, column=0, columnspan=2, sticky="e")
        self._make_button(buttons, "收进托盘", CLOSE_TRAY, primary=True).pack(side="left")
        self._make_button(buttons, "彻底退出", CLOSE_QUIT).pack(side="left", padx=(8, 0))
        self._make_button(buttons, "取消", None).pack(side="left", padx=(8, 0))

        self._center()
        self.top.grab_set()

    def _make_button(self, parent, text: str, action, primary: bool = False) -> tk.Button:
        return tk.Button(
            parent, text=text, command=lambda a=action: self._done(a),
            relief="flat", bd=0, padx=14, pady=7, cursor="hand2",
            font=(FAMILY, 9), highlightthickness=0,
            bg=ACCENT if primary else CHIP_BG,
            fg=ACCENT_FG if primary else CHIP_FG,
            activebackground=ACCENT_HOVER if primary else CHIP_HOVER,
            activeforeground=ACCENT_FG if primary else CHIP_FG,
        )

    def _center(self) -> None:
        self.top.update_idletasks()
        width = self.top.winfo_width()
        height = self.top.winfo_height()
        x = self._root.winfo_rootx() + (self._root.winfo_width() - width) // 2
        y = self._root.winfo_rooty() + (self._root.winfo_height() - height) // 3
        self.top.geometry(f"+{max(0, x)}+{max(0, y)}")

    def _done(self, action) -> None:
        self.result = action
        self._close()

    def _cancel(self) -> None:
        self.result = None
        self._close()

    def _close(self) -> None:
        try:
            self.top.grab_release()
        except tk.TclError:
            pass
        self.top.destroy()

    def ask(self):
        """显示对话框并等待用户选择。"""
        try:
            self.top.wait_window()
        except tk.TclError:
            return None
        return self.result


def run(backend, store: ConfigStore) -> None:
    root = tk.Tk()
    try:
        ttk.Style().theme_use("vista")
    except tk.TclError:
        pass
    app = App(root, backend, store)

    root.protocol("WM_DELETE_WINDOW", app.request_close)
    root.mainloop()