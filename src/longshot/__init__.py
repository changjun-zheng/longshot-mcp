"""longshot: long screenshots of code editors, exposed as an MCP tool."""

from .daily import detect_daily_setup
from .project import read_project_lines, search_project
from .vscode import (
    CaptureOptions,
    CaptureResult,
    VSCodeCapture,
    restitch_directory,
    verify_capture_directory,
)

__all__ = [
    "CaptureOptions",
    "CaptureResult",
    "VSCodeCapture",
    "detect_daily_setup",
    "restitch_directory",
    "read_project_lines",
    "search_project",
    "verify_capture_directory",
]
__version__ = "0.4.0"
