from __future__ import annotations

from pathlib import Path

from longshot.project import search_project


def _make_project(tmp_path: Path) -> Path:
    root = tmp_path / "demo"
    (root / "src" / "service").mkdir(parents=True)
    (root / "src" / "web").mkdir(parents=True)
    (root / "node_modules" / "pkg").mkdir(parents=True)
    (root / "target").mkdir()
    (root / ".git").mkdir()
    (root / "src" / "service" / "OrderService.java").write_text(
        "public class OrderService {\n"
        "  // 创建订单\n"
        "  public Order createOrder(Request request) {\n"
        "    validate(request);\n"
        "    return save(request);\n"
        "  }\n"
        "\n"
        "  public void cancelOrder(String id) {}\n"
        "}\n",
        encoding="utf-8",
    )
    (root / "src" / "web" / "OrderController.java").write_text(
        "class OrderController {\n"
        "  private OrderService service;\n"
        "  void submit() { service.createOrder(null); }\n"
        "}\n",
        encoding="utf-8",
    )
    (root / "node_modules" / "pkg" / "index.js").write_text("createOrder()\n", encoding="utf-8")
    (root / "target" / "OrderService.class").write_bytes(b"createOrder\x00\x01")
    (root / ".git" / "config").write_text("createOrder\n", encoding="utf-8")
    return root


def test_search_project_groups_matches_by_file_with_lines_and_context(
    tmp_path: Path,
) -> None:
    root = _make_project(tmp_path)

    result = search_project(root, "createOrder", context_lines=1)

    assert result["ok"] is True
    assert result["project_dir"] == str(root.resolve())
    assert result["files_scanned"] == 2
    assert result["files_matched"] == 2
    assert result["match_count"] == 2
    assert result["truncated"] is False
    by_path = {entry["path"]: entry for entry in result["files"]}
    assert set(by_path) == {
        "src/service/OrderService.java",
        "src/web/OrderController.java",
    }
    service = by_path["src/service/OrderService.java"]
    assert service["absolute_path"] == str((root / "src/service/OrderService.java").resolve())
    match = service["matches"][0]
    assert match["line"] == 3
    assert "public Order createOrder" in match["text"]
    assert [entry["line"] for entry in match["context"]] == [2, 3, 4]
    assert match["context"][0]["text"] == "  // 创建订单"


def test_search_project_skips_ignored_hidden_and_binary_files(tmp_path: Path) -> None:
    root = _make_project(tmp_path)
    (root / ".hidden.java").write_text("createOrder\n", encoding="utf-8")

    result = search_project(root, "createOrder")

    paths = [entry["path"] for entry in result["files"]]
    assert all("node_modules" not in path for path in paths)
    assert all("target" not in path for path in paths)
    assert all(".git" not in path for path in paths)
    assert ".hidden.java" not in paths
    assert result["skipped_files"] == 0


def test_search_project_file_pattern_and_case_sensitivity(tmp_path: Path) -> None:
    root = _make_project(tmp_path)

    only_java = search_project(root, "createOrder", file_pattern="*.java")
    assert only_java["files_scanned"] == 2
    assert only_java["match_count"] == 2

    only_controller = search_project(root, "createOrder", file_pattern="**/*Controller.java")
    assert [entry["path"] for entry in only_controller["files"]] == [
        "src/web/OrderController.java"
    ]

    lower = search_project(root, "createorder", case_sensitive=False)
    assert lower["match_count"] == 2
    upper = search_project(root, "createorder", case_sensitive=True)
    assert upper["ok"] is True
    assert upper["match_count"] == 0
    assert upper["files"] == []


def test_search_project_chinese_query_and_utf8_source(tmp_path: Path) -> None:
    root = _make_project(tmp_path)
    result = search_project(root, "创建订单")
    assert result["match_count"] == 1
    assert result["files"][0]["path"] == "src/service/OrderService.java"
    assert result["files"][0]["matches"][0]["line"] == 2


def test_search_project_respects_max_results_and_reports_truncation(tmp_path: Path) -> None:
    root = _make_project(tmp_path)
    result = search_project(root, "createOrder", max_results=1)
    assert result["match_count"] == 1
    assert result["files_matched"] == 1
    assert result["truncated"] is True


def test_search_project_clamps_context_and_handles_invalid_roots(tmp_path: Path) -> None:
    root = _make_project(tmp_path)
    result = search_project(root, "createOrder", context_lines=99)
    assert all(len(m["context"]) <= 11 for f in result["files"] for m in f["matches"])

    missing = search_project(tmp_path / "nope", "x")
    assert missing["ok"] is False and "project directory not found" in missing["error"]
    empty = search_project(root, "   ")
    assert empty["ok"] is False and "query" in empty["error"]


def test_search_project_decodes_gb18030_sources(tmp_path: Path) -> None:
    root = tmp_path / "gbk"
    root.mkdir()
    (root / "Legacy.java").write_bytes(
        "class Legacy { // 订单服务\n  void createOrder() {}\n}\n".encode("gb18030")
    )
    result = search_project(root, "订单服务")
    assert result["match_count"] == 1
    assert result["files"][0]["matches"][0]["line"] == 1
