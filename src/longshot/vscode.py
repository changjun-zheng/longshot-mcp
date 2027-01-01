"""VS Code (Electron) capture engine.

Starts an isolated VS Code window with a devtools port, scrolls the Monaco
editor by assigning ``scrollTop`` (no synthetic input), captures every
viewport through CDP and stitches the frames into one image.

Monaco specifics this module relies on:

* its scrollable element reports a fake ~1.6e7 px height, so the real content
  height comes from ``.overflow-guard``;
* an assigned ``scrollTop`` is consumed as a delta and the DOM value is reset,
  so the position cannot be read back and scrolling is downward-only;
* the painted offset lives in ``.lines-content``'s inline ``top``.
"""

from __future__ import annotations

import io
import itertools
import json
import os
import socket
import string
import subprocess
import tempfile
import time
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass, field, replace
from pathlib import Path

import numpy as np
from PIL import Image

from .cdp import CDP, CDPError, capture_png, find_page_target
from .daily import detect_daily_setup
from .stitch import stitch_rgb, to_gray
from .verify import check_content, read_lines

DEFAULT_PROFILE = Path(tempfile.gettempdir()) / "longshot-mcp" / "profile"

# A fixed window keeps image widths reproducible; ``window_size="none"`` disables it.
# VS Code 1.151 dropped window.newWindowWidth/Height and reuses the geometry of
# the last window stored in the profile, so the size is applied to the real
# window after launch (see resize_window) instead of through settings.
DEFAULT_WINDOW_SIZE = (1200, 800)

# Settings that make screenshots stable and repeatable in a throwaway profile.
PROFILE_SETTINGS = {
    # A smooth-scrolling editor paints behind its own scroll state, which tears
    # the seams; this was the main source of misalignment in the spike.
    "editor.smoothScrolling": False,
    "editor.stickyScroll.enabled": False,
    "editor.renderValidationDecorations": "off",
    "editor.cursorBlinking": "solid",
    "editor.occurrencesHighlight": "off",
    "editor.selectionHighlight": False,
    "editor.codeLens": False,
    # Scrollbar overlays sit inside the captured clip and fade in only while
    # scrolling, which breaks pixel verification of the last frame seam.
    "editor.scrollbar.horizontal": "hidden",
    "editor.scrollbar.vertical": "hidden",
    # Hover tooltips from extensions (for example git blame popups) follow the
    # mouse over the editor and end up covering code in the middle of a run.
    "editor.hover.enabled": False,
    # A folded or wrapped line breaks the line = offset / lineHeight model the
    # capture relies on, and inlay hints / git decorations smuggle extra pixels
    # into lines when extensions are loaded.
    "editor.folding": False,
    "editor.wordWrap": "off",
    "editor.inlayHints.enabled": "off",
    "git.decorations.enabled": False,
    "git.blame.editorDecoration.enabled": False,
    # VS Code's built-in git hover provider checks only this key (not the
    # enabled key above), so without it a git blame popup can cover the editor.
    "git.blame.editorDecoration.disableHover": True,
    "scm.diffDecorations": "none",
    "workbench.startupEditor": "none",
    # VS Code 1.151 opens the Chat/Agents auxiliary bar by default in a
    # workspace, which shrinks the editor from ~1000 to ~530 CSS px. Hide it so
    # long code lines are not clipped in project captures.
    "workbench.secondarySideBar.defaultVisibility": "hidden",
    "security.workspace.trust.enabled": False,
    # Never let this profile start an update: a pending installer holds the
    # vscode-updating mutex and refuses to launch new windows.
    "update.mode": "none",
    "extensions.autoCheckUpdates": False,
    "extensions.autoUpdate": False,
    "telemetry.telemetryLevel": "off",
}

HELPER_JS = r"""
window.__longshot = (() => {
  function roots() {
    return Array.from(document.querySelectorAll('.monaco-editor')).filter(el => {
      const r = el.getBoundingClientRect();
      return r.width > 200 && r.height > 200;
    });
  }
  function root() {
    const list = roots();
    if (!list.length) return null;
    return list.reduce((best, el) => {
      const a = el.getBoundingClientRect(), b = best.getBoundingClientRect();
      return a.width * a.height > b.width * b.height ? el : best;
    });
  }
  function scroller() {
    const r = root();
    if (!r) return null;
    let node = r.querySelector('.view-lines');
    while (node) {
      if (node.scrollHeight > node.clientHeight + 20) return node;
      node = node.parentElement;
    }
    return null;
  }
  function remaining(r) {
    const guard = r.querySelector('.overflow-guard');
    return guard ? guard.scrollHeight : 0;
  }
  function clipOf(r) {
    const rr = r.getBoundingClientRect();
    let right = rr.right;
    const mini = r.querySelector('.minimap');
    if (mini) {
      const mr = mini.getBoundingClientRect();
      if (mr.width > 4) right = Math.min(right, mr.left);
    }
    return {x: rr.x, y: rr.y, width: right - rr.x, height: rr.height};
  }
  function renderOffset(r) {
    const lc = r.querySelector('.lines-content');
    if (!lc) return null;
    const value = parseFloat(lc.style.top);
    return Number.isFinite(value) ? -value : null;
  }
  // VS Code paints the gutter on a canvas, so line numbers are derived from
  // each rendered line's inline offset instead of reading the margin.
  function firstLineInfo(r, clip, lineHeight) {
    const lines = Array.from(r.querySelectorAll('.view-lines .view-line'));
    if (!lines.length) return null;
    let lh = lineHeight;
    if (!lh && lines.length > 1) {
      const first = parseFloat(lines[0].style.top);
      const second = parseFloat(lines[1].style.top);
      if (Number.isFinite(first) && Number.isFinite(second) && second > first) {
        lh = second - first;
      }
    }
    const top = parseFloat(lines[0].style.top);
    if (!lh || !Number.isFinite(top)) return null;
    return {
      firstNumber: Math.round(top / lh) + 1,
      topOffset: lines[0].getBoundingClientRect().top - clip.y,
      lineHeight: lh
    };
  }
  // The last rendered line still inside the viewport, derived from its inline
  // offset so it works with the line-number gutter hidden.
  function lastVisibleLine(r, clip, lineHeight) {
    const lines = Array.from(r.querySelectorAll('.view-lines .view-line'));
    let best = null;
    for (const el of lines) {
      const rect = el.getBoundingClientRect();
      if (rect.top < clip.y + clip.height - 1) best = el;
    }
    if (!best || !lineHeight) return null;
    const top = parseFloat(best.style.top);
    return {
      number: Number.isFinite(top) ? Math.round(top / lineHeight) + 1 : null,
      text: best.textContent ? best.textContent.slice(0, 400) : ''
    };
  }
  function probe() {
    const r = root();
    if (!r) return {ok: false, reason: 'no .monaco-editor'};
    const s = scroller();
    if (!s) return {ok: false, reason: 'no scroll container'};
    const line = r.querySelector('.view-line');
    const clip = clipOf(r);
    return {
      ok: true,
      remaining: remaining(r),
      clientHeight: s.clientHeight,
      clip: clip,
      renderOffset: renderOffset(r),
      firstLineInfo: firstLineInfo(r, clip, line ? line.getBoundingClientRect().height : null),
      lastLine: lastVisibleLine(r, clip, line ? line.getBoundingClientRect().height : null),
      hasSticky: !!r.querySelector('.sticky-widget'),
      lineHeight: line ? line.getBoundingClientRect().height : null,
      firstLine: line && line.textContent ? line.textContent.slice(0, 400) : '',
      dpr: window.devicePixelRatio,
      visibility: document.visibilityState,
      viewport: {
        width: window.innerWidth,
        height: window.innerHeight,
        outerWidth: window.outerWidth,
        outerHeight: window.outerHeight
      },
      editorCount: roots().length
    };
  }
  async function scrollStep(step) {
    const r = root();
    const s = scroller();
    if (!r || !s) return {ok: false};
    const before = remaining(r);
    s.scrollTop = step;
    let after = before;
    for (let i = 0; i < 30; i++) {
      await new Promise(res => setTimeout(res, 40));
      after = remaining(r);
      if (after !== before) break;
    }
    await new Promise(res => setTimeout(res, 120));
    return {ok: true, remaining: remaining(r), applied: before - remaining(r)};
  }
  function hideOverlays() {
    const selectors = [
      '.monaco-editor .sticky-widget',
      '.notifications-toasts',
      '.notification-toast',
      '.notification-list-item',
      '.notifications-center'
    ];
    let hidden = 0;
    selectors.forEach(selector => {
      document.querySelectorAll(selector).forEach(el => {
        el.style.display = 'none';
        hidden += 1;
      });
    });
    return hidden;
  }
  return {probe, scrollStep, hideOverlays};
})();
'ok'
"""

