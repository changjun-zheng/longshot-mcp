from __future__ import annotations

import pytest

from longshot.cdp import CDPError, loopback_url


def test_loopback_url_builds_list_endpoint() -> None:
    assert loopback_url(9334, "/json/list") == "http://127.0.0.1:9334/json/list"


@pytest.mark.parametrize("port", [0, -1, 65536, "9334", None])
def test_loopback_url_rejects_bad_ports(port) -> None:
    with pytest.raises(CDPError):
        loopback_url(port, "/json/list")


@pytest.mark.parametrize(
    "path", ["/", "/json", "http://evil.example/json/list", "/json/version/../list"]
)
def test_loopback_url_rejects_unknown_paths(path: str) -> None:
    with pytest.raises(CDPError):
        loopback_url(9334, path)
