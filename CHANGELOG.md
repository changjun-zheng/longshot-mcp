# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.5.0] - 2027-01-01

### Added

- Daily VS Code setup mode: `--use-daily-setup` (CLI) and `use_daily_setup`
  (MCP `capture_code_image`) auto-detect the user's extensions directory and
  read only `workbench.colorTheme` and `editor.fontSize` from their JSONC
  `settings.json` (explicit `extensions_dir`, `theme` and `font_size` win),
  while captures remain in an isolated throwaway profile with no account
  sharing. The throwaway profile also disables hover, git blame hover and
  editor scrollbars so extension UI cannot cover code or contaminate seams
  (`src/longshot/daily.py`, `tests/test_daily.py`, `tests/test_cli.py`,
  `tests/test_server.py`).

### Fixed

- Project mode collapses the Explorer sidebar by clicking VS Code's titlebar
  toggle instead of relying on Ctrl+B, which keymap extensions (IntelliJ
  keybindings) rebind; the sidebar is re-checked after resizing and before every
  frame, and a sidebar that cannot be collapsed fails the run instead of
  producing a clipped screenshot (`tests/test_project_mode.py`).

## [0.4.0] - 2027-01-01

### Added

- Project-aware capture: `--project <dir>` (CLI) and `project_dir` (MCP
  `capture_code_image`) open the file inside its project workspace. The
  throwaway profile hides VS Code's secondary (Chat/Agents) sidebar, and the
  Explorer sidebar is collapsed with a CDP key event only when it is visible,
  so project windows keep the same editor width as single-file captures;
  `run.json` records `options.project_dir` (`tests/test_cli.py`,
  `tests/test_server.py`).
- Project source search: `search_project()` in `src/longshot/project.py`, the
  CLI subcommand `longshot search <project> <query>` and MCP tool
  `search_project_code`. Literal, read-only search skips hidden, VCS, build and
  binary files, groups matches per file with 1-based line numbers and context,
  supports glob filters, case sensitivity and bounded results, and returns
  structured errors for missing directories or empty queries
  (`tests/test_project.py`, `tests/test_cli.py`, `tests/test_server.py`).
- Project file reader: `read_project_lines()` and MCP tool `read_project_file`
  return numbered source lines from a file inside the project (bounded by
  `max_lines` up to 400, restricted to `project_dir`, structured errors for
  missing, binary, oversized or out-of-project files) so agents can confirm
  method boundaries before choosing capture ranges (`tests/test_project.py`,
  `tests/test_server.py`).

## [0.3.0] - 2027-01-01

### Added

- Offline capture audit: `verify_capture_directory(directory)` returns
  `{ok, directory, proof, checks, problems}` with `record`, `frames`,
  `frame_images`, `proof`, `layout` and `verification` checks. It reuses
  `collect_problems()` so stored and recomputed problems both fail the audit,
  and validates proof height against the sum of region heights plus inter-region
  gaps (`tests/test_verify.py`).
- CLI offline commands `longshot restitch <out_dir>` and
  `longshot verify <out_dir>`: JSON on stdout, exit code 0 when `ok` is true and
  1 otherwise; top-level `longshot --version` (`tests/test_cli.py`).
- MCP tool `verify_capture` (documented `out_dir` parameter, structured result
  for missing or broken directories, no protocol error) and its server
  instructions entry (`tests/test_server.py`).
- Portable frame lookup: when a recorded absolute frame path no longer exists,
  restitch and audit fall back to the same file name inside the capture
  directory, so a capture folder can be moved or copied and still be rebuilt or
  verified.

### Changed

- `restitch_directory()` reports an unreadable `run.json` and missing/unreadable
  frame images as `{"ok": false, "error": ...}` instead of raising; the error
  names the affected frame.
- README (English and Chinese), CHANGELOG and AGENTS.md document the offline
  commands, the `verify_capture` tool and the audit invariants.

### Fixed

- `restitch_capture` failed with `FileNotFoundError` after a capture directory
  was moved to another path or machine, because `run.json` stores absolute
  frame paths from the capture machine.

## [0.2.0] - 2027-01-01

### Added

- `restitch_capture` / `restitch_directory` rebuild `proof.png` from `run.json`
  region by region and reproduce the original image pixel for pixel, including
  multi-range captures and ranges that fit in a single frame
  (`tests/test_restitch.py`).
- Per-region coverage reporting: `verification.regions[]` carries
  `coverage_complete`, `covered_to_line` and `stop_reason` (`covered`,
  `bottom`, `max_frames`, `scroll_failed`, `no_movement`, `target_reached`),
  and `verification.problems[]` collects every failure a strict run cares
  about (missing coverage, bad line numbers, text mismatch, blank frame,
  unverified seam, height drift above 0.5%).