PROBE_FN = "function () { return this.probe(); }"
SCROLL_FN = "async function (v) { return await this.scrollStep(v); }"
HIDE_FN = "function () { return this.hideOverlays(); }"
SIDEBAR_VISIBLE_JS = r"""(() => {
  const el = document.querySelector('.monaco-workbench .part.sidebar');
  if (!el) return false;
  const rect = el.getBoundingClientRect();
  const style = getComputedStyle(el);
  return rect.width > 4 && rect.height > 4
    && style.display !== 'none' && style.visibility !== 'hidden';
})()"""
TOGGLE_SIDEBAR_JS = r"""(() => {
  const selectors = [
    '.monaco-workbench .part.titlebar a.action-label.codicon-panel-left',
    '.monaco-workbench .titlebar a.action-label.codicon-panel-left',
  ];
  for (const selector of selectors) {
    const el = document.querySelector(selector);
    if (el) { el.click(); return true; }
  }
  const candidates = [...document.querySelectorAll('.monaco-workbench a.action-label')];
  const match = candidates.find(el => {
    const label = el.getAttribute('aria-label') || '';
    const cls = String(el.className || '');
    return cls.includes('codicon-panel-left')
      || label.includes('Ctrl+B')
      || /主侧栏|Primary Side Bar/i.test(label);
  });
  if (!match) return false;
  match.click();
  return true;
})()"""


class CaptureAborted(RuntimeError):
    """Raised when the caller asked to stop a running capture."""


class AbortToken:
    """Cooperative cancellation flag shared with the caller.

    The capture checks it between frames; aborting it makes the run close its
    window and report ``aborted`` instead of a half-written proof.
    """

    def __init__(self) -> None:
        self._aborted = False

    def abort(self) -> None:
        self._aborted = True

    @property
    def aborted(self) -> bool:
        return self._aborted


@dataclass
class CaptureOptions:
    file: Path
    out_dir: Path
    from_line: int = 1
    to_line: int | None = None
    regions: list[tuple[int, int | None]] | None = None
    # Optional project folder opened as the VS Code workspace around the file.
    project_dir: Path | None = None
    profile_dir: Path = DEFAULT_PROFILE
    port: int | None = None
    code_exe: str | None = None
    extensions_dir: str | None = None
    # Reuse daily VS Code extension files and theme/font size; explicit values win.
    use_daily_setup: bool = False
    keep_window: bool = False
    settle: float = 0.4
    max_frames: int = 200
    overlap_css: int = 80
    ready_timeout: float = 90.0
    # Presentation options; they only affect the throwaway profile.
    theme: str | None = None
    font_size: int | None = None
    line_numbers: bool = True
    minimap: bool = True
    window_size: str | None = None
    strict: bool = False
    # Cooperative cancellation and progress reporting for long-running callers.
    abort: AbortToken | None = None
    on_progress: Callable[[dict], None] | None = None


def settings_overrides(options: CaptureOptions) -> dict:
    """Translate presentation options into VS Code settings for this run.

    The window size is not a setting: VS Code 1.151 removed
    ``window.newWindowWidth``/``Height`` and otherwise restores the previous
    window geometry from the profile, so the window is resized after launch by
    :func:`resize_window` instead.
    """
    overrides: dict = {}
    if options.theme:
        overrides["workbench.colorTheme"] = options.theme
    if options.font_size:
        overrides["editor.fontSize"] = int(options.font_size)
    if not options.line_numbers:
        overrides["editor.lineNumbers"] = "off"
    if not options.minimap:
        overrides["editor.minimap.enabled"] = False
    return overrides


def parse_window_size(value: str | tuple[int, int] | None) -> tuple[int, int] | None:
    """Resolve ``None``/``auto`` to the default size, ``none``/``off`` to nothing.

    Returns the outer window size in CSS pixels, or ``None`` when the window
    size should be left to VS Code.
    """
    if isinstance(value, tuple):
        return value
    text = (value or "auto").strip().lower()
    if text in ("none", "off", "editor", "vs-code"):
        return None
    if text in ("auto", "default", ""):
        return DEFAULT_WINDOW_SIZE
    try:
        width, height = (int(part) for part in text.replace("×", "x").split("x"))
    except ValueError as exc:
        raise ValueError(f"invalid window size {value!r}; expected WxH") from exc
    if width < 400 or height < 300:
        raise ValueError(f"window size {value!r} is too small to capture code")
    return (width, height)


def parse_regions(spec: str) -> list[tuple[int, int | None]]:
    """Parse ``"10-40,80-120,150-"`` into ascending, non-overlapping regions.

    A region may be a single line (``42``), a closed range (``10-40``) or an
    open range to the end of the file (``150-``).
    """
    regions: list[tuple[int, int | None]] = []
    for chunk in spec.split(","):
        chunk = chunk.strip()
        if not chunk:
            continue
        if "-" in chunk:
            start_text, end_text = chunk.split("-", 1)
            start = int(start_text.strip())
            end = int(end_text.strip()) if end_text.strip() else None
        else:
            start = end = int(chunk)
        if start < 1:
            raise ValueError(f"invalid line number in {chunk!r}")
        if end is not None and end < start:
            raise ValueError(f"region {chunk!r} ends before it starts")
        regions.append((start, end))
    if not regions:
        raise ValueError("empty region specification")
    for previous, current in itertools.pairwise(regions):
        previous_end = previous[1] if previous[1] is not None else 2**31
        if current[0] <= previous_end:
            raise ValueError("regions must be ascending and non-overlapping")
    return regions


@dataclass
class CaptureResult:
    proof: Path | None = None
    frames: list[dict] = field(default_factory=list)
    overlaps: list[dict] = field(default_factory=list)
    geometry: dict = field(default_factory=dict)
    verification: dict = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    error: str | None = None
    aborted: bool = False

    def as_dict(self) -> dict:
        return {
            "proof": str(self.proof) if self.proof else None,
            "frame_count": len(self.frames),
            "frames": self.frames,
            "overlaps": self.overlaps,
            "geometry": self.geometry,
            "verification": self.verification,
            "notes": self.notes,
            "error": self.error,
            "aborted": self.aborted,
        }


