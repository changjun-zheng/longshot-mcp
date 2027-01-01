"""longshot: long screenshots of code editors, exposed as an MCP tool."""

from .project import search_project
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
    "restitch_directory",
    "search_project",
    "verify_capture_directory",
]
__version__ = "0.3.0"
