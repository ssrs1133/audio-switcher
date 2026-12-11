"""真实 Windows 音频接口的冒烟测试：只做无副作用的操作。"""

import sys

import pytest

from audio_switcher.audio_core import AudioBackend

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="仅适用于 Windows")


@pytest.fixture(scope="module")
def backend():
    return AudioBackend()


def test_lists_builtin_devices(backend):
    names = [e.name for e in backend.list_endpoints(False)]
    assert any(name.startswith("扬声器") for name in names), names


def test_read_and_write_same_volume(backend):
    device_id = backend.get_default(False)
    assert device_id
    before = backend.get_volume(device_id)
    assert backend.set_volume(device_id, before) == before
    assert backend.get_volume(device_id) == before


def test_default_is_reported_for_each_direction(backend):
    assert backend.get_default(False) is not None
    assert backend.get_default(True) is not None


def test_set_default_to_current_default_is_a_noop(backend):
    device_id = backend.get_default(False)
    backend.set_default(device_id)
    assert backend.get_default(False) == device_id