- `--window-size` is applied by resizing the capture window through Win32
  `SetWindowPos` (per-monitor DPI aware); `run.json` records
  `window_requested_css`, `window_actual_css` and `viewport_css`. The capture
  profile also pins folding, word wrap, inlay hints and git decorations off.
- MCP: `capture_code_image` returns a compact summary by default and takes
  `include_details=true` for the per-frame and per-seam records; every
  parameter has a schema description; the server publishes a title,
  description and instructions (used by clients such as Codex to describe
  deferred tool namespaces); captures are serialised with a lock; default
  output directories stay unique within one second; `restitch_capture`
  returns `{"ok": false, "error": ...}` instead of raising
  (`tests/test_server.py`).
- CLI argument checks: invalid `--lines` specifications, `--from-line` below 1,
  `--to-line` before `--from-line` and bad `--window-size` values exit with
  code 2 before a window is opened.
- `scripts/pii_scan.py`: scans tracked files for phone numbers, ID numbers,
  private IPv4 addresses and local user paths, ignoring hash-like digit runs in
  lockfiles. A line can opt out with `privacy:allow`.
- Progress notifications (one per captured frame, plus launch/ready/region/
  writing stages) and cooperative cancellation: cancelling a request stops the
  capture between frames and closes the window.
- Content-level verification: line-number continuity across frames and a text
  comparison of each frame's first visible line (and the final frame's last
  visible line) against the file on disk, folded into `--strict`.
- The project installs as a standalone tool (`uv tool install .`), with package
  metadata (readme, license, URLs, classifiers) so the wheel is publishable.

### Changed

- MCP captures default to `~/.longshot/captures/<timestamp>`; the previous
  relative default depended on the client's working directory.
- The capture window now defaults to a fixed 1200x800, so two runs over the same
  file produce the same image width. `--window-size none` restores "let VS Code
  decide".

### Fixed

- `restitch_capture` crashed with `KeyError: 'client_height'` because the
  height lives on `geometry`, not on the frames, and it stitched all frames of
  a multi-range capture into one sequence. It now reads
  `geometry.client_height_css` and rebuilds each region from absolute frame
  positions.
- `--window-size` was ignored, and widths drifted between runs, because
  VS Code 1.151 removed the `window.newWindowWidth` / `window.newWindowHeight`
  settings and inherits the last window geometry; the window is now resized
  after launch.
- A window opened with `--goto <line>` reported a `content_height_css` that was
  too small (the overflow guard's scroll height shrinks with the scroll
  offset), which truncated open-ended ranges starting past line 1 and made
  restitch crop single-frame ranges starting past line 1 at the wrong rows.
- `--from-line 50 --lines "10-40,80-100"` aborted with "past the requested
  start"; the window now opens at the first requested region's start line.
- Line numbers were read from the gutter, which VS Code 1.148 paints on a
  canvas, so frame bookkeeping silently lost them. They are now derived from the
  rendered line offsets and also work with `--no-line-numbers`.

## [0.1.0] - 2026-11-30

### Added

- Long screenshots of a VS Code window over the Chrome DevTools Protocol:
  scroll the Monaco viewport by viewport, capture with
  `Page.captureScreenshot`, stitch the frames into one RGB image.
- Line ranges (`--from-line/--to-line`) and several disjoint ranges in a single
  image (`--lines "10-40,80-120,150-"`); ranges shorter than a viewport are
  cropped from one frame instead of stitched.
- Presentation options for the throwaway window: `--theme`, `--font-size`,
  `--[no-]line-numbers`, `--[no-]minimap`, `--window-size`.
- `--strict` turns the per-run checks (coverage, blank frames, seam agreement,
  height drift) into a failing exit code.
- MCP server (`longshot serve`) with `capture_code_image`, `restitch_capture`
  and `capture_environment`.
- `run.json` records every frame and seam, so a capture can be audited or
  re-stitched without touching the editor again.
- Unit tests for stitching, region parsing, profile settings and CDP URL
  validation; Ruff configuration and a CI workflow.

### Fixed

- Seam placement sampled the wrong rows of the previous frame when looking for
  the emptiest band between frames.
- Captures started with a profile that allowed smooth scrolling and automatic
  updates, which respectively tore the seams and let a pending installer block
  new windows.
- The position probe depended on the line-number gutter, so
  `--no-line-numbers` failed to become ready.
- A viewport that did not advance is now reported instead of being duplicated.
