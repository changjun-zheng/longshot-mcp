"""Content-level checks for a capture.

Geometry can be perfect while the wrong lines were captured, so these checks tie
the frames back to the file on disk:

* every rendered line's number must agree with its scroll position (line
  continuity — catches a skipped or duplicated viewport);
* the text of the first visible line of every frame, and of the last visible
  line of the last frame, must equal the corresponding file line.

Rendered text differs from the source in whitespace only (the editor draws
non-breaking spaces for indentation and may expand tabs), so comparison ignores
leading and trailing whitespace.
"""

from __future__ import annotations

from dataclasses import dataclass, field

NBSP = "\u00a0"
COMPARE_CHARS = 300


def normalize(text: str) -> str:
    """Collapse editor rendering differences that do not change the code."""
    return text.replace(NBSP, " ").strip()


def read_lines(path) -> list[str]:
    """Read a source file as lines, tolerating any encoding/line-ending mix."""
    raw = path.read_bytes()
    for encoding in ("utf-8-sig", "utf-8", "utf-16", "latin-1"):
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:  # pragma: no cover - latin-1 never fails
        text = raw.decode("utf-8", errors="replace")
    return text.splitlines()


@dataclass
class ContentCheck:
    frames_checked: int = 0
    line_numbers_continuous: bool | None = None
    text_matches: bool | None = None
    mismatches: list[dict] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "frames_checked": self.frames_checked,
            "line_numbers_continuous": self.line_numbers_continuous,
            "text_matches": self.text_matches,
            "mismatches": self.mismatches[:5],
        }

    @property
    def ok(self) -> bool:
        return (
            self.line_numbers_continuous is not False
            and self.text_matches is not False
        )


def _expected_line_delta(delta_px: float, line_height: float) -> int:
    return int(round(delta_px / line_height))


def check_content(
    frames: list[dict], lines: list[str], line_height: float
) -> ContentCheck:
    """Verify frame bookkeeping against the file contents."""
    result = ContentCheck()
    if not frames or line_height <= 0:
        return result

    numbered = [f for f in frames if f.get("first_number")]
    if numbered:
        continuous = True
        for previous, current in zip(numbered, numbered[1:], strict=False):
            same_region = previous.get("region") == current.get("region")
            if not same_region:
                continue
            delta_px = current["position_css"] - previous["position_css"]
            expected = _expected_line_delta(delta_px, line_height)
            actual = current["first_number"] - previous["first_number"]
            if expected <= 0 or abs(expected - actual) > 1:
                continuous = False
                result.mismatches.append(
                    {
                        "kind": "line-continuity",
                        "region": current.get("region"),
                        "expected_delta": expected,
                        "actual_delta": actual,
                        "previous_line": previous["first_number"],
                        "line": current["first_number"],
                    }
                )
        result.line_numbers_continuous = continuous
    else:
        result.line_numbers_continuous = None

    text_ok = True
    for frame in frames:
        candidates = []
        if frame.get("first_number") and frame.get("first_line") is not None:
            candidates.append((frame["first_number"], frame["first_line"]))
        if frame is frames[-1] and frame.get("last_number") and frame.get("last_line"):
            candidates.append((frame["last_number"], frame["last_line"]))
        for number, rendered in candidates:
            if not 1 <= number <= len(lines):
                continue
            result.frames_checked += 1
            expected = normalize(lines[number - 1])[:COMPARE_CHARS]
            actual = normalize(rendered)[:COMPARE_CHARS]
            if expected != actual:
                text_ok = False
                result.mismatches.append(
                    {
                        "kind": "text",
                        "frame": frame.get("path"),
                        "line": number,
                        "expected": expected[:80],
                        "actual": actual[:80],
                    }
                )
    result.text_matches = text_ok if result.frames_checked else None
    return result
