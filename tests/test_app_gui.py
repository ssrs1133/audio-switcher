"""界面层面的测试：用假的后端驱动真实窗口，验证按钮和下拉框确实起作用。"""

import types

import tkinter as tk

import pytest

from audio_switcher.app import HOTKEY_INPUT, HOTKEY_OUTPUT, App
from audio_switcher.config import CLOSE_ASK, CLOSE_QUIT, CLOSE_TRAY, ConfigStore
from audio_switcher.earphone_volume import RelativeVolume
from audio_switcher.hotkeys import MOD_ALT, MOD_CONTROL, VK_SPACE
from audio_switcher.models import (
    ROLE_HEADPHONE,
    ROLE_MIC_HEADSET,
    ROLE_SPEAKER,
    AudioSession,
)

from helpers import ep
from test_switcher import FakeBackend
from test_classifier import BUILTIN_MIC, SPEAKER, WIRED_HP


@pytest.fixture(scope="module")
def root():
    """整个测试过程只创建一个窗口（同一个进程里重复创建会失败）。"""
    try:
        window = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f"当前环境无法创建窗口：{exc}")
    window.geometry("+-3000+-3000")  # 把窗口移到屏幕外，测试时不打扰用户
    yield window
    window.destroy()


@pytest.fixture
def app(root, tmp_path):
    backend = FakeBackend([SPEAKER, WIRED_HP], [BUILTIN_MIC])
    backend.defaults = {False: "spk", True: "mic"}
    backend.master = 100
    backend.master_writes = []

    def get_volume(device_id):
        return backend.master

    def set_volume(device_id, percent):
        backend.master = percent
        backend.master_writes.append(percent)
        return percent

    backend.get_volume = get_volume
    backend.set_volume = set_volume
    store = ConfigStore(tmp_path / "config.json")
    application = App(root, backend, store, with_tray=False)
    root.update()
    yield application, backend, store
    application.close()
    for child in root.winfo_children():
        child.destroy()


def pumps(app, times=3):
    for _ in range(times):
        app.root.update_idletasks()
        app.root.update()


def test_buttons_show_which_device_is_in_use(app):
    application, backend, _ = app
    assert application.choice_buttons[ROLE_SPEAKER].cget("bg") != application.choice_buttons[ROLE_HEADPHONE].cget("bg")
    # 启动时耳机已连接，按约定直接使用耳机
    assert "当前输出：耳机 (Realtek(R) Audio)" in application.current_var.get()
    assert application.volume_scale.cget("state") == "normal"


def test_clicking_a_button_switches_the_default_device(app):
    application, backend, _ = app
    application._on_choose(ROLE_HEADPHONE)
    assert backend.defaults[False] == "hp"
    assert "耳机 (Realtek(R) Audio)" in application.current_var.get()
    application._on_choose(ROLE_SPEAKER)
    assert backend.defaults[False] == "spk"
    assert "扬声器 (Realtek(R) Audio)" in application.current_var.get()


def test_button_is_disabled_when_no_such_device(app):
    application, _, _ = app
    assert str(application.choice_buttons[ROLE_MIC_HEADSET].cget("state")) == "disabled"


def test_manual_mapping_is_saved_and_applied(app):
    application, backend, store = app
    other = ep("x", "线路输出 (USB Audio Device)", adapter="USB Audio Device")
    backend.endpoints[False].append(other)
    application._refresh()  # 新设备出现后，下拉框在刷新时才会列出它
    application.mapping_boxes[ROLE_HEADPHONE].set("线路输出 (USB Audio Device)")
    application._on_mapping_chosen(ROLE_HEADPHONE)
    assert backend.defaults[False] == "x"
    assert store.load()["overrides"] == {ROLE_HEADPHONE: "x"}
    assert "手动" in application.mapping_note.cget("text")

    application._on_reset_overrides()
    assert store.load()["overrides"] == {}
    assert backend.defaults[False] == "hp"  # 恢复自动识别后，回到自动识别出的耳机


# ---------- 音量：按系统音量百分比 ----------

def with_music(backend):
    backend.sessions["hp"] = {"music": AudioSession(id="music", level=100, active=True)}


def press(entry, keysym):
    entry.event_generate("<KeyPress>", keysym=keysym)


def click(entry):
    """像真人一样点一下输入框：焦点进来 → 按下 → 松开。"""
    entry.event_generate("<FocusIn>")
    entry.event_generate("<Button-1>", x=6, y=6)
    entry.event_generate("<ButtonRelease-1>", x=6, y=6)


