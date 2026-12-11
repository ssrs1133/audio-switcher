"""托盘菜单的测试：输出切换的选中状态、动作回传（不启动真实图标）。"""

import pystray

from audio_switcher.tray import ACTION_OUTPUT, Tray


class FakeIcon:
    """只记录 update_menu 被调用几次。"""

    def __init__(self):
        self.updates = 0

    def update_menu(self):
        self.updates += 1


def make_tray():
    return Tray({"speaker": "扬声器", "headphone": "耳机"})


def test_output_click_is_queued_for_the_ui_thread():
    tray = make_tray()
    tray._make_output_handler("headphone")()
    assert tray.take() == (ACTION_OUTPUT, "headphone")


def test_set_output_marks_the_current_device_and_refreshes_once():
    tray = make_tray()
    icon = FakeIcon()
    tray._icon = icon

    tray.set_output("headphone")
    assert tray._output == "headphone"
    assert icon.updates == 1

    tray.set_output("headphone")        # 没变化就不再刷新
    assert icon.updates == 1


def test_missing_device_is_greyed_out_in_the_menu():
    tray = make_tray()
    icon = FakeIcon()
    tray._icon = icon

    tray.set_output_available({"speaker": True, "headphone": False})
    assert tray._output_enabled == {"speaker": True, "headphone": False}
    assert icon.updates == 1


def test_menu_has_an_output_submenu(monkeypatch):
    captured = {}

    class FakeIcon:
        def __init__(self, name, image, title, menu):
            captured["menu"] = menu

        def run(self):
            pass

        def update_menu(self):
            pass

        def stop(self):
            pass

    monkeypatch.setattr(pystray, "Icon", FakeIcon)
    monkeypatch.setattr("audio_switcher.tray.make_icon_image", lambda *a, **k: None)

    tray = make_tray()
    assert tray.start() is True
    try:
        texts = [item.text for item in captured["menu"]]
        assert "打开面板" in texts
        assert "声音输出" in texts
        assert "退出程序" in texts

        output = next(item for item in captured["menu"] if item.text == "声音输出")
        assert [item.text for item in output.submenu] == ["扬声器", "耳机"]
    finally:
        tray.stop()