"""A fake Canvas API: the single test seam.

Routes map a request path (without the /api/v1 prefix) to a saved JSON
response; a key such as ``"POST /courses/1/discussion_topics"`` routes one
method only. A route given as a list of responses is served as paginated pages,
linked with Canvas-style ``Link: <...>; rel="next"`` headers. Every request
the client sends is recorded so tests can check what was asked of Canvas.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import httpx

from canvas_connector.client import CanvasClient

BASE_URL = "https://canvas.example.edu"
FIXTURES = Path(__file__).parent / "fixtures" / "canvas"


def saved(name: str) -> Any:
    """Load a saved Canvas response from tests/fixtures/canvas/<name>.json."""
    return json.loads((FIXTURES / f"{name}.json").read_text())


class FakeCanvas:
    def __init__(self, routes: dict[str, Any] | None = None) -> None:
        self.routes: dict[str, Any] = dict(routes or {})
        self.requests: list[httpx.Request] = []
        # Responses to serve, in order, before falling back to routes.
        self.queued: list[httpx.Response] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.queued:
            return self.queued.pop(0)
        path = request.url.path.removeprefix("/api/v1")
        key = f"{request.method} {path}"
        if key not in self.routes and (request.method != "GET" or path not in self.routes):
            return httpx.Response(404, json={"errors": [{"message": "The specified resource does not exist."}]})
        body = self.routes.get(key, self.routes.get(path))
        if isinstance(body, Paged):
            page = int(request.url.params.get("page", "1"))
            headers = {}
            if page < len(body.pages):
                next_url = request.url.copy_set_param("page", str(page + 1))
                headers["Link"] = f'<{next_url}>; rel="next"'
            return httpx.Response(200, json=body.pages[page - 1], headers=headers)
        if callable(body):
            response: httpx.Response = body(request)
            return response
        return httpx.Response(200, json=body)

    def client(self, sleep: Callable[[float], None] = lambda _: None) -> CanvasClient:
        return CanvasClient(
            BASE_URL,
            "test-token",
            transport=httpx.MockTransport(self.handler),
            sleep=sleep,
        )

    def client_from_env(self, environ: Mapping[str, str]) -> CanvasClient:
        """A client built from environment settings, as the CLI builds one."""
        return CanvasClient.from_env(environ, transport=httpx.MockTransport(self.handler))

    def paths(self) -> list[str]:
        return [r.url.path.removeprefix("/api/v1") for r in self.requests]

    def writes(self) -> list[httpx.Request]:
        """Every request that could change Canvas."""
        return [r for r in self.requests if r.method != "GET"]


class Paged:
    """A route served as several pages."""

    def __init__(self, *pages: list[Any]) -> None:
        self.pages = list(pages)
