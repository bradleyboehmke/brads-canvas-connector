"""`canvas upload-check`, run end to end against a fake Canvas."""

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
from click.testing import CliRunner, Result

from canvas_connector.cli import cli
from fake_canvas import FakeCanvas

NOW = datetime(2027, 1, 26, 14, 0, tzinfo=timezone.utc)  # Tue Jan 26, 9:00 AM ET
COURSES = [
    {"id": 1932720, "name": "(27SS-Full) DATA MINING AND ANALYSIS (001)", "course_code": "2271-1_22BANA4080001",
     "workflow_state": "available"},
    {"id": 1932740, "name": "(27SS-Full) DATA MINING AND ANALYSIS (002)", "course_code": "2271-1_22BANA4080002",
     "workflow_state": "available"},
]
UPLOAD = "https://uploads.example.com/files/abc"
UPLOAD_QUESTION = {"id": 501, "question_type": "file_upload_question", "points_possible": 1,
                   "question_text": "<p>Upload your completed Week 2 Lab notebook (.ipynb).</p>"}


def notebook(*code: str) -> bytes:
    """A notebook with a Part B heading and the code cells under it."""
    cells = [{"cell_type": "markdown", "source": "## Part B: Challenges", "metadata": {}}]
    cells += [{"cell_type": "code", "source": c, "metadata": {}, "outputs": []} for c in code]
    return json.dumps({"cells": cells, "metadata": {}, "nbformat": 4}).encode()


def file_body(data: bytes) -> Any:
    return lambda _request: httpx.Response(200, content=data)


def student(uid: int, name: str, sortable: str, answers: list[dict[str, Any]] | None, comments: list[Any] = (),  # type: ignore[assignment]
            **kw: Any) -> dict[str, Any]:
    submitted = answers is not None
    return {"user_id": uid, "user": {"id": uid, "name": name, "sortable_name": sortable}, "attempt": 1 if submitted else None,
            "submitted_at": "2027-01-24T20:00:00Z" if submitted else None,
            "workflow_state": "pending_review" if submitted else "unsubmitted",
            "submission_history": [{"attempt": 1, "submission_data": answers or []}] if submitted else [],
            "submission_comments": list(comments), **kw}


def answer(question: int, *files: int, correct: Any = "undefined", points: float = 0) -> dict[str, Any]:
    return {"question_id": question, "attachment_ids": [str(f) for f in files], "correct": correct, "points": points}


def course_routes(cid: int, submissions: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        f"/courses/{cid}/quizzes": [
            {"id": 6122825, "title": "Week 2 Homework Quiz", "published": True, "due_at": "2027-01-25T04:59:00Z",
             "assignment_id": 24432710, "quiz_type": "assignment"},
            {"id": 6122826, "title": "Week 4 Homework Quiz", "published": True, "due_at": "2027-02-08T04:59:00Z",
             "assignment_id": 24432686, "quiz_type": "assignment"},
            {"id": 6122827, "title": "Week 3 Homework Quiz", "published": False, "due_at": "2027-01-20T04:59:00Z",
             "assignment_id": 24432690, "quiz_type": "assignment"},
        ],
        f"/courses/{cid}/quizzes/6122825/questions": [
            {"id": 499, "question_type": "text_only_question", "points_possible": 0},
            {"id": 500, "question_type": "multiple_choice_question", "points_possible": 1}, UPLOAD_QUESTION],
        f"/courses/{cid}/assignments/24432710/submissions": submissions,
        f"/courses/{cid}/quizzes/6122825/submissions": {"quiz_submissions": [
            {"id": 9000 + s["user_id"], "user_id": s["user_id"], "attempt": 1} for s in submissions if s["submitted_at"]]},
    }