def selection(entry):
    if not entry.selection_present():
        return None
    return entry.index("sel.first"), entry.index("sel.last")


def test_volume_control_is_relative_to_the_system_volume(app):
    application, _, _ = app
    assert isinstance(application._volume_for("hp"), RelativeVolume)


def test_slider_shows_the_percentage_not_the_absolute_level(app):
    """系统 10% 时滑到 60%，显示 60.00%，实际听到的是系统音量的六成。"""
    application, backend, _ = app
    backend.master = 10
    with_music(backend)
    application._on_volume("60")
    application._render_volume()

    assert backend.master == 10                              # 系统音量条不动
    assert backend.sessions["hp"]["music"].level == 60
    assert application.volume_entry_var.get() == "60.00"
    assert "6.00%" in application.volume_hint.get()


def test_typing_a_number_and_pressing_enter_sets_the_volume(app):
    """点进输入框直接敲 0.37 回车：不用先手动删掉旧数字，两位小数原样生效。"""
    application, backend, _ = app
    backend.master = 100
    with_music(backend)
    entry = application.volume_entry
    click(entry)
    for char in "0.37":
        press(entry, char)
        application._render_volume()                # 定时刷新夹在敲键中间也不能捣乱
    entry.event_generate("<Return>")
    application._render_volume()

    assert backend.sessions["hp"]["music"].level == pytest.approx(0.37)
    assert entry.get() == "0.37"
    assert "0.37%" in application.volume_hint.get()


def test_second_number_can_be_typed_right_after_enter(app):
    """用户实测的 bug：第一个数回车生效后，直接再敲第二个数要能改得动。"""
    application, backend, _ = app
    with_music(backend)
    entry = application.volume_entry
    click(entry)
    for char in "37":
        press(entry, char)
    entry.event_generate("<Return>")
    for _ in range(3):                              # 焦点没离开，定时刷新还在跑
        application._render_volume()
    assert backend.sessions["hp"]["music"].level == 37

    for char in "50":
        press(entry, char)
        application._render_volume()
    assert entry.get() == "50"
    entry.event_generate("<Return>")
    application._render_volume()

    assert backend.sessions["hp"]["music"].level == 50
    assert entry.get() == "50.00"


def test_extra_decimals_are_rounded_to_two(app):
    """0.1234 这种多余的位数按两位小数处理。"""
    application, _, _ = app
    application.volume_entry_var.set("0.1234")
    application._on_entry_apply()
    assert application.volume_entry_var.get() == "0.12"


def test_full_width_period_from_the_ime_is_accepted(app):
    """中文输入法下句号键打出「。」时，也当作小数点。"""
    application, backend, _ = app
    backend.master = 100
    with_music(backend)
    application.volume_entry_var.set("0。37")
    application._on_entry_apply()
    assert backend.sessions["hp"]["music"].level == pytest.approx(0.37)
    assert application.volume_entry_var.get() == "0.37"


def test_clicking_the_entry_selects_the_whole_number(app):
    """点一下就整段选中：接着输入就是替换，而不是接在旧数字后面。"""
    application, backend, _ = app
    with_music(backend)
    entry = application.volume_entry
    click(entry)
    assert selection(entry) == (0, len(entry.get()))

    click(entry)                                    # 已经聚焦时再点一下也一样
    assert selection(entry) == (0, len(entry.get()))


def test_drag_selection_is_kept_on_release(app):
    """拖选其中几位时不要被改成整段选中。"""
    application, _, _ = app
    entry = application.volume_entry
    entry.select_range(0, 2)
    entry.event_generate("<ButtonRelease-1>", x=6, y=6)
    assert selection(entry) == (0, 2)


def test_leaving_the_entry_drops_the_selection(app):
    """焦点离开：数字生效并取消选中，不要一直挂着一块高亮。"""
    application, backend, _ = app
    with_music(backend)
    entry = application.volume_entry
    click(entry)
    for char in "40":
        press(entry, char)
    entry.event_generate("<Return>")
    assert entry.selection_present()

    entry.event_generate("<FocusOut>")
    assert entry.selection_present() == 0
    assert backend.sessions["hp"]["music"].level == 40


def test_dragging_the_slider_makes_the_entry_follow(app):
    """拖滑块时输入框跟着走，不会被「还在编辑」挡住。"""
    application, backend, _ = app
    with_music(backend)
    application._on_entry_focus_in()
    application._on_volume("40")
    application._render_volume()
    assert application.volume_entry_var.get() == "40.00"