def find_code_exe(explicit: str | None = None) -> str:
    local_appdata = os.environ.get("LOCALAPPDATA", "")
    program_files = os.environ.get("PROGRAMFILES", "")
    candidates = [
        explicit,
        os.environ.get("LONGSHOT_CODE_EXE"),
        str(Path(local_appdata) / "Programs/Microsoft VS Code/Code.exe"),
        str(Path(program_files) / "Microsoft VS Code/Code.exe"),
    ]
    # VS Code may live on a non-system drive (e.g. D:\Users\<name>\AppData\...).
    user = os.environ.get("USERNAME", "")
    for drive in string.ascii_uppercase:
        if user and Path(f"{drive}:/").exists():
            candidates.append(
                f"{drive}:/Users/{user}/AppData/Local/Programs/Microsoft VS Code/Code.exe"
            )
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return str(candidate)
    raise FileNotFoundError(
        "VS Code executable not found; pass --code-exe or set LONGSHOT_CODE_EXE"
    )


def pick_free_port(preferred: int | None = None, span: range = range(9334, 9360)) -> int:
    def free(port: int) -> bool:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            return sock.connect_ex(("127.0.0.1", port)) != 0

    if preferred:
        if not free(preferred):
            raise RuntimeError(f"port {preferred} is already in use")
        return preferred
    for port in span:
        if free(port):
            return port
    raise RuntimeError("no free port in range for the devtools endpoint")


def write_profile_settings(profile_dir: Path, overrides: dict | None = None) -> Path:
    """Merge the capture settings (and any per-run overrides) into the profile."""
    user_dir = profile_dir / "User"
    user_dir.mkdir(parents=True, exist_ok=True)
    settings_path = user_dir / "settings.json"
    current: dict = {}
    if settings_path.exists():
        try:
            current = json.loads(settings_path.read_text(encoding="utf-8") or "{}")
        except json.JSONDecodeError:
            current = {}
    current.update(PROFILE_SETTINGS)
    if overrides:
        current.update({key: value for key, value in overrides.items() if value is not None})
    settings_path.write_text(json.dumps(current, indent=4) + "\n", encoding="utf-8")
    return settings_path


def _tree_pids(profile_dir: Path) -> list[int]:
    """PIDs of our own VS Code instance (matched by --user-data-dir)."""
    try:
        import psutil
    except ImportError:  # pragma: no cover - psutil is a declared dependency
        return []
    marker = str(profile_dir).lower()
    pids = []
    for proc in psutil.process_iter(["pid", "name", "cmdline"]):
        try:
            if (proc.info["name"] or "").lower() != "code.exe":
                continue
            cmdline = " ".join(proc.info["cmdline"] or []).lower()
            if marker in cmdline:
                pids.append(proc.info["pid"])
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return pids


def close_instance(profile_dir: Path, proc: subprocess.Popen | None = None) -> None:
    try:
        import psutil
    except ImportError:  # pragma: no cover
        if proc:
            proc.kill()
        return
    pids = _tree_pids(profile_dir)
    for pid in pids:
        try:
            psutil.Process(pid).terminate()
        except psutil.Error:
            continue
    deadline = time.time() + 10
    while time.time() < deadline and _tree_pids(profile_dir):
        time.sleep(0.3)
    for pid in _tree_pids(profile_dir):
        try:
            psutil.Process(pid).kill()
        except psutil.Error:
            continue


def _capture_window_hwnd(profile_dir: Path) -> int | None:
    """Return the HWND of the visible top-level window owned by our instance."""
    if os.name != "nt":
        return None
    import ctypes
    from ctypes import wintypes

    pids = set(_tree_pids(profile_dir))
    if not pids:
        return None
    user32 = ctypes.windll.user32
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    found: list[tuple[int, int]] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(hwnd, _):
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if (
            pid.value in pids
            and user32.IsWindowVisible(hwnd)
            and user32.GetWindowTextLengthW(hwnd) > 0
        ):
            rect = wintypes.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(rect))
            area = (rect.right - rect.left) * (rect.bottom - rect.top)
            found.append((area, int(hwnd)))
        return True

    user32.EnumWindows(visit, 0)
    if not found:
        return None
    return max(found)[1]


def resize_window(profile_dir: Path, width: int, height: int) -> dict:
    """Resize the capture window to ``width`` x ``height`` CSS pixels.

    Electron follows the window size it saved in the profile, and VS Code no
    longer has a setting for the size of a new window, so the real window is
    resized through the Win32 API once it is up. Returns a small report:
    ``{"applied": bool, "requested_css": [...], "actual_css": [...] | None,
    "reason": str}``.
    """
    report: dict = {
        "applied": False,
        "requested_css": [int(width), int(height)],
        "actual_css": None,
        "reason": "",
    }
    if os.name != "nt":
        report["reason"] = "window resizing is only implemented on Windows"
        return report
    import ctypes
    from ctypes import wintypes

    hwnd = _capture_window_hwnd(profile_dir)
    if hwnd is None:
        report["reason"] = "capture window not found"
        return report

    user32 = ctypes.windll.user32
    # Work in physical pixels on this thread and convert the CSS size with the
    # window's DPI, so the result is the same on scaled displays.
    set_awareness = getattr(user32, "SetThreadDpiAwarenessContext", None)
    previous_context = None
    if set_awareness is not None:
        set_awareness.argtypes = [ctypes.c_void_p]
        set_awareness.restype = ctypes.c_void_p
        previous_context = set_awareness(ctypes.c_void_p(-4))  # PER_MONITOR_AWARE_V2
    try:
        scale = 1.0
        get_dpi = getattr(user32, "GetDpiForWindow", None)
        if get_dpi is not None:
            get_dpi.argtypes = [wintypes.HWND]
            get_dpi.restype = ctypes.c_uint
            dpi = int(get_dpi(hwnd) or 0)
            if dpi > 0:
                scale = dpi / 96.0

        user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        user32.SetWindowPos.argtypes = [
            wintypes.HWND,
            wintypes.HWND,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_uint,
        ]
        rect = wintypes.RECT()
        if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            report["reason"] = "GetWindowRect failed"
            return report
        target_w = int(round(width * scale))
        target_h = int(round(height * scale))
        SWP_NOZORDER = 0x0004
        SWP_NOACTIVATE = 0x0010
        ok = user32.SetWindowPos(
            hwnd, None, rect.left, rect.top, target_w, target_h, SWP_NOZORDER | SWP_NOACTIVATE
        )
        if not ok:
            report["reason"] = "SetWindowPos failed"
            return report
        after = wintypes.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(after))
        report.update(
            {
                "applied": True,
                "actual_css": [
                    round((after.right - after.left) / scale, 1),
                    round((after.bottom - after.top) / scale, 1),
                ],
                "dpi_scale": round(scale, 3),
            }
        )
        return report
    finally:
        if set_awareness is not None and previous_context:
            set_awareness(ctypes.c_void_p(previous_context))


def _format_clip(clip: dict) -> dict:
    return {key: round(float(clip[key]), 2) for key in ("x", "y", "width", "height")}


