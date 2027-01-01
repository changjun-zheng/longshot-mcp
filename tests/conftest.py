from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import numpy as np
from PIL import Image

_CONTENT_HEIGHT = 500
_CLIENT_HEIGHT = 200
_LINE_HEIGHT = 10.0
_POSITIONS = [0, 60, 120]
_PROOF_HEIGHT = 310


def capture_content(height: int = _CONTENT_HEIGHT, width: int = 24) -> np.ndarray:
    """A tall deterministic RGB image; every row has a distinct pattern."""
    rows = np.arange(height, dtype=np.int64)[:, None, None]
    cols = np.arange(width, dtype=np.int64)[None, :, None]
    channels = np.arange(3, dtype=np.int64)[None, None, :]
    return ((rows * 5 + cols * 3 + channels * 40) % 256).astype(np.uint8)


def make_capture(directory: Path) -> Path:
    """Write a small, self-consistent saved capture into ``directory``."""
    directory.mkdir(parents=True, exist_ok=True)
    content = capture_content()
    frames = []
    for index, pos in enumerate(_POSITIONS):
        path = directory / f"frame_{index:02d}.png"
        Image.fromarray(content[pos:pos + _CLIENT_HEIGHT]).save(path)
        frames.append(
            {
                "path": str(path),
                "region": 0,
                "position_css": float(pos),
                "first_line": 1,
                "first_number": pos // 10 + 1,
                "last_number": (pos + _CLIENT_HEIGHT) // 10,
                "remaining_css": _CONTENT_HEIGHT - pos,
                "clip": {"x": 0, "y": 0, "width": 24, "height": _CLIENT_HEIGHT},
                "image": [24, _CLIENT_HEIGHT],
                "mean_luma": 100.0,
                "settle_diffs": [0.0],
            }
        )
    Image.fromarray(content[:_PROOF_HEIGHT]).save(directory / "proof.png")
    record = {
        "options": {
            "file": "Sample.java",
            "from_line": 1,
            "to_line": None,
            "regions": [[1, None]],
        },
        "geometry": {
            "client_height_css": float(_CLIENT_HEIGHT),
            "line_height_css": _LINE_HEIGHT,
            "content_height_css": float(_CONTENT_HEIGHT),
            "text_end_css": float(_PROOF_HEIGHT),
            "image_scale": 1.0,
            "proof_height_px": _PROOF_HEIGHT,
            "regions": [
                {
                    "region": 0,
                    "frames": len(_POSITIONS),
                    "size_px": [24, _PROOF_HEIGHT],
                    "height_deviation_pct": 0.0,
                }
            ],
        },
        "frames": frames,
        "overlaps": [],
        "verification": {
            "regions": [
                {
                    "region": 0,
                    "from_line": 1,
                    "to_line": None,
                    "frames": len(_POSITIONS),
                    "size_px": [24, _PROOF_HEIGHT],
                    "height_deviation_pct": 0.0,
                    "coverage_complete": True,
                    "covered_to_line": 31,
                    "stop_reason": "covered",
                }
            ],
            "size_px": [24, _PROOF_HEIGHT],
            "all_frames_visible_content": True,
            "seams_verified": True,
            "content": {"line_numbers_continuous": True, "text_matches": True},
            "problems": [],
        },
        "ok": True,
    }
    (directory / "run.json").write_text(json.dumps(record, indent=2), encoding="utf-8")
    return directory


def update_record(directory: Path, mutate: Callable[[dict], None]) -> dict:
    """Load ``run.json``, apply ``mutate(record)`` and write it back."""
    path = directory / "run.json"
    record = json.loads(path.read_text(encoding="utf-8"))
    mutate(record)
    path.write_text(json.dumps(record, indent=2), encoding="utf-8")
    return record