@pytest.mark.parametrize("text", ["abc", "", "—", "1.2.3"])
def test_invalid_input_restores_the_current_value(app, text):
    application, backend, _ = app
    with_music(backend)
    application._on_volume("40")

    application.volume_entry_var.set(text)          # 回车
    application._on_entry_apply()
    assert application.volume_entry_var.get() == "40.00"

    application.volume_entry_var.set(text)          # 焦点离开
    application._on_entry_blur()
    assert application.volume_entry_var.get() == "40.00"
    assert backend.sessions["hp"]["music"].level == 40


def test_closing_restores_app_volumes(app):
    application, backend, _ = app
    backend.sessions["hp"] = {"music": AudioSession(id="music", level=100, active=True)}
    application._on_volume("40")
    application.close()
    assert backend.sessions["hp"]["music"].level == 100


# ---------- 全局快捷键 ----------

class FakeHotkeyManager:
    """记录注册了什么组合键，并可模拟被其他程序占用。"""

    last = None

    def __init__(self):
        self.pending = []
        self.applied = {}
        self.stopped = False
        self.error = None
        FakeHotkeyManager.last = self

    def apply(self, bindings):
        if self.error:
            return self.error
        self.applied = dict(bindings)
        return None

    def take(self):
        return self.pending.pop(0) if self.pending else None

    def stop(self):
        self.stopped = True


def test_setting_a_hotkey_registers_and_saves(app, monkeypatch):
    monkeypatch.setattr("audio_switcher.app.HotkeyManager", FakeHotkeyManager)
    application, _, store = app

    application._set_hotkey("output", "Ctrl+Alt+O")

    assert FakeHotkeyManager.last.applied.get(HOTKEY_OUTPUT) == "Ctrl+Alt+O"
    assert FakeHotkeyManager.last.applied.get(HOTKEY_INPUT, "") == ""
    assert store.load()["hotkeys"]["output"] == "Ctrl+Alt+O"
    assert "Ctrl+Alt+O" in application.hotkey_buttons["output"].cget("text")


class FakeKeyPoller:
    """代替真实的按键轮询：测试里直接塞入「用户按下的键」。"""

    last = None

    def __init__(self):
        self.pending = []
        self.stopped = False
        FakeKeyPoller.last = self

    def start(self):
        pass

    def stop(self):
        self.stopped = True

    def take(self):
        return self.pending.pop(0) if self.pending else None


@pytest.fixture
def capturing(app, monkeypatch):
    """进入「切换输出」的按键捕获状态；返回 (application, store)。"""
    monkeypatch.setattr("audio_switcher.app.HotkeyManager", FakeHotkeyManager)
    monkeypatch.setattr("audio_switcher.app.KeyPoller", FakeKeyPoller)
    application, _, store = app
    application._begin_hotkey_capture("output")
    return application, store


def test_capture_uses_the_pressed_keys(capturing):
    application, store = capturing
    FakeKeyPoller.last.pending.append((MOD_CONTROL | MOD_ALT, ord("O")))
    application._hotkey_tick()

    assert store.load()["hotkeys"]["output"] == "Ctrl+Alt+O"
    assert application._capturing is None
    assert FakeKeyPoller.last.stopped is True          # 设置完成后停止轮询


def test_capture_accepts_ctrl_space(capturing):
    """Ctrl+Space 是用户想要的热键：它由系统按键状态读出，不经过输入法。"""
    application, store = capturing
    FakeKeyPoller.last.pending.append((MOD_CONTROL, VK_SPACE))
    application._hotkey_tick()

    assert store.load()["hotkeys"]["output"] == "Ctrl+Space"
    assert "Ctrl+Space" in application.hotkey_buttons["output"].cget("text")


def test_window_key_events_cannot_set_the_hotkey(capturing):
    """窗口自己的键盘事件只用于取消 / 清除；否则被输入法改写过的按键会设错组合。"""
    application, store = capturing
    application._on_hotkey_key(types.SimpleNamespace(keysym="O", state=0x0004))
    application._on_hotkey_key(types.SimpleNamespace(keysym="??", keycode=229, state=0x0004))

    assert application._capturing == "output"
    assert store.load()["hotkeys"]["output"] == ""


def test_capture_rejects_unsupported_keys(capturing):
    application, store = capturing
    FakeKeyPoller.last.pending.append((MOD_CONTROL, 0x2C))       # Print Screen
    application._hotkey_tick()

    assert application._capturing == "output"         # 继续等
    assert "不支持" in application.message_var.get()
    assert store.load()["hotkeys"]["output"] == ""


