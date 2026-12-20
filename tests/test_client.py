import httpx
import pytest

from canvas_connector.client import (
    CanvasAuthError,
    CanvasClient,
    CanvasError,
    ConfigError,
)
from fake_canvas import FakeCanvas, Paged


def test_missing_token_names_the_environment_variable() -> None:
    with pytest.raises(ConfigError, match="CANVAS_API_TOKEN"):
        CanvasClient.from_env({"CANVAS_BASE_URL": "https://canvas.example.edu"})


def test_missing_base_url_names_the_environment_variable() -> None:
    with pytest.raises(ConfigError, match="CANVAS_BASE_URL"):
        CanvasClient.from_env({"CANVAS_API_TOKEN": "abc"})


def test_sends_the_token_as_a_bearer_header() -> None:
    fake = FakeCanvas({"/users/self": {"id": 1}})
    fake.client().get("/users/self")
    assert fake.requests[0].headers["Authorization"] == "Bearer test-token"


def test_rejected_token_says_to_replace_it() -> None:
    fake = FakeCanvas()
    fake.queued.append(httpx.Response(401, json={"errors": [{"message": "Invalid access token."}]}))
    with pytest.raises(CanvasAuthError, match="CANVAS_API_TOKEN"):
        fake.client().get("/users/self")


def test_follows_pagination_until_the_last_page() -> None:
    fake = FakeCanvas({"/courses": Paged([{"id": 1}, {"id": 2}], [{"id": 3}])})
    assert fake.client().get_all("/courses") == [{"id": 1}, {"id": 2}, {"id": 3}]
    assert len(fake.requests) == 2


def test_waits_and_retries_when_rate_limited() -> None:
    waits: list[float] = []
    fake = FakeCanvas({"/users/self": {"id": 1}})
    fake.queued.append(httpx.Response(403, text="403 Forbidden (Rate Limit Exceeded)"))
    assert fake.client(sleep=waits.append).get("/users/self") == {"id": 1}
    assert len(waits) == 1


def test_gives_up_after_repeated_rate_limits() -> None:
    fake = FakeCanvas({"/users/self": {"id": 1}})
    fake.queued.extend(httpx.Response(403, text="403 Forbidden (Rate Limit Exceeded)") for _ in range(10))
    with pytest.raises(CanvasError, match="rate limit"):
        fake.client().get("/users/self")


def test_other_errors_report_the_status_and_canvas_message() -> None:
    fake = FakeCanvas()
    with pytest.raises(CanvasError, match="404.*does not exist"):
        fake.client().get("/courses/999")


def proxy_client(fake: FakeCanvas, **env: str) -> CanvasClient:
    """A client built from a cloud environment where Anthropic's proxy adds the token."""
    environ = {"CANVAS_AUTH": "proxy", "CANVAS_BASE_URL": "https://canvas.example.edu", **env}
    return CanvasClient.from_env(environ, transport=httpx.MockTransport(fake.handler))


def test_proxy_mode_needs_no_token_and_sends_no_authorization_header() -> None:
    fake = FakeCanvas({"/users/self": {"id": 1}})
    assert proxy_client(fake).get("/users/self") == {"id": 1}
    assert "Authorization" not in fake.requests[0].headers


def test_rejected_sign_in_in_proxy_mode_names_the_network_secret() -> None:
    fake = FakeCanvas()
    fake.queued.append(httpx.Response(401, json={"errors": [{"message": "Invalid access token."}]}))
    with pytest.raises(CanvasAuthError, match="network secret") as error:
        proxy_client(fake).get("/users/self")
    assert "CANVAS_API_TOKEN" not in str(error.value)


def test_unknown_canvas_auth_value_is_refused_by_name() -> None:
    with pytest.raises(ConfigError, match="CANVAS_AUTH.*proxi.*proxy"):
        CanvasClient.from_env(
            {"CANVAS_AUTH": "proxi", "CANVAS_API_TOKEN": "abc", "CANVAS_BASE_URL": "https://canvas.example.edu"}
        )


def test_proxy_mode_still_needs_the_base_url() -> None:
    with pytest.raises(ConfigError, match="CANVAS_BASE_URL"):
        CanvasClient.from_env({"CANVAS_AUTH": "proxy"})


def test_proxy_mode_can_save_a_file_to_canvas() -> None:
    fake = FakeCanvas({"POST /users/self/files": {"upload_url": "https://uploads.example.com/files/abc", "upload_params": {}}})
    fake.routes["POST /files/abc"] = {"id": 7, "display_name": "report.md"}
    saved_file = proxy_client(fake).send_file("/users/self/files", "report.md", b"# Report", "text/markdown", folder_id=3)
    assert saved_file["id"] == 7
    assert all("Authorization" not in r.headers for r in fake.requests)
