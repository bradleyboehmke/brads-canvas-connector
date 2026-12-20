"""The Canvas client: the only module that talks HTTP to Canvas.

It handles authentication, pagination, rate limits and errors, so the rest of
the library works with plain JSON.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping
from typing import Any

import httpx

TOKEN_VAR = "CANVAS_API_TOKEN"
BASE_URL_VAR = "CANVAS_BASE_URL"
AUTH_VAR = "CANVAS_AUTH"
PROXY_AUTH = "proxy"  # a cloud run: Anthropic's proxy adds the token (ADR 0006)
MAX_RATE_LIMIT_RETRIES = 3


class CanvasError(Exception):
    """Canvas returned an error, or could not be reached."""


class CanvasAuthError(CanvasError):
    """Canvas rejected the API token."""


class CanvasNotFound(CanvasError):
    """Canvas has no such resource."""


class CanvasUnavailable(CanvasError):
    """Canvas answered 503: the resource isn't ready yet, so try again shortly."""


class ConfigError(Exception):
    """The connector is not configured: an environment variable is missing."""


class CanvasClient:
    def __init__(
        self,
        base_url: str,
        token: str,
        *,
        proxy: bool = False,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._http = httpx.Client(
            base_url=base_url.rstrip("/") + "/api/v1",
            # In proxy mode the network secret adds the token outside this run (ADR 0006).
            headers={} if proxy else {"Authorization": f"Bearer {token}"},
            transport=transport,
            timeout=30.0,
        )
        self._sleep = sleep
        self._proxy = proxy
        self.web_url = base_url.rstrip("/")  # Canvas's address in a browser, for links
        self._graphql_url = base_url.rstrip("/") + "/api/graphql"

    @classmethod
    def from_env(cls, environ: Mapping[str, str], *, transport: httpx.BaseTransport | None = None) -> CanvasClient:
        """Build a client from the environment. With ``CANVAS_AUTH=proxy`` the
        client sends no token: a network secret outside the run adds it."""
        token = environ.get(TOKEN_VAR, "").strip()
        base_url = environ.get(BASE_URL_VAR, "").strip()
        auth = environ.get(AUTH_VAR, "").strip()
        if auth not in ("", PROXY_AUTH):
            raise ConfigError(
                f"{AUTH_VAR}={auth!r} is not a sign-in mode. Set {AUTH_VAR}={PROXY_AUTH} in a cloud "
                f"environment whose network secret adds the token, or leave it unset to use {TOKEN_VAR}."
            )
        proxy = auth == PROXY_AUTH
        if not token and not proxy:
            raise ConfigError(
                f"{TOKEN_VAR} is not set. Create a token in Canvas "
                f"(Account > Settings > New Access Token) and export it as {TOKEN_VAR}."
            )
        if not base_url:
            raise ConfigError(
                f"{BASE_URL_VAR} is not set. Export your Canvas address, "
                f"e.g. {BASE_URL_VAR}=https://canvas.example.edu"
            )
        return cls(base_url, "" if proxy else token, proxy=proxy, transport=transport)

    def get(self, path: str, params: Mapping[str, Any] | None = None) -> Any:
        """GET one resource and return its JSON."""
        return self._request("GET", path, params=params).json()

    def pause(self, seconds: float) -> None:
        """Wait, as between polls of a Canvas background job."""
        self._sleep(seconds)

    def post(self, path: str, body: Mapping[str, Any]) -> Any:
        """POST a JSON body and return Canvas's JSON reply."""
        return self._request("POST", path, body=body).json()

    def put(self, path: str, body: Mapping[str, Any]) -> Any:
        """PUT a JSON body and return Canvas's JSON reply."""
        return self._request("PUT", path, body=body).json()

    def delete(self, path: str) -> None:
        """DELETE a resource."""
        self._request("DELETE", path)

    def graphql(self, query: str, variables: Mapping[str, Any]) -> dict[str, Any]:
        """Run a Canvas GraphQL query or mutation and return its ``data``."""
        reply = self._request("POST", self._graphql_url, body={"query": query, "variables": dict(variables)}).json()
        if reply.get("errors"):
            raise CanvasError(f"Canvas refused the request: {error_messages(reply['errors'])}")
        data: dict[str, Any] = reply.get("data") or {}
        return data

    def download(self, url: str) -> bytes:
        """GET a file's bytes, such as a submission's attachment, following
        Canvas's redirect to where the file is stored."""
        return self._request("GET", url, follow_redirects=True).content

    def send_file(
        self, path: str, name: str, data: bytes, content_type: str, folder_id: int, on_duplicate: str = "rename"
    ) -> dict[str, Any]:
        """Send a file into a Canvas folder, e.g. ``path="/courses/1/files"``,
        and return the new file. Canvas hands back a storage address for the
        bytes; the API token is never sent there."""
        ticket = self.post(
            path,
            {"name": name, "size": len(data), "content_type": content_type, "parent_folder_id": folder_id, "on_duplicate": on_duplicate},
        )
        request = self._http.build_request("POST", ticket["upload_url"], data=ticket.get("upload_params", {}), files={"file": (name, data, content_type)})
        request.headers.pop("Authorization", None)
        try:
            response = self._http.send(request)
        except httpx.HTTPError as exc:
            raise CanvasError(f"Could not send {name} to Canvas: {exc}") from exc
        if response.is_redirect:  # older Canvas: confirm the upload where it points
            return dict(self._request("GET", response.headers["Location"]).json())
        if response.is_error:
            raise CanvasError(f"Sending {name} to Canvas failed with {response.status_code}: {_error_message(response)}")
        return dict(response.json())

    def get_all(self, path: str, params: Mapping[str, Any] | None = None, key: str | None = None) -> list[Any]:
        """GET a list, following Canvas pagination to the last page. ``key``
        names the list in each page when Canvas wraps it in an object, as it
        does for quiz submissions."""
        items: list[Any] = []
        response = self._request("GET", path, params={"per_page": 100, **(params or {})})
        items.extend(response.json()[key] if key else response.json())
        while next_link := response.links.get("next"):
            response = self._request("GET", next_link["url"])
            items.extend(response.json()[key] if key else response.json())
        return items

    def _request(
        self,
        method: str,
        url: str,
        *,
        params: Mapping[str, Any] | None = None,
        body: Mapping[str, Any] | None = None,
        follow_redirects: bool = False,
    ) -> httpx.Response:
        # A rate-limited request was refused before Canvas acted on it, so
        # retrying is safe for writes too.
        for attempt in range(MAX_RATE_LIMIT_RETRIES + 1):
            try:
                response = self._http.request(
                    method, url, params=params, json=body, follow_redirects=follow_redirects
                )
            except httpx.HTTPError as exc:
                raise CanvasError(f"Could not reach Canvas: {exc}") from exc
            if not _is_rate_limited(response):
                break
            if attempt == MAX_RATE_LIMIT_RETRIES:
                raise CanvasError("Canvas kept refusing requests (rate limit exceeded). Try again in a minute.")
            self._sleep(2.0**attempt)
        if response.status_code == 401:
            if self._proxy:
                raise CanvasAuthError(
                    f"Canvas rejected the sign-in ({AUTH_VAR}={PROXY_AUTH}): the network secret for "
                    f"{httpx.URL(self.web_url).host} is missing, expired or revoked. Create a new token "
                    "in Canvas and replace the network secret in the cloud environment."
                )
            raise CanvasAuthError(
                f"Canvas rejected the API token: it is missing, expired or revoked. "
                f"Create a new token in Canvas and update {TOKEN_VAR}."
            )
        if response.status_code == 404:
            raise CanvasNotFound(f"Canvas returned 404 for {url}: {_error_message(response)}")
        if response.status_code == 503:
            raise CanvasUnavailable(f"Canvas returned 503 for {url}: {_error_message(response)}")
        if response.is_error:
            raise CanvasError(f"Canvas returned {response.status_code} for {url}: {_error_message(response)}")
        return response


def _is_rate_limited(response: httpx.Response) -> bool:
    return response.status_code == 403 and "rate limit" in response.text.lower()


def _error_message(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        return response.text.strip() or response.reason_phrase
    if isinstance(body, dict):
        errors = body.get("errors")
        if isinstance(errors, list) and errors:
            return error_messages(errors)
        if isinstance(errors, dict):
            return str(errors)
        if "message" in body:
            return str(body["message"])
    return response.text.strip()


def error_messages(errors: list[Any]) -> str:
    return "; ".join(str(e.get("message", e)) if isinstance(e, dict) else str(e) for e in errors)
