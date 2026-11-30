"""longshot: long screenshots of code editors, exposed as an MCP tool."""

from .vscode import CaptureOptions, CaptureResult, VSCodeCapture, restitch_directory

__all__ = [
    "CaptureOptions",
    "CaptureResult",
    "VSCodeCapture",
    "restitch_directory",
]
__version__ = "0.1.0"
