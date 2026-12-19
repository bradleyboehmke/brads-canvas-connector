import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
from click.testing import CliRunner, Result

from canvas_connector.cli import cli
from fake_canvas import FakeCanvas

NOW = datetime(2027, 1, 13, 12, 5, tzinfo=timezone.utc)  # Wed Jan 13, 7:05 AM ET
COURSES = [
    {"id": 1932720, "name": "(27SS-Full) DATA MINING AND ANALYSIS (001)", "course_code": "2271-1_22BANA4080001",
     "workflow_state": "available"},
    {"id": 1932740, "name": "(27SS-Full) DATA MINING AND ANALYSIS (002)", "course_code": "2271-1_22BANA4080002",
     "workflow_state": "available"},
]
UPLOAD = "https://uploads.example.com/files/abc"
ADA, GRACE = {"id": 11, "name": "Ada Lovelace", "sortable_name": "Lovelace, Ada"}, \
    {"id": 12, "name": "Grace Hopper", "sortable_name": "Hopper, Grace"}


def users(request: httpx.Request) -> httpx.Response:
    if "student" in request.url.params.get_list("enrollment_type[]"):
        return httpx.Response(200, json=[ADA, GRACE])
    return httpx.Response(200, json=[{"id": 1}, {"id": 2}])


def submissions(request: httpx.Request) -> httpx.Response:
    def node(aid: int, uid: int, **kw: Any) -> dict[str, Any]:
        return {"assignment": {"_id": str(aid)}, "user": {"_id": str(uid)}, "missing": False, "excused": False,
                "score": None, "postedAt": None, "state": "unsubmitted", **kw}
    nodes = [
        node(301, 11, missing=True), node(301, 12, missing=True, excused=True), node(301, 99, missing=True),
        node(300, 11, score=8.0), node(300, 12, score=9.0, postedAt="2027-01-10T00:00:00Z"),
        node(300, 13, missing=True),
    ]
    return httpx.Response(200, json={"data": {"course": {"submissionsConnection": {
        "pageInfo": {"hasNextPage": False, "endCursor": None}, "nodes": nodes}}}})


def course_routes(cid: int, homework_2_due: str = "2027-01-14T04:59:00Z") -> dict[str, Any]:
    return {
        f"/courses/{cid}/users": users,
        f"/courses/{cid}/assignments": [
            {"id": 300, "name": " Homework 1 ", "due_at": "2027-01-05T04:59:00Z", "published": True, "needs_grading_count": 6,
             "html_url": f"https://canvas.example.edu/courses/{cid}/assignments/300"},
            {"id": 301, "name": "Week 1 Quiz", "due_at": "2027-01-09T04:59:00Z", "published": True, "needs_grading_count": 0,
             "quiz_id": 77, "peer_reviews": True, "html_url": f"https://canvas.example.edu/courses/{cid}/assignments/301"},
            {"id": 302, "name": "Homework 2", "due_at": homework_2_due, "published": True, "needs_grading_count": 0,
             "html_url": f"https://canvas.example.edu/courses/{cid}/assignments/302"},
            {"id": 303, "name": "Final Project", "due_at": "2027-05-01T03:59:00Z", "published": True, "needs_grading_count": 0,
             "html_url": f"https://canvas.example.edu/courses/{cid}/assignments/303"},
        ],
        f"/courses/{cid}/assignments/301/peer_reviews": [
            {"assessor_id": 11, "user_id": 12, "workflow_state": "assigned"},
            {"assessor_id": 12, "user_id": 11, "workflow_state": "completed"},
        ],
        f"/courses/{cid}/modules": [
            {"id": 1, "name": "Week 2", "published": True, "unlock_at": "2027-01-15T13:00:00Z",
             "items": [{"id": 5, "type": "Assignment", "content_id": 302, "title": "Homework 2"}]},
        ],
        f"/courses/{cid}/discussion_topics": lambda r: httpx.Response(200, json=[
            {"id": 60, "title": "Week 2 overview", "posted_at": "2027-01-11T14:00:00Z", "delayed_post_at": None,
             "html_url": f"https://canvas.example.edu/courses/{cid}/discussion_topics/60"},
        ] if r.url.params.get("only_announcements") else [
            {"id": 50, "title": "Course Open Forum", "last_reply_at": "2027-01-08T10:00:00Z", "posted_at": "2027-01-05T12:00:00Z",
             "author": {"id": 1}, "html_url": f"https://canvas.example.edu/courses/{cid}/discussion_topics/50"}]),
        f"/courses/{cid}/discussion_topics/50/view": {
            "participants": [{"id": 11, "display_name": "Ada Lovelace"}],
            "view": [{"id": cid % 1000, "user_id": 11, "created_at": "2027-01-08T10:00:00Z", "message": "<p>Where is lab 2?</p>"}]},
    }


