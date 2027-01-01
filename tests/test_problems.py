from __future__ import annotations

from longshot.vscode import collect_problems


def _meta(**overrides) -> dict:
    base = {
        "region": 0,
        "from_line": 1,
        "to_line": None,
        "frames": 6,
        "size_px": [100, 600],
        "height_deviation_pct": 0.0,
        "coverage_complete": True,
        "covered_to_line": 181,
        "stop_reason": "covered",
    }
    return {**base, **overrides}


def _verification(**overrides) -> dict:
    base = {
        "all_frames_visible_content": True,
        "seams_verified": True,
    }
    return {**base, **overrides}


def _content(**overrides) -> dict:
    base = {"line_numbers_continuous": True, "text_matches": True}
    return {**base, **overrides}


def test_clean_run_has_no_problems() -> None:
    assert collect_problems(_verification(), _content(), [_meta()]) == []


def test_truncated_region_is_reported_with_its_stop_reason() -> None:
    meta = _meta(
        region=1,
        to_line=120,
        coverage_complete=False,
        covered_to_line=80,
        stop_reason="max_frames",
    )
    problems = collect_problems(_verification(), _content(), [meta])
    assert len(problems) == 1
    assert "region 1" in problems[0]
    assert "line 80" in problems[0]
    assert "line 120" in problems[0]
    assert "max_frames" in problems[0]


def test_truncated_open_region_mentions_the_end_of_the_file() -> None:
    meta = _meta(coverage_complete=False, covered_to_line=60, stop_reason="scroll_failed")
    problems = collect_problems(_verification(), _content(), [meta])
    assert "end of the file" in problems[0]
    assert "scroll_failed" in problems[0]


def test_requested_line_beyond_the_file_is_a_problem() -> None:
    meta = _meta(to_line=500, covered_to_line=181)
    problems = collect_problems(_verification(), _content(), [meta])
    assert problems == ["coverage stopped at line 181 < requested 500"]


def test_height_deviation_above_half_a_percent_is_a_problem() -> None:
    meta = _meta(height_deviation_pct=0.51)
    problems = collect_problems(_verification(), _content(), [meta])
    assert problems == ["region 0 height deviates 0.51%"]


def test_every_failed_check_is_collected() -> None:
    verification = _verification(all_frames_visible_content=False, seams_verified=False)
    content = _content(line_numbers_continuous=False, text_matches=False)
    problems = collect_problems(verification, content, [_meta()])
    assert len(problems) == 4
    assert any("blank" in item for item in problems)
    assert any("seam" in item for item in problems)
    assert any("line numbers" in item for item in problems)
    assert any("text" in item for item in problems)