def fake_canvas() -> FakeCanvas:
    first = [
        student(11, "Ada Lovelace", "Lovelace, Ada", [answer(500, correct=True, points=1), answer(501, 71)]),
        student(13, "Alan Turing", "Turing, Alan", [answer(501, 72)]),
        student(12, "Grace Hopper", "Hopper, Grace", [answer(501, 73, correct=True, points=1)]),
        student(14, "Edsger Dijkstra", "Dijkstra, Edsger", [answer(500, correct=False)]),
        student(15, "Barbara Liskov", "Liskov, Barbara", None),
        student(99, "Test Student", "Student, Test", [answer(501)]),
    ]
    second = [student(21, "Katherine Johnson", "Johnson, Katherine", [answer(501, 74)])]
    files = {71: ("lab2.ipynb", notebook("x = 1")), 72: ("lab2.html", b"<!DOCTYPE html><html></html>"),
             73: ("lab2.ipynb", notebook("y = 2")), 74: ("Lab 2.ipynb", notebook("z = 3"))}
    routes: dict[str, Any] = {
        "/courses": COURSES,
        "/users/self": {"id": 1},
        "/users/self/folders/by_path/course-desk/upload-check": [{"id": 1}, {"id": 40}, {"id": 43}],
        "POST /users/self/files": {"upload_url": UPLOAD, "upload_params": {}},
        "POST /files/abc": lambda r: httpx.Response(201, json={"id": 9}),
        **course_routes(1932720, first),
        **course_routes(1932740, second),
    }
    for fid, (name, data) in files.items():
        routes[f"/files/{fid}"] = {"id": fid, "display_name": name, "url": f"https://canvas.example.edu/files/{fid}/download"}
        routes[f"/files/{fid}/download"] = file_body(data)
    routes["PUT /courses/1932720/quizzes/6122825/submissions/9011"] = {"quiz_submissions": [{"id": 9011}]}
    routes["PUT /courses/1932720/quizzes/6122825/submissions/9013"] = {"quiz_submissions": [{"id": 9013}]}
    routes["PUT /courses/1932720/quizzes/6122825/submissions/9014"] = {"quiz_submissions": [{"id": 9014}]}
    routes["PUT /courses/1932740/quizzes/6122825/submissions/9021"] = {"quiz_submissions": [{"id": 9021}]}
    routes["PUT /courses/1932720/assignments/24432710/submissions/13"] = {"id": 1}
    return FakeCanvas(routes)


def run(fake: FakeCanvas, data_dir: Path | None, *args: str, now: datetime = NOW) -> Result:
    return CliRunner().invoke(cli, ["upload-check", *args], obj={"client": fake.client(), "now": now},
                              env={"CANVAS_DATA_DIR": str(data_dir) if data_dir else None})


def uploads(fake: FakeCanvas) -> list[httpx.Request]:
    return [r for r in fake.requests if r.url.host == "uploads.example.com"]


def saved(fake: FakeCanvas) -> dict[str, tuple[Any, str]]:
    """Files sent to Brad's own Canvas files: name -> (parent folder id, text sent)."""
    tickets = [json.loads(r.content) for r in fake.requests if r.method == "POST" and r.url.path.endswith("/users/self/files")]

    def file_part(body: bytes) -> str:
        return body.decode().split("\r\n\r\n", 1)[1].rsplit("\r\n--", 1)[0]
    return {t["name"]: (t["parent_folder_id"], file_part(u.content)) for t, u in zip(tickets, uploads(fake))}


def canvas_writes(fake: FakeCanvas) -> list[tuple[str, Any]]:
    """Every write to a Course: (path, body)."""
    return [(r.url.path.removeprefix("/api/v1"), json.loads(r.content)) for r in fake.writes()
            if r.url.path.startswith("/api/v1/courses/")]


REPORT = "2027-01-26-0900.md"


def test_a_preview_writes_nothing_but_the_report(tmp_path: Path) -> None:
    fake = fake_canvas()
    result = run(fake, tmp_path)
    assert result.exit_code == 0, result.output
    assert canvas_writes(fake) == []
    folder, report = saved(fake)[REPORT]
    assert folder == 43 and report.startswith("# Upload check, Tue Jan 26, 2027 9:00 AM ET\n\nPreview: nothing")
    assert (tmp_path / "upload-check" / REPORT).read_text() == report
    assert "course-desk/upload-check/2027-01-26-0900.md" in result.output


