"""MCP server exposing the long-screenshot pipeline as tools.

Run with ``longshot serve`` (stdio transport). Every capture is local: the
image never leaves the machine, and the tool only reads the file it is asked
to open.
"""

from __future__ import annotations

import asyncio
import queue
import time
from contextlib import suppress
from pathlib import Path

from mcp.server.mcpserver import Context, MCPServer

from . import __version__
from .vscode import (
    DEFAULT_PROFILE,
    AbortToken,
    CaptureOptions,
    VSCodeCapture,
    parse_regions,
    parse_window_size,
)

mcp = MCPServer("longshot", version=__version__)

# MCP clients start the server from an arbitrary working directory, so captures
# must not default to a relative path. The CLI keeps its project-local default.
MCP_OUTPUT_ROOT = Path.home() / ".longshot" / "captures"


def _capture(options: CaptureOptions) -> dict:
    result = VSCodeCapture(options).run()
    return {
        "ok": result.error is None,
        "proof": str(result.proof) if result.proof else None,
        "out_dir": str(options.out_dir),
        **result.as_dict(),
    }


async def _drain_progress(events: queue.SimpleQueue, ctx: Context) -> None:
    while True:
        try:
            event = events.get_nowait()
        except queue.Empty:
            return
        with suppress(Exception):
            await ctx.report_progress(event["progress"], None, event.get("message"))


async def _run_capture(
    options: CaptureOptions, token: AbortToken, events: queue.SimpleQueue, ctx: Context
) -> dict:
    """Run the blocking capture in a worker thread, forwarding progress."""
    loop = asyncio.get_running_loop()
    future = loop.run_in_executor(None, _capture, options)
    try:
        while True:
            done, _ = await asyncio.wait({future}, timeout=0.25)
            await _drain_progress(events, ctx)
            if done:
                return future.result()
    except asyncio.CancelledError:
        # The client cancelled: tell the capture to stop between frames and
        # let it close its own window; the next call gets a fresh port.
        token.abort()
        raise


@mcp.tool()
async def capture_code_image(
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
    window_size: str | None = None,
    strict: bool = False,
    ctx: Context | None = None,  # injected by the server, not part of the schema
) -> dict:
    """Capture a long screenshot of a code file in an isolated VS Code window.

    Opens the file in a throwaway VS Code profile with a devtools port, scrolls
    the editor viewport by viewport, and stitches the frames into one tall PNG.
    The window is closed afterwards unless ``keep_window`` is true.

    Progress is reported per captured frame, and cancelling the request stops the
    capture between frames (the window is closed either way).

    Args:
        file: absolute path of the file to capture.
        from_line: first line to include (1-based).
        to_line: last line to include; omit to capture to the end of the file.
        lines: several ranges captured into a single image, e.g.
            "10-40,80-120,150-". Overrides ``from_line``/``to_line``. Use this
            to capture only the key parts of a file instead of everything.
        output_dir: directory for frames, proof.png and run.json; defaults to
            ~/.longshot/captures/<timestamp> so the server can run from any
            working directory.
        keep_window: leave the VS Code window open for inspection.
        extensions_dir: reuse an existing extensions directory (e.g.
            "C:/Users/<user>/.vscode/extensions") instead of starting without
            extensions; language servers may draw diagnostics unless
            "editor.renderValidationDecorations" is off (the default profile
            already sets that).
        theme: colour theme for the capture window, e.g. "Default Light+".
        font_size: editor font size in the capture window.
        show_line_numbers: include the line-number gutter.
        show_minimap: keep the minimap visible in the window (it is cropped out
            of the image either way).
        window_size: capture window size such as "1400x900"; defaults to
            1200x800 so image widths are reproducible, "none" lets VS Code
            decide.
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
    try:
        parse_window_size(window_size)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    stamp = time.strftime("%Y%m%dT%H%M%S")
    out_dir = Path(output_dir).expanduser().resolve() if output_dir else (
        MCP_OUTPUT_ROOT / stamp
    ).resolve()
    token = AbortToken()
    events: queue.SimpleQueue = queue.SimpleQueue()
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
        window_size=window_size,
        strict=bool(strict),
        abort=token,
        on_progress=events.put,
    )
    if ctx is None:
        # Called outside a request (e.g. from a test): run it synchronously.
        return _capture(options)
    return await _run_capture(options, token, events, ctx)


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