def test_capture_requires_a_modifier(capturing):
    application, store = capturing
    FakeKeyPoller.last.pending.append((0, ord("O")))            # 只按了一个字母
    application._hotkey_tick()

    assert application._capturing == "output"         # 继续等
    assert "Ctrl" in application.message_var.get()
    assert store.load()["hotkeys"]["output"] == ""


def test_turning_the_ime_off_again_when_the_window_gets_focus(root, tmp_path, monkeypatch):
    """数字框用不到输入法：启动时关掉，窗口每次获得焦点时再确认一次。"""
    calls = []
    monkeypatch.setattr("audio_switcher.app.disable_ime", lambda hwnd: calls.append(hwnd))
    backend = FakeBackend([SPEAKER, WIRED_HP], [BUILTIN_MIC])
    application = App(root, backend, ConfigStore(tmp_path / "config.json"), with_tray=False)
    try:
        assert calls and calls[-1] == application._hwnd(application.root)   # 启动时那一次
        before = len(calls)
        application.root.event_generate("<FocusIn>")
        root.update()
        assert len(calls) > before                          # 获得焦点时又关了一次
        assert calls[-1] == application._hwnd(application.root)
    finally:
        application.close()
        for child in root.winfo_children():
            child.destroy()


def test_backspace_clears_the_hotkey(app, monkeypatch):
    monkeypatch.setattr("audio_switcher.app.HotkeyManager", FakeHotkeyManager)
    application, _, store = app
    application._set_hotkey("output", "Ctrl+Alt+O")

    application._begin_hotkey_capture("output")
    application._on_hotkey_key(types.SimpleNamespace(keysym="BackSpace", state=0))

    assert store.load()["hotkeys"]["output"] == ""
    assert "未设置" in application.hotkey_buttons["output"].cget("text")
    assert FakeHotkeyManager.last.stopped is True


def test_registration_failure_keeps_the_previous_hotkey(app, monkeypatch):
    monkeypatch.setattr("audio_switcher.app.HotkeyManager", FakeHotkeyManager)
    application, _, store = app
    application._set_hotkey("output", "Ctrl+Alt+O")

    FakeHotkeyManager.last.error = "Ctrl+Alt+I 已被其他程序占用"
    application._set_hotkey("output", "Ctrl+Alt+I")

    assert store.load()["hotkeys"]["output"] == "Ctrl+Alt+O"
    assert "失败" in application.message_var.get()


def test_hotkey_toggles_output(app, monkeypatch):
    monkeypatch.setattr("audio_switcher.app.HotkeyManager", FakeHotkeyManager)
    application, backend, _ = app
    application._set_hotkey("output", "Ctrl+Alt+O")

    FakeHotkeyManager.last.pending.append(HOTKEY_OUTPUT)
    application._hotkey_tick()
    assert backend.defaults[False] == "spk"          # 启动时是耳机，切到扬声器

    FakeHotkeyManager.last.pending.append(HOTKEY_OUTPUT)
    application._hotkey_tick()
    assert backend.defaults[False] == "hp"


def test_hotkey_toggles_input(app, monkeypatch):
    monkeypatch.setattr("audio_switcher.app.HotkeyManager", FakeHotkeyManager)
    application, backend, _ = app
    backend.endpoints[True].append(
        ep("hmic", "耳机麦克风 (Realtek(R) Audio)", is_input=True)
    )
    application._refresh()
    assert backend.defaults[True] == "hmic"          # 插入后自动切到耳机麦克风
    application._set_hotkey("input", "Ctrl+Alt+I")

    FakeHotkeyManager.last.pending.append(HOTKEY_INPUT)
    application._hotkey_tick()
    assert backend.defaults[True] == "mic"

    FakeHotkeyManager.last.pending.append(HOTKEY_INPUT)
    application._hotkey_tick()
    assert backend.defaults[True] == "hmic"


def test_hotkey_toggle_reports_a_missing_device(app, monkeypatch):
    """目标设备不在时不能装作切换成功，要明确提示。"""
    monkeypatch.setattr("audio_switcher.app.HotkeyManager", FakeHotkeyManager)
    application, backend, _ = app
    backend.endpoints[False] = [SPEAKER]          # 拔掉耳机
    application._refresh()

    application._toggle_output()

    assert "没有可用的耳机" in application.message_var.get()