def fake_canvas() -> FakeCanvas:
    return FakeCanvas({
        "/courses": COURSES,
        "/users/self": {"id": 1},
        "/conversations": lambda r: httpx.Response(200, json=[
            {"id": 7, "subject": "Grades", "workflow_state": "unread", "last_message_at": "2027-01-09T13:00:00Z",
             "context_code": "course_1932740", "participants": [{"id": 1, "name": "Brad"}, {"id": 12, "name": "Grace Hopper"}]},
            {"id": 3, "subject": "From last fall", "workflow_state": "unread", "last_message_at": "2026-10-02T13:00:00Z",
             "context_code": "course_555", "participants": [{"id": 1, "name": "Brad"}, {"id": 11, "name": "Ada Lovelace"}]},
            {"id": 4, "subject": "Team question", "workflow_state": "unread", "last_message_at": "2027-01-08T13:00:00Z",
             "context_code": "course_1932720", "participants": [{"id": 1, "name": "Brad"}] + [
                 {"id": 20 + n, "name": name} for n, name in enumerate(["Ada Lovelace", "Grace Hopper", "Alan Turing", "Edsger Dijkstra"])]},
            {"id": 8, "subject": "Just now", "workflow_state": "unread", "last_message_at": "2027-01-13T10:00:00Z",
             "context_code": "course_1932740", "participants": [{"id": 1, "name": "Brad"}, {"id": 11, "name": "Ada Lovelace"}]},
        ] if r.url.params.get("scope") == "unread" else []),
        "/planner_notes": [
            {"id": 5, "title": "Place unassigned students in teams", "todo_date": "2027-01-15T17:00:00Z", "course_id": 1932720},
            {"id": 6, "title": "Place unassigned students in teams", "todo_date": "2027-01-15T17:00:00Z", "course_id": 1932740},
            {"id": 9, "title": "Read the TA guide", "todo_date": None, "course_id": None},
        ],
        "/planner/overrides": [{"id": 70, "plannable_type": "planner_note", "plannable_id": 6, "marked_complete": False}],
        "/users/self/folders/by_path/course-desk/week": [{"id": 1}, {"id": 40}, {"id": 42}],
        "POST /users/self/files": {"upload_url": UPLOAD, "upload_params": {}},
        "POST /files/abc": lambda r: httpx.Response(201, json={"id": 9}),
        "POST /api/graphql": submissions,
        **course_routes(1932720),
        **course_routes(1932740, homework_2_due="2027-01-15T04:59:00Z"),
    })


def run(fake: FakeCanvas, data_dir: Path | None, *args: str) -> Result:
    return CliRunner().invoke(cli, list(args), obj={"client": fake.client(), "now": NOW},
                              env={"CANVAS_DATA_DIR": str(data_dir) if data_dir else None})


def uploads(fake: FakeCanvas) -> list[httpx.Request]:
    return [r for r in fake.requests if r.url.host == "uploads.example.com"]


def saved(fake: FakeCanvas) -> dict[str, tuple[Any, str]]:
    """Files sent to Brad's own Canvas files: name -> (parent folder id, text sent)."""
    tickets = [json.loads(r.content) for r in fake.requests if r.method == "POST" and r.url.path.endswith("/users/self/files")]
    def file_part(body: bytes) -> str:
        text = body.decode()
        return text.split("\r\n\r\n", 1)[1].rsplit("\r\n--", 1)[0]
    return {t["name"]: (t["parent_folder_id"], file_part(u.content)) for t, u in zip(tickets, uploads(fake))}


def writes(fake: FakeCanvas) -> list[httpx.Request]:
    return [r for r in fake.writes()
            if not (r.url.path == "/api/graphql" and json.loads(r.content)["query"].lstrip().startswith("query"))]