def test_the_preview_shows_each_outcome_and_skips_quizzes_not_due_or_unpublished(tmp_path: Path) -> None:
    fake = fake_canvas()
    run(fake, None)
    report = saved(fake)[REPORT][1]
    assert "- Point (2): 001 Ada Lovelace, 002 Katherine Johnson" in report
    assert "  - 001 Alan Turing: lab2.html is an HTML file" in report
    assert "- Zero, no file (1): 001 Edsger Dijkstra" in report
    assert "Grace Hopper" not in report and "Barbara" not in report and "Test Student" not in report
    assert "Week 4" not in report and "Week 3" not in report
    assert not any("6122826" in p or "6122827" in p for p in fake.paths())


def test_apply_scores_the_open_upload_questions_and_comments_on_wrong_files(tmp_path: Path) -> None:
    fake = fake_canvas()
    result = run(fake, tmp_path, "--apply")
    assert result.exit_code == 0, result.output
    writes = canvas_writes(fake)
    assert writes[:3] == [
        ("/courses/1932720/quizzes/6122825/submissions/9011",
         {"quiz_submissions": [{"attempt": 1, "questions": {"501": {"score": 1.0}}}]}),
        ("/courses/1932720/quizzes/6122825/submissions/9013",
         {"quiz_submissions": [{"attempt": 1, "questions": {"501": {"score": 0}}}]}),
        ("/courses/1932720/assignments/24432710/submissions/13",
         {"comment": {"text_comment": writes[2][1]["comment"]["text_comment"]}}),
    ]
    assert writes[2][1]["comment"]["text_comment"].startswith("Hi Alan,\n\nFor question 2 on the Week 2 Homework Quiz")
    assert writes[3:] == [
        ("/courses/1932720/quizzes/6122825/submissions/9014",
         {"quiz_submissions": [{"attempt": 1, "questions": {"501": {"score": 0}}}]}),
        ("/courses/1932740/quizzes/6122825/submissions/9021",
         {"quiz_submissions": [{"attempt": 1, "questions": {"501": {"score": 1.0}}}]}),
    ]
    assert saved(fake)[REPORT][1].split("\n\n")[1].startswith("Applied:")


def test_apply_adds_a_line_to_each_courses_change_log(tmp_path: Path) -> None:
    run(fake_canvas(), tmp_path, "--apply")
    log = (tmp_path / "27SS" / "bana4080-001-full" / "course-log" / "CHANGELOG.md").read_text()
    assert "## 2027-01-26: Upload check" in log
    assert "- Week 2 Homework Quiz (quiz 6122825): 1 point, 1 zero for a wrong file (commented), 1 zero for no file" in log
    assert "course-desk/upload-check/2027-01-26-0900.md" in log
    assert (tmp_path / "27SS" / "bana4080-002-full" / "course-log" / "CHANGELOG.md").exists()


