from __future__ import annotations

import asyncio
from pathlib import Path

from conftest import make_capture

from longshot import server


def _full_result(**overrides) -> dict:
    base = {
        "ok": True,
        "proof": "C:/out/proof.png",
        "out_dir": "C:/out",
        "frame_count": 6,
        "frames": [{"path": "frame_00.png"}],
        "overlaps": [{"seam_verified": True}],
        "geometry": {"line_height_css": 19.0},
        "verification": {
            "size_px": [100, 600],
            "first_line": 1,
            "last_line_in_image": 180,
            "regions": [{"region": 0}],
            "problems": [],
            "seams_verified": True,
            "all_frames_visible_content": True,
        },
        "notes": ["proof written"],
        "error": None,
        "aborted": False,
    }
    return {**base, **overrides}


def test_compact_keeps_the_essentials_and_drops_frame_detail() -> None:
    compact = server._compact(_full_result())
    assert compact["ok"] is True
    assert compact["proof"] == "C:/out/proof.png"
    assert compact["size_px"] == [100, 600]
    assert compact["last_line_in_image"] == 180
    assert compact["problems"] == []
    assert "frames" not in compact
    assert "overlaps" not in compact
    assert "run.json" in compact["details_omitted"]


def test_compact_surfaces_errors() -> None:
    compact = server._compact({"ok": False, "error": "boom", "verification": {}})
    assert compact["ok"] is False
    assert compact["error"] == "boom"
    assert compact["problems"] == []


