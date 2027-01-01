"""Read-only source search inside a local project for agent-guided captures."""

from __future__ import annotations

import fnmatch
import os
from pathlib import Path, PurePosixPath

IGNORED_DIRS = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        ".idea",
        ".vscode",
        ".gradle",
        ".mvn",
        "__pycache__",
        "node_modules",
        "target",
        "build",
        "dist",
        "out",
        "bin",
        "obj",
        "vendor",
        "venv",
        ".venv",
        "coverage",
        "logs",
    }
)
MAX_FILE_BYTES = 2_000_000
MAX_SCAN_FILES = 5000
MAX_RESULTS = 200
MAX_CONTEXT_LINES = 5
MAX_TEXT_CHARS = 400


def _is_ignored_dir(name: str) -> bool:
    """Return whether a directory should be skipped during project search."""
    return name.startswith(".") or name in IGNORED_DIRS


def _decode_text(raw: bytes) -> str | None:
    """Decode source bytes as UTF-8 (then GB18030), or return None for binary data."""
    if b"\x00" in raw[:4096]:
        return None
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        pass
    try:
        return raw.decode("gb18030")
    except UnicodeDecodeError:
        return None


def _matches_patterns(relative_path: str, patterns: list[str]) -> bool:
    """Return whether a POSIX relative path matches any glob pattern."""
    if not patterns:
        return True
    posix = PurePosixPath(relative_path)
    return any(
        fnmatch.fnmatch(relative_path, pattern)
        or posix.match(pattern)
        or fnmatch.fnmatch(posix.name, pattern)
        for pattern in patterns
    )


def _preview(line: str) -> str:
    """Trim trailing whitespace and cap a source line for compact JSON output."""
    text = line.rstrip()
    if len(text) > MAX_TEXT_CHARS:
        return text[:MAX_TEXT_CHARS] + "…"
    return text


def search_project(
    project_dir: Path | str,
    query: str,
    *,
    file_pattern: str | None = None,
    max_results: int = 50,
    context_lines: int = 2,
    case_sensitive: bool = False,
) -> dict:
    """Search source files in a local project for a literal text query.

    Args:
        project_dir: Project root directory to scan.
        query: Literal text to find, such as a class or method name.
        file_pattern: Optional comma-separated glob patterns (for example
            ``"*.java,*.kt"``) to restrict which files are searched.
        max_results: Upper bound on returned matches, clamped to 1..200.
        context_lines: Lines of context around each match, clamped to 0..5.
        case_sensitive: Whether matching is case-sensitive.

    Returns:
        A JSON-serialisable dict with ``ok``, ``files`` (grouped matches with
        relative and absolute paths), counters, ``truncated``, ``skipped_files``
        and ``warnings``. Missing directories and invalid input return
        ``{"ok": False, "error": ...}`` instead of raising.
    """
    root = Path(project_dir).expanduser().resolve()
    if not root.is_dir():
        return {"ok": False, "error": f"project directory not found: {root}"}
    needle = query.strip()
    if not needle:
        return {"ok": False, "error": "query must not be empty"}

    limit = max(1, min(int(max_results), MAX_RESULTS))
    context = max(0, min(int(context_lines), MAX_CONTEXT_LINES))
    patterns = [part.strip() for part in (file_pattern or "").split(",") if part.strip()]
    want = needle if case_sensitive else needle.lower()

    files_scanned = 0
    skipped_files = 0
    matches_count = 0
    truncated = False
    matched_files: list[dict] = []
    warnings: list[str] = []

    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(name for name in dirnames if not _is_ignored_dir(name))
        for name in sorted(filenames):
            if name.startswith("."):
                continue
            path = Path(dirpath) / name
            try:
                relative = path.relative_to(root).as_posix()
            except ValueError:
                continue
            if not _matches_patterns(relative, patterns):
                continue
            if files_scanned >= MAX_SCAN_FILES:
                truncated = True
                break
            try:
                if path.stat().st_size > MAX_FILE_BYTES:
                    skipped_files += 1
                    continue
                raw = path.read_bytes()
            except OSError as exc:
                skipped_files += 1
                if len(warnings) < 20:
                    warnings.append(f"{relative}: {exc.strerror or exc}")
                continue
            text = _decode_text(raw)
            if text is None:
                skipped_files += 1
                continue
            files_scanned += 1
            lines = text.splitlines()
            lowered = None if case_sensitive else [line.lower() for line in lines]
            file_matches: list[dict] = []
            for index, line in enumerate(lines):
                haystack = line if case_sensitive else lowered[index]
                if want not in haystack:
                    continue
                start = max(0, index - context)
                end = min(len(lines), index + context + 1)
                file_matches.append(
                    {
                        "line": index + 1,
                        "text": _preview(line),
                        "context": [
                            {"line": number + 1, "text": _preview(lines[number])}
                            for number in range(start, end)
                        ],
                    }
                )
                matches_count += 1
                if matches_count >= limit:
                    truncated = True
                    break
            if file_matches:
                matched_files.append(
                    {
                        "path": relative,
                        "absolute_path": str(path.resolve()),
                        "matches": file_matches,
                    }
                )
            if truncated:
                break
        if truncated:
            break

    return {
        "ok": True,
        "project_dir": str(root),
        "query": needle,
        "case_sensitive": case_sensitive,
        "file_pattern": file_pattern or "",
        "files_scanned": files_scanned,
        "files_matched": len(matched_files),
        "match_count": matches_count,
        "truncated": truncated,
        "skipped_files": skipped_files,
        "files": matched_files,
        "warnings": warnings,
    }