def test_a_valid_reply_inside_the_fix_window_is_scored_and_thanked(tmp_path: Path) -> None:
    fake = fake_canvas()
    asked = ("Hi Alan,\n\nFor question 2 on the Week 2 Homework Quiz, the file you uploaded (lab2.html) is an HTML file, "
             "not the .ipynb notebook the question asked for, so that question is a zero for now.\n\n"
             "Reply to this comment with your Week 2 Lab notebook (.ipynb) attached by Tuesday, February 2, "
             "and I'll give you the point.\n\nThanks,\nBrad")
    comments = [
        {"id": 1, "author_id": 1, "created_at": "2027-01-26T14:00:00Z", "comment": asked},
        {"id": 2, "author_id": 13, "created_at": "2027-01-28T15:00:00Z", "comment": "here",
         "attachments": [{"id": 75, "display_name": "lab2.ipynb", "url": "https://canvas.example.edu/files/75/download"}]},
    ]
    subs = fake.routes["/courses/1932720/assignments/24432710/submissions"]
    subs[1] = student(13, "Alan Turing", "Turing, Alan", [answer(501, 72, correct=False, points=0)], comments)
    fake.routes["/files/75/download"] = file_body(notebook("x = 1"))
    result = run(fake, None, "--apply", "--course", "bana4080-001", now=datetime(2027, 1, 29, 14, tzinfo=timezone.utc))
    assert result.exit_code == 0, result.output
    writes = canvas_writes(fake)
    assert ("/courses/1932720/quizzes/6122825/submissions/9013",
            {"quiz_submissions": [{"attempt": 1, "questions": {"501": {"score": 1.0}}}]}) in writes
    assert ("/courses/1932720/assignments/24432710/submissions/13",
            {"comment": {"text_comment": "Got it, thanks!\nBrad"}}) in writes
    assert "2027-01-29-0900-partial.md" in saved(fake)


def test_a_course_that_fails_is_reported_and_the_others_still_run(tmp_path: Path) -> None:
    fake = fake_canvas()
    fake.routes["/courses/1932740/quizzes"] = lambda r: httpx.Response(500, json={"errors": [{"message": "boom"}]})
    result = run(fake, None, "--apply")
    assert result.exit_code == 0, result.output
    report = saved(fake)[REPORT][1]
    assert "## Not checked\n\n- bana4080-002:" in report and "001 Ada Lovelace" in report
    assert not any("1932740" in path for path, _ in canvas_writes(fake))


def test_quiz_narrows_the_run_to_one_quiz(tmp_path: Path) -> None:
    fake = fake_canvas()
    result = run(fake, None, "--quiz", "Week 4", "--json")
    data = json.loads(result.output)
    assert data["outcomes"] == [] and data["partial"] is True


def test_an_unfinished_part_b_is_held_and_not_scored(tmp_path: Path) -> None:
    fake = fake_canvas()
    fake.routes["/files/71/download"] = file_body(notebook("total = ____ * ____"))
    run(fake, None, "--apply")
    assert "- Held, Part B unfinished (1):\n  - 001 Ada Lovelace: lab2.ipynb: Part B unfinished: cell 1" in saved(fake)[REPORT][1]
    assert not any(p.endswith("/submissions/9011") for p, _ in canvas_writes(fake))


def test_a_write_canvas_refuses_is_reported_and_the_rest_still_go_through(tmp_path: Path) -> None:
    fake = fake_canvas()
    fake.routes["PUT /courses/1932720/quizzes/6122825/submissions/9013"] = \
        lambda r: httpx.Response(400, json={"errors": [{"message": "attempt is locked"}]})
    result = run(fake, None, "--apply")
    assert result.exit_code == 0, result.output
    assert "Write failed: bana4080-001 Alan Turing, Week 2 Homework Quiz:" in result.output
    paths = [p for p, _ in canvas_writes(fake)]
    assert "/courses/1932720/assignments/24432710/submissions/13" not in paths  # no comment without its zero
    assert "/courses/1932740/quizzes/6122825/submissions/9021" in paths
    assert "## Writes that failed\n\n- bana4080-001 Alan Turing" in saved(fake)[REPORT][1]


def test_the_change_log_counts_only_the_writes_that_went_through(tmp_path: Path) -> None:
    fake = fake_canvas()
    fake.routes["PUT /courses/1932720/quizzes/6122825/submissions/9013"] = \
        lambda r: httpx.Response(400, json={"errors": [{"message": "attempt is locked"}]})
    run(fake, tmp_path, "--apply")
    log = (tmp_path / "27SS" / "bana4080-001-full" / "course-log" / "CHANGELOG.md").read_text()
    assert "- Week 2 Homework Quiz (quiz 6122825): 1 point, 1 zero for no file" in log


