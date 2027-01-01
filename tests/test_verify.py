from __future__ import annotations

from pathlib import Path

from conftest import capture_content, make_capture, update_record
from PIL import Image

from longshot.verify import check_content, normalize, read_lines
from longshot.vscode import verify_capture_directory

LINES = [
    "package demo;",
    "",
    "    public class Sample {",
    "        private int value;",
    "    }",
]


def _frame(number: int, position: float, text: str, region: int = 0, **extra) -> dict:
    return {
        "path": f"frame_{number:02d}.png",
        "region": region,
        "position_css": position,
        "first_number": number,
        "first_line": text,
        "last_number": None,
        "last_line": "",
        **extra,
    }


def test_normalize_handles_rendering_only_differences() -> None:
    assert normalize("\u00a0\u00a0\u00a0 int x;\n") == "int x;"
    assert normalize("   ") == ""


def test_read_lines_handles_bom_and_crlf(tmp_path) -> None:
    path = tmp_path / "a.java"
    path.write_bytes(b"\xef\xbb\xbfpackage demo;\r\n\r\nclass A {}\r\n")
    assert read_lines(path) == ["package demo;", "", "class A {}"]


def test_matching_frames_pass() -> None:
    frames = [
        _frame(1, 0.0, "package demo;"),
        _frame(3, 38.0, "    public class Sample {"),
        _frame(5, 76.0, "    }"),
    ]
    check = check_content(frames, LINES, line_height=19.0)
    assert check.ok
    assert check.line_numbers_continuous is True
    assert check.text_matches is True
    assert check.frames_checked == 3


def test_text_mismatch_is_reported() -> None:
    frames = [
        _frame(1, 0.0, "package other;"),
        _frame(3, 38.0, "    public class Sample {"),
    ]
    check = check_content(frames, LINES, line_height=19.0)
    assert check.text_matches is False
    assert check.mismatches[0]["kind"] == "text"
    assert check.mismatches[0]["line"] == 1


def test_skipped_viewport_breaks_line_continuity() -> None:
    # 38 px apart should be 2 lines, but the numbers jump by 4.
    frames = [
        _frame(1, 0.0, "package demo;"),
        _frame(5, 38.0, "    }"),
    ]
    check = check_content(frames, LINES, line_height=19.0)
    assert check.line_numbers_continuous is False
    assert check.mismatches[0]["kind"] == "line-continuity"


def test_frames_without_line_numbers_skip_number_checks() -> None:
    frames = [
        {**_frame(1, 0.0, "package demo;"), "first_number": None},
        {**_frame(3, 38.0, "    public class Sample {"), "first_number": None},
    ]
    check = check_content(frames, LINES, line_height=19.0)
    assert check.line_numbers_continuous is None
    # The text check still runs from the first_line payload.
    assert check.frames_checked == 0
    assert check.text_matches is None
    assert check.ok


def test_last_frame_is_checked_against_its_last_visible_line() -> None:
    frames = [
        _frame(1, 0.0, "package demo;"),
        _frame(
            5,
            76.0,
            "    }",
            last_number=5,
            last_line="    }",
        ),
    ]
    check = check_content(frames, LINES, line_height=19.0)
    assert check.frames_checked == 3  # 2 first-lines + 1 last-line
    assert check.mismatches == []


def test_out_of_range_line_numbers_are_ignored() -> None:
    frames = [_frame(99, 0.0, "whatever")]
    check = check_content(frames, LINES, line_height=19.0)
    assert check.frames_checked == 0
    assert check.text_matches is None


def _check(result: dict, name: str) -> dict:
    matches = [entry for entry in result["checks"] if entry["name"] == name]
    assert len(matches) == 1, result["checks"]
    return matches[0]


def test_audit_passes_a_healthy_capture(tmp_path: Path) -> None:
    capture = make_capture(tmp_path / "capture")

    result = verify_capture_directory(capture)

    assert result["ok"] is True
    assert result["directory"] == str(capture)
    assert result["proof"] == str(capture / "proof.png")
    assert result["problems"] == []
    assert [entry["name"] for entry in result["checks"]] == [
        "record",
        "frames",
        "frame_images",
        "proof",
        "layout",
        "verification",
    ]
    assert all(entry["ok"] for entry in result["checks"])


def test_audit_reports_a_missing_record(tmp_path: Path) -> None:
    result = verify_capture_directory(tmp_path)

    assert result["ok"] is False
    assert [entry["name"] for entry in result["checks"]] == ["record"]
    assert result["checks"][0]["ok"] is False
    assert "run.json not found" in result["problems"][0]


def test_audit_reports_a_corrupt_record(tmp_path: Path) -> None:
    (tmp_path / "run.json").write_text("{not json", encoding="utf-8")

    result = verify_capture_directory(tmp_path)

    assert result["ok"] is False
    assert _check(result, "record")["ok"] is False
    assert "cannot read run.json" in _check(result, "record")["detail"]


def test_audit_reports_a_record_without_frames(tmp_path: Path) -> None:
    capture = make_capture(tmp_path / "capture")
    update_record(capture, lambda record: record.__setitem__("frames", []))

    result = verify_capture_directory(capture)

    assert result["ok"] is False
    assert _check(result, "frames")["ok"] is False
    assert "records no frames" in _check(result, "frames")["detail"]