def test_week_saves_the_report_to_canvas_and_a_local_copy(tmp_path: Path) -> None:
    fake = fake_canvas()
    result = run(fake, tmp_path, "week")
    assert result.exit_code == 0, result.output
    folder, sent = saved(fake)["2027-01-11.md"]
    assert folder == 42 and sent.startswith("# Week ahead, Mon Jan 11 to Sun Jan 17, 2027")
    assert (tmp_path / "week" / "2027-01-11.md").read_text() == sent
    assert "course-desk/week/2027-01-11.md" in result.output and "Due this week: 1" in result.output


def test_week_writes_nothing_to_canvas_but_the_report(tmp_path: Path) -> None:
    fake = fake_canvas()
    run(fake, None, "week")
    assert all(r.url.path.endswith("/users/self/files") or r.url.host == "uploads.example.com" for r in writes(fake))
    assert len(uploads(fake)) == 1 and list(tmp_path.iterdir()) == []


def test_the_report_shows_what_canvas_holds(tmp_path: Path) -> None:
    fake = fake_canvas()
    run(fake, None, "week")
    report = saved(fake)["2027-01-11.md"][1]
    assert "- Homework 2 due dates differ: 001 Wed Jan 13 11:59 PM; 002 Thu Jan 14 11:59 PM" in report
    assert '- Homework 2 (due Wed Jan 13 11:59 PM) is hidden from students: in module "Week 2", locked until Fri Jan 15 8:00 AM (both)' in report
    assert "- No announcement posts next week, Mon Jan 18 to Sun Jan 24 (both)" in report
    assert "- Homework 1, due Mon Jan 4 11:59 PM (8 days ago): 6 to grade, 1 not released (each)" in report
    assert "- Week 1 Quiz, due Fri Jan 8 11:59 PM: 1 of 2 not done (each)" in report
    assert "- Week 1 Quiz, due Fri Jan 8 11:59 PM: 1 missing (each)" in report
    assert "- Week 2 overview: Mon Jan 11 9:00 AM, posted (both)" in report
    assert "- 001 Ada Lovelace, overdue 5 days: Where is lab 2? (clear id: 720)" in report
    assert "- 002 unread message from Grace Hopper, Sat Jan 9 8:00 AM: Grades" in report and "Just now" not in report
    assert "From last fall" not in report
    assert "- 001 unread message from Ada Lovelace, Grace Hopper, Alan Turing and 1 more, Fri Jan 8 8:00 AM: Team question" in report
    assert "- Fri Jan 15: Place unassigned students in teams (both) [id 5]" in report
    assert "- No date: Read the TA guide [id 9]" in report


def test_a_course_that_fails_to_load_is_not_checked(tmp_path: Path) -> None:
    fake = fake_canvas()
    fake.routes["/courses/1932740/assignments"] = lambda r: httpx.Response(500, json={"errors": [{"message": "boom"}]})
    result = run(fake, None, "week")
    assert result.exit_code == 0, result.output
    assert "- 002 was not checked:" in saved(fake)["2027-01-11.md"][1]


def test_week_of_another_date_is_partial(tmp_path: Path) -> None:
    fake = fake_canvas()
    result = run(fake, None, "week", "--week", "2027-01-20", "--json")
    data = json.loads(result.output)
    assert data["report"] == "course-desk/week/2027-01-18-partial.md" and data["partial"] is True
    assert data["week_start"] == "2027-01-18" and "2027-01-18-partial.md" in saved(fake)


def test_todo_add_for_an_offering_makes_one_note_per_course(tmp_path: Path) -> None:
    fake = fake_canvas()
    fake.routes["POST /planner_notes"] = lambda r: httpx.Response(200, json={"id": 80, **json.loads(r.content)})
    result = run(fake, None, "todo", "add", "Place unassigned students in teams", "--date", "2027-02-08", "--course", "bana4080")
    assert result.exit_code == 0, result.output
    notes = [json.loads(r.content) for r in writes(fake)]
    assert notes == [
        {"title": "Place unassigned students in teams", "todo_date": "2027-02-08T12:00:00-05:00", "course_id": cid}
        for cid in (1932720, 1932740)
    ]
    assert "bana4080-001" in result.output and "bana4080-002" in result.output


def test_todo_add_without_a_course(tmp_path: Path) -> None:
    fake = fake_canvas()
    fake.routes["POST /planner_notes"] = lambda r: httpx.Response(200, json={"id": 81, **json.loads(r.content)})
    run(fake, None, "todo", "add", "Read the TA guide", "--date", "2027-01-08")
    assert [json.loads(r.content) for r in writes(fake)] == [{"title": "Read the TA guide", "todo_date": "2027-01-08T12:00:00-05:00"}]


