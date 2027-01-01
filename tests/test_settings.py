from __future__ import annotations

import json
from pathlib import Path

import pytest

from longshot.vscode import (
    DEFAULT_WINDOW_SIZE,
    PROFILE_SETTINGS,
    CaptureOptions,
    parse_window_size,
    resize_window,
    settings_overrides,
    write_profile_settings,
)


def _read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def test_writes_the_capture_settings(tmp_path: Path) -> None:
    path = write_profile_settings(tmp_path)
    data = _read(path)
    for key, value in PROFILE_SETTINGS.items():
        assert data[key] == value
    # The two settings that used to break runs must stay pinned.
    assert data["editor.smoothScrolling"] is False
    assert data["update.mode"] == "none"


def test_applies_overrides(tmp_path: Path) -> None:
    path = write_profile_settings(tmp_path, {"workbench.colorTheme": "Default Light+"})
    assert _read(path)["workbench.colorTheme"] == "Default Light+"


def test_preserves_unrelated_existing_keys(tmp_path: Path) -> None:
    user_dir = tmp_path / "User"
    user_dir.mkdir()
    (user_dir / "settings.json").write_text(
        json.dumps({"my.custom": 1, "editor.fontSize": 20}), encoding="utf-8"
    )
    path = write_profile_settings(tmp_path, {"editor.fontSize": 16})
    data = _read(path)
    assert data["my.custom"] == 1
    assert data["editor.fontSize"] == 16


def test_ignores_none_overrides(tmp_path: Path) -> None:
    path = write_profile_settings(tmp_path, {"workbench.colorTheme": None})
    assert "workbench.colorTheme" not in _read(path)


def test_replaces_a_corrupt_settings_file(tmp_path: Path) -> None:
    user_dir = tmp_path / "User"
    user_dir.mkdir()
    (user_dir / "settings.json").write_text("{ not json", encoding="utf-8")
    data = _read(write_profile_settings(tmp_path))
    assert data["editor.smoothScrolling"] is False


def _options(**kwargs) -> CaptureOptions:
    base = {"file": Path("a.java"), "out_dir": Path("out")}
    return CaptureOptions(**{**base, **kwargs})


def test_settings_overrides_translate_presentation_options() -> None:
    overrides = settings_overrides(
        _options(
            theme="Default Light+",
            font_size=14,
            line_numbers=False,
            minimap=False,
            window_size=(1280, 900),
        )
    )
    assert overrides["workbench.colorTheme"] == "Default Light+"
    assert overrides["editor.fontSize"] == 14
    assert overrides["editor.lineNumbers"] == "off"
    assert overrides["editor.minimap.enabled"] is False


def test_settings_overrides_do_not_touch_window_settings() -> None:
    # VS Code 1.151 removed window.newWindowWidth/Height; the window is sized
    # through resize_window instead, so nothing window.* may leak into settings.
    overrides = settings_overrides(_options(window_size=(1280, 900)))
    assert overrides == {}
    defaults = settings_overrides(_options())
    assert defaults == {}
    assert not any(key.startswith("window.") for key in PROFILE_SETTINGS)
    pinned = {key: PROFILE_SETTINGS[key] for key in (
        "editor.folding", "editor.wordWrap", "editor.inlayHints.enabled"
    )}
    assert pinned == {
        "editor.folding": False,
        "editor.wordWrap": "off",
        "editor.inlayHints.enabled": "off",
    }


def test_resize_window_reports_when_no_window_is_running(tmp_path: Path) -> None:
    report = resize_window(tmp_path, 1200, 800)
    assert report["applied"] is False
    assert report["requested_css"] == [1200, 800]
    assert report["reason"]


@pytest.mark.parametrize("value", [None, "auto", "default", ""])
def test_window_size_defaults_to_the_fixed_size(value) -> None:
    assert parse_window_size(value) == DEFAULT_WINDOW_SIZE


def test_window_size_parses_explicit_size() -> None:
    assert parse_window_size("1400x900") == (1400, 900)


@pytest.mark.parametrize("value", ["wide", "1400", "abcxdef"])
def test_window_size_rejects_garbage(value: str) -> None:
    with pytest.raises(ValueError):
        parse_window_size(value)


def test_window_size_rejects_tiny_windows() -> None:
    with pytest.raises(ValueError, match="too small"):
        parse_window_size("320x240")