def test_hotkey_registration_failure_is_shown_at_startup(root, tmp_path, monkeypatch):
    class FailingManager(FakeHotkeyManager):
        def __init__(self):
            super().__init__()
            self.error = "Ctrl+Alt+O 已被其他程序占用"

    monkeypatch.setattr("audio_switcher.app.HotkeyManager", FailingManager)

    backend = FakeBackend([SPEAKER, WIRED_HP], [BUILTIN_MIC])
    backend.defaults = {False: "spk", True: "mic"}
    backend.master = 100
    store = ConfigStore(tmp_path / "config.json")
    store.save({}, hotkeys={"output": "Ctrl+Alt+O"})

    application = App(root, backend, store, with_tray=False)
    try:
        assert "未能注册" in application.message_var.get()
    finally:
        application.close()
        for child in root.winfo_children():
            child.destroy()


# ---------- 关闭与托盘 ----------

def test_close_asks_first_when_the_choice_is_unknown(app, monkeypatch):
    application, backend, _ = app
    asked = {}

    def fake_ask():
        asked["called"] = True
        return CLOSE_TRAY

    application._close_action = CLOSE_ASK
    monkeypatch.setattr(application, "_ask_close_action", fake_ask)
    monkeypatch.setattr(application, "hide_to_tray", lambda: asked.setdefault("tray", True))
    monkeypatch.setattr(application, "quit", lambda: asked.setdefault("quit", True))
    application.request_close()

    assert asked.get("called") is True
    assert asked.get("tray") is True
    assert "quit" not in asked


def test_close_quits_directly_when_configured(app, monkeypatch):
    application, _, _ = app
    called = {}
    application._close_action = CLOSE_QUIT
    monkeypatch.setattr(application, "quit", lambda: called.setdefault("quit", True))
    monkeypatch.setattr(application, "hide_to_tray", lambda: called.setdefault("tray", True))
    application.request_close()
    assert called.get("quit") is True
    assert "tray" not in called


def test_close_action_setting_is_saved_and_applied(app, monkeypatch):
    """「设置」里选的关闭行为立即保存，下一次关窗口就按它执行。"""
    application, _, store = app
    application._on_close_action(CLOSE_TRAY)

    assert store.load()["close_action"] == CLOSE_TRAY
    assert application.close_buttons[CLOSE_TRAY].cget("bg") != application.close_buttons[CLOSE_ASK].cget("bg")

    called = {}
    monkeypatch.setattr(application, "hide_to_tray", lambda: called.setdefault("tray", True))
    application.request_close()
    assert called.get("tray") is True


def test_close_action_can_be_changed_back_at_any_time(app):
    """选过一次也能改回来，不会永久固定。"""
    application, _, store = app
    application._on_close_action(CLOSE_QUIT)
    application._on_close_action(CLOSE_ASK)

    assert store.load()["close_action"] == CLOSE_ASK
    assert application.close_buttons[CLOSE_ASK].cget("bg") != application.close_buttons[CLOSE_QUIT].cget("bg")


def test_cancelling_the_dialog_keeps_the_window_open(app, monkeypatch):
    application, _, _ = app
    application._close_action = CLOSE_ASK
    monkeypatch.setattr(application, "_ask_close_action", lambda: None)
    monkeypatch.setattr(application, "hide_to_tray", lambda: pytest.fail("不应收进托盘"))
    monkeypatch.setattr(application, "quit", lambda: pytest.fail("不应退出"))
    application.request_close()


def test_hiding_without_a_tray_keeps_the_window_visible(app, monkeypatch):
    """系统不给托盘时不能把窗口藏起来，否则用户就找不到了。"""

    class NoTray:
        def start(self):
            return False

    application, _, _ = app
    monkeypatch.setattr("audio_switcher.app.Tray", lambda *a, **k: NoTray())
    application.hide_to_tray()
    assert application.root.state() != "withdrawn"
    assert "托盘" in application.message_var.get()


def test_tray_actions_are_executed_by_the_window_thread(app, monkeypatch):
    """托盘菜单的回调在别的线程里，要排队回到界面线程执行。"""
    shown = {}

    class FakeTray:
        def __init__(self, *args, **kwargs):
            self.actions = []
            self.notices = []

        def start(self):
            return True

        def set_output(self, role):
            self.output = role

        def set_output_available(self, available):
            self.available = dict(available)

        def notify(self, message):
            self.notices.append(message)

        def take(self):
            return self.actions.pop(0) if self.actions else None

        def stop(self):
            shown["stopped"] = True

    application, _, _ = app
    application._tray = FakeTray()
    application._tray.actions.append(("show", None))
    monkeypatch.setattr(application, "show_window", lambda: shown.setdefault("shown", True))
    application._tray_tick()
    assert shown.get("shown") is True


