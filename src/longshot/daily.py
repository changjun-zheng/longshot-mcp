"""Detect the user's daily VS Code extensions directory and appearance settings.

Captures still run in a throwaway profile so the user's running editor, account
session and workspace state are never touched. With ``use_daily_setup`` enabled
the capture only reuses the extension files and two safe appearance keys
(theme and font size) from the daily settings file.
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

APPEARANCE_KEYS = ("workbench.colorTheme", "editor.fontSize")
MIN_FONT_SIZE = 6
MAX_FONT_SIZE = 72


def _strip_jsonc(text: str) -> str:
    """Remove JSONC comments and trailing commas while preserving strings."""
    without_comments: list[str] = []
    index = 0
    length = len(text)
    in_string = False
    while index < length:
        char = text[index]
        if in_string:
            without_comments.append(char)
            if char == "\\" and index + 1 < length:
                without_comments.append(text[index + 1])
                index += 2
                continue
            if char == '"':
                in_string = False
            index += 1
            continue
        if char == '"':
            in_string = True
            without_comments.append(char)
            index += 1
            continue
        if char == "/" and index + 1 < length and text[index + 1] == "/":
            index += 2
            while index < length and text[index] not in "\r\n":
                index += 1
            continue
        if char == "/" and index + 1 < length and text[index + 1] == "*":
            index += 2
            while index + 1 < length and not (
                text[index] == "*" and text[index + 1] == "/"
            ):
                index += 1
            index += 2
            continue
        without_comments.append(char)
        index += 1

    cleaned = "".join(without_comments)
    result: list[str] = []
    index = 0
    length = len(cleaned)
    in_string = False
    while index < length:
        char = cleaned[index]
        if in_string:
            result.append(char)
            if char == "\\" and index + 1 < length:
                result.append(cleaned[index + 1])
                index += 2
                continue
            if char == '"':
                in_string = False
            index += 1
            continue
        if char == '"':
            in_string = True
            result.append(char)
            index += 1
            continue
        if char == ",":
            lookahead = index + 1
            while lookahead < length and cleaned[lookahead] in " \t\r\n":
                lookahead += 1
            if lookahead < length and cleaned[lookahead] in "}]":
                index += 1
                continue
        result.append(char)
        index += 1
    return re.sub(r"[ \t]+\n", "\n", "".join(result))


def daily_settings_path(
    home: Path | None = None, appdata: Path | None = None
) -> Path:
    """Return the default daily VS Code ``settings.json`` path for this OS.

    Args:
        home: Optional home directory override (used by tests).
        appdata: Optional Windows roaming AppData override (used by tests).

    Returns:
        The expected path of the user's VS Code User/settings.json.
    """
    home_dir = Path(home) if home is not None else Path.home()
    if appdata is not None:
        return Path(appdata) / "Code" / "User" / "settings.json"
    if sys.platform == "win32":
        env_appdata = os.environ.get("APPDATA")
        base = Path(env_appdata) if env_appdata else home_dir / "AppData" / "Roaming"
        return base / "Code" / "User" / "settings.json"
    if sys.platform == "darwin":
        return (
            home_dir
            / "Library"
            / "Application Support"
            / "Code"
            / "User"
            / "settings.json"
        )
    return home_dir / ".config" / "Code" / "User" / "settings.json"


def daily_extensions_path(home: Path | None = None) -> Path:
    """Return the conventional daily VS Code extensions directory."""
    home_dir = Path(home) if home is not None else Path.home()
    return home_dir / ".vscode" / "extensions"


def _read_appearance(settings_path: Path) -> tuple[dict, str | None]:
    """Read only theme and font size from a JSONC settings file."""
    try:
        raw = settings_path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return {}, None
    except OSError as exc:
        return {}, f"could not read daily settings {settings_path}: {exc.strerror or exc}"
    try:
        data = json.loads(_strip_jsonc(raw))
    except (json.JSONDecodeError, ValueError) as exc:
        return {}, f"could not parse daily settings {settings_path}: {exc}"
    if not isinstance(data, dict):
        return {}, f"daily settings are not a JSON object: {settings_path}"
    appearance: dict = {}
    theme = data.get("workbench.colorTheme")
    if isinstance(theme, str) and theme.strip():
        appearance["theme"] = theme.strip()
    font_size = data.get("editor.fontSize")
    if (
        isinstance(font_size, (int, float))
        and not isinstance(font_size, bool)
        and MIN_FONT_SIZE <= font_size <= MAX_FONT_SIZE
    ):
        appearance["font_size"] = int(round(font_size))
    return appearance, None


def detect_daily_setup(
    *,
    extensions_dir: str | None = None,
    theme: str | None = None,
    font_size: int | None = None,
    home: Path | None = None,
    appdata: Path | None = None,
    settings_path: Path | None = None,
) -> dict:
    """Resolve daily VS Code extensions and appearance without touching its profile.

    Explicit ``extensions_dir``, ``theme`` and ``font_size`` values always win;
    only missing values are detected. The returned dict has ``extensions_dir``,
    ``extensions_source`` (``explicit``/``detected``/``none``), ``theme``,
    ``font_size``, ``settings_path``, ``settings_used`` and human-readable
    ``notes``. Missing or malformed settings files never raise.
    """
    notes: list[str] = []
    if extensions_dir:
        resolved_extensions = str(extensions_dir)
        extensions_source = "explicit"
    else:
        candidate = daily_extensions_path(home)
        if candidate.is_dir():
            resolved_extensions = str(candidate)
            extensions_source = "detected"
            notes.append(f"daily extensions: {candidate}")
        else:
            resolved_extensions = None
            extensions_source = "none"
            notes.append(f"daily extensions not found at {candidate}; extensions disabled")

    appearance: dict = {}
    settings_file = (
        Path(settings_path)
        if settings_path is not None
        else daily_settings_path(home=home, appdata=appdata)
    )
    settings_used = False
    if theme is None or font_size is None:
        if settings_file.is_file():
            appearance, warning = _read_appearance(settings_file)
            if warning:
                notes.append(warning)
            else:
                settings_used = True
                description = []
                if "theme" in appearance:
                    description.append(f"theme={appearance['theme']}")
                if "font_size" in appearance:
                    description.append(f"font_size={appearance['font_size']}")
                if description:
                    notes.append(
                        "daily appearance: "
                        + ", ".join(description)
                        + f" (from {settings_file})"
                    )
        else:
            notes.append(f"daily settings not found at {settings_file}")

    resolved_theme = theme if theme is not None else appearance.get("theme")
    resolved_font = font_size if font_size is not None else appearance.get("font_size")
    return {
        "extensions_dir": resolved_extensions,
        "extensions_source": extensions_source,
        "theme": resolved_theme,
        "font_size": resolved_font,
        "settings_path": str(settings_file),
        "settings_used": settings_used,
        "notes": notes,
    }
