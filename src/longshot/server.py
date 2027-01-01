"""MCP server exposing the long-screenshot pipeline as tools.

Run with ``longshot serve`` (stdio transport). Every operation is local: the
image never leaves the machine, and tools only read the files or project
folders they are asked to inspect.
"""

from __future__ import annotations

import asyncio
import queue
import time
from contextlib import suppress
from pathlib import Path
from typing import Annotated

from mcp.server.mcpserver import Context, MCPServer
from pydantic import Field

from . import __version__
from .project import read_project_lines, search_project
from .vscode import (
    DEFAULT_PROFILE,
    AbortToken,
    CaptureOptions,
    VSCodeCapture,
    parse_regions,
    parse_window_size,
    restitch_directory,
    verify_capture_directory,
)

mcp = MCPServer(
    "longshot",
    version=__version__,
    title="Longshot",
    description="Real-pixel long screenshots of code files from a local VS Code window.",
    instructions=(
        "longshot captures real-pixel long screenshots of source files with a local "
        "VS Code window. For an existing project, use search_project_code first to "
        "locate classes or methods and their 1-based line numbers, then "
        "read_project_file to inspect surrounding source lines when exact method "
        "boundaries are needed, and call capture_code_image with project_dir and "
        "lines to capture only the key code. "
        "Use capture_code_image to make a screenshot (strict=true "
        "fails the run when coverage or seams do not verify); pass project_dir to open "
        "a local project folder as the workspace around the file. Pass use_daily_setup=true "
        "to reuse the local user's daily VS Code extension directory and theme/font size "
        "from settings.json while still capturing in an isolated throwaway profile "
        "(account login is not shared). It returns the proof "
        "PNG path, covered lines, geometry and a problems list. Use restitch_capture "
        "to rebuild proof.png from an existing capture directory without reopening "
        "the editor, and verify_capture to audit a saved capture directory offline "
        "(frames, proof.png, layout and verification problems). Use "
        "capture_environment to check where VS Code was found."
    ),
)

# MCP clients start the server from an arbitrary working directory, so captures
# must not default to a relative path. The CLI keeps its project-local default.
MCP_OUTPUT_ROOT = Path.home() / ".longshot" / "captures"

# Every capture drives the same throwaway VS Code profile and its own debugging
# port, so two runs must never overlap: the second waits for the first to close.
_CAPTURE_LOCK = asyncio.Lock()


def _new_output_dir() -> Path:
    """Create a fresh timestamped capture directory under ``MCP_OUTPUT_ROOT``."""
    MCP_OUTPUT_ROOT.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%dT%H%M%S")
    for suffix in range(1, 1000):
        name = stamp if suffix == 1 else f"{stamp}-{suffix}"
        candidate = MCP_OUTPUT_ROOT / name
        try:
            candidate.mkdir()
        except FileExistsError:
            continue
        return candidate.resolve()
    raise RuntimeError(f"cannot allocate a capture directory under {MCP_OUTPUT_ROOT}")


def _capture(options: CaptureOptions) -> dict:
    result = VSCodeCapture(options).run()
    return {
        "ok": result.error is None,
        "proof": str(result.proof) if result.proof else None,
        "out_dir": str(options.out_dir),
        **result.as_dict(),
    }


