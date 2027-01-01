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


def test_search_command_prints_matches_and_exit_code(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    project = tmp_path / "project"
    project.mkdir()
    (project / "OrderService.java").write_text(
        "class OrderService {\n  void createOrder() {}\n}\n", encoding="utf-8"
    )

    code, payload = _run_json(
        capsys, ["search", str(project), "createOrder", "--file-pattern", "*.java"]
    )

    assert code == 0
    assert payload["ok"] is True
    assert payload["match_count"] == 1
    assert payload["files"][0]["path"] == "OrderService.java"
    assert payload["files"][0]["matches"][0]["line"] == 2


def test_search_command_reports_missing_directory(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, payload = _run_json(capsys, ["search", str(tmp_path / "nope"), "x"])
    assert code == 1
    assert payload["ok"] is False
    assert "project directory not found" in payload["error"]


def test_capture_parser_reads_project_option(tmp_path: Path) -> None:
    project = tmp_path / "project"
    args = cli.build_parser().parse_args(["capture", "A.java", "--project", str(project)])
    assert args.project == str(project)


def test_capture_parser_reads_daily_setup_flag() -> None:
    default = cli.build_parser().parse_args(["capture", "A.java"])
    assert default.use_daily_setup is False
    enabled = cli.build_parser().parse_args(["capture", "A.java", "--use-daily-setup"])
    assert enabled.use_daily_setup is True


def test_capture_rejects_missing_project_directory(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    sample = tmp_path / "A.java"
    sample.write_text("class A {}\n", encoding="utf-8")
    missing = tmp_path / "missing-project"

    code = cli.main(
        [
            "capture",
            str(sample),
            "--project",
            str(missing),
            "--out",
            str(tmp_path / "out"),
        ]
    )

    captured = capsys.readouterr()
    assert code == 2
    assert "--project directory not found" in captured.err


def test_capture_passes_project_directory_to_options(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from longshot.vscode import CaptureResult

    project = tmp_path / "project"
    project.mkdir()
    sample = tmp_path / "A.java"
    sample.write_text("class A {}\n", encoding="utf-8")
    seen: dict = {}

    class FakeCapture:
        def __init__(self, options) -> None:
            seen["options"] = options

        def run(self) -> CaptureResult:
            return CaptureResult()

    monkeypatch.setattr(cli, "VSCodeCapture", FakeCapture)
    code = cli.main(
        [
            "capture",
            str(sample),
            "--project",
            str(project),
            "--use-daily-setup",
            "--out",
            str(tmp_path / "out"),
        ]
    )
    payload = json.loads(capsys.readouterr().out)

    assert code == 0
    assert payload["ok"] is True
    assert seen["options"].project_dir == project.resolve()
    assert seen["options"].use_daily_setup is True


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
