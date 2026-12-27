"""Разбор списков звуковых устройств Windows (dshow) и macOS (avfoundation) — на образцах вывода ffmpeg."""
import os
import sys
import tempfile

os.environ.setdefault('FFMPEG_LAB_HOME', tempfile.mkdtemp())
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src'))
import ffmpeg_filter_lab as core  # noqa: E402

DSHOW_NEW = '''[dshow @ 000001] "HD Webcam" (video)
[dshow @ 000001]   Alternative name "@device_pnp_\\\\?\\usb#vid_1"
[dshow @ 000001] "Микрофон (Realtek Audio)" (audio)
[dshow @ 000001]   Alternative name "@device_cm_{33D9A762}\\wave_{1}"
[dshow @ 000001] "Stereo Mix (Realtek Audio)" (audio)
'''
DSHOW_OLD = '''[dshow @ 0] DirectShow video devices
[dshow @ 0]  "Integrated Camera"
[dshow @ 0]     Alternative name "@device_pnp_x"
[dshow @ 0] DirectShow audio devices
[dshow @ 0]  "Microphone (USB)"
[dshow @ 0]     Alternative name "@device_cm_y"
'''
AVF = '''[AVFoundation indev @ 0x1] AVFoundation video devices:
[AVFoundation indev @ 0x1] [0] FaceTime HD Camera
[AVFoundation indev @ 0x1] AVFoundation audio devices:
[AVFoundation indev @ 0x1] [0] MacBook Pro Microphone
[AVFoundation indev @ 0x1] [1] USB Audio
'''


def test_dshow_new_and_old(monkeypatch):
    monkeypatch.setattr(core, '_list_devices', lambda ff, a: DSHOW_NEW)
    assert core._dshow_audio('ff') == ['Микрофон (Realtek Audio)', 'Stereo Mix (Realtek Audio)']
    monkeypatch.setattr(core, '_list_devices', lambda ff, a: DSHOW_OLD)
    assert core._dshow_audio('ff') == ['Microphone (USB)']


def test_avfoundation(monkeypatch):
    monkeypatch.setattr(core, '_list_devices', lambda ff, a: AVF)
    assert core._avf_audio('ff') == [('0', 'MacBook Pro Microphone'), ('1', 'USB Audio')]


def test_mic_inputs_linux_default():
    if sys.platform.startswith('linux'):
        assert core.mic_inputs('ff', '')[0] == ('pulse', 'default')


def test_data_dir_is_absolute():
    assert os.path.isabs(core.DATA_DIR)
