from __future__ import annotations

import pytest

from longshot.vscode import parse_regions


def test_single_line() -> None:
    assert parse_regions("42") == [(42, 42)]


def test_closed_and_open_ranges() -> None:
    assert parse_regions("10-40, 80-120,150-") == [(10, 40), (80, 120), (150, None)]


def test_whitespace_and_trailing_comma() -> None:
    assert parse_regions(" 1 - 5 , 9 ") == [(1, 5), (9, 9)]


def test_rejects_overlap() -> None:
    with pytest.raises(ValueError, match="ascending"):
        parse_regions("80-120,10-40")


def test_rejects_touching_ranges() -> None:
    with pytest.raises(ValueError, match="ascending"):
        parse_regions("10-40,40-60")


def test_rejects_reversed_range() -> None:
    with pytest.raises(ValueError):
        parse_regions("40-10")


def test_rejects_zero_or_negative() -> None:
    with pytest.raises(ValueError):
        parse_regions("0-10")


def test_rejects_empty_spec() -> None:
    with pytest.raises(ValueError):
        parse_regions(" , ")


def test_open_range_must_be_last() -> None:
    with pytest.raises(ValueError, match="ascending"):
        parse_regions("10-,50-60")
