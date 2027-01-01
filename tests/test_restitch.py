from __future__ import annotations

import json
import shutil
from pathlib import Path

import numpy as np
from PIL import Image

from longshot.vscode import combine_pieces, compose_piece, restitch_directory


def _content(height: int = 500, width: int = 24) -> np.ndarray:
    """A tall deterministic RGB image; every row has a distinct pattern."""
    rows = np.arange(height, dtype=np.int64)[:, None, None]
    cols = np.arange(width, dtype=np.int64)[None, :, None]
    channels = np.arange(3, dtype=np.int64)[None, None, :]
    return ((rows * 5 + cols * 3 + channels * 40) % 256).astype(np.uint8)


def _write_frames(
    directory: Path, content: np.ndarray, positions: list[int], height: int
) -> list[Path]:
    paths = []
    for index, pos in enumerate(positions):
        path = directory / f"frame_{index:02d}.png"
        Image.fromarray(content[pos: pos + height]).save(path)
        paths.append(path)
    return paths


def _record(
    directory: Path,
    paths: list[Path],
    positions: list[int],
    content_h: int = 500,
    client_h: int = 200,
    regions: list[list[int | None]] | None = None,
    first_numbers: list[int] | None = None,
    remaining: list[int] | None = None,
    region_ids: list[int] | None = None,
) -> None:
    frames = []
    for index, path in enumerate(paths):
        entry = {
            "path": str(path),
            "region": region_ids[index] if region_ids else 0,
            "position_css": round(positions[index] - positions[0], 2),
            "first_number": first_numbers[index] if first_numbers else positions[index] // 10 + 1,
            "image": [24, client_h],
            "clip": {"x": 0, "y": 0, "width": 24, "height": client_h},
            "mean_luma": 100.0,
            "settle_diffs": [0.0],
        }
        if remaining is not None:
            entry["remaining_css"] = remaining[index]
        frames.append(entry)
    record = {
        "options": {"from_line": 1, "to_line": None, "regions": regions or [[1, None]]},
        "geometry": {
            "client_height_css": float(client_h),
            "line_height_css": 10.0,
            "content_height_css": float(content_h),
            "text_end_css": float(content_h - client_h + 10),
            "image_scale": 1.0,
        },
        "frames": frames,
    }
    (directory / "run.json").write_text(json.dumps(record), encoding="utf-8")


def test_restitch_rebuilds_a_stitched_proof(tmp_path: Path) -> None:
    content = _content()
    # Region 1-end: three overlapping viewports at 0, 60, 120; text ends at row 310.
    positions = [0, 60, 120]
    paths = _write_frames(tmp_path, content, positions, height=200)
    _record(tmp_path, paths, positions, remaining=[500, 440, 380])
    (tmp_path / "proof.png").write_bytes(b"stale")

    result = restitch_directory(tmp_path)

    assert result["ok"] is True
    assert result["size"] == [24, 310]
    rebuilt = np.asarray(Image.open(result["proof"]).convert("RGB"))
    assert np.array_equal(rebuilt, content[:310])
    record = json.loads((tmp_path / "run.json").read_text(encoding="utf-8"))
    assert record["geometry"]["proof_height_px"] == 310
    assert len(record["overlaps"]) == 2


def test_restitch_keeps_regions_separate(tmp_path: Path) -> None:
    content = _content()
    # Region 0 crops lines 1-3 (rows 0-30) from a frame at offset 0.
    # Region 1 crops lines 20-25 (rows 190-250) from a frame at offset 100.
    paths = _write_frames(tmp_path, content, [0, 100], height=200)
    record = {
        "options": {"from_line": 1, "to_line": 5, "regions": [[1, 3], [20, 25]]},
        "geometry": {
            "client_height_css": 200.0,
            "line_height_css": 10.0,
            "content_height_css": 500.0,
            "text_end_css": 310.0,
            "image_scale": 1.0,
        },
        "frames": [
            {
                "path": str(paths[0]),
                "region": 0,
                "position_css": 0.0,
                "first_number": 1,
                "remaining_css": 500,
                "image": [24, 200],
            },
            {
                "path": str(paths[1]),
                "region": 1,
                "position_css": 0.0,
                "first_number": 11,
                "remaining_css": 400,
                "image": [24, 200],
            },
        ],
    }
    (tmp_path / "run.json").write_text(json.dumps(record), encoding="utf-8")

    result = restitch_directory(tmp_path)

    assert result["ok"] is True
    rebuilt = np.asarray(Image.open(result["proof"]).convert("RGB"))
    gap = 12
    assert rebuilt.shape == (30 + gap + 60, 24, 3)
    assert np.array_equal(rebuilt[:30], content[0:30])
    assert np.array_equal(rebuilt[30 + gap:], content[190:250])
    assert len(result["geometry"]["regions"]) == 2