def test_tray_output_action_switches_the_default_device(app):
    """托盘菜单点「耳机」/「扬声器」，和界面按钮走同一条切换逻辑。"""

    class FakeTray:
        def __init__(self):
            self.actions = []
            self.notices = []

        def take(self):
            return self.actions.pop(0) if self.actions else None

        def set_output(self, role):
            self.output = role

        def set_output_available(self, available):
            self.available = dict(available)

        def notify(self, message):
            self.notices.append(message)

    application, backend, _ = app
    application._tray = FakeTray()

    application._tray.actions.append(("output", ROLE_SPEAKER))
    application._tray_tick()
    assert backend.defaults[False] == "spk"
    assert "扬声器" in application._tray.notices[-1]

    application._tray.actions.append(("output", ROLE_HEADPHONE))
    application._tray_tick()
    assert backend.defaults[False] == "hp"
    assert "耳机" in application._tray.notices[-1]


def test_tray_output_menu_follows_the_current_output(app):
    """托盘菜单的选中项要跟着界面上的当前输出走。"""

    class FakeTray:
        def set_output(self, role):
            self.output = role

        def set_output_available(self, available):
            self.available = dict(available)

    application, _, _ = app
    application._tray = FakeTray()
    application._render()

    # 启动时耳机已连接，按约定直接使用耳机
    assert application._tray.output == ROLE_HEADPHONE
    assert application._tray.available == {ROLE_SPEAKER: True, ROLE_HEADPHONE: True}


def test_startup_output_choice_is_saved(app):
    """「启动时使用」：保存下来，并交给下次启动的切换逻辑。"""
    application, _, store = app
    application._on_startup_output(ROLE_SPEAKER)

    assert store.load()["startup_output"] == ROLE_SPEAKER
    assert application.switcher.startup_output == ROLE_SPEAKER
    assert (application.startup_buttons[ROLE_SPEAKER].cget("bg")
            != application.startup_buttons[ROLE_HEADPHONE].cget("bg"))


def test_autostart_toggle_calls_the_registry(app, monkeypatch):
    calls = []
    monkeypatch.setattr("audio_switcher.app.autostart.set_enabled",
                        lambda on: calls.append(on))
    application, _, _ = app

    application.autostart_var.set(True)
    application._on_autostart()
    application.autostart_var.set(False)
    application._on_autostart()

    assert calls == [True, False]


def test_autostart_failure_puts_the_checkbox_back(app, monkeypatch):
    def fail(_on):
        raise OSError("拒绝访问")

    monkeypatch.setattr("audio_switcher.app.autostart.set_enabled", fail)
    application, _, _ = app
    before = bool(application.autostart_var.get())
    application.autostart_var.set(not before)

    application._on_autostart()

    assert bool(application.autostart_var.get()) is before
    assert "失败" in application.message_var.get()


def test_tray_starts_when_the_window_opens(root, tmp_path, monkeypatch):
    """窗口开着的时候托盘也要在，才能随时快捷切换输出。"""
    called = {}
    monkeypatch.setattr(App, "_start_tray", lambda self: called.setdefault("started", True))

    backend = FakeBackend([SPEAKER, WIRED_HP], [BUILTIN_MIC])
    backend.defaults = {False: "hp", True: "mic"}
    backend.master = 100
    application = App(root, backend, ConfigStore(tmp_path / "config.json"), with_tray=True)
    try:
        assert called.get("started") is True
    finally:
        application.close()
        for child in root.winfo_children():
            child.destroy()


def test_quit_stops_the_tray_and_destroys_the_window(app, monkeypatch):
    application, backend, _ = app
    stopped = {}

    class FakeTray:
        def set_output(self, role):
            self.output = role

        def set_output_available(self, available):
            self.available = dict(available)

        def notify(self, message):
            self.notice = message

        def stop(self):
            stopped["tray"] = True

    application._tray = FakeTray()
    backend.sessions["hp"] = {"music": AudioSession(id="music", level=100, active=True)}
    application._volume_for("hp").set_level(30)
    monkeypatch.setattr(application.root, "destroy", lambda: stopped.setdefault("destroyed", True))
    application.quit()

    assert stopped.get("tray") is True
    assert stopped.get("destroyed") is True
    assert backend.sessions["hp"]["music"].level == 100  # 退出前已还原应用音量
    assert application._quitting is True