def test_quiz_matches_whole_words_so_week_1_is_not_week_10(tmp_path: Path) -> None:
    fake = fake_canvas()
    quizzes = fake.routes["/courses/1932720/quizzes"]
    quizzes[0] = {**quizzes[0], "title": "Week 12 Homework Quiz"}
    data = json.loads(run(fake, None, "--quiz", "Week 1", "--course", "bana4080-001", "--json").output)
    assert data["outcomes"] == []


def test_a_refused_comment_still_logs_the_score_that_was_written(tmp_path: Path) -> None:
    fake = fake_canvas()
    fake.routes["PUT /courses/1932720/assignments/24432710/submissions/13"] = \
        lambda r: httpx.Response(400, json={"errors": [{"message": "no"}]})
    result = run(fake, tmp_path, "--apply")
    assert "Write failed: bana4080-001 Alan Turing, Week 2 Homework Quiz: comment not added:" in result.output
    log = (tmp_path / "27SS" / "bana4080-001-full" / "course-log" / "CHANGELOG.md").read_text()
    assert "1 point, 1 zero for a wrong file (0 commented), 1 zero for no file" in log


def test_a_notebook_matching_one_already_scored_is_held(tmp_path: Path) -> None:
    fake = fake_canvas()
    fake.routes["/files/73/download"] = file_body(notebook("x = 1"))  # Grace's scored notebook, same as Ada's
    run(fake, None)
    assert "  - 001 Ada Lovelace: same cells as 001 Grace Hopper" in saved(fake)[REPORT][1]


def test_a_quiz_with_every_upload_scored_downloads_nothing(tmp_path: Path) -> None:
    fake = fake_canvas()
    fake.routes["/courses/1932740/assignments/24432710/submissions"] = [
        student(21, "Katherine Johnson", "Johnson, Katherine", [answer(501, 74, correct=True, points=1)])]
    run(fake, None, "--course", "bana4080-002")
    assert not any(r.method == "GET" and r.url.path.startswith("/api/v1/files/") for r in fake.requests)


def section_dates_only(fake: FakeCanvas, *due: str) -> FakeCanvas:
    """Week 2's quiz with no main due date in 001, only per-section ones."""
    quizzes = fake.routes["/courses/1932720/quizzes"]
    fake.routes["/courses/1932720/quizzes"] = [{**quizzes[0], "due_at": None, "only_visible_to_overrides": True}, *quizzes[1:]]
    fake.routes["/courses/1932720/assignments/24432710/overrides"] = [
        {"id": 70 + n, "course_section_id": 800 + n, "due_at": d} for n, d in enumerate(due)]
    return fake


def checked_in_001(result: Result) -> list[str]:
    return [o["student"] for o in json.loads(result.output)["outcomes"] if o["course"] == "bana4080-001"]


def test_a_quiz_with_only_section_due_dates_is_checked_once_the_latest_has_passed() -> None:
    fake = section_dates_only(fake_canvas(), "2027-01-23T04:59:00Z", "2027-01-25T04:59:00Z")
    result = run(fake, None, "--json")
    assert "Ada Lovelace" in checked_in_001(result)
    assert "Week 2 Homework Quiz (section due dates, the latest Sun Jan 24)" in json.loads(result.output)["markdown"]


def test_a_quiz_with_a_section_date_still_ahead_waits() -> None:
    fake = section_dates_only(fake_canvas(), "2027-01-25T04:59:00Z", "2027-01-28T04:59:00Z")
    assert checked_in_001(run(fake, None, "--json")) == []


def test_a_quiz_open_to_everyone_with_no_main_due_date_waits() -> None:
    fake = section_dates_only(fake_canvas(), "2027-01-23T04:59:00Z")
    quizzes = fake.routes["/courses/1932720/quizzes"]
    fake.routes["/courses/1932720/quizzes"] = [{**quizzes[0], "only_visible_to_overrides": False}, *quizzes[1:]]
    assert checked_in_001(run(fake, None, "--json")) == []