def test_todo_add_needs_a_date_because_canvas_requires_one(tmp_path: Path) -> None:
    fake = fake_canvas()
    result = run(fake, None, "todo", "add", "Read the TA guide")
    assert result.exit_code != 0 and "--date" in result.output and writes(fake) == []


def test_todo_done_marks_every_note_of_the_group(tmp_path: Path) -> None:
    fake = fake_canvas()
    fake.routes["POST /planner/overrides"] = {"id": 71}
    fake.routes["PUT /planner/overrides/70"] = {"id": 70}
    result = run(fake, None, "todo", "done", "5")
    assert result.exit_code == 0, result.output
    done = [(r.method, r.url.path.removeprefix("/api/v1"), json.loads(r.content)) for r in writes(fake)]
    assert done == [
        ("POST", "/planner/overrides", {"plannable_type": "planner_note", "plannable_id": 5, "marked_complete": True}),
        ("PUT", "/planner/overrides/70", {"marked_complete": True}),
    ]
    assert "Place unassigned students in teams" in result.output


def test_todo_done_with_an_unknown_id_changes_nothing(tmp_path: Path) -> None:
    fake = fake_canvas()
    result = run(fake, None, "todo", "done", "404")
    assert result.exit_code != 0 and "404" in result.output and writes(fake) == []


def test_todo_list_shows_each_group_once(tmp_path: Path) -> None:
    result = run(fake_canvas(), None, "todo", "list")
    assert result.exit_code == 0, result.output
    assert result.output.count("Place unassigned students in teams") == 1
    assert "[id 5] Fri Jan 15" in result.output and "bana4080-001, bana4080-002" in result.output
    assert "[id 9] no date" in result.output


def test_desk_save_puts_a_triage_file_beside_its_report(tmp_path: Path) -> None:
    triage = tmp_path / "triage" / "2027-01-11-triage.md"
    triage.parent.mkdir()
    triage.write_text("# Week ahead triage\n")
    fake = fake_canvas()
    result = run(fake, tmp_path, "desk", "save", str(triage), "--kind", "week")
    assert result.exit_code == 0, result.output
    assert saved(fake)["2027-01-11-triage.md"] == (42, "# Week ahead triage\n")
    assert (tmp_path / "week" / "2027-01-11-triage.md").read_text() == "# Week ahead triage\n"
    assert "course-desk/week/2027-01-11-triage.md" in result.output


DECEMBER = datetime(2026, 12, 19, 15, 0, tzinfo=timezone.utc)  # fall is over, spring not yet published
FALL = [{"id": 1800001, "name": "(26FS-Full) DATA MINING AND ANALYSIS (001)", "course_code": "2268-1_22BANA4080001",
         "workflow_state": "available"}]


def in_december(fake: FakeCanvas, *args: str) -> Result:
    fake.routes["/courses"] = FALL + [{**c, "workflow_state": "unpublished"} for c in COURSES]
    return CliRunner().invoke(cli, list(args), obj={"client": fake.client(), "now": DECEMBER}, env={"CANVAS_DATA_DIR": None})


def test_todo_add_goes_to_the_courses_of_the_term_its_date_falls_in() -> None:
    fake = fake_canvas()
    fake.routes["POST /planner_notes"] = lambda r: httpx.Response(200, json={"id": 80, **json.loads(r.content)})
    result = in_december(fake, "todo", "add", "Place unassigned students in teams", "--date", "2027-02-08", "--course", "bana4080")
    assert result.exit_code == 0, result.output
    assert [json.loads(r.content)["course_id"] for r in writes(fake)] == [1932720, 1932740]


def test_todo_list_and_done_see_todos_for_a_term_not_yet_started() -> None:
    fake = fake_canvas()
    listed = in_december(fake, "todo", "list")
    assert "[id 5] Fri Jan 15" in listed.output, listed.output
    fake.routes["POST /planner/overrides"] = {"id": 71}
    fake.routes["PUT /planner/overrides/70"] = {"id": 70}
    assert in_december(fake, "todo", "done", "5").exit_code == 0


def test_a_course_graphql_cannot_find_is_not_checked() -> None:
    fake = fake_canvas()
    fake.routes["POST /api/graphql"] = {"data": {"course": None}}
    result = run(fake, None, "week")
    assert result.exit_code == 0, result.output
    assert "- 001 was not checked:" in saved(fake)["2027-01-11.md"][1]
