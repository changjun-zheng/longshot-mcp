"""Frame stitching for long screenshots.

The overlap between two consecutive frames is known from the editor's own
scroll geometry, so pixel matching is only used to confirm (and, when the
compositor skews a frame by a few pixels, to correct) that geometry. The seam
is cut on the emptiest row band inside the overlap so no glyph gets split.
"""

from __future__ import annotations

import numpy as np


def to_gray(rgb: np.ndarray) -> np.ndarray:
    return rgb.mean(axis=2).astype(np.float32)


def overlap_score(prev: np.ndarray, cur: np.ndarray, k: int, band: int = 240) -> float:
    band = min(k, band, prev.shape[0], cur.shape[0])
    if band < 4:
        return 1e9
    a = prev[prev.shape[0] - k: prev.shape[0] - k + band]
    b = cur[:band]
    return float(np.abs(a - b).mean())


def best_overlap_near(
    prev: np.ndarray, cur: np.ndarray, expected: int, search: int = 12
) -> tuple[int, float, float]:
    """Return (best_k, best_score, score_at_expected)."""
    h = min(prev.shape[0], cur.shape[0])
    lo = max(24, expected - search)
    hi = min(h - 24, expected + search)
    best_k, best_score = expected, float("inf")
    for k in range(lo, hi + 1):
        score = overlap_score(prev, cur, k)
        if score < best_score:
            best_k, best_score = k, score
    return best_k, best_score, overlap_score(prev, cur, expected)


def choose_seam_row(
    prev: np.ndarray, cur: np.ndarray, k: int, band: int = 8
) -> tuple[int, float]:
    """Pick the row offset inside the overlap where both frames are emptiest.

    ``trim`` is the row of ``cur`` that continues the image; the matching row of
    ``prev`` is ``prev.shape[0] - (k - trim)``, because ``k - trim`` rows are cut
    from the bottom of ``prev``.
    """
    height = prev.shape[0]
    lo = max(band, int(k * 0.3))
    hi = min(cur.shape[0] - band, int(k * 0.7))
    if hi <= lo:
        return k // 2, 999.0
    best_t, best_score = k // 2, float("inf")
    for t in range(lo, hi + 1):
        drop = k - t
        pivot = height - drop
        if pivot - band < 0 or pivot + band > height:
            continue
        a = float(prev[pivot - band: pivot + band].mean())
        b = float(cur[t - band: t + band].mean())
        score = a + b + 4.0 * abs(a - b)
        if score < best_score:
            best_t, best_score = t, score
    return best_t, best_score


def stitch_rgb(
    frames_rgb: list[np.ndarray],
    positions: list[float],
    client_h: float,
    line_height: float,
    base: float = 0.0,
) -> tuple[np.ndarray, list[dict], dict]:
    """Stitch RGB frames; matching and seam finding run on grayscale copies."""
    if len(frames_rgb) < 2:
        raise ValueError("need at least 2 frames")
    if len(frames_rgb) != len(positions):
        raise ValueError("frames and positions must have the same length")

    grays = [to_gray(frame) for frame in frames_rgb]
    # Screenshots are device pixels; the editor geometry is in CSS pixels.
    scale = frames_rgb[0].shape[0] / client_h
    canvas = frames_rgb[0].copy()
    overlaps: list[dict] = []

    for i in range(1, len(frames_rgb)):
        frame_h = grays[i].shape[0]
        delta = positions[i] - positions[i - 1]
        k_dev = int(round(frame_h - delta * scale))
        if not 0 < k_dev < min(grays[i - 1].shape[0], frame_h):
            raise ValueError(
                f"pair {i - 1}->{i}: unusable overlap {k_dev} px (shift {delta:.1f} css px)"
            )

        pixel_k, pixel_score, score_at_dom = best_overlap_near(
            grays[i - 1], grays[i], k_dev, search=int(round(16 * scale))
        )
        # Only override the geometry when the DOM offset is visibly wrong: at
        # sub-pixel-difference levels both candidates score like noise, and
        # following the pixel minimum would shift the seam by a few pixels.
        follow_pixels = score_at_dom > 0.5 and pixel_score < 0.75 * score_at_dom
        k_use = pixel_k if follow_pixels else k_dev
        trim, seam_score = choose_seam_row(grays[i - 1], grays[i], k_use)
        if seam_score > 90:
            boundary = round((positions[i] + (k_use / scale) / 2.0) / line_height) * line_height
            snapped = int(round((boundary - positions[i]) * scale))
            trim = snapped if 0 < snapped < k_use else k_use // 2
        drop = k_use - trim

        # A seam is "verified" when the alignment matches to anti-aliasing noise
        # level (light themes sit around 0.5, dark ones below 0.1).
        seam_verified = min(score_at_dom, pixel_score) <= 1.0

        overlaps.append(
            {
                "pair": f"{i - 1}->{i}",
                "content_shift_css": round(delta, 2),
                "overlap_css": round(k_dev / scale, 2),
                "overlap_dev_px": k_dev,
                "overlap_used_dev_px": k_use,
                "seam_score": round(seam_score, 1),
                "pixel_delta_dev_px": pixel_k - k_dev,
                "seam_trim_dev_px": trim,
                "seam_dropped_from_prev_dev_px": drop,
                "pixel_best_k": pixel_k,
                "pixel_best_score": round(pixel_score, 3),
                "score_at_dom_k": round(score_at_dom, 3),
                "used_pixel_override": follow_pixels,
                "pixel_agrees": abs(pixel_k - k_dev) <= 2 * scale,
                "seam_verified": seam_verified,
            }
        )
        canvas = np.vstack([canvas[: canvas.shape[0] - drop], frames_rgb[i][trim:]])

    expected_height = (positions[-1] - base + client_h) * scale
    geometry = {
        "image_scale": round(scale, 3),
        "expected_proof_height_dev_px": round(expected_height, 2),
        "proof_height_px": int(canvas.shape[0]),
        "height_deviation_pct": round(
            100 * (canvas.shape[0] - expected_height) / expected_height, 2
        ),
    }
    return canvas, overlaps, geometry
