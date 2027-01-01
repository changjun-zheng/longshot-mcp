"""Command line entry point: ``capture`` / ``search`` / ``serve`` / ``restitch`` / ``verify``."""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections.abc import Callable
from pathlib import Path

from . import __version__
from .project import search_project
from .vscode import (
    DEFAULT_PROFILE,
    CaptureOptions,
    VSCodeCapture,
    close_instance,
    parse_regions,
    parse_window_size,
    restitch_directory,
    verify_capture_directory,
)


def _default_out_dir() -> Path:
    stamp = time.strftime("%Y%m%dT%H%M%S")
    return Path("artifacts") / "longshot" / stamp


def cmd_capture(args: argparse.Namespace) -> int:
    try:
        parse_window_size(args.window_size)
        regions = parse_regions(args.lines) if args.lines else None
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    if args.from_line < 1:
        print("--from-line must be at least 1", file=sys.stderr)
        return 2
    if args.to_line is not None and args.to_line < args.from_line:
        print(
            f"--to-line {args.to_line} is before --from-line {args.from_line}",
            file=sys.stderr,
        )
        return 2
    project_dir = None
    if args.project:
        project_dir = Path(args.project).resolve()
        if not project_dir.is_dir():
            print(f"--project directory not found: {project_dir}", file=sys.stderr)
            return 2
    window_size = args.window_size
    options = CaptureOptions(
        file=Path(args.file).resolve(),
        out_dir=Path(args.out).resolve() if args.out else _default_out_dir().resolve(),
        from_line=args.from_line,
        to_line=args.to_line,
        regions=regions,
        project_dir=project_dir,
        profile_dir=Path(args.profile).resolve() if args.profile else DEFAULT_PROFILE,
        port=args.port,
        code_exe=args.code_exe,
        extensions_dir=args.extensions_dir,
        use_daily_setup=args.use_daily_setup,
        keep_window=args.keep_window,
        settle=args.settle,
        max_frames=args.max_frames,
        overlap_css=args.overlap,
        theme=args.theme,
        font_size=args.font_size,
        line_numbers=args.line_numbers,
        minimap=args.minimap,
        window_size=window_size,
        strict=args.strict,
    )
    try:
        result = VSCodeCapture(options).run()
    except KeyboardInterrupt:
        # Ctrl+C must not leave a capture window behind.
        close_instance(options.profile_dir)
        print(json.dumps({"ok": False, "error": "interrupted"}, ensure_ascii=False))
        return 130
    payload = {
        "ok": result.error is None,
        "proof": str(result.proof) if result.proof else None,
        "out_dir": str(options.out_dir),
        **result.as_dict(),
    }
    print(json.dumps(payload, indent=2, ensure_ascii=False))
    return 0 if result.error is None else 1


def _run_directory_command(
    args: argparse.Namespace, operation: Callable[[Path], dict]
) -> int:
    directory = Path(args.out_dir).resolve()
    try:
        result = operation(directory)
    except Exception as exc:  # offline helpers report failures, never tracebacks
        result = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0 if result.get("ok") else 1


def cmd_restitch(args: argparse.Namespace) -> int:
    return _run_directory_command(args, restitch_directory)


def cmd_verify(args: argparse.Namespace) -> int:
    return _run_directory_command(args, verify_capture_directory)


def cmd_search(args: argparse.Namespace) -> int:
    try:
        result = search_project(
            args.project_dir,
            args.query,
            file_pattern=args.file_pattern,
            max_results=args.max_results,
            context_lines=args.context,
            case_sensitive=args.case_sensitive,
        )
    except Exception as exc:  # offline helpers report failures, never tracebacks
        result = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0 if result.get("ok") else 1