def _compact(full: dict) -> dict:
    """Drop per-frame and seam detail so an agent gets a small, useful result."""
    verification = full.get("verification") or {}
    return {
        "ok": full.get("ok"),
        "error": full.get("error"),
        "proof": full.get("proof"),
        "out_dir": full.get("out_dir"),
        "frame_count": full.get("frame_count"),
        "size_px": verification.get("size_px"),
        "first_line": verification.get("first_line"),
        "last_line_in_image": verification.get("last_line_in_image"),
        "regions": verification.get("regions", []),
        "problems": verification.get("problems", []),
        "seams_verified": verification.get("seams_verified"),
        "all_frames_visible_content": verification.get("all_frames_visible_content"),
        "geometry": full.get("geometry") or {},
        "notes": full.get("notes", []),
        "aborted": full.get("aborted", False),
        "details_omitted": (
            "per-frame and seam details are saved in run.json; "
            "pass include_details=true to get them inline"
        ),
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
        # Hold the capture lock until the worker has actually closed its
        # window, otherwise the queued call would collide with it.
        with suppress(Exception):
            await asyncio.wait_for(asyncio.shield(future), timeout=30)
        raise


@mcp.tool()
async def capture_code_image(
    file: Annotated[
        str, Field(description="Absolute path of the code file to capture.")
    ],
    from_line: Annotated[
        int, Field(description="First line to include (1-based). Ignored when lines is set.")
    ] = 1,
    to_line: Annotated[
        int | None,
        Field(description="Last line to include; omit to capture to the end of the file."),
    ] = None,
    lines: Annotated[
        str | None,
        Field(
            description=(
                'Several ranges captured into one image, e.g. "10-40,80-120,150-". '
                "Overrides from_line/to_line; use it to capture only key parts of a file."
            )
        ),
    ] = None,
    project_dir: Annotated[
        str | None,
        Field(
            description=(
                "Optional local project folder to open as the VS Code workspace around "
                "the file (e.g. the homework project root). The sidebar is collapsed "
                "automatically so the captured editor keeps the full window width; "
                "run.json records project_dir."
            )
        ),
    ] = None,
    output_dir: Annotated[
        str | None,
        Field(
            description=(
                "Directory for frames, proof.png and run.json; defaults to "
                "~/.longshot/captures/<timestamp> so the server can run from any "
                "working directory."
            )
        ),
    ] = None,
    keep_window: Annotated[
        bool, Field(description="Leave the VS Code window open for inspection.")
    ] = False,
    extensions_dir: Annotated[
        str | None,
        Field(
            description=(
                "Reuse an existing extensions directory (e.g. "
                "C:/Users/<user>/.vscode/extensions) instead of starting without "
                "extensions; language servers may draw diagnostics unless "
                "editor.renderValidationDecorations is off (the default profile sets that)."
            )
        ),
    ] = None,
    theme: Annotated[
        str | None,
        Field(description='Colour theme for the capture window, e.g. "Default Light+".'),
    ] = None,
    use_daily_setup: Annotated[
        bool,
        Field(
            description=(
                "Reuse the local user's daily VS Code extensions directory and read "
                "theme/font size from their settings.json while keeping the isolated "
                "throwaway profile (account/login state is not shared). Explicit "
                "extensions_dir, theme and font_size override detected values."
            )
        ),
    ] = False,
    font_size: Annotated[
        int | None, Field(description="Editor font size in the capture window.")
    ] = None,
    show_line_numbers: Annotated[
        bool, Field(description="Include the line-number gutter.")
    ] = True,
    show_minimap: Annotated[
        bool,
        Field(
            description=(
                "Keep the minimap visible in the window "
                "(it is cropped out of the image either way)."
            )
        ),
    ] = True,
    window_size: Annotated[
        str | None,
        Field(
            description=(
                'Capture window size such as "1400x900"; defaults to 1200x800 so '
                'image widths are reproducible, "none" lets VS Code decide.'
            )
        ),
    ] = None,
    strict: Annotated[
        bool, Field(description="Fail the run when coverage, seams or heights do not verify.")
    ] = False,
    include_details: Annotated[
        bool,
        Field(
            description=(
                "Also return per-frame and per-seam records inline (large); they are "
                "always saved in run.json."
            )
        ),
    ] = False,
    ctx: Context | None = None,  # injected by the server, not part of the schema
) -> dict:
    """Capture a long screenshot of a code file in an isolated VS Code window.

    Opens the file in a throwaway VS Code profile with a devtools port, scrolls
    the editor viewport by viewport, and stitches the frames into one tall PNG.
    The window is closed afterwards unless ``keep_window`` is true.

    Progress is reported per captured frame, and cancelling the request stops the
    capture between frames (the window is closed either way). Calls are
    serialised because they share one capture profile.

    Returns a compact summary by default: ``ok``, ``proof`` (the PNG path),
    ``size_px``, covered lines, per-region coverage, ``problems`` (empty when
    everything verified), ``seams_verified`` and ``notes``. Pass
    ``include_details=true`` to also get the per-frame and per-seam records; the
    full record is always written to ``run.json`` in ``out_dir``. Pass
    ``project_dir`` to open the file inside its project workspace with the
    sidebar collapsed so the editor keeps full width, and ``use_daily_setup`` to
    reuse the local user's extensions and theme/font size in the throwaway
    profile without sharing their account login.
    """
    target = Path(file).expanduser().resolve()
    if not target.is_file():
        return {"ok": False, "error": f"file not found: {target}"}
    if from_line < 1:
        return {"ok": False, "error": "from_line must be at least 1"}
    if to_line is not None and to_line < from_line:
        return {"ok": False, "error": f"to_line {to_line} is before from_line {from_line}"}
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
    project_path = None
    if project_dir:
        project_path = Path(project_dir).expanduser().resolve()
        if not project_path.is_dir():
            return {"ok": False, "error": f"project directory not found: {project_path}"}
    out_dir = Path(output_dir).expanduser().resolve() if output_dir else _new_output_dir()
    token = AbortToken()
    events: queue.SimpleQueue = queue.SimpleQueue()
    options = CaptureOptions(
        file=target,
        out_dir=out_dir,
        from_line=int(from_line),
        to_line=int(to_line) if to_line else None,
        regions=regions,
        project_dir=project_path,
        profile_dir=DEFAULT_PROFILE,
        extensions_dir=extensions_dir,
        use_daily_setup=bool(use_daily_setup),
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
        full = _capture(options)
    else:
        async with _CAPTURE_LOCK:
            full = await _run_capture(options, token, events, ctx)
    return full if include_details else _compact(full)


@mcp.tool()
def search_project_code(
    project_dir: Annotated[
        str,
        Field(description="Local project root folder to search (read-only)."),
    ],
    query: Annotated[
        str,
        Field(
            description=(
                "Literal text to find, e.g. a class or method name like 'createOrder' "
                "or 'class OrderService'. Case-insensitive by default."
            )
        ),
    ],
    file_pattern: Annotated[
        str | None,
        Field(
            description=(
                "Optional comma-separated glob filter such as '*.java' or "
                "'**/*Service.java' to narrow the search."
            )
        ),
    ] = None,
    max_results: Annotated[
        int,
        Field(description="Maximum matches to return (clamped to 1..200)."),
    ] = 50,
    context_lines: Annotated[
        int,
        Field(description="Lines of context before and after each match (clamped to 0..5)."),
    ] = 2,
    case_sensitive: Annotated[
        bool,
        Field(description="Match case-sensitively when true."),
    ] = False,
) -> dict:
    """Find where relevant code lives in a local project before capturing it.

    Read-only literal search over source files (ignores .git, node_modules,
    target, build and other generated folders). Returns matches grouped by
    file with 1-based line numbers, surrounding context and absolute paths, so
    an agent can choose exact ranges and call ``capture_code_image`` with
    ``project_dir`` and ``lines``. Missing directories, empty queries and
    unreadable files yield a structured result instead of raising.
    """
    try:
        return search_project(
            project_dir,
            query,
            file_pattern=file_pattern,
            max_results=max_results,
            context_lines=context_lines,
            case_sensitive=case_sensitive,
        )
    except Exception as exc:  # noqa: BLE001 - report, never crash the session
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


@mcp.tool()
def read_project_file(
    project_dir: Annotated[
        str,
        Field(description="Project root folder that contains the file (read-only)."),
    ],
    file: Annotated[
        str,
        Field(
            description=(
                "Absolute path, or path relative to project_dir, of the text file "
                "to read (for example a file returned by search_project_code)."
            )
        ),
    ],
    start_line: Annotated[
        int,
        Field(description="First line to return (1-based)."),
    ] = 1,
    end_line: Annotated[
        int | None,
        Field(description="Last line to return (inclusive); omit to read until max_lines or EOF."),
    ] = None,
    max_lines: Annotated[
        int,
        Field(description="Maximum number of lines to return (clamped to 1..400)."),
    ] = 200,
) -> dict:
    """Read numbered lines from a source file inside a project before capturing.

    Lets an agent inspect exact method boundaries after ``search_project_code``
    and choose the ``lines`` ranges for ``capture_code_image`` without guessing.
    Read-only and restricted to files under ``project_dir``. Missing, binary,
    oversized or out-of-project files yield a structured ``ok: false`` result.
    """
    try:
        return read_project_lines(
            project_dir,
            file,
            start_line=int(start_line),
            end_line=int(end_line) if end_line is not None else None,
            max_lines=int(max_lines),
        )
    except Exception as exc:  # noqa: BLE001 - report, never crash the session
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


@mcp.tool()
def restitch_capture(
    out_dir: Annotated[
        str,
        Field(
            description="Directory containing run.json and frame_XX.png from an earlier capture."
        ),
    ],
) -> dict:
    """Rebuild proof.png from the frames of a previous capture.

    Useful when the frames are fine but the stitch settings changed, or when the
    proof needs regenerating without touching the editor again.

    Returns the new proof path and geometry, or ``{"ok": false, "error": ...}``
    when the directory is not a readable capture.
    """
    try:
        return restitch_directory(Path(out_dir).expanduser().resolve())
    except Exception as exc:  # noqa: BLE001 - report, never crash the session
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


@mcp.tool()
def verify_capture(
    out_dir: Annotated[
        str,
        Field(
            description=(
                "Saved capture directory containing run.json, frame_XX.png and proof.png."
            )
        ),
    ],
) -> dict:
    """Audit a saved capture directory offline, without opening VS Code.

    Checks that run.json parses, every recorded frame exists with its recorded
    pixel size, proof.png matches the recorded size, the layout height equals the
    sum of region heights plus gaps, and verification reports no problems.

    Returns ``{ok, directory, proof, checks, problems}`` where each entry in
    ``checks`` has a ``name``, ``ok`` and optional ``detail``. A missing or
    broken directory yields ``ok`` false instead of raising.
    """
    try:
        return verify_capture_directory(Path(out_dir).expanduser().resolve())
    except Exception as exc:  # noqa: BLE001 - report, never crash the session
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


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