def render_position(state: dict, fallback_lh: float) -> float | None:
    """Current scroll offset of the editor content in CSS pixels."""
    rendered = state.get("renderOffset")
    if isinstance(rendered, (int, float)):
        return float(rendered)
    info = state.get("firstLineInfo") or {}
    number = info.get("firstNumber")
    if not number:
        return None
    line_height = info.get("lineHeight") or fallback_lh
    return (number - 1) * line_height - float(info.get("topOffset") or 0.0)


def content_height_from_probe(probe: dict, line_h: float) -> float:
    """Full height of the scrollable document, from a probe at any offset.

    ``remaining`` is measured from the viewport bottom to the end of the
    scroll range (overflow-guard.scrollHeight shrinks as the editor scrolls),
    so a window opened with ``--goto <line>`` starts already scrolled and
    reports less than the whole document. Adding the current offset back
    recovers the real height.
    """
    remaining = float(probe.get("remaining") or 0.0)
    offset = render_position(probe, line_h) or 0.0
    return remaining + max(0.0, offset)


def collect_problems(
    verification: dict, content: dict, region_meta: list[dict]
) -> list[str]:
    """List everything a strict run should treat as a failure."""
    problems: list[str] = []
    if content.get("line_numbers_continuous") is False:
        problems.append("line numbers are not continuous across frames")
    if content.get("text_matches") is False:
        problems.append("captured text does not match the file on disk")
    if not verification.get("all_frames_visible_content", True):
        problems.append("at least one frame looks blank (possible black capture)")
    if not verification.get("seams_verified", True):
        problems.append("at least one seam could not be pixel-verified")
    for meta in region_meta:
        region = meta.get("region")
        wanted = meta.get("to_line")
        covered = meta.get("covered_to_line")
        if meta.get("coverage_complete") is False:
            target = f"line {wanted}" if wanted else "the end of the file"
            where = f"line {covered}" if covered else "the last captured frame"
            problems.append(
                f"region {region} stopped at {where} before {target} "
                f"({meta.get('stop_reason', 'unknown')})"
            )
        elif wanted and covered is not None and covered < wanted:
            problems.append(f"coverage stopped at line {covered} < requested {wanted}")
        deviation = abs(float(meta.get("height_deviation_pct") or 0.0))
        if deviation > 0.5:
            problems.append(
                f"region {region} height deviates {meta.get('height_deviation_pct')}%"
            )
    return problems


def compose_piece(
    frames: list[np.ndarray],
    positions: list[float],
    client_h: float,
    line_h: float,
    start_px: float,
    end_px: float,
    text_end: float,
    region: int = 0,
) -> tuple[np.ndarray, list[dict], dict]:
    """Turn one region's frames into a single image.

    ``positions`` are CSS offsets relative to the first frame of the region (so
    the first frame sits at 0); ``start_px``, ``end_px`` and ``text_end`` use
    the same origin. Returns ``(canvas, overlaps, geometry)``.
    """
    if not frames:
        raise RuntimeError(f"region {region}: no frames captured")
    scale = frames[0].shape[0] / client_h
    target_end = min(end_px, text_end)

    if len(frames) == 1:
        # A range shorter than one viewport needs a crop, not a stitch.
        frame = frames[0]
        top = max(0, int(round(start_px * scale)))
        bottom = min(frame.shape[0], int(round(target_end * scale)))
        if bottom - top < 10:
            raise RuntimeError(f"region {region}: requested range is empty")
        canvas = frame[top:bottom]
        geometry = {
            "image_scale": round(scale, 3),
            "expected_proof_height_dev_px": bottom - top,
            "proof_height_px": int(canvas.shape[0]),
            "height_deviation_pct": 0.0,
        }
        return canvas, [], geometry

    canvas, overlaps, geometry = stitch_rgb(frames, positions, client_h, line_h, 0.0)
    # The last frame can overshoot the requested end when the file ends first.
    overshoot = int(round((positions[-1] + client_h - target_end) * scale))
    if overshoot > 0 and canvas.shape[0] - overshoot > 10:
        canvas = canvas[: canvas.shape[0] - overshoot]
        geometry["expected_proof_height_dev_px"] -= overshoot
        geometry["proof_height_px"] = int(canvas.shape[0])
        geometry["height_deviation_pct"] = round(
            100 * (canvas.shape[0] - geometry["expected_proof_height_dev_px"])
            / geometry["expected_proof_height_dev_px"], 2
        )
    for item in overlaps:
        item["region"] = region
    return canvas, overlaps, geometry


def combine_pieces(pieces: list[np.ndarray], gap_dev: int = 0) -> np.ndarray:
    """Stack region images vertically, leaving a blank gap between regions."""
    if len(pieces) == 1:
        return pieces[0]
    background = np.median(pieces[0][-8:].reshape(-1, 3), axis=0).astype(np.uint8)
    parts: list[np.ndarray] = []
    for index, piece in enumerate(pieces):
        if index and gap_dev > 0:
            parts.append(np.tile(background, (gap_dev, piece.shape[1], 1)).astype(np.uint8))
        parts.append(piece)
    return np.vstack(parts)


def _frame_content_position(frame: dict, content_h: float | None, line_h: float) -> float | None:
    """Recover a frame's absolute content offset (CSS px) from its run.json record.

    ``remaining_css`` is the editor's remaining scrollable height, which is the
    content height minus the current offset. Older records without it fall back
    to the first visible line number.
    """
    remaining = frame.get("remaining_css")
    if content_h is not None and isinstance(remaining, (int, float)):
        return float(content_h) - float(remaining)
    number = frame.get("first_number")
    if isinstance(number, (int, float)) and number > 0:
        return (float(number) - 1) * line_h
    return None


def _frame_image_path(meta: dict, directory: Path) -> Path:
    """Locate a frame image, falling back to its file name in ``directory``.

    ``run.json`` records absolute paths from the machine that produced the
    capture. Once a capture directory is moved or copied those paths no longer
    exist, so look for the same file name next to ``run.json`` instead.
    """
    recorded_text = str(meta.get("path") or "")
    recorded = Path(recorded_text)
    if recorded_text and recorded.is_file():
        return recorded
    name = recorded.name
    if name:
        local = directory / name
        if local.is_file():
            return local
    raise FileNotFoundError(f"frame image not found: {name or '(no path recorded)'}")


