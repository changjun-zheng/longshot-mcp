# longshot-mcp

A Model Context Protocol tool that takes **real-pixel long screenshots of code
editors** — the whole file, or only the ranges you care about.

Current support: **VS Code** (and editors built on the same Electron/Monaco
stack) on Windows. JetBrains IDEs are on the roadmap.

- [Overview](#overview)
- [Features](#features)
- [Requirements](#requirements)
- [Install](#install)
- [Usage: CLI](#usage-cli)
- [Usage: MCP](#usage-mcp)
- [Output](#output)
- [How it works](#how-it-works)
- [Limitations](#limitations)
- [Roadmap](#roadmap)
- [Contributing](#contributing)
- [License](#license)

## Overview

Screenshots of code are usually made for reviews, pull requests, reports or
course submissions. Re-rendering the source with a syntax highlighter produces
a pretty image that is **not** what the editor actually showed. This tool
captures the editor window itself, scrolls it viewport by viewport through the
Chrome DevTools Protocol, and stitches the frames into a single image with no
duplicated or missing lines.

## Features

- **Real pixels**: frames come from `Page.captureScreenshot`, not from a
  re-render. Line numbers, theme, font and syntax colours are whatever the
  editor uses.
- **Whole file or selected ranges**: `--from-line/--to-line`, or several
  disjoint ranges in one image (`--lines "10-40,80-120,150-"`).
- **Deterministic stitching**: the overlap between frames is derived from the
  editor's own scroll geometry and confirmed by pixel comparison; seams are cut
  on blank rows so no glyph is split.
- **Verification built in**: every run reports coverage, a black-frame check and
  per-seam confirmation in `run.json`.
- **Non-intrusive**: a throwaway profile and a separate window are used; the
  window is closed when the capture ends. Your running editor is never touched,
  and no synthetic mouse or keyboard input is sent.
- **Two front ends**: a CLI for humans and an MCP server for agents.

## Requirements

| | |
|---|---|
| OS | Windows 10/11 (developed and tested on 10.0.26200) |
| Editor | VS Code 1.148 (validated; older/newer versions may need selector updates) |
| Python | 3.11+ |
| Tooling | [uv](https://docs.astral.sh/uv/) |

## Install

Install it as a standalone tool (recommended):

```bash
# from a checkout
uv tool install .

# or straight from the repository (not on PyPI yet)
uv tool install "longshot-mcp @ git+https://github.com/changjun-zheng/longshot-mcp"
```

`longshot` then runs from anywhere, with the `capture` and `serve` subcommands.

For development, work inside the repository instead:

```bash
git clone https://github.com/changjun-zheng/longshot-mcp.git
cd longshot-mcp
uv sync --group dev
uv run longshot capture samples/Sample.java --out artifacts/check --strict
```

`Code.exe` is discovered automatically from `LOCALAPPDATA`, `PROGRAMFILES`, or a
per-user install on another drive. If it is not found, pass `--code-exe` or set
`LONGSHOT_CODE_EXE`.

When used as an MCP server, point the client at the installed tool:

```json
{
  "mcpServers": {
    "longshot": { "command": "longshot", "args": ["serve"] }
  }
}
```

## Usage: CLI

```bash
# whole file
uv run longshot capture samples/Sample.java --out artifacts/demo

# a line range
uv run longshot capture samples/Sample.java --from-line 50 --to-line 120

# only the interesting parts, in one image
uv run longshot capture samples/Sample.java --lines "10-45,120-180"

# reuse your extension set (theme and language support closer to your daily use)
uv run longshot capture samples/Sample.java --extensions-dir "%USERPROFILE%\.vscode\extensions"

# keep the window open for inspection
uv run longshot capture samples/Sample.java --keep-window
```

| Option | Default | Meaning |
|---|---|---|
| `--from-line`, `--to-line` | `1`, end of file | inclusive line range |
| `--lines` | – | comma separated ranges, e.g. `10-40,80-120,150-`; overrides the two options above |
| `--out` | `artifacts/longshot/<timestamp>` | output directory |
| `--profile` | `%TEMP%\longshot-mcp\profile` | profile used for the throwaway window |
| `--port` | first free `9334+` | devtools port |
| `--code-exe` | auto-detected | path to `Code.exe` |
| `--extensions-dir` | – | reuse an extensions directory instead of `--disable-extensions` |
| `--keep-window` | off | do not close the window |
| `--theme` | editor default | colour theme for the capture window, e.g. `"Default Light+"` |
| `--font-size` | editor default | font size in the capture window |
| `--line-numbers` / `--no-line-numbers` | on | keep the line-number gutter in the image |
| `--minimap` / `--no-minimap` | on | whether the window shows a minimap (it is cropped out either way) |
| `--window-size` | `1200x800` | capture window size for reproducible image widths; `none` lets VS Code decide |
| `--settle` | `0.4` | seconds to wait before each frame |
| `--overlap` | `80` | CSS pixels of overlap between frames |
| `--strict` | off | fail the run when coverage, seams or heights do not verify |

`--strict` turns the per-run checks into an exit code: a warning about missing
coverage, a blank frame, an unverified seam or a height drift above 0.5% makes
the command fail while still writing `proof.png` and `run.json` for inspection.

## Usage: MCP

The server speaks MCP over stdio:

```bash
uv run longshot serve
```

Captures taken through MCP default to `~/.longshot/captures/<timestamp>` instead
of a path relative to the server's working directory, which is arbitrary for a
client-launched process. Progress is reported once per captured frame, and
cancelling the request stops the capture between frames and closes the window.

Client configuration (installed as a tool — see [Install](#install)):

```json
{
  "mcpServers": {
    "longshot": { "command": "longshot", "args": ["serve"] }
  }
}
```

Without a tool install, run it from the checkout instead:

```json
{
  "mcpServers": {
    "longshot": {
      "command": "uv",
      "args": ["run", "--directory", "/path/to/longshot-mcp", "longshot", "serve"]
    }
  }
}
```

| Tool | Purpose |
|---|---|
| `capture_code_image` | capture a file (or `lines="10-40,80-120"` for selected parts) and return the proof path plus verification |
| `restitch_capture` | rebuild `proof.png` from the frames of an earlier run |
| `capture_environment` | report the detected editor executable and profile location |

## Output

```
artifacts/longshot/<timestamp>/
  frame_00.png ...   # one viewport per frame, in device pixels
  proof.png          # stitched RGB image
  run.json           # options, per-frame and per-seam metadata, verification
```

`run.json` records, for every frame, its scroll position, first visible line,
clip rectangle and a stabilisation delta; for every seam, the geometric overlap,
the pixel-verified overlap and whether the two agreed.

### Verification

Every run reports what it checked in `run.json` under `verification`:

| Field | Meaning |
|---|---|
| `regions[]` | per range: first/last line, frames, size, height deviation (0.5% or more is a problem) |
| `all_frames_visible_content` | no blank/black frame |
| `seams_verified` | every seam aligns within anti-aliasing noise (≈0.05 dark, ≈0.5 light themes) |
| `content.line_numbers_continuous` | each frame's line number agrees with its scroll position (catches a skipped or duplicated viewport) |
| `content.text_matches` | the first visible line of every frame, and the last visible line of the final frame, equal the lines in the file on disk |
| `problems[]` | everything that failed; `--strict` turns a non-empty list into a failing exit code while still writing `proof.png` and `run.json` |

The text comparison ignores leading/trailing whitespace, because the editor draws
indentation as non-breaking spaces; it compares the first 300 characters, which
is enough to catch a wrong or shifted line.

## How it works

1. Launch VS Code with `--user-data-dir=<throwaway> --remote-debugging-port=<free>`
   and `--goto <file>:<line>:1`.
2. Pin settings in the throwaway profile: smooth scrolling off, sticky scroll
   off, validation decorations off, updates off.
3. Scroll by assigning `scrollTop` through `Runtime.callFunctionOn`, then capture
   the editor area with `Page.captureScreenshot`.
4. Reconstruct the overlap from the editor's own geometry (`.lines-content`
   offset, cross-checked against the gutter's line numbers), verify it against
   the pixels, and stitch RGB frames.
5. Close only the window created for this run, matched by its `--user-data-dir`.

The reasoning behind these choices, including the editor bugs that made them
necessary, is documented in [docs/gate0-validation.md](docs/gate0-validation.md).

## Limitations

- **Downward scrolling only.** A capture starts at its first requested line;
  an editor that is already scrolled further cannot be rewound.
- **The window uses a throwaway profile.** It has no signed-in account and, by
  default, no extensions. `--extensions-dir` reuses the extensions while keeping
  the profile isolated; account state is not shared.
- **Device pixels.** On a 200% display the image is twice the CSS size; the
  ratio is measured per run.
- **Internal editor DOM.** Selectors such as `.lines-content` and
  `.overflow-guard` are not public API; a VS Code upgrade can break them. A
  gutter-based fallback exists but has not been exercised on newer builds.
- **One monitor per run.** Moving the window to a display with a different scale
  changes the viewport size mid-run.
- Occluded windows capture correctly; minimized windows have not been tested.

## Roadmap

- **JetBrains IDEs** (IDEA, PyCharm): decided on a companion plugin that reports
  the visible line range and scroll position over a loopback-only HTTP endpoint;
  the design and milestones are in
  [docs/jetbrains-plugin-plan.md](docs/jetbrains-plugin-plan.md). Why the
  outside-in routes (UI Automation, posted wheel messages, pixel matching) do not
  work is recorded in [docs/native-platform-notes.md](docs/native-platform-notes.md).
- **Generic Win32**: reuse the `PrintWindow` capture with an accessibility-driven
  scroll position.
- **Fallback for unsupported windows**: a manual scrolling capture (ShareX is one
  option) with this tool taking over verification and archiving.

## Contributing

Issues and pull requests are welcome. Please keep changes scoped and verify the
pipeline before sending a patch:

```bash
uv sync --group dev
uv run ruff check src tests scripts
uv run pytest -q
uv run longshot capture samples/Sample.java --out artifacts/check --strict
```

`samples/Sample.java` has 18 markers (`// MARKER_010` … `// MARKER_180`); a
correct `proof.png` shows each of them exactly once, in order. CI runs the lint
and unit tests on every push and pull request; the capture itself is not part of
CI because it needs a desktop session with VS Code installed.

Useful conventions:

- one commit per logical change;
- keep machine-specific paths and credentials out of code, tests and docs;
- describe in the commit message which capture path was exercised.

## License

MIT — see [LICENSE](LICENSE).

## Acknowledgements

- [Chrome DevTools Protocol](https://chromedevtools.github.io/devtools-protocol/)
  documentation for `Page.captureScreenshot` and `Runtime.callFunctionOn`.
- [ShareX](https://github.com/ShareX/ShareX) — an excellent open-source capture
  suite; this project does not bundle or link it, but its scrolling capture is a
  reasonable manual fallback for editors that are not supported yet.

No third-party source code is copied into this repository.