def test_audit_reports_a_missing_frame(tmp_path: Path) -> None:
    capture = make_capture(tmp_path / "capture")
    (capture / "frame_01.png").unlink()

    result = verify_capture_directory(capture)

    assert result["ok"] is False
    check = _check(result, "frame_images")
    assert check["ok"] is False
    assert "frame_01.png" in check["detail"]
    assert _check(result, "proof")["ok"] is True
    assert _check(result, "verification")["ok"] is True


def test_audit_reports_a_wrong_frame_size(tmp_path: Path) -> None:
    capture = make_capture(tmp_path / "capture")
    Image.fromarray(capture_content(199)).save(capture / "frame_00.png")

    result = verify_capture_directory(capture)

    assert result["ok"] is False
    check = _check(result, "frame_images")
    assert check["ok"] is False
    assert "frame_00.png is 24x199" in check["detail"]
    assert "recorded 24x200" in check["detail"]


def test_audit_reports_a_missing_proof(tmp_path: Path) -> None:
    capture = make_capture(tmp_path / "capture")
    (capture / "proof.png").unlink()

    result = verify_capture_directory(capture)

    assert result["ok"] is False
    assert result["proof"] is None
    assert _check(result, "proof")["ok"] is False
    assert "proof.png not found" in _check(result, "proof")["detail"]
    # The recorded layout itself is still consistent.
    assert _check(result, "layout")["ok"] is True


def test_audit_reports_an_unreadable_proof(tmp_path: Path) -> None:
    capture = make_capture(tmp_path / "capture")
    (capture / "proof.png").write_text("not an image", encoding="utf-8")

    result = verify_capture_directory(capture)

    assert result["ok"] is False
    assert result["proof"] is None
    assert "cannot open proof.png" in _check(result, "proof")["detail"]


def test_audit_reports_a_wrong_proof_size(tmp_path: Path) -> None:
    capture = make_capture(tmp_path / "capture")
    Image.fromarray(capture_content(300)).save(capture / "proof.png")

    result = verify_capture_directory(capture)

    assert result["ok"] is False
    proof = _check(result, "proof")
    assert proof["ok"] is False
    assert "proof.png is 24x300" in proof["detail"]
    assert "recorded 24x310" in proof["detail"]
    layout = _check(result, "layout")
    assert layout["ok"] is False
    assert "expect 310px" in layout["detail"]
    assert "proof.png height 300" in layout["detail"]


def test_audit_reports_a_layout_mismatch_even_when_proof_matches_record(
    tmp_path: Path,
) -> None:
    capture = make_capture(tmp_path / "capture")

    def mutate(record: dict) -> None:
        record["geometry"]["proof_height_px"] = 311
        record["verification"]["size_px"] = [24, 311]

    update_record(capture, mutate)
    Image.fromarray(capture_content(311)).save(capture / "proof.png")

    result = verify_capture_directory(capture)

    assert result["ok"] is False
    assert _check(result, "proof")["ok"] is True
    layout = _check(result, "layout")
    assert layout["ok"] is False
    assert "regions and gaps expect 310px" in layout["detail"]
    assert "recorded proof height 311" in layout["detail"]
    assert "proof.png height 311" in layout["detail"]


def test_audit_layout_includes_gaps_between_regions(tmp_path: Path) -> None:
    capture = make_capture(tmp_path / "capture")

    def mutate(record: dict) -> None:
        record["geometry"]["image_scale"] = 2.0
        record["geometry"]["proof_height_px"] = 324
        record["verification"]["size_px"] = [24, 324]
        record["verification"]["regions"] = [
            {"region": 0, "size_px": [24, 100], "height_deviation_pct": 0.0},
            {"region": 1, "size_px": [24, 200], "height_deviation_pct": 0.0},
        ]

    update_record(capture, mutate)
    Image.fromarray(capture_content(324)).save(capture / "proof.png")

    result = verify_capture_directory(capture)

    assert result["ok"] is True, result["problems"]
    assert _check(result, "layout")["ok"] is True


def test_audit_reports_recorded_verification_problems(tmp_path: Path) -> None:
    capture = make_capture(tmp_path / "capture")
    update_record(
        capture,
        lambda record: record["verification"].__setitem__("problems", ["forced problem"]),
    )

    result = verify_capture_directory(capture)

    assert result["ok"] is False
    verification = _check(result, "verification")
    assert verification["ok"] is False
    assert "forced problem" in verification["detail"]


def test_audit_reports_recomputed_verification_problems(tmp_path: Path) -> None:
    capture = make_capture(tmp_path / "capture")

    def mutate(record: dict) -> None:
        record["verification"]["content"]["text_matches"] = False

    update_record(capture, mutate)

    result = verify_capture_directory(capture)

    assert result["ok"] is False
    verification = _check(result, "verification")
    assert verification["ok"] is False
    assert "captured text does not match" in verification["detail"]


def test_audit_reports_a_missing_verification_section(tmp_path: Path) -> None:
    capture = make_capture(tmp_path / "capture")
    update_record(capture, lambda record: record.pop("verification"))

    result = verify_capture_directory(capture)

    assert result["ok"] is False
    verification = _check(result, "verification")
    assert verification["ok"] is False
    assert "no verification section" in verification["detail"]
    assert not any(entry["name"] == "layout" for entry in result["checks"])