def restitch_directory(directory: Path) -> dict:
    """Rebuild proof.png in colour from the frames recorded in run.json."""
    record_path = directory / "run.json"
    if not record_path.is_file():
        return {"ok": False, "error": f"run.json not found in {directory}"}
    try:
        record = json.loads(record_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return {"ok": False, "error": f"cannot read run.json as JSON: {exc}"}
    if not isinstance(record, dict):
        return {"ok": False, "error": "run.json is not a JSON object"}
    frames_meta = record.get("frames") or []
    if not frames_meta:
        return {"ok": False, "error": "run.json records no frames"}
    geometry = record.get("geometry", {})
    options = record.get("options", {})

    client_h = geometry.get("client_height_css") or frames_meta[0].get("client_height")
    if not client_h:
        scale_hint = float(geometry.get("image_scale") or 1.0)
        client_h = frames_meta[0]["image"][1] / scale_hint
    client_h = float(client_h)
    line_h = float(geometry.get("line_height_css") or 19.0)
    content_h = geometry.get("content_height_css")
    content_h = float(content_h) if content_h is not None else None
    text_end = geometry.get("text_end_css")
    if text_end is not None:
        text_end = float(text_end)
    elif content_h is not None:
        text_end = content_h - client_h + line_h

    regions = options.get("regions") or geometry.get("regions_requested")
    if not regions:
        regions = [[options.get("from_line", 1), options.get("to_line")]]

    grouped: dict[int, list[dict]] = {}
    for meta in frames_meta:
        grouped.setdefault(int(meta.get("region", 0)), []).append(meta)

    pieces: list[np.ndarray] = []
    overlaps: list[dict] = []
    region_geoms: list[dict] = []
    region_sizes: list[dict] = []
    for region in sorted(grouped):
        group = grouped[region]
        images = []
        for meta in group:
            try:
                frame_path = _frame_image_path(meta, directory)
                with Image.open(frame_path) as frame_image:
                    images.append(np.asarray(frame_image.convert("RGB")))
            except (OSError, ValueError) as exc:
                return {
                    "ok": False,
                    "error": f"region {region}: cannot load frame: {exc}",
                }
        absolute = [_frame_content_position(meta, content_h, line_h) for meta in group]
        if absolute[0] is None:
            return {
                "ok": False,
                "error": f"region {region}: cannot locate the first frame in content coordinates",
            }
        base = absolute[0]
        positions = [pos - base if pos is not None else 0.0 for pos in absolute]
        bounds = list(regions[region]) if region < len(regions) else [1, None]
        start_line = int(bounds[0] or 1)
        end_line = bounds[1] if len(bounds) > 1 else None
        start_px = (start_line - 1) * line_h
        if end_line:
            end_px = float(end_line) * line_h
        elif text_end is not None:
            end_px = text_end
        else:
            end_px = start_px + positions[-1] + client_h
        region_text_end = text_end if text_end is not None else end_px
        piece, piece_overlaps, piece_geometry = compose_piece(
            images,
            positions,
            client_h,
            line_h,
            start_px - base,
            end_px - base,
            region_text_end - base,
            region,
        )
        pieces.append(piece)
        overlaps.extend(piece_overlaps)
        region_geoms.append(piece_geometry)
        region_sizes.append(
            {
                "region": region,
                "frames": len(group),
                "size_px": [int(piece.shape[1]), int(piece.shape[0])],
                "height_deviation_pct": piece_geometry.get("height_deviation_pct"),
            }
        )

    scale = region_geoms[0]["image_scale"]
    gap_dev = int(round(12 * scale)) if len(pieces) > 1 else 0
    canvas = combine_pieces(pieces, gap_dev)
    proof = directory / "proof.png"
    Image.fromarray(canvas.astype("uint8")).save(proof)

    proof_geometry: dict = {
        "image_scale": scale,
        "proof_height_px": int(canvas.shape[0]),
        "regions": region_sizes,
        "gap_dev_px": gap_dev,
    }
    if len(pieces) == 1:
        proof_geometry.update(
            {key: value for key, value in region_geoms[0].items() if key != "image_scale"}
        )
    record["overlaps"] = overlaps
    record["geometry"] = {**geometry, **proof_geometry}
    record_path.write_text(
        json.dumps(record, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return {
        "ok": True,
        "proof": str(proof),
        "size": [int(canvas.shape[1]), int(canvas.shape[0])],
        "geometry": proof_geometry,
        "overlaps": overlaps,
    }


def verify_capture_directory(directory: Path) -> dict:
    """Audit a saved capture directory without opening the editor.

    Returns ``{ok, directory, proof, checks, problems}`` where ``checks`` holds
    named ``{name, ok, detail?}`` entries: ``record`` (run.json readable),
    ``frames`` (at least one frame recorded), ``frame_images`` (each frame
    found and matching its recorded pixel size), ``proof`` (proof.png present
    with the recorded size), ``layout`` (proof height equals the sum of region
    heights plus inter-region gaps) and ``verification`` (no stored or
    recomputed problems).
    """
    checks: list[dict] = []
    problems: list[str] = []

    def add(name: str, ok: bool, detail: str = "") -> bool:
        entry: dict = {"name": name, "ok": ok}
        if detail:
            entry["detail"] = detail
        checks.append(entry)
        if not ok and detail:
            problems.append(f"{name}: {detail}")
        return ok

    result: dict = {
        "ok": False,
        "directory": str(directory),
        "proof": None,
        "checks": checks,
        "problems": problems,
    }
    record_path = directory / "run.json"
    if not record_path.is_file():
        add("record", False, f"run.json not found in {directory}")
        return result
    try:
        record = json.loads(record_path.read_text(encoding="utf-8"))
        if not isinstance(record, dict):
            raise ValueError("run.json is not a JSON object")
    except (OSError, ValueError) as exc:
        add("record", False, f"cannot read run.json: {exc}")
        return result
    add("record", True)

    raw_frames = record.get("frames")
    frames = raw_frames if isinstance(raw_frames, list) else []
    add("frames", bool(frames), "" if frames else "run.json records no frames")

    frame_problems: list[str] = []
    for meta in frames:
        if not isinstance(meta, dict):
            frame_problems.append("frame entry is not an object")
            continue
        try:
            frame_path = _frame_image_path(meta, directory)
            with Image.open(frame_path) as frame_image:
                size = [int(frame_image.width), int(frame_image.height)]
        except (OSError, ValueError) as exc:
            frame_problems.append(str(exc))
            continue
        recorded = meta.get("image")
        if isinstance(recorded, list) and len(recorded) == 2 and list(recorded) != size:
            frame_problems.append(
                f"{frame_path.name} is {size[0]}x{size[1]}, "
                f"recorded {recorded[0]}x{recorded[1]}"
            )
    if frames:
        add("frame_images", not frame_problems, "; ".join(frame_problems))

    verification = record.get("verification")
    verification = verification if isinstance(verification, dict) else None
    geometry = record.get("geometry")
    geometry = geometry if isinstance(geometry, dict) else {}

    proof_path = directory / "proof.png"
    proof_size: tuple[int, int] | None = None
    if not proof_path.is_file():
        add("proof", False, "proof.png not found")
    else:
        try:
            with Image.open(proof_path) as proof_image:
                proof_size = (int(proof_image.width), int(proof_image.height))
        except (OSError, ValueError) as exc:
            add("proof", False, f"cannot open proof.png: {exc}")
        else:
            result["proof"] = str(proof_path)
            expected = verification.get("size_px") if verification else None
            detail = ""
            if (
                isinstance(expected, list)
                and len(expected) == 2
                and all(isinstance(value, (int, float)) for value in expected)
                and proof_size != (int(expected[0]), int(expected[1]))
            ):
                detail = (
                    f"proof.png is {proof_size[0]}x{proof_size[1]}, "
                    f"recorded {expected[0]}x{expected[1]}"
                )
            add("proof", not detail, detail)

    stored_regions: list = []
    if verification is not None:
        raw_regions = verification.get("regions")
        if isinstance(raw_regions, list):
            stored_regions = raw_regions
    heights: list[int] = []
    for meta in stored_regions:
        size = meta.get("size_px") if isinstance(meta, dict) else None
        if isinstance(size, list) and len(size) == 2 and isinstance(size[1], (int, float)):
            heights.append(int(size[1]))
    if stored_regions and len(heights) == len(stored_regions):
        scale = float(geometry.get("image_scale") or 1.0)
        gaps = int(round(12 * scale)) * (len(heights) - 1)
        expected_h = sum(heights) + gaps
        mismatches: list[str] = []
        recorded_h = geometry.get("proof_height_px")
        if isinstance(recorded_h, (int, float)) and int(recorded_h) != expected_h:
            mismatches.append(f"recorded proof height {int(recorded_h)}")
        if proof_size is not None and proof_size[1] != expected_h:
            mismatches.append(f"proof.png height {proof_size[1]}")
        detail = ""
        if mismatches:
            detail = f"regions and gaps expect {expected_h}px but " + ", ".join(mismatches)
        add("layout", not mismatches, detail)

    if verification is None:
        add("verification", False, "run.json has no verification section")
    else:
        content = verification.get("content")
        content = content if isinstance(content, dict) else {}
        failing: list[str] = []
        stored_problems = verification.get("problems")
        if isinstance(stored_problems, list):
            failing.extend(str(item) for item in stored_problems)
        recomputed = collect_problems(verification, content, stored_regions)
        for item in recomputed:
            if item not in failing:
                failing.append(item)
        add("verification", not failing, "; ".join(failing))

    result["ok"] = all(entry["ok"] for entry in checks) and not problems
    return result


class VSCodeCapture:
    def __init__(self, options: CaptureOptions) -> None:
        self.options = options
        self.result = CaptureResult()
        self._proc: subprocess.Popen | None = None
        self._cdp: CDP | None = None

    # -- cancellation and progress --------------------------------------
    def _check_abort(self) -> None:
        if self.options.abort is not None and self.options.abort.aborted:
            raise CaptureAborted("aborted by the caller")

    def _progress(self, stage: str, frames: int = 0, message: str = "") -> None:
        callback = self.options.on_progress
        if callback is None:
            return
        with suppress(Exception):
            # A progress sink must never break a capture.
            callback(
                {
                    "stage": stage,
                    "frames": frames,
                    "progress": frames,
                    "message": message or stage,
                }
            )

    # -- session ---------------------------------------------------------
    def _launch(self, port: int, goto_line: int) -> None:
        opts = self.options
        args = [
            find_code_exe(opts.code_exe),
            f"--user-data-dir={opts.profile_dir}",
            f"--remote-debugging-port={port}",
            "--new-window",
            "--disable-workspace-trust",
            "--skip-welcome",
        ]
        if opts.extensions_dir:
            args.append(f"--extensions-dir={opts.extensions_dir}")
        else:
            args.append("--disable-extensions")
        args += ["--goto", f"{opts.file}:{goto_line}:1"]
        if opts.project_dir is not None:
            # VS Code 1.151 opens the workspace folder and the --goto file in
            # the same new window in this argument order (verified on 1.151.1).
            args.append(str(opts.project_dir))
        self.result.notes.append("launch: " + " ".join(args[1:]))
        self._proc = subprocess.Popen(  # noqa: S603 - fixed executable, list args
            args,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
        )

    def _wait_ready(self, port: int) -> dict:
        deadline = time.time() + self.options.ready_timeout
        last: dict = {"ok": False, "reason": "not connected"}
        self._progress("waiting", message="waiting for the editor window")
        while time.time() < deadline:
            self._check_abort()
            time.sleep(0.6)
            try:
                target = find_page_target(port)
            except CDPError as exc:
                last = {"ok": False, "reason": str(exc)[:160]}
                continue
            if self._cdp is None:
                self._cdp = CDP(target["webSocketDebuggerUrl"])
                self._cdp.send("Page.enable")
                self._cdp.send("Runtime.enable")
            try:
                self._cdp.bind_helper(HELPER_JS)
                last = self._cdp.call(PROBE_FN)
            except CDPError as exc:
                last = {"ok": False, "reason": str(exc)[:160]}
                continue
            if last.get("ok") and (
                last.get("firstLineInfo") or last.get("renderOffset") is not None
            ):
                return last
        raise TimeoutError(f"editor did not become ready: {last}")

    def _hide_project_sidebar(self, timeout: float = 3.0) -> bool:
        """Collapse the Explorer sidebar so a project capture keeps full width.

        Workspace layout is persisted in the throwaway profile, so the sidebar
        may already be hidden on later runs; only toggle it when it is actually
        visible, otherwise Ctrl+B would open it instead. Clicking the titlebar
        toggle works regardless of the user's keymap extension (for example
        IntelliJ keybindings rebind Ctrl+B); the key event is only a fallback.
        """
        assert self._cdp is not None
        try:
            if not self._cdp.eval_value(SIDEBAR_VISIBLE_JS):
                return False
            if not self._cdp.eval_value(TOGGLE_SIDEBAR_JS):
                for event_type in ("rawKeyDown", "keyUp"):
                    self._cdp.send(
                        "Input.dispatchKeyEvent",
                        type=event_type,
                        modifiers=2,  # Ctrl
                        key="b",
                        code="KeyB",
                        windowsVirtualKeyCode=66,
                        nativeVirtualKeyCode=66,
                    )
            deadline = time.time() + timeout
            while time.time() < deadline:
                time.sleep(0.15)
                if not self._cdp.eval_value(SIDEBAR_VISIBLE_JS):
                    return True
        except CDPError:
            return False
        return False

    def _sidebar_visible(self) -> bool:
        """Return whether the editor's left sidebar is currently visible."""
        assert self._cdp is not None
        try:
            return bool(self._cdp.eval_value(SIDEBAR_VISIBLE_JS))
        except CDPError:
            return False

    def _ensure_project_sidebar_hidden(self, note: str) -> bool:
        """Collapse a visible project sidebar, raising if it stays open.

        Extensions may open the sidebar asynchronously after startup, so this
        is checked again after resizing and before every frame; a sidebar that
        cannot be collapsed must fail the run instead of producing a clipped
        screenshot.
        """
        if self._hide_project_sidebar():
            self.result.notes.append(note)
            return True
        if self._sidebar_visible():
            raise RuntimeError("project sidebar is visible and could not be collapsed")
        return False

    def _wait_viewport_stable(self, timeout: float = 5.0) -> dict:
        """Wait for the editor to finish re-laying out after a window resize."""
        assert self._cdp is not None
        state = self._cdp.call(PROBE_FN)
        deadline = time.time() + timeout
        while time.time() < deadline:
            time.sleep(0.25)
            previous, state = state, self._cdp.call(PROBE_FN)
            if not state.get("ok"):
                continue
            viewport = state.get("viewport") or {}
            previous_viewport = previous.get("viewport") or {}
            if (
                viewport.get("width") == previous_viewport.get("width")
                and viewport.get("height") == previous_viewport.get("height")
                and state.get("clientHeight") == previous.get("clientHeight")
            ):
                return state
        return state

    # -- capture ---------------------------------------------------------
    def _position(self, state: dict, fallback_lh: float) -> float | None:
        return render_position(state, fallback_lh)

    def _stable_capture(
        self, clip: dict, settle: float, attempts: int = 4
    ) -> tuple[bytes, list[float]]:
        """Capture until two consecutive screenshots agree (no mid-scroll frame)."""
        assert self._cdp is not None
        time.sleep(settle)
        # A toast can slide in while we wait, so hide again right before the shot.
        self._cdp.call(HIDE_FN)
        png = capture_png(self._cdp, clip)
        diffs: list[float] = []
        previous = to_gray(np.asarray(Image.open(io.BytesIO(png)).convert("RGB")))
        for _ in range(attempts):
            time.sleep(0.25)
            self._cdp.call(HIDE_FN)
            nxt = capture_png(self._cdp, clip)
            current = to_gray(np.asarray(Image.open(io.BytesIO(nxt)).convert("RGB")))
            diff = float(np.abs(previous - current).mean())
            diffs.append(round(diff, 3))
            png, previous = nxt, current
            if diff < 0.05:
                break
        return png, diffs

    def _record_frame(
        self, png: bytes, rgb: np.ndarray, state: dict, pos: float, base: float,
        settle_diffs: list[float], region: int,
    ) -> None:
        opts = self.options
        index = len(self.result.frames)
        frame_path = opts.out_dir / f"frame_{index:02d}.png"
        frame_path.write_bytes(png)
        info = state.get("firstLineInfo") or {}
        last = state.get("lastLine") or {}
        self.result.frames.append(
            {
                "path": str(frame_path),
                "region": region,
                "position_css": round(pos - base, 2),
                "first_line": state.get("firstLine"),
                "first_number": info.get("firstNumber"),
                "last_number": last.get("number"),
                "last_line": last.get("text", ""),
                "remaining_css": state.get("remaining"),
                "clip": _format_clip(state["clip"]),
                "image": [int(rgb.shape[1]), int(rgb.shape[0])],
                "mean_luma": round(float(rgb.mean()), 2),
                "settle_diffs": settle_diffs,
            }
        )

    def _capture_region(
        self,
        start_px: float,
        end_px: float,
        client_h: float,
        line_h: float,
        text_end: float,
        step_css: float,
        region: int,
    ) -> tuple[list[np.ndarray], list[float], str]:
        """Scroll down to ``start_px`` and capture until ``end_px`` is covered.

        Returns the frames, their absolute CSS positions and why the loop
        stopped (``covered``, ``bottom``, ``max_frames``, ``scroll_failed``,
        ``no_movement`` or ``target_reached``).
        """
        assert self._cdp is not None
        opts = self.options

        state = self._cdp.call(PROBE_FN)
        pos = self._position(state, line_h)
        if pos is None:
            raise RuntimeError("cannot read content position")
        if pos > start_px + line_h:
            raise RuntimeError(
                f"editor is at line {pos / line_h + 1:.0f}, past the requested start "
                f"line {start_px / line_h + 1:.0f}; Monaco cannot scroll upwards"
            )
        if pos < start_px - 1:
            moved = self._cdp.call(SCROLL_FN, float(start_px - pos))
            if not moved or not moved.get("ok"):
                raise RuntimeError(f"cannot scroll to the start of the region: {moved}")
            state = self._cdp.call(PROBE_FN)

        frames: list[np.ndarray] = []
        positions: list[float] = []
        base: float | None = None
        remaining = float(state["remaining"])
        target_end = min(end_px, text_end)
        stop_reason = "max_frames"

        while len(frames) < opts.max_frames:
            self._check_abort()
            if opts.project_dir is not None and self._ensure_project_sidebar_hidden(
                f"region {region}: project sidebar hidden during capture"
            ):
                self._wait_viewport_stable()
            before = self._cdp.call(PROBE_FN)
            # Notifications can pop up mid-run (e.g. "extensions disabled"),
            # so re-hide fixed overlays before every frame.
            self._cdp.call(HIDE_FN)
            png, settle_diffs = self._stable_capture(before["clip"], opts.settle)
            state = self._cdp.call(PROBE_FN)
            pos = self._position(state, line_h)
            if pos is None:
                raise RuntimeError(f"frame {len(self.result.frames)}: cannot read position")

            pre_pos = self._position(before, line_h)
            if pre_pos is not None and abs(pre_pos - pos) > 1:
                # The editor kept moving while we were shooting; take one more.
                self.result.notes.append(
                    f"frame {len(self.result.frames)}: position drifted "
                    f"({pre_pos:.0f} -> {pos:.0f} px), recapturing"
                )
                self._cdp.call(HIDE_FN)
                png, settle_diffs = self._stable_capture(state["clip"], opts.settle)
                state = self._cdp.call(PROBE_FN)
                again = self._position(state, line_h)
                if again is not None:
                    pos = again

            if base is None:
                base = pos
            rgb = np.asarray(Image.open(io.BytesIO(png)).convert("RGB"))
            if frames and pos <= positions[-1] + 0.5:
                # Same viewport twice would silently duplicate content.
                raise RuntimeError(
                    f"region {region}: the editor did not scroll past {pos:.0f} px; "
                    "refusing to duplicate a viewport"
                )
            frames.append(rgb)
            positions.append(pos)
            self._record_frame(png, rgb, state, pos, base, settle_diffs, region)
            first = self.result.frames[-1]["first_number"]
            self._progress(
                "frame",
                frames=len(self.result.frames),
                message=f"region {region}, line {first if first else '?'}",
            )

            if positions[-1] + client_h >= target_end - 1:
                stop_reason = "covered"
                break
            if remaining <= client_h + 1:
                self.result.notes.append(f"bottom reached in region {region}")
                stop_reason = "bottom"
                break
            delta = min(step_css, (target_end - client_h) - positions[-1])
            if delta <= 2:
                stop_reason = "target_reached"
                break
            moved = self._cdp.call(SCROLL_FN, float(delta))
            if not moved or not moved.get("ok"):
                self.result.notes.append(f"scroll failed: {moved}")
                stop_reason = "scroll_failed"
                break
            if float(moved.get("applied") or 0) <= 2:
                self.result.notes.append(f"no movement left in region {region}")
                stop_reason = "no_movement"
                break
            remaining = float(moved["remaining"])

        return frames, positions, stop_reason

    def run(self) -> CaptureResult:
        opts = self.options
        if opts.use_daily_setup:
            daily = detect_daily_setup(
                extensions_dir=opts.extensions_dir,
                theme=opts.theme,
                font_size=opts.font_size,
            )
            opts = replace(
                opts,
                extensions_dir=daily["extensions_dir"],
                theme=daily["theme"],
                font_size=daily["font_size"],
            )
            self.options = opts
            self.result.notes.extend(daily["notes"])
        opts.out_dir.mkdir(parents=True, exist_ok=True)
        opts.profile_dir.mkdir(parents=True, exist_ok=True)
        overrides = settings_overrides(opts)
        write_profile_settings(opts.profile_dir, overrides)
        if overrides:
            self.result.notes.append(
                "profile overrides: " + ", ".join(f"{k}={v}" for k, v in overrides.items())
            )
        if not opts.file.is_file():
            raise FileNotFoundError(f"file not found: {opts.file}")
        if opts.project_dir is not None and not Path(opts.project_dir).is_dir():
            raise NotADirectoryError(f"project directory not found: {opts.project_dir}")

        regions = opts.regions or [(opts.from_line, opts.to_line)]
        self._check_abort()
        port = pick_free_port(opts.port)
        self.result.geometry["port"] = port
        self.result.notes.append(f"profile: {opts.profile_dir}")
        try:
            self._launch(port, regions[0][0])
            self._progress("launching", message=f"launched on port {port}")
            probe = self._wait_ready(port)
            assert self._cdp is not None
            self.result.notes.append(f"fixed overlays hidden: {self._cdp.call(HIDE_FN)}")
            probe = self._cdp.call(PROBE_FN)
            if opts.project_dir is not None:
                self.result.notes.append(f"project folder: {opts.project_dir}")
                if self._ensure_project_sidebar_hidden("project sidebar hidden for capture"):
                    probe = self._wait_viewport_stable()
            size = parse_window_size(opts.window_size)
            if size is not None:
                report = resize_window(opts.profile_dir, *size)
                self.result.geometry["window_requested_css"] = [int(size[0]), int(size[1])]
                if report["applied"]:
                    self.result.geometry["window_actual_css"] = report["actual_css"]
                    self.result.notes.append(
                        "window resized to "
                        f"{report['actual_css'][0]:.0f}x{report['actual_css'][1]:.0f} css px"
                    )
                    probe = self._wait_viewport_stable()
                else:
                    self.result.notes.append(f"window size not applied: {report['reason']}")
            if opts.project_dir is not None and self._ensure_project_sidebar_hidden(
                "project sidebar hidden after layout settled"
            ):
                probe = self._wait_viewport_stable()
            viewport = probe.get("viewport") or {}
            if viewport:
                self.result.geometry["viewport_css"] = [
                    viewport.get("width"),
                    viewport.get("height"),
                ]
            self._progress("ready", message="editor ready")

            client_h = float(probe["clientHeight"])
            line_h = float(probe.get("lineHeight") or 19.0)
            content_h = content_height_from_probe(probe, line_h)
            text_end = content_h - client_h + line_h
            step_css = max(40.0, client_h - opts.overlap_css)
            self.result.geometry.update(
                {
                    "client_height_css": client_h,
                    "line_height_css": line_h,
                    "content_height_css": content_h,
                    "text_end_css": round(text_end, 2),
                    "step_css": round(step_css, 2),
                    "dpr": probe.get("dpr"),
                    "visibility": probe.get("visibility"),
                    "regions_requested": [[start, end] for start, end in regions],
                }
            )

            file_lines = read_lines(opts.file)
            pieces: list[np.ndarray] = []
            region_meta: list[dict] = []
            for index, (start_line, end_line) in enumerate(regions):
                self._check_abort()
                start_px = (start_line - 1) * line_h
                end_px = (end_line * line_h) if end_line else text_end
                self._progress(
                    "region",
                    frames=len(self.result.frames),
                    message=f"region {index + 1}/{len(regions)}: lines "
                    f"{start_line}-{end_line or 'end'}",
                )
                frames, positions, stop_reason = self._capture_region(
                    start_px, end_px, client_h, line_h, text_end, step_css, index
                )
                base_pos = positions[0]
                relative = [pos - base_pos for pos in positions]
                piece, overlaps, geometry = compose_piece(
                    frames,
                    relative,
                    client_h,
                    line_h,
                    start_px - base_pos,
                    end_px - base_pos,
                    text_end - base_pos,
                    index,
                )
                if len(frames) == 1:
                    self.result.notes.append(f"region {index}: single frame cropped")
                pieces.append(piece)
                self.result.overlaps.extend(overlaps)
                scale = frames[0].shape[0] / client_h
                target_end = min(end_px, text_end)
                covered_until = positions[-1] + client_h
                region_meta.append(
                    {
                        "region": index,
                        "from_line": start_line,
                        "to_line": end_line,
                        "frames": len(frames),
                        "size_px": [int(piece.shape[1]), int(piece.shape[0])],
                        "height_deviation_pct": geometry["height_deviation_pct"],
                        "coverage_complete": covered_until >= target_end - 2,
                        "covered_to_line": min(
                            len(file_lines), int(round(covered_until / line_h))
                        ),
                        "stop_reason": stop_reason,
                    }
                )
                if stop_reason == "max_frames":
                    self.result.notes.append(
                        f"warning: region {index} hit the max_frames limit of "
                        f"{opts.max_frames} frames"
                    )
                self.result.geometry["image_scale"] = round(scale, 3)
            last_line_in_image = region_meta[-1]["covered_to_line"]

            gap_dev = int(round(12 * self.result.geometry.get("image_scale", 1.0)))
            canvas = combine_pieces(pieces, gap_dev if len(pieces) > 1 else 0)
            self._check_abort()
            self._progress("writing", frames=len(self.result.frames), message="writing proof.png")
            proof = opts.out_dir / "proof.png"
            Image.fromarray(canvas.astype("uint8")).save(proof)
            self.result.proof = proof
            self.result.geometry["proof_height_px"] = int(canvas.shape[0])

            first_line = self.result.frames[0]["first_number"]
            if first_line is None:
                # Line numbers can be hidden; fall back to the requested start.
                first_line = regions[0][0]
            self.result.verification = {
                "regions": region_meta,
                "first_line": first_line,
                "last_line_in_image": last_line_in_image,
                "requested_from_line": regions[0][0],
                "requested_to_line": regions[0][1] if len(regions) == 1 else None,
                "size_px": [int(canvas.shape[1]), int(canvas.shape[0])],
                "all_frames_visible_content": all(
                    f["mean_luma"] > 2 for f in self.result.frames
                ),
                "seams_verified": all(
                    o["seam_verified"] for o in self.result.overlaps
                ),
            }
            for meta in region_meta:
                end = meta["to_line"]
                if end and meta["height_deviation_pct"]:
                    self.result.notes.append(
                        f"warning: region {meta['region']} deviates "
                        f"{meta['height_deviation_pct']}% from the expected height"
                    )

            content = check_content(self.result.frames, file_lines, line_h)
            self.result.verification["content"] = content.as_dict()
            problems = collect_problems(
                self.result.verification, content.as_dict(), region_meta
            )
            self.result.verification["problems"] = problems
            if opts.strict and problems:
                # Keep the proof and the run record, but report the run as failed.
                self.result.error = "strict verification failed: " + "; ".join(problems)

            payload = {
                "options": {
                    "file": str(opts.file),
                    "project_dir": str(opts.project_dir) if opts.project_dir else None,
                    "from_line": opts.from_line,
                    "to_line": opts.to_line,
                    "regions": [[start, end] for start, end in regions],
                    "port": port,
                    "profile_dir": str(opts.profile_dir),
                    "extensions_dir": opts.extensions_dir,
                    "use_daily_setup": opts.use_daily_setup,
                    "theme": opts.theme,
                    "font_size": opts.font_size,
                },
                **self.result.as_dict(),
            }
            (opts.out_dir / "run.json").write_text(
                json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8"
            )
            self.result.notes.append(f"proof: {proof} {canvas.shape[1]}x{canvas.shape[0]}")
            self._progress("done", frames=len(self.result.frames), message="capture finished")
        except CaptureAborted:
            self.result.aborted = True
            self.result.error = "aborted by the caller"
        except Exception as exc:  # noqa: BLE001 - report, do not crash the caller
            self.result.error = f"{type(exc).__name__}: {exc}"
        finally:
            if self._cdp:
                self._cdp.close()
            if not opts.keep_window:
                close_instance(opts.profile_dir, self._proc)
                self.result.notes.append("test window closed")
        return self.result
