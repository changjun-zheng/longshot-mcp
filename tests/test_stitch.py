from __future__ import annotations

import numpy as np

from longshot.stitch import (
    best_overlap_near,
    choose_seam_row,
    overlap_score,
    stitch_rgb,
)


def _synthetic_frame(height: int, width: int, seed: int) -> np.ndarray:
    """Deterministic "text-like" frame: bright glyph rows on a dark background."""
    rng = np.random.default_rng(seed)
    frame = np.full((height, width, 3), 30, dtype=np.uint8)
    for row in range(0, height, 20):
        width_used = rng.integers(width // 3, width - 1)
        frame[row + 4: row + 12, 2:width_used] = rng.integers(120, 255, size=(8, width_used - 2, 3))
    return frame


def test_stitch_recovers_exact_content_for_integer_shift() -> None:
    height, width, shift = 240, 60, 80
    top = _synthetic_frame(height, width, seed=1)
    bottom = _synthetic_frame(height, width, seed=2)
    frame_a = top
    frame_b = np.vstack([top[shift:], bottom[:shift]])

    canvas, overlaps, geometry = stitch_rgb(
        [frame_a, frame_b], positions=[0.0, float(shift)], client_h=height, line_height=10.0
    )

    expected = np.vstack([top, bottom[:shift]])[: height + shift]
    assert canvas.shape[0] == geometry["proof_height_px"]
    assert geometry["height_deviation_pct"] == 0.0
    assert overlaps[0]["overlap_dev_px"] == height - shift
    assert np.array_equal(canvas, expected)


def test_stitch_reports_no_height_drift_for_three_frames() -> None:
    height, width = 200, 40
    frames = [_synthetic_frame(height, width, seed=s) for s in (1, 2, 3)]
    shift = 60
    chained = [frames[0], np.vstack([frames[0][shift:], frames[1][:shift]]),
               np.vstack([frames[1][shift:], frames[2][:shift]])]
    canvas, overlaps, geometry = stitch_rgb(
        chained, positions=[0.0, float(shift), 2 * float(shift)],
        client_h=height, line_height=10.0,
    )
    assert len(overlaps) == 2
    assert geometry["height_deviation_pct"] == 0.0
    assert canvas.shape[0] == height + 2 * shift


def test_best_overlap_prefers_the_true_alignment() -> None:
    height, width = 200, 40
    top = _synthetic_frame(height, width, seed=5)
    bottom = _synthetic_frame(height, width, seed=6)
    shift = 60
    frame_a = top
    frame_b = np.vstack([top[shift:], bottom[:shift]])
    k, score, score_at_dom = best_overlap_near(
        frame_a.mean(axis=2), frame_b.mean(axis=2), height - shift, search=8
    )
    assert k == height - shift
    assert score < 0.5
    assert score_at_dom < 0.5


def test_choose_seam_row_stays_aligned_and_prefers_dark_rows() -> None:
    height, width = 200, 30
    frame = np.full((height, width), 20, dtype=np.float32)
    frame[0:120] = 120  # bright block above, blank block below
    shift = 50
    cur = np.vstack([frame[shift:], frame[:shift]])
    k = height - shift

    trim, score = choose_seam_row(frame, cur, k)

    assert 0 < trim < k
    # The seam must continue the same content: at that point prev and cur show
    # the identical row band. This is what the earlier implementation got wrong
    # (it sampled `prev[drop]` instead of `prev[height - drop]`).
    pivot = height - (k - trim)
    band = 6
    a = frame[pivot - band: pivot + band].mean()
    b = cur[trim - band: trim + band].mean()
    assert np.isclose(a, b, atol=1e-6)
    # ...and it should prefer the dark part of the overlap over the bright block.
    assert score < 240


def test_overlap_score_is_zero_for_a_perfect_match() -> None:
    height, width, shift = 160, 30, 40
    prev = _synthetic_frame(height, width, seed=9).mean(axis=2)
    filler = _synthetic_frame(shift, width, seed=10).mean(axis=2)
    cur = np.vstack([prev[shift:], filler])
    assert overlap_score(prev, cur, height - shift) == 0.0