def test_new_output_dir_is_unique_even_within_one_second(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(server, "MCP_OUTPUT_ROOT", tmp_path / "captures")
    first = server._new_output_dir()
    second = server._new_output_dir()
    assert first != second
    assert first.is_dir() and second.is_dir()
    assert first.parent == (tmp_path / "captures").resolve()


def test_restitch_reports_missing_directory_instead_of_raising(tmp_path: Path) -> None:
    result = server.restitch_capture(str(tmp_path / "nope"))
    assert result["ok"] is False
    assert "run.json" in result["error"]


def test_restitch_reports_corrupt_run_json(tmp_path: Path) -> None:
    (tmp_path / "run.json").write_text("{not json", encoding="utf-8")
    result = server.restitch_capture(str(tmp_path))
    assert result["ok"] is False
    assert "JSON" in result["error"]


def test_capture_rejects_bad_input_without_launching(tmp_path: Path) -> None:
    missing = asyncio.run(server.capture_code_image(str(tmp_path / "missing.java")))
    assert missing["ok"] is False and "file not found" in missing["error"]

    sample = tmp_path / "a.py"
    sample.write_text("x = 1\n", encoding="utf-8")
    bad_lines = asyncio.run(server.capture_code_image(str(sample), lines="10-5"))
    assert bad_lines["ok"] is False and "invalid lines" in bad_lines["error"]

    bad_window = asyncio.run(
        server.capture_code_image(str(sample), window_size="10x10")
    )
    assert bad_window["ok"] is False and "too small" in bad_window["error"]

    bad_range = asyncio.run(
        server.capture_code_image(str(sample), from_line=5, to_line=2)
    )
    assert bad_range["ok"] is False and "before" in bad_range["error"]


def test_server_publishes_instructions_for_deferred_tool_namespaces() -> None:
    # Codex lists local MCP servers as deferred namespaces described by the
    # server instructions; without them the namespace has no description.
    assert server.mcp.title == "Longshot"
    assert server.mcp.description
    assert "capture_code_image" in (server.mcp.instructions or "")


def test_capture_schema_documents_every_parameter_and_hides_ctx() -> None:
    tools = asyncio.run(server.mcp.list_tools())
    capture = next(t for t in tools if t.name == "capture_code_image")
    schema = (
        capture.inputSchema if hasattr(capture, "inputSchema") else capture.input_schema
    )
    props = schema["properties"]
    assert "ctx" not in props
    assert "include_details" in props
    assert "project_dir" in props
    assert "use_daily_setup" in props
    for name, spec in props.items():
        assert spec.get("description"), f"{name} has no description"


def test_capture_rejects_missing_project_directory(tmp_path: Path) -> None:
    sample = tmp_path / "a.py"
    sample.write_text("x = 1\n", encoding="utf-8")

    result = asyncio.run(
        server.capture_code_image(str(sample), project_dir=str(tmp_path / "nope"))
    )

    assert result["ok"] is False
    assert "project directory" in result["error"]


def test_capture_passes_project_directory_to_options(
    tmp_path: Path, monkeypatch
) -> None:
    project = tmp_path / "project"
    project.mkdir()
    sample = tmp_path / "a.py"
    sample.write_text("x = 1\n", encoding="utf-8")
    seen: dict = {}

    def fake_capture(options) -> dict:
        seen["options"] = options
        return _full_result()

    monkeypatch.setattr(server, "_capture", fake_capture)
    result = asyncio.run(
        server.capture_code_image(
            str(sample),
            project_dir=str(project),
            use_daily_setup=True,
            output_dir=str(tmp_path / "out"),
        )
    )

    assert result["ok"] is True
    assert seen["options"].project_dir == project.resolve()
    assert seen["options"].use_daily_setup is True


def test_read_project_file_tool_returns_lines_and_documents_schema(
    tmp_path: Path,
) -> None:
    project = tmp_path / "project"
    project.mkdir()
    (project / "OrderService.java").write_text(
        "class OrderService {\n  void createOrder() {}\n}\n", encoding="utf-8"
    )

    result = server.read_project_file(
        str(project), "OrderService.java", start_line=1, end_line=2
    )

    assert result["ok"] is True
    assert result["total_lines"] == 3
    assert [entry["line"] for entry in result["lines"]] == [1, 2]
    assert result["lines"][1]["text"] == "  void createOrder() {}"

    missing = server.read_project_file(str(tmp_path / "nope"), "x.java")
    assert missing["ok"] is False and "project directory not found" in missing["error"]
    outside = server.read_project_file(str(project), str(tmp_path / "x.txt"))
    assert outside["ok"] is False and "outside project" in outside["error"]

    tools = asyncio.run(server.mcp.list_tools())
    reader = next(t for t in tools if t.name == "read_project_file")
    schema = reader.inputSchema if hasattr(reader, "inputSchema") else reader.input_schema
    props = schema["properties"]
    assert {"project_dir", "file", "start_line", "end_line", "max_lines"} <= set(props)
    for name, spec in props.items():
        assert spec.get("description"), f"{name} has no description"
    assert "read_project_file" in (server.mcp.instructions or "")


def test_search_project_code_returns_grouped_matches(tmp_path: Path) -> None:
    project = tmp_path / "project"
    project.mkdir()
    (project / "OrderService.java").write_text(
        "class OrderService {\n  void createOrder() {}\n}\n", encoding="utf-8"
    )

    result = server.search_project_code(str(project), "createOrder", file_pattern="*.java")

    assert result["ok"] is True
    assert result["match_count"] == 1
    assert result["files"][0]["absolute_path"] == str(
        (project / "OrderService.java").resolve()
    )
    assert result["files"][0]["matches"][0]["line"] == 2


def test_search_project_code_reports_missing_directory_and_documents_schema(
    tmp_path: Path,
) -> None:
    missing = server.search_project_code(str(tmp_path / "nope"), "x")
    assert missing["ok"] is False and "project directory not found" in missing["error"]
    empty = server.search_project_code(str(tmp_path), " ")
    assert empty["ok"] is False and "query" in empty["error"]

    tools = asyncio.run(server.mcp.list_tools())
    search = next(t for t in tools if t.name == "search_project_code")
    schema = (
        search.inputSchema if hasattr(search, "inputSchema") else search.input_schema
    )
    props = schema["properties"]
    assert {"project_dir", "query", "file_pattern", "max_results", "context_lines",
            "case_sensitive"} <= set(props)
    for name, spec in props.items():
        assert spec.get("description"), f"{name} has no description"
    assert "search_project_code" in (server.mcp.instructions or "")


def test_verify_capture_reports_missing_directory_instead_of_raising(
    tmp_path: Path,
) -> None:
    result = server.verify_capture(str(tmp_path / "nope"))
    assert result["ok"] is False
    assert result["problems"]
    assert result["checks"][0]["name"] == "record"
    assert result["checks"][0]["ok"] is False


def test_verify_capture_passes_a_healthy_capture(tmp_path: Path) -> None:
    capture = make_capture(tmp_path / "capture")
    result = server.verify_capture(str(capture))
    assert result["ok"] is True
    assert result["problems"] == []
    assert [entry["name"] for entry in result["checks"]] == [
        "record",
        "frames",
        "frame_images",
        "proof",
        "layout",
        "verification",
    ]


def test_verify_capture_schema_documents_out_dir() -> None:
    tools = asyncio.run(server.mcp.list_tools())
    verify = next(t for t in tools if t.name == "verify_capture")
    schema = (
        verify.inputSchema if hasattr(verify, "inputSchema") else verify.input_schema
    )
    assert schema["properties"]["out_dir"].get("description")
    assert "verify_capture" in (server.mcp.instructions or "")
