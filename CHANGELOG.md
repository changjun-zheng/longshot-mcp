# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Changed

- MCP captures default to `~/.longshot/captures/<timestamp>`; the previous
  relative default depended on the client's working directory.
- The capture window now defaults to a fixed 1200x800, so two runs over the same
  file produce the same image width. `--window-size none` restores "let VS Code
  decide".

### Added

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

### Fixed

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
