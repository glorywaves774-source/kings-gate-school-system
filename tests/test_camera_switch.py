"""The passport-photo camera can be switched between cameras (front/back on phones, each webcam on a computer)."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
JS = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
CSS = (ROOT / "static" / "style.css").read_text(encoding="utf-8")


def test_switch_button_lists_every_camera():
    assert "cam-switch" in JS and "Switch camera" in JS
    assert "enumerateDevices" in JS and "videoinput" in JS
    assert "deviceId = { exact:" in JS


def test_phone_front_back_fallback_and_choice_is_remembered():
    assert "facingMode = facing" in JS and "'environment'" in JS
    assert "school-camera-device" in JS and "school-camera-facing" in JS
    assert "pointer: coarse" in JS


def test_stale_camera_and_busy_camera_are_handled():
    assert "OverconstrainedError" in JS and "NotReadableError" in JS
    assert "mine !== attempt" in JS  # quick double taps keep only the newest camera


def test_back_camera_preview_is_not_mirrored():
    assert ".cam-panel.cam-rear video{transform:none}" in CSS
