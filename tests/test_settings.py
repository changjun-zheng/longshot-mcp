from __future__ import annotations

import json
from pathlib import Path

from longshot.vscode import (
    PROFILE_SETTINGS,
    CaptureOptions,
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
    assert overrides["window.newWindowDimensions"] == "offset"
    assert overrides["window.newWindowWidth"] == 1280
    assert overrides["window.newWindowHeight"] == 900


def test_settings_overrides_are_empty_by_default() -> None:
    assert settings_overrides(_options()) == {}
