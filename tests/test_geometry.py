from __future__ import annotations

from longshot.vscode import content_height_from_probe, render_position


def test_content_height_at_the_top_is_just_remaining() -> None:
    probe = {"remaining": 4091, "renderOffset": 0}
    assert content_height_from_probe(probe, 19.0) == 4091


def test_content_height_adds_back_a_goto_scroll_offset() -> None:
    # A window opened with "--goto 50" is already scrolled, so the overflow
    # guard reports 3489; the real document is 3489 + 602 = 4091 tall.
    probe = {"remaining": 3489, "renderOffset": 602}
    assert content_height_from_probe(probe, 19.0) == 4091


def test_content_height_falls_back_to_the_first_line_info() -> None:
    probe = {
        "remaining": 3489,
        "firstLineInfo": {"firstNumber": 32, "topOffset": 0, "lineHeight": 19},
    }
    assert content_height_from_probe(probe, 19.0) == 3489 + 31 * 19


def test_render_position_without_offset_information_is_none() -> None:
    assert render_position({"remaining": 100}, 19.0) is None