def cmd_serve(_: argparse.Namespace) -> int:
    from .server import main as serve

    serve()
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="longshot", description=__doc__)
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {__version__}"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    capture = sub.add_parser("capture", help="capture a long screenshot of a file in VS Code")
    capture.add_argument("file", help="file to capture (opened in an isolated VS Code window)")
    capture.add_argument("--from-line", type=int, default=1, help="first line to include")
    capture.add_argument("--to-line", type=int, default=None, help="last line to include")
    capture.add_argument(
        "--lines",
        default=None,
        help="several ranges in one image, e.g. \"10-40,80-120,150-\" "
        "(overrides --from-line/--to-line)",
    )
    capture.add_argument("--out", help="output directory (default: artifacts/longshot/<timestamp>)")
    capture.add_argument(
        "--project",
        default=None,
        help="project folder to open as the VS Code workspace around the file "
        "(the editor sidebar is collapsed automatically)",
    )
    capture.add_argument("--profile", help=f"VS Code profile dir (default: {DEFAULT_PROFILE})")
    capture.add_argument(
        "--port", type=int, default=None, help="devtools port (default: first free 9334+)"
    )
    capture.add_argument("--code-exe", default=None, help="path to Code.exe")
    capture.add_argument(
        "--extensions-dir",
        default=None,
        help="reuse an extensions directory instead of --disable-extensions "
        "(e.g. %%USERPROFILE%%\\.vscode\\extensions)",
    )
    capture.add_argument(
        "--use-daily-setup",
        action="store_true",
        help="auto-detect your daily VS Code extensions directory and read your "
        "theme/font size from settings.json while keeping the isolated throwaway "
        "profile (account login is not shared; explicit options override)",
    )
    capture.add_argument("--keep-window", action="store_true", help="leave the window open")
    capture.add_argument(
        "--settle", type=float, default=0.4, help="seconds to wait before each frame"
    )
    capture.add_argument("--max-frames", type=int, default=200)
    capture.add_argument("--overlap", type=int, default=80, help="CSS px of overlap between frames")
    capture.add_argument("--theme", default=None, help='colour theme, e.g. "Default Light+"')
    capture.add_argument("--font-size", type=int, default=None, help="editor font size")
    capture.add_argument(
        "--line-numbers",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="include the line-number gutter (default: on)",
    )
    capture.add_argument(
        "--minimap",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="keep the minimap in the window (it is still cropped out of the image)",
    )
    capture.add_argument(
        "--window-size",
        default=None,
        help=f"capture window size, e.g. 1400x900; defaults to "
        f"{1200}x{800} so widths are reproducible, 'none' lets VS Code decide",
    )
    capture.add_argument(
        "--strict",
        action="store_true",
        help="fail the run when coverage, seams or heights do not verify",
    )
    capture.set_defaults(func=cmd_capture)

    search = sub.add_parser(
        "search",
        help="search a project's source files for text and report line numbers",
    )
    search.add_argument("project_dir", help="project root directory to search (read-only)")
    search.add_argument("query", help="literal text to find, e.g. a class or method name")
    search.add_argument(
        "--file-pattern",
        default=None,
        help='comma-separated glob filter, e.g. "*.java,*.kt"',
    )
    search.add_argument("--max-results", type=int, default=50)
    search.add_argument(
        "--context", type=int, default=2, help="context lines before/after each match"
    )
    search.add_argument("--case-sensitive", action="store_true")
    search.set_defaults(func=cmd_search)

    restitch = sub.add_parser(
        "restitch",
        help="rebuild proof.png and overlaps from a saved capture's frames",
    )
    restitch.add_argument("out_dir", help="capture output directory containing run.json")
    restitch.set_defaults(func=cmd_restitch)

    verify = sub.add_parser(
        "verify",
        help="audit a saved capture directory without opening VS Code",
    )
    verify.add_argument("out_dir", help="capture output directory containing run.json")
    verify.set_defaults(func=cmd_verify)

    serve = sub.add_parser("serve", help="run the MCP server on stdio")
    serve.set_defaults(func=cmd_serve)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