def test_restitch_falls_back_to_line_numbers_without_remaining(tmp_path: Path) -> None:
    content = _content()
    paths = _write_frames(tmp_path, content, [0], height=200)
    record = {
        "options": {"from_line": 1, "to_line": 3},
        "geometry": {
            "client_height_css": 200.0,
            "line_height_css": 10.0,
            "content_height_css": 500.0,
            "image_scale": 1.0,
        },
        "frames": [
            {
                "path": str(paths[0]),
                "position_css": 0.0,
                "first_number": 1,
                "image": [24, 200],
            }
        ],
    }
    (tmp_path / "run.json").write_text(json.dumps(record), encoding="utf-8")

    result = restitch_directory(tmp_path)

    assert result["ok"] is True
    rebuilt = np.asarray(Image.open(result["proof"]).convert("RGB"))
    assert np.array_equal(rebuilt, content[0:30])


def test_restitch_reports_missing_record(tmp_path: Path) -> None:
    result = restitch_directory(tmp_path)
    assert result["ok"] is False
    assert "run.json" in result["error"]


def test_restitch_reports_corrupt_record(tmp_path: Path) -> None:
    (tmp_path / "run.json").write_text("{not json", encoding="utf-8")
    result = restitch_directory(tmp_path)
    assert result["ok"] is False
    assert "cannot read run.json" in result["error"]


def test_restitch_finds_frames_in_a_moved_directory(tmp_path: Path) -> None:
    content = _content()
    origin = tmp_path / "origin"
    origin.mkdir()
    positions = [0, 60, 120]
    paths = _write_frames(origin, content, positions, height=200)
    _record(origin, paths, positions, remaining=[500, 440, 380])

    moved = tmp_path / "moved"
    shutil.move(str(origin), str(moved))

    result = restitch_directory(moved)

    assert result["ok"] is True, result
    assert result["size"] == [24, 310]
    rebuilt = np.asarray(Image.open(moved / "proof.png").convert("RGB"))
    assert np.array_equal(rebuilt, content[:310])


def test_restitch_reports_a_missing_frame(tmp_path: Path) -> None:
    content = _content()
    positions = [0, 60, 120]
    paths = _write_frames(tmp_path, content, positions, height=200)
    _record(tmp_path, paths, positions, remaining=[500, 440, 380])
    paths[1].unlink()

    result = restitch_directory(tmp_path)

    assert result["ok"] is False
    assert "frame_01.png" in result["error"]
    assert "cannot load frame" in result["error"]


def test_restitch_reports_an_unreadable_frame(tmp_path: Path) -> None:
    content = _content()
    positions = [0]
    paths = _write_frames(tmp_path, content, positions, height=200)
    _record(tmp_path, paths, positions, remaining=[500])
    paths[0].write_text("not an image", encoding="utf-8")

    result = restitch_directory(tmp_path)

    assert result["ok"] is False
    assert "cannot load frame" in result["error"]


def test_compose_piece_crops_single_frame_and_reports_empty_range() -> None:
    content = _content()
    frame = content[100:300]

    piece, overlaps, geometry = compose_piece(
        [frame], [0.0], client_h=200, line_h=10,
        start_px=20, end_px=80, text_end=310, region=2,
    )

    assert overlaps == []
    assert geometry["height_deviation_pct"] == 0.0
    assert np.array_equal(piece, content[120:180])
    try:
        compose_piece([frame], [0.0], 200, 10, start_px=400, end_px=420, text_end=310)
    except RuntimeError as exc:
        assert "empty" in str(exc)
    else:  # pragma: no cover - the call above must raise
        raise AssertionError("an empty range must not produce a piece")


def test_combine_pieces_inserts_background_gap() -> None:
    first = np.full((10, 4, 3), 30, dtype=np.uint8)
    second = np.full((6, 4, 3), 200, dtype=np.uint8)

    combined = combine_pieces([first, second], gap_dev=3)

    assert combined.shape == (19, 4, 3)
    assert np.all(combined[10:13] == 30)
    assert np.all(combined[13:] == 200)
