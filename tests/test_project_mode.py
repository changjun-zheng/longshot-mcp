from __future__ import annotations

from pathlib import Path

import pytest

from longshot import vscode
from longshot.vscode import (
    PROFILE_SETTINGS,
    CaptureOptions,
    VSCodeCapture,
)


def _options(tmp_path: Path, **overrides) -> CaptureOptions:
    sample = tmp_path / "Sample.java"
    sample.write_text("class Sample {}\n", encoding="utf-8")
    return CaptureOptions(
        file=sample,
        out_dir=tmp_path / "out",
        profile_dir=tmp_path / "profile",
        **overrides,
    )


def test_profile_settings_hide_the_secondary_sidebar() -> None:
    assert PROFILE_SETTINGS["workbench.secondarySideBar.defaultVisibility"] == "hidden"
    assert PROFILE_SETTINGS["editor.hover.enabled"] is False
    assert PROFILE_SETTINGS["git.blame.editorDecoration.disableHover"] is True
    assert PROFILE_SETTINGS["editor.scrollbar.horizontal"] == "hidden"
    assert PROFILE_SETTINGS["editor.scrollbar.vertical"] == "hidden"


def test_hide_project_sidebar_skips_when_already_hidden(tmp_path: Path) -> None:
    class FakeCDP:
        def __init__(self) -> None:
            self.evaluated = 0
            self.sent: list[tuple] = []

        def eval_value(self, expression: str) -> bool:
            self.evaluated += 1
            assert "part.sidebar" in expression
            return False

        def send(self, method: str, **params) -> None:
            self.sent.append((method, params))

    capture = VSCodeCapture(_options(tmp_path))
    fake = FakeCDP()
    capture._cdp = fake  # type: ignore[assignment]

    assert capture._hide_project_sidebar() is False
    assert fake.sent == []
    assert fake.evaluated == 1


def test_hide_project_sidebar_clicks_titlebar_toggle_when_visible(tmp_path: Path) -> None:
    class FakeCDP:
        def __init__(self) -> None:
            self.visible = True
            self.clicked = 0
            self.sent: list[tuple] = []

        def eval_value(self, expression: str):
            if "part.sidebar" in expression:
                return self.visible
            if "action-label.codicon-panel-left" in expression:
                self.clicked += 1
                if self.visible:
                    self.visible = False
                return True
            raise AssertionError(f"unexpected expression: {expression[:80]}")

        def send(self, method: str, **params) -> None:
            self.sent.append((method, params))

    capture = VSCodeCapture(_options(tmp_path))
    fake = FakeCDP()
    capture._cdp = fake  # type: ignore[assignment]

    assert capture._hide_project_sidebar(timeout=1.0) is True
    assert fake.clicked == 1
    assert fake.sent == []


def test_hide_project_sidebar_falls_back_to_ctrl_b_without_toggle_button(
    tmp_path: Path,
) -> None:
    class FakeCDP:
        def __init__(self) -> None:
            self.visible = True
            self.sent: list[tuple] = []

        def eval_value(self, expression: str):
            if "part.sidebar" in expression:
                return self.visible
            if "action-label.codicon-panel-left" in expression:
                return False
            raise AssertionError(f"unexpected expression: {expression[:80]}")

        def send(self, method: str, **params) -> None:
            self.sent.append((method, params))
            if params.get("type") == "keyUp":
                self.visible = False

    capture = VSCodeCapture(_options(tmp_path))
    fake = FakeCDP()
    capture._cdp = fake  # type: ignore[assignment]

    assert capture._hide_project_sidebar(timeout=1.0) is True
    assert [entry[0] for entry in fake.sent] == [
        "Input.dispatchKeyEvent",
        "Input.dispatchKeyEvent",
    ]
    for _, params in fake.sent:
        assert params["modifiers"] == 2
        assert params["key"] == "b"
        assert params["code"] == "KeyB"
        assert params["windowsVirtualKeyCode"] == 66
        assert params["nativeVirtualKeyCode"] == 66
    assert [entry[1]["type"] for entry in fake.sent] == ["rawKeyDown", "keyUp"]


def test_hide_project_sidebar_survives_cdp_errors(tmp_path: Path) -> None:
    class BrokenCDP:
        def eval_value(self, expression: str) -> bool:
            raise vscode.CDPError("gone")

    capture = VSCodeCapture(_options(tmp_path))
    capture._cdp = BrokenCDP()  # type: ignore[assignment]
    assert capture._hide_project_sidebar() is False


def test_ensure_project_sidebar_hidden_raises_if_sidebar_stays_visible(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    capture = VSCodeCapture(_options(tmp_path))
    monkeypatch.setattr(capture, "_hide_project_sidebar", lambda: False)
    monkeypatch.setattr(capture, "_sidebar_visible", lambda: True)

    with pytest.raises(RuntimeError, match="could not be collapsed"):
        capture._ensure_project_sidebar_hidden("hidden")


def test_ensure_project_sidebar_hidden_is_noop_when_already_hidden(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    capture = VSCodeCapture(_options(tmp_path))
    monkeypatch.setattr(capture, "_hide_project_sidebar", lambda: False)
    monkeypatch.setattr(capture, "_sidebar_visible", lambda: False)

    assert capture._ensure_project_sidebar_hidden("hidden") is False
    assert capture.result.notes == []


def test_launch_appends_project_folder_after_goto(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = tmp_path / "project"
    project.mkdir()
    launcher_calls: list[list[str]] = []

    class FakeProc:
        pass

    def fake_popen(args, **kwargs):
        launcher_calls.append(list(args))
        return FakeProc()

    monkeypatch.setattr(vscode, "find_code_exe", lambda _exe: "Code.exe")
    monkeypatch.setattr(vscode.subprocess, "Popen", fake_popen)

    options = _options(tmp_path, project_dir=project)
    VSCodeCapture(options)._launch(9555, 12)

    args = launcher_calls[0]
    goto_index = args.index("--goto")
    assert args[goto_index + 1] == f"{options.file}:12:1"
    assert args[goto_index + 2] == str(project)
    assert "--new-window" in args
    assert "--disable-workspace-trust" in args


def test_launch_omits_project_folder_for_single_file_capture(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    launcher_calls: list[list[str]] = []

    def fake_popen(args, **kwargs):
        launcher_calls.append(list(args))
        return object()

    monkeypatch.setattr(vscode, "find_code_exe", lambda _exe: "Code.exe")
    monkeypatch.setattr(vscode.subprocess, "Popen", fake_popen)

    options = _options(tmp_path)
    VSCodeCapture(options)._launch(9555, 1)

    args = launcher_calls[0]
    assert args[args.index("--goto") + 1] == f"{options.file}:1:1"
    assert args[-1] == f"{options.file}:1:1"
