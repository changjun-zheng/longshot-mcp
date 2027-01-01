# longshot-mcp

English | [简体中文](README.zh-CN.md)

A Model Context Protocol (MCP) tool that takes **real-pixel long screenshots of
code editors** — the whole file, or only the ranges you care about.

Current support: **VS Code** (and editors built on the same Electron/Monaco
stack) on Windows. JetBrains IDEs are not supported yet.

- [Overview](#overview)
- [Features](#features)
- [Requirements](#requirements)
- [Install](#install)
- [Usage: CLI](#usage-cli)
- [Usage: MCP](#usage-mcp)
- [Daily VS Code setup](#daily-vs-code-setup)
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
- **Verification built in**: every run reports per-region coverage
  (`coverage_complete`, `covered_to_line`, `stop_reason`), a black-frame check and
  per-seam confirmation in `run.json`; `problems[]` lists everything a strict run
  would fail on.
- **Offline inspection**: `longshot verify <out_dir>` (and the `verify_capture`
  MCP tool) audits a saved capture directory without launching an editor, and
  `longshot restitch <out_dir>` rebuilds `proof.png` from its frames even after
  the directory has been moved.
- **Deterministic window size**: the capture window is resized through Win32
  `SetWindowPos` before the first frame, so image widths stay the same across
  runs even on VS Code builds that dropped the old window-size settings.
- **Project-aware capture**: pass `--project <folder>` (or MCP `project_dir`) to
  open the file inside its project workspace. The Chat/Agents auxiliary bar stays
  hidden and the Explorer sidebar is collapsed automatically, so project windows
  keep the same full-width editor as single-file captures.
- **Project code navigation for agents**: `longshot search <project> <query>`
  (and the `search_project_code` MCP tool) finds literal text across source
  files while skipping hidden, VCS and build folders, and returns grouped
  matches with 1-based line numbers and context. The MCP `read_project_file`
  tool returns numbered lines inside the project so an agent can confirm exact
  method boundaries before choosing the `lines` range to capture.
- **Daily VS Code setup (optional)**: `--use-daily-setup` (MCP
  `use_daily_setup`) auto-detects your daily extensions directory and reads
  only `workbench.colorTheme` and `editor.fontSize` from your `settings.json`
  (JSONC comments and trailing commas supported). Explicit `--extensions-dir`,
  `--theme` and `--font-size` override detected values. The capture still uses
  a throwaway profile, so your running editor and account login stay isolated;
  hover/git-blame popups and scrollbars stay hidden for stable seams.
- **Non-intrusive**: a throwaway profile and a separate window are used; the
  window is closed when the capture ends. Your running editor is never touched,
  and no OS-level synthetic mouse or keyboard input is sent (project mode
  collapses its own sidebar through the DevTools connection inside the
  isolated capture window).
- **Two front ends**: a CLI for humans and an MCP server for agents.

## Requirements

| | |
|---|---|
| OS | Windows 10/11 (developed and tested on 10.0.26200) |
| Editor | VS Code 1.148 and 1.151 (validated; other versions may need selector updates) |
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

`longshot` then runs from anywhere, with the `capture`, `search`, `restitch`,
`verify` and `serve` subcommands.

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

# open the file inside its project workspace (sidebar collapsed automatically)
uv run longshot capture src/main/java/com/example/order/service/OrderService.java \
  --project . --out artifacts/order-service --strict

# reuse your daily VS Code extensions, theme and font size (account stays isolated)
uv run longshot capture src/main/java/com/example/order/service/OrderService.java \
  --project . --use-daily-setup --window-size 1400x800 --out artifacts/order-service --strict

# reuse an explicit extension set
uv run longshot capture samples/Sample.java --extensions-dir "%USERPROFILE%\.vscode\extensions"

# keep the window open for inspection
uv run longshot capture samples/Sample.java --keep-window
```

Offline commands work on a saved capture directory without starting VS Code.
They print JSON on stdout and exit 0 when `ok` is true, otherwise 1:

```bash
# audit frames, proof.png, layout and verification results
uv run longshot verify artifacts/demo

# rebuild proof.png and overlaps from the saved frames (also after moving the folder)
uv run longshot restitch artifacts/demo

# print the installed version
uv run longshot --version

# find where a class or method lives before capturing (read-only)
uv run longshot search . "createOrder" --file-pattern "*.java"
```

| Command | Meaning |
|---|---|
| `longshot capture <file> [options]` | capture a file in an isolated VS Code window |
| `longshot search <project> <query>` | find literal text in a project's source files; JSON with grouped matches and 1-based line numbers |
| `longshot verify <out_dir>` | audit a saved capture directory; JSON on stdout, exit 0 when ok |
| `longshot restitch <out_dir>` | rebuild `proof.png` from the frames in `<out_dir>`; JSON on stdout, exit 0 when ok |
| `longshot serve` | run the MCP server on stdio |
| `longshot --version` | print the version |

Options for `longshot capture`:

| Option | Default | Meaning |
|---|---|---|
| `--from-line`, `--to-line` | `1`, end of file | inclusive line range |
| `--lines` | – | comma separated ranges, e.g. `10-40,80-120,150-`; overrides the two options above |
| `--out` | `artifacts/longshot/<timestamp>` | output directory |
| `--project` | – | project folder opened as the VS Code workspace around the file; the auxiliary bar is hidden and the Explorer sidebar collapsed so the editor keeps full width |
| `--profile` | `%TEMP%\longshot-mcp\profile` | profile used for the throwaway window |
| `--port` | first free `9334+` | devtools port |
| `--code-exe` | auto-detected | path to `Code.exe` |
| `--extensions-dir` | – | reuse an extensions directory instead of `--disable-extensions` |
| `--use-daily-setup` | off | auto-detect your daily extensions directory and read theme/font size from your VS Code `settings.json`; explicit options override, account login is not shared |
| `--keep-window` | off | do not close the window |
| `--theme` | editor default | colour theme for the capture window, e.g. `"Default Light+"` |
| `--font-size` | editor default | font size in the capture window |
| `--line-numbers` / `--no-line-numbers` | on | keep the line-number gutter in the image |
| `--minimap` / `--no-minimap` | on | whether the window shows a minimap (it is cropped out either way) |
| `--window-size` | `1200x800` | capture window size for reproducible image widths (resized with Win32 `SetWindowPos`, DPI aware); `none` lets VS Code decide |
| `--settle` | `0.4` | seconds to wait before each frame |
| `--overlap` | `80` | CSS pixels of overlap between frames |
| `--strict` | off | fail the run when coverage, seams or heights do not verify |

Options for `longshot search`:

| Option | Default | Meaning |
|---|---|---|
| `--file-pattern` | all text files | comma separated glob filter, e.g. `"*.java,*.kt"` or `"**/*Service.java"` |
| `--max-results` | `50` | maximum matches to return (clamped to 1..200) |
| `--context` | `2` | lines of context before and after each match (clamped to 0..5) |
| `--case-sensitive` | off | match case-sensitively |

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
client-launched process; the directory name stays unique even if two calls land
in the same second. Progress is reported once per captured frame, and
cancelling the request stops the capture between frames and closes the window.

Calls are serialised (they share one capture profile), so a second capture waits
for the first window to close. `capture_code_image` returns a compact summary by
default — `ok`, `proof`, `size_px`, covered lines, per-region coverage,
`problems`, `seams_verified`, `notes` — which is a few hundred tokens for an
agent. Pass `include_details=true` to get the per-frame and per-seam records
inline; the full record is always written to `run.json`. Pass `project_dir` to
open the file inside a local project workspace; the sidebar is collapsed so the
editor keeps full width. Pass `use_daily_setup=true` to reuse the local user's
daily extensions and theme/font size in the throwaway profile without sharing
their account login. Every parameter carries a schema description, and the
server publishes a title, description and instructions so clients that show MCP
servers as deferred tool namespaces (e.g. Codex) can describe them.

A typical agent workflow for a project assignment:

1. `search_project_code(project_dir, query)` to locate the class or method and
   its line numbers.
2. `read_project_file(project_dir, file, start_line, end_line)` when exact
   method boundaries are needed.
3. `capture_code_image(file, project_dir, lines, strict=true, use_daily_setup=true)`
   to capture only the selected code ranges from a real VS Code window.
4. `verify_capture(out_dir)` to audit the saved frames, `proof.png`, layout and
   verification record offline.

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
| `capture_code_image` | capture a file (or `lines="10-40,80-120"` for selected parts) and return the proof path plus verification; `project_dir` opens it inside its project workspace, `use_daily_setup=true` reuses daily extensions/theme/font size, and `include_details=true` adds per-frame and per-seam records |
| `search_project_code` | read-only literal search in a project (`query`, optional `file_pattern`, `max_results`, `context_lines`, `case_sensitive`), returning matches grouped by file with 1-based line numbers and context |
| `read_project_file` | read numbered source lines from a file inside a project (`start_line`, `end_line`, `max_lines` up to 400) so an agent can confirm exact method boundaries before choosing capture ranges |
| `verify_capture` | audit a saved capture directory (`out_dir`) offline and return `{ok, directory, proof, checks, problems}` |
| `restitch_capture` | rebuild `proof.png` from the frames of an earlier run (`{"ok": false, "error": ...}` if the directory is not a readable capture) |
| `capture_environment` | report the detected editor executable and profile location |

## Daily VS Code setup

`--use-daily-setup` (CLI) and `use_daily_setup=true` (MCP) make the capture
window resemble your daily VS Code without touching your running editor or
sharing your account session:

- **Extensions**: auto-detects `%USERPROFILE%\.vscode\extensions`. If that
  directory does not exist, extensions stay disabled and the run notes say so.
  An explicit `--extensions-dir` / `extensions_dir` overrides detection.
- **Appearance**: reads only `workbench.colorTheme` and `editor.fontSize`
  (clamped to 6..72) from `%APPDATA%\Code\User\settings.json`. JSONC comments,
  block comments and trailing commas are supported. Explicit `--theme`,
  `--font-size` / `theme`, `font_size` override detected values.
- **Isolation**: captures still use a throwaway `--user-data-dir`; account
  login, extension sign-in state, snippets, keybindings and workspace state are
  not shared.
- **Stable pixels**: the throwaway profile disables editor hover, git blame
  hover, code lens, folding, word wrap, inlay hints and scrollbars, so
  extension popups cannot cover code or contaminate seams during a capture.
- **Diagnostics**: `run.json` notes record the detected extensions directory
  and appearance values, and `options` records the resolved `extensions_dir`,
  `use_daily_setup`, `theme` and `font_size`.
- **Large fonts**: if your daily font size is large, pass a wider window such
  as `--window-size 1400x800` / `window_size="1400x800"` so long code lines are
  not clipped horizontally.

## Output

```
artifacts/longshot/<timestamp>/
  frame_00.png ...   # one viewport per frame, in device pixels
  proof.png          # stitched RGB image
  run.json           # options, per-frame and per-seam metadata, verification
```

`run.json` records, for every frame, its scroll position, first visible line,
clip rectangle and a stabilisation delta; for every seam, the geometric overlap,
the pixel-verified overlap and whether the two agreed. `options.project_dir` is
set when the capture opened a project folder; `options.use_daily_setup`,
`options.extensions_dir`, `options.theme` and `options.font_size` record the
resolved daily setup values.

### Verification

Every run reports what it checked in `run.json` under `verification`:

| Field | Meaning |
|---|---|
| `regions[]` | per range: `from_line`, `to_line`, `frames`, `size_px`, `height_deviation_pct`, `coverage_complete`, `covered_to_line`, `stop_reason` (0.5% height deviation or more is a problem) |
| `all_frames_visible_content` | no blank/black frame |
| `seams_verified` | every seam aligns within anti-aliasing noise (≈0.05 dark, ≈0.5 light themes) |
| `content.line_numbers_continuous` | each frame's line number agrees with its scroll position (catches a skipped or duplicated viewport) |
| `content.text_matches` | the first visible line of every frame, and the last visible line of the final frame, equal the lines in the file on disk |
| `problems[]` | everything that failed; `--strict` turns a non-empty list into a failing exit code while still writing `proof.png` and `run.json` |

`stop_reason` explains why a region's capture loop ended: `covered` (requested
lines reached), `bottom` (end of the file), `max_frames`, `scroll_failed`,
`no_movement` or `target_reached`. `coverage_complete` is false when the loop
stopped before `to_line` or the end of the file, and `covered_to_line` is the
last line the crop actually contains — so a request past the end of the file
shows up as `coverage stopped at line N < requested M` in `problems[]`.

The text comparison ignores leading/trailing whitespace, because the editor draws
indentation as non-breaking spaces; it compares the first 300 characters, which
is enough to catch a wrong or shifted line.

### Offline audit

`longshot verify <out_dir>` (or the `verify_capture` MCP tool) checks a saved
capture without opening VS Code and returns
`{ok, directory, proof, checks, problems}`. Each entry in `checks` has a `name`,
`ok` and an optional `detail`:

| Check | Passes when |
|---|---|
| `record` | `run.json` exists and parses as a JSON object |
| `frames` | at least one frame is recorded |
| `frame_images` | every frame exists (recorded path, or the same file name inside the capture directory) and matches its recorded pixel size |
| `proof` | `proof.png` exists, opens, and matches the recorded `size_px` |
| `layout` | the recorded proof height equals the sum of region heights plus the 12 px × scale gap between regions |
| `verification` | neither `verification.problems[]` nor problems recomputed from the stored coverage/content flags are present |

`longshot restitch <out_dir>` and `restitch_capture` resolve frames the same
portable way, so a capture folder can be moved or copied to another machine and
still be rebuilt; a missing or unreadable frame returns `{"ok": false, "error": ...}`
instead of raising.

## How it works

1. Launch VS Code with `--user-data-dir=<throwaway> --remote-debugging-port=<free>`
   and `--goto <file>:<line>:1`; in project mode the workspace folder is appended
   after `--goto`. The throwaway profile keeps the Chat/Agents auxiliary bar
   hidden, and the Explorer sidebar is collapsed by clicking VS Code's titlebar
   toggle (independent of keymap extensions) only when it is actually visible;
   it is re-checked after resizing and before every frame and fails the run if
   it cannot be collapsed.
2. Pin settings in the throwaway profile: smooth scrolling off, sticky scroll
   off, validation decorations off, updates off, plus folding, word wrap, inlay
   hints, code lens, hover and scrollbars off, and git decorations/blame hover
   off so the pixels stay stable even when daily extensions are loaded.
   `--use-daily-setup` reads only the daily theme and font size from the user's
   `settings.json` and passes their extension directory to VS Code.
3. Resize the new window to the requested size with Win32 `SetWindowPos`
   (per-monitor DPI aware). VS Code 1.151 removed `window.newWindowWidth` /
   `window.newWindowHeight` and inherits the previous window geometry, so the
   size has to be applied to the window itself; `run.json` records the requested
   size, the actual outer size and the resulting viewport.
4. Scroll by assigning `scrollTop` through `Runtime.callFunctionOn`, then capture
   the editor area with `Page.captureScreenshot`.
5. Reconstruct the overlap from the editor's own geometry (`.lines-content`
   offset, cross-checked against the gutter's line numbers), verify it against
   the pixels, and stitch RGB frames. `restitch_capture` repeats this step from
   `run.json` and the saved frames alone.
6. Close only the window created for this run, matched by its `--user-data-dir`.

The reasoning behind these choices, including the editor bugs that made them
necessary, is documented in [docs/gate0-validation.md](docs/gate0-validation.md).

## Limitations

- **Downward scrolling only.** A capture starts at its first requested line;
  an editor that is already scrolled further cannot be rewound.
- **Project search is literal.** `search` / `search_project_code` matches literal
  text (not regex or AST) and skips files above 2 MB; it is meant to locate code
  for capture, not to replace an IDE index.
- **The window uses a throwaway profile.** It has no signed-in account and, by
  default, no extensions. `--extensions-dir` reuses the extensions while keeping
  the profile isolated; `--use-daily-setup` detects the extensions directory and
  reads theme/font size from your user settings, but account state, snippets,
  keybindings and other settings are still not shared. Large daily font sizes
  may need a wider `--window-size` (e.g. `1400x800`) so long lines are not
  clipped, and loading many extensions can increase startup time.
- **Extension UI is deliberately quiet.** Hover tooltips, git blame popups and
  editor scrollbars are disabled in the capture profile so they cannot cover
  code or break seam verification.
- **Device pixels.** On a 200% display the image is twice the CSS size; the
  ratio is measured per run.
- **Internal editor DOM.** Selectors such as `.lines-content` and
  `.overflow-guard` are not public API; a VS Code upgrade can break them. A
  gutter-based fallback exists but has not been exercised on newer builds.
- **One monitor per run.** Moving the window to a display with a different scale
  changes the viewport size mid-run.
- **Window resizing is Win32-specific.** `--window-size` resizes the launched
  window with `SetWindowPos`, so it needs an interactive desktop session;
  `--window-size none` skips the resize and lets VS Code pick the size.
- **Occluded windows capture correctly; minimized windows have not been tested.**

## Roadmap

- **JetBrains IDEs** (IDEA, PyCharm): not planned for the near term. The
  outside-in routes were measured and do not work — the details are in
  [docs/native-platform-notes.md](docs/native-platform-notes.md). The plugin
  design that would work is written down in
  [docs/jetbrains-plugin-plan.md](docs/jetbrains-plugin-plan.md) but is not
  implemented.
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
