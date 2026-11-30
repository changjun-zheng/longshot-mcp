"""Minimal Chrome DevTools Protocol client.

Only what a screenshot pipeline needs: JSON-RPC over the page target's
websocket, plus calls into a helper object injected into the page.

The HTTP endpoint is deliberately restricted to the loopback interface: the
only supported peers are local browser/Electron devtools servers.
"""

from __future__ import annotations

import base64
import ipaddress
import json
import urllib.error
import urllib.request
from typing import Any

from websocket import create_connection

LOOPBACK = "127.0.0.1"


class CDPError(RuntimeError):
    """Raised when the page or the browser refuses a CDP command."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D401
        raise CDPError(f"CDP endpoint tried to redirect to {newurl!r}")


def loopback_url(port: int, path: str) -> str:
    """Build an http URL that can only ever point at the local machine."""
    if not isinstance(port, int) or not 1 <= port <= 65535:
        raise CDPError(f"invalid port: {port!r}")
    if path not in ("/json/list", "/json/version"):
        raise CDPError(f"unsupported CDP path: {path!r}")
    if not ipaddress.ip_address(LOOPBACK).is_loopback:
        raise CDPError("CDP host must be a loopback address")
    return f"http://{LOOPBACK}:{port}{path}"


class CDP:
    def __init__(self, ws_url: str, timeout: float = 30.0) -> None:
        # Chrome rejects DevTools websocket handshakes that carry an Origin
        # header, so never send one (avoids --remote-allow-origins).
        self._ws = create_connection(
            ws_url,
            timeout=timeout,
            max_size=128 * 1024 * 1024,
            suppress_origin=True,
        )
        self._next_id = 0
        self._helper_id: str | None = None
        self.events: list[dict] = []

    def send(self, method: str, **params: Any) -> dict:
        self._next_id += 1
        msg_id = self._next_id
        self._ws.send(json.dumps({"id": msg_id, "method": method, "params": params}))
        while True:
            message = json.loads(self._ws.recv())
            if message.get("id") == msg_id:
                if "error" in message:
                    raise CDPError(f"{method} failed: {message['error']}")
                return message.get("result", {})
            self.events.append(message)

    def eval_value(self, expression: str) -> Any:
        """Evaluate a constant expression authored in this package."""
        result = self.send(
            "Runtime.evaluate",
            expression=expression,
            returnByValue=True,
            awaitPromise=True,
        )
        if result.get("exceptionDetails"):
            raise CDPError(f"JS error: {json.dumps(result['exceptionDetails'])[:600]}")
        return result.get("result", {}).get("value")

    def bind_helper(self, helper_js: str, name: str = "window.__longshot") -> None:
        """Install the helper object and remember its objectId."""
        self.eval_value(helper_js)
        result = self.send("Runtime.evaluate", expression=name, returnByValue=False)
        object_id = result.get("result", {}).get("objectId")
        if not object_id:
            raise CDPError(f"could not bind {name}")
        self._helper_id = object_id

    def call(self, fn_decl: str, *args: Any) -> Any:
        """Call a method on the bound helper; arguments travel as CDP arguments."""
        if self._helper_id is None:
            raise CDPError("helper not bound")
        result = self.send(
            "Runtime.callFunctionOn",
            objectId=self._helper_id,
            functionDeclaration=fn_decl,
            arguments=[{"value": arg} for arg in args],
            returnByValue=True,
            awaitPromise=True,
        )
        if result.get("exceptionDetails"):
            raise CDPError(f"JS error: {json.dumps(result['exceptionDetails'])[:600]}")
        return result.get("result", {}).get("value")

    def close(self) -> None:
        try:
            self._ws.close()
        except Exception:  # noqa: BLE001 - best effort
            pass


def list_targets(port: int, timeout: float = 5.0) -> list[dict]:
    url = loopback_url(port, "/json/list")
    opener = urllib.request.build_opener(_NoRedirect)
    try:
        with opener.open(url, timeout=timeout) as response:
            return json.load(response)
    except (urllib.error.URLError, TimeoutError) as exc:
        raise CDPError(f"cannot reach CDP on port {port}: {exc}") from exc


def find_page_target(port: int) -> dict:
    """Return the workbench page target of a running VS Code instance."""
    targets = list_targets(port)
    pages = [
        target
        for target in targets
        if target.get("type") == "page" and "workbench" in (target.get("url") or "")
    ]
    if not pages:
        listing = [(t.get("type"), (t.get("url") or "")[:60]) for t in targets]
        raise CDPError(f"no workbench page target on port {port}: {listing}")
    return pages[0]


def capture_png(cdp: CDP, clip: dict) -> bytes:
    result = cdp.send(
        "Page.captureScreenshot",
        format="png",
        fromSurface=True,
        captureBeyondViewport=False,
        clip={
            "x": round(clip["x"], 2),
            "y": round(clip["y"], 2),
            "width": round(clip["width"], 2),
            "height": round(clip["height"], 2),
            "scale": 1,
        },
    )
    return base64.b64decode(result["data"])
