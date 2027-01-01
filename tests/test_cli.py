from __future__ import annotations

import json
from pathlib import Path

import pytest
from conftest import make_capture

from longshot import __version__, cli


def _run_json(capsys: pytest.CaptureFixture[str], argv: list[str]) -> tuple[int, dict]:
    code = cli.main(argv)
    return code, json.loads(capsys.readouterr().out)


def test_version_flag_prints_the_package_version(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as exited:
        cli.main(["--version"])
    assert exited.value.code == 0
    assert capsys.readouterr().out.strip() == f"longshot {__version__}"


def test_restitch_command_rebuilds_a_capture(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    capture = make_capture(tmp_path / "capture")
    (capture / "proof.png").unlink()

    code, payload = _run_json(capsys, ["restitch", str(capture)])

    assert code == 0
    assert payload["ok"] is True
    assert payload["size"] == [24, 310]
    assert (capture / "proof.png").is_file()


def test_restitch_command_exits_one_for_a_missing_capture(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, payload = _run_json(capsys, ["restitch", str(tmp_path / "nope")])

    assert code == 1
    assert payload["ok"] is False
    assert "run.json" in payload["error"]


def test_restitch_command_reports_unexpected_errors(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def boom(_: Path) -> dict:
        raise RuntimeError("boom")

    monkeypatch.setattr(cli, "restitch_directory", boom)

    code, payload = _run_json(capsys, ["restitch", str(tmp_path)])

    assert code == 1
    assert payload == {"ok": False, "error": "RuntimeError: boom"}


def test_verify_command_passes_a_healthy_capture(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    capture = make_capture(tmp_path / "capture")

    code, payload = _run_json(capsys, ["verify", str(capture)])

    assert code == 0
    assert payload["ok"] is True
    assert payload["problems"] == []
    assert payload["directory"] == str(capture.resolve())
    assert [entry["name"] for entry in payload["checks"]] == [
        "record",
        "frames",
        "frame_images",
        "proof",
        "layout",
        "verification",
    ]


def test_verify_command_exits_one_for_a_broken_capture(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    capture = make_capture(tmp_path / "capture")
    (capture / "proof.png").unlink()

    code, payload = _run_json(capsys, ["verify", str(capture)])

    assert code == 1
    assert payload["ok"] is False
    assert any(entry["name"] == "proof" and not entry["ok"] for entry in payload["checks"])
    assert any("proof.png not found" in problem for problem in payload["problems"])


def test_verify_command_reports_a_missing_directory(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, payload = _run_json(capsys, ["verify", str(tmp_path / "nope")])

    assert code == 1
    assert payload["ok"] is False
    assert payload["problems"]
    assert payload["checks"][0]["name"] == "record"
