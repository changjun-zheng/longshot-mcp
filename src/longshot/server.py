"""MCP server exposing the long-screenshot pipeline as tools.

Run with ``longshot serve`` (stdio transport). Every capture is local: the
image never leaves the machine, and the tool only reads the file it is asked
to open.
"""

from __future__ import annotations

import time
from pathlib import Path

from mcp.server.mcpserver import MCPServer

from . import __version__
from .vscode import DEFAULT_PROFILE, CaptureOptions, VSCodeCapture, parse_regions

mcp = MCPServer("longshot", version=__version__)

DEFAULT_OUTPUT_ROOT = Path("artifacts") / "longshot"


def _capture(options: CaptureOptions) -> dict:
    result = VSCodeCapture(options).run()
    return {
        "ok": result.error is None,
        "proof": str(result.proof) if result.proof else None,
        "out_dir": str(options.out_dir),
        **result.as_dict(),
    }


@mcp.tool()
def capture_code_image(
    file: str,
    from_line: int = 1,
    to_line: int | None = None,
    lines: str | None = None,
    output_dir: str | None = None,
    keep_window: bool = False,
    extensions_dir: str | None = None,
    theme: str | None = None,
    font_size: int | None = None,
    show_line_numbers: bool = True,
    show_minimap: bool = True,
    strict: bool = False,
) -> dict:
    """Capture a long screenshot of a code file in an isolated VS Code window.

    Opens the file in a throwaway VS Code profile with a devtools port, scrolls
    the editor viewport by viewport, and stitches the frames into one tall PNG.
    The window is closed afterwards unless ``keep_window`` is true.

    Args:
        file: absolute path of the file to capture.
        from_line: first line to include (1-based).
        to_line: last line to include; omit to capture to the end of the file.
        lines: several ranges captured into a single image, e.g.
            "10-40,80-120,150-". Overrides ``from_line``/``to_line``. Use this
            to capture only the key parts of a file instead of everything.
        output_dir: directory for frames, proof.png and run.json.
        keep_window: leave the VS Code window open for inspection.
        extensions_dir: reuse an existing extensions directory (e.g.
            "C:/Users/me/.vscode/extensions") instead of starting without
            extensions; language servers may draw diagnostics unless
            "editor.renderValidationDecorations" is off (the default profile
            already sets that).
        theme: colour theme for the capture window, e.g. "Default Light+".
        font_size: editor font size in the capture window.
        show_line_numbers: include the line-number gutter.
        show_minimap: keep the minimap visible in the window (it is cropped out
            of the image either way).
        strict: fail the run when coverage, seams or heights do not verify.

    Returns:
        A summary with the proof path, per-region and per-frame metadata, stitch
        geometry and verification flags (coverage, black-frame check, seam
        agreement).
    """
    target = Path(file).expanduser().resolve()
    if not target.is_file():
        return {"ok": False, "error": f"file not found: {target}"}
    regions = None
    if lines:
        try:
            regions = parse_regions(lines)
        except ValueError as exc:
            return {"ok": False, "error": f"invalid lines specification: {exc}"}
    stamp = time.strftime("%Y%m%dT%H%M%S")
    out_dir = Path(output_dir).expanduser().resolve() if output_dir else (
        DEFAULT_OUTPUT_ROOT / stamp
    ).resolve()
    options = CaptureOptions(
        file=target,
        out_dir=out_dir,
        from_line=max(1, int(from_line)),
        to_line=int(to_line) if to_line else None,
        regions=regions,
        profile_dir=DEFAULT_PROFILE,
        extensions_dir=extensions_dir,
        keep_window=bool(keep_window),
        theme=theme,
        font_size=int(font_size) if font_size else None,
        line_numbers=bool(show_line_numbers),
        minimap=bool(show_minimap),
        strict=bool(strict),
    )
    return _capture(options)


@mcp.tool()
def restitch_capture(out_dir: str) -> dict:
    """Rebuild proof.png from the frames of a previous capture.

    Useful when the frames are fine but the stitch settings changed, or when the
    proof needs regenerating without touching the editor again.

    Args:
        out_dir: directory containing run.json and frame_XX.png files.

    Returns:
        A summary with the new proof path and geometry.
    """
    from .vscode import restitch_directory

    directory = Path(out_dir).expanduser().resolve()
    return restitch_directory(directory)


@mcp.tool()
def capture_environment() -> dict:
    """Report what the capture pipeline needs, before attempting a capture.

    Returns the resolved VS Code executable, the profile directory used for
    throwaway windows, and whether the profile is already initialised.
    """
    from .vscode import find_code_exe

    info: dict = {
        "profile_dir": str(DEFAULT_PROFILE),
        "profile_initialised": (DEFAULT_PROFILE / "User" / "settings.json").is_file(),
    }
    try:
        info["code_exe"] = find_code_exe()
    except FileNotFoundError as exc:
        info["code_exe"] = None
        info["error"] = str(exc)
    return info


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
