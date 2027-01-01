from __future__ import annotations

import json
from pathlib import Path

from longshot.daily import (
    _strip_jsonc,
    daily_extensions_path,
    daily_settings_path,
    detect_daily_setup,
)


def test_strip_jsonc_handles_comments_strings_and_trailing_commas() -> None:
    source = """{
      // theme comment
      "workbench.colorTheme": "One Dark Pro",
      "url": "https://example.com/a//b", /* keep the string intact */
      "editor.fontSize": 15,
      "nested": { "arr": [1, 2,], },
    }"""

    parsed = json.loads(_strip_jsonc(source))

    assert parsed["workbench.colorTheme"] == "One Dark Pro"
    assert parsed["url"] == "https://example.com/a//b"
    assert parsed["editor.fontSize"] == 15
    assert parsed["nested"]["arr"] == [1, 2]


def test_detect_daily_setup_reuses_extensions_and_safe_appearance(tmp_path: Path) -> None:
    home = tmp_path / "home"
    extensions = home / ".vscode" / "extensions"
    extensions.mkdir(parents=True)
    appdata = tmp_path / "AppData" / "Roaming"
    settings = appdata / "Code" / "User" / "settings.json"
    settings.parent.mkdir(parents=True)
    settings.write_text(
        """{
          // only theme and font size are relevant
          "workbench.colorTheme": "One Dark Pro",
          "editor.fontSize": 15,
          "editor.fontFamily": "Fira Code",
          "someSecretToken": "https://example.com/a//b",
        }""",
        encoding="utf-8",
    )

    result = detect_daily_setup(home=home, appdata=appdata)

    assert result["extensions_dir"] == str(extensions)
    assert result["extensions_source"] == "detected"
    assert result["theme"] == "One Dark Pro"
    assert result["font_size"] == 15
    assert result["settings_used"] is True
    assert result["settings_path"] == str(settings)
    assert any("daily extensions" in note for note in result["notes"])
    assert any("One Dark Pro" in note for note in result["notes"])


def test_detect_daily_setup_explicit_options_win(tmp_path: Path) -> None:
    home = tmp_path / "home"
    (home / ".vscode" / "extensions").mkdir(parents=True)
    settings = tmp_path / "settings.json"
    settings.write_text(
        '{"workbench.colorTheme": "Daily Theme", "editor.fontSize": 12}',
        encoding="utf-8",
    )

    result = detect_daily_setup(
        extensions_dir="C:/custom/extensions",
        theme="Default Light+",
        font_size=18,
        home=home,
        settings_path=settings,
    )

    assert result["extensions_dir"] == "C:/custom/extensions"
    assert result["extensions_source"] == "explicit"
    assert result["theme"] == "Default Light+"
    assert result["font_size"] == 18
    assert result["settings_used"] is False


def test_detect_daily_setup_handles_missing_and_malformed_settings(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    missing = detect_daily_setup(home=home, appdata=tmp_path / "none")
    assert missing["extensions_dir"] is None
    assert missing["extensions_source"] == "none"
    assert missing["theme"] is None
    assert missing["font_size"] is None
    assert missing["settings_used"] is False

    broken = tmp_path / "settings.json"
    broken.write_text('{"workbench.colorTheme": "Broken"', encoding="utf-8")
    malformed = detect_daily_setup(home=home, settings_path=broken)
    assert malformed["theme"] is None
    assert malformed["font_size"] is None
    assert any("could not parse daily settings" in note for note in malformed["notes"])

    invalid = tmp_path / "invalid.json"
    invalid.write_text(
        '{"workbench.colorTheme": 42, "editor.fontSize": true}', encoding="utf-8"
    )
    values = detect_daily_setup(home=home, settings_path=invalid)
    assert values["theme"] is None
    assert values["font_size"] is None

    too_large = tmp_path / "large.json"
    too_large.write_text('{"editor.fontSize": 999}', encoding="utf-8")
    assert detect_daily_setup(home=home, settings_path=too_large)["font_size"] is None


def test_daily_paths_follow_platform_conventions(tmp_path: Path) -> None:
    home = tmp_path / "home"
    appdata = tmp_path / "AppData"
    assert daily_settings_path(home=home, appdata=appdata) == (
        appdata / "Code" / "User" / "settings.json"
    )
    assert daily_extensions_path(home) == home / ".vscode" / "extensions"
