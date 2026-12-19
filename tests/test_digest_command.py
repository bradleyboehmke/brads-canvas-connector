import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
from click.testing import CliRunner, Result

from canvas_connector.cli import cli
from fake_canvas import FakeCanvas

NOW = datetime(2027, 1, 13, 12, 5, tzinfo=timezone.utc)
COURSES = [
    {"id": 1932720, "name": "(27SS-Full) DATA MINING AND ANALYSIS (001)", "course_code": "2271-1_22BANA4080001",
     "workflow_state": "available"},
    {"id": 1932740, "name": "(27SS-Full) DATA MINING AND ANALYSIS (002)", "course_code": "2271-1_22BANA4080002",
     "workflow_state": "available"},
]
UPLOAD = "https://uploads.example.com/files/abc"


def users(request: httpx.Request) -> httpx.Response:
    if "student" in request.url.params.get_list("enrollment_type[]"):
        return httpx.Response(200, json=[{"id": 11, "name": "Ada Lovelace", "sortable_name": "Lovelace, Ada"}])
    return httpx.Response(200, json=[{"id": 1}, {"id": 2}])


def course_routes(cid: int) -> dict[str, Any]:
    return {
        f"/courses/{cid}/users": users,
        f"/courses/{cid}/discussion_topics": lambda r: httpx.Response(200, json=[] if r.url.params.get("only_announcements") else [
            {"id": 50, "title": "Course Open Forum", "last_reply_at": "2027-01-13T10:00:00Z", "posted_at": "2027-01-05T12:00:00Z",
             "author": {"id": 1}, "html_url": f"https://canvas.example.edu/courses/{cid}/discussion_topics/50"}]),
        f"/courses/{cid}/discussion_topics/50/view": {
            "participants": [{"id": 11, "display_name": "Ada Lovelace"}],
            "view": [{"id": cid % 1000, "user_id": 11, "created_at": "2027-01-13T10:00:00Z", "message": "<p>Where is lab 2?</p>"}]},
    }


def fake_canvas(memory: bytes | None = None) -> FakeCanvas:
    routes: dict[str, Any] = {
        "/courses": COURSES,
        "/users/self": {"id": 1},
        "/conversations": [],
        "POST /users/self/folders": {"id": 40},
        "POST /users/self/files": {"upload_url": UPLOAD, "upload_params": {}},
        "POST /files/abc": lambda r: httpx.Response(201, json={"id": 9}),
        "POST /api/graphql": {"data": {"course": {"submissionsConnection": {
            "pageInfo": {"hasNextPage": False, "endCursor": None}, "nodes": []}}}},
        **course_routes(1932720),
        **course_routes(1932740),
    }
    if memory is not None:
        routes["/users/self/folders/by_path/course-desk"] = [{"id": 40}]
        routes["/folders/40/files"] = [{"id": 9, "display_name": "digest-state.json", "url": "https://canvas.example.edu/files/9/download"}]
        routes["/files/9/download"] = lambda r: httpx.Response(200, content=memory)
    return FakeCanvas(routes)


def digest(fake: FakeCanvas, data_dir: Path, *args: str) -> Result:
    return CliRunner().invoke(cli, ["digest", *args], obj={"client": fake.client(), "now": NOW},
                              env={"CANVAS_DATA_DIR": str(data_dir)})


def writes(fake: FakeCanvas) -> list[httpx.Request]:
    """Requests that could change Canvas: GraphQL reads are POSTs, so they count only if they aren't queries."""
    return [r for r in fake.writes()
            if not (r.url.path == "/api/graphql" and json.loads(r.content)["query"].lstrip().startswith("query"))]


def uploads(fake: FakeCanvas) -> list[httpx.Request]:
    return [r for r in fake.requests if r.url.host == "uploads.example.com"]


def uploaded_memory(fake: FakeCanvas) -> dict[str, Any]:
    body = uploads(fake)[-1].content
    start = body.rindex(b"{", 0, body.index(b'"version"'))
    return dict(json.loads(body[start: body.rindex(b"}") + 1]))


def test_a_full_run_writes_the_report_and_saves_the_memory(tmp_path: Path) -> None:
    fake = fake_canvas()
    result = digest(fake, tmp_path)
    assert result.exit_code == 0, result.output
    report = (tmp_path / "digest" / "2027-01-13.md").read_text()
    assert "Where is lab 2?" in report and "### bana4080-002" in report
    assert "New discussions: 2" in result.output and str(tmp_path / "digest" / "2027-01-13.md") in result.output
    assert len(uploads(fake)) == 1
    assert uploaded_memory(fake)["last_full_run"] == NOW.isoformat()


def test_a_partial_run_does_not_save_the_memory(tmp_path: Path) -> None:
    fake = fake_canvas()
    result = digest(fake, tmp_path, "--course", "bana4080-001")
    assert result.exit_code == 0, result.output
    assert (tmp_path / "digest" / "2027-01-13-partial.md").exists()
    assert not (tmp_path / "digest" / "2027-01-13.md").exists()
    assert uploads(fake) == [] and writes(fake) == []


def test_the_only_writes_are_to_brads_own_files(tmp_path: Path) -> None:
    fake = fake_canvas()
    digest(fake, tmp_path)
    assert writes(fake) and all("/users/self/" in str(r.url) or r.url.host == "uploads.example.com" for r in writes(fake))


def test_json_prints_items(tmp_path: Path) -> None:
    result = digest(fake_canvas(), tmp_path, "--json")
    data = json.loads(result.output)
    assert [i["id"] for i in data["items"] if i["kind"] == "discussion"] == ["D1", "D2"]


def test_clear_adds_the_entry_to_its_courses_cleared_list(tmp_path: Path) -> None:
    fake = fake_canvas()
    result = digest(fake, tmp_path, "clear", "740")
    assert result.exit_code == 0, result.output
    assert "740" in result.output and "bana4080-002" in result.output
    assert uploaded_memory(fake)["courses"]["1932740"]["cleared"] == [740]
    assert uploaded_memory(fake)["last_full_run"] is None


def test_clear_with_an_unknown_id_saves_nothing(tmp_path: Path) -> None:
    fake = fake_canvas()
    result = digest(fake, tmp_path, "clear", "720", "5")
    assert result.exit_code != 0 and "5" in result.output
    assert uploads(fake) == []


def test_a_full_run_after_clearing_reports_no_roster_changes(tmp_path: Path) -> None:
    fake = fake_canvas()
    digest(fake, tmp_path, "clear", "720")
    second = fake_canvas(memory=json.dumps(uploaded_memory(fake)).encode())
    digest(second, tmp_path)
    report = (tmp_path / "digest" / "2027-01-13.md").read_text()
    assert "Added: Ada Lovelace" not in report
    assert "clear id: 720" not in report and "clear id: 740" in report


def test_a_canvas_failure_saves_no_memory(tmp_path: Path) -> None:
    fake = fake_canvas()
    fake.routes["/conversations"] = lambda r: httpx.Response(500, json={"errors": [{"message": "boom"}]})
    result = digest(fake, tmp_path)
    assert result.exit_code == 1 and "boom" in result.output
    assert uploads(fake) == []


def test_json_names_the_report_and_whether_the_run_was_partial(tmp_path: Path) -> None:
    full = json.loads(digest(fake_canvas(), tmp_path, "--json").output)
    assert full["report"] == str(tmp_path / "digest" / "2027-01-13.md") and full["partial"] is False
    part = json.loads(digest(fake_canvas(), tmp_path, "--json", "--course", "bana4080-001").output)
    assert part["report"] == str(tmp_path / "digest" / "2027-01-13-partial.md") and part["partial"] is True
