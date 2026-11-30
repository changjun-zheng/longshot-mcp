from __future__ import annotations

from longshot.verify import check_content, normalize, read_lines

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
