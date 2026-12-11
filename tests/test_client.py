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
