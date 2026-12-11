"""Grading: Feedback files, uploading them as Draft grades, and Releasing
grades, run end to end against a fake Canvas and a real Student data folder."""

import json
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import pytest
from click.testing import CliRunner, Result

from canvas_connector.cli import cli
from fake_canvas import FakeCanvas, saved

NOW = datetime(2026, 12, 11, 14, 30, tzinfo=ZoneInfo("America/New_York"))


@pytest.fixture
def fake() -> FakeCanvas:
    return FakeCanvas(
        {
            "/courses": saved("courses"),
            "/courses/102/assignments": saved("assignments"),
            "/courses/102/assignments/5001/submissions": saved("submissions_5001"),
            "/courses/102/assignments/5002/submissions": saved("submissions_5002"),
        }
    )


@pytest.fixture
def data_dir(tmp_path: Path) -> Path:
    return tmp_path / "canvas-data"


def run(fake: FakeCanvas, data_dir: Path, *args: str, answer: str | None = None) -> Result:
    return CliRunner().invoke(
        cli,
        list(args),
        obj={"client": fake.client(), "now": NOW},
        env={"CANVAS_DATA_DIR": str(data_dir)},
        input=answer,
    )


def feedback_dir(data_dir: Path, assignment: str = "lab-1-exploring-data") -> Path:
    return data_dir / "26FS" / "bana4080-002-full" / assignment / "feedback"


def test_feedback_writes_a_blank_feedback_file_per_submission_following_the_rubric(
    fake: FakeCanvas, data_dir: Path
) -> None:
    result = run(fake, data_dir, "feedback", "bana4080-002", "Lab 1")
    assert result.exit_code == 0, result.output
    avery = (feedback_dir(data_dir) / "quinn-avery.md").read_text()
    assert avery == (
        "---\n"
        "assignment: Lab 1: Exploring Data\n"
        "student: Quinn, Avery\n"
        "canvas_user_id: 11\n"
        "score:\n"
        "---\n"
        "\n"
        "# Quinn, Avery\n"
        "\n"
        "## Code runs (/10)\n"
        "\n"
        "## Interpretation (/10)\n"
        "\n"
        "## Overall Feedback\n"
    )
    assert (feedback_dir(data_dir) / "ellis-jordan.md").exists()
    assert not (feedback_dir(data_dir) / "moss-riley.md").exists(), "a missing submission gets no Feedback file"
    assert "Wrote 2 Feedback files" in result.stdout


def test_a_group_assignment_gets_one_feedback_file_per_group(fake: FakeCanvas, data_dir: Path) -> None:
    result = run(fake, data_dir, "feedback", "bana4080-002", "Team Project")
    assert result.exit_code == 0, result.output
    files = sorted(p.name for p in feedback_dir(data_dir, "team-project-proposal").iterdir())
    assert files == ["team-1.md"]
    team = (feedback_dir(data_dir, "team-project-proposal") / "team-1.md").read_text()
    assert "group: Team 1\ncanvas_group_id: 401\n" in team
    assert "## Overall Feedback" in team


def test_feedback_never_replaces_an_existing_feedback_file(fake: FakeCanvas, data_dir: Path) -> None:
    run(fake, data_dir, "feedback", "bana4080-002", "Lab 1")
    edited = feedback_dir(data_dir) / "quinn-avery.md"
    edited.write_text("my edits")
    result = run(fake, data_dir, "feedback", "bana4080-002", "Lab 1")
    assert edited.read_text() == "my edits"
    assert "Wrote 0 Feedback files" in result.stdout
    assert "Kept 2 existing Feedback files" in result.stdout


# --- upload ------------------------------------------------------------------

AVERY = """---
assignment: Lab 1: Exploring Data
student: Quinn, Avery
canvas_user_id: 11
score: 17.5
---

# Quinn, Avery

## Code runs (10/10)

Runs cleanly.

## Interpretation (7.5/10)

Say what the spread means.

## Overall Feedback

Solid first lab.

## What Comes Next

Try a second dataset.
"""


def graphql(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json={"data": {"ok": True}})


@pytest.fixture
def grading(fake: FakeCanvas) -> FakeCanvas:
    fake.routes["POST /api/graphql"] = graphql
    for user in (11, 12, 13):
        fake.routes[f"PUT /courses/102/assignments/5001/submissions/{user}"] = {"id": 9000 + user}
        fake.routes[f"PUT /courses/102/assignments/5002/submissions/{user}"] = {"id": 9200 + user}
    return fake


def write_feedback(data_dir: Path, name: str, text: str, assignment: str = "lab-1-exploring-data") -> Path:
    folder = feedback_dir(data_dir, assignment)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_text(text)
    return path


def sent(fake: FakeCanvas) -> list[tuple[str, str, Any]]:
    return [(r.method, r.url.path.removeprefix("/api/v1"), json.loads(r.content)) for r in fake.writes()]


def test_upload_dry_run_shows_each_score_and_comment_and_sends_nothing(grading: FakeCanvas, data_dir: Path) -> None:
    write_feedback(data_dir, "quinn-avery.md", AVERY)
    result = run(grading, data_dir, "upload", "bana4080-002", "Lab 1", "--dry-run")
    assert result.exit_code == 0, result.output
    assert "Quinn, Avery: 17.5 / 20" in result.stdout
    assert "Code runs: 10 / 10" in result.stdout
    assert "Runs cleanly." in result.stdout
    assert "Solid first lab." in result.stdout
    assert "Dry run: nothing uploaded." in result.stdout
    assert grading.writes() == []


def test_upload_sends_hidden_draft_grades_with_rubric_scores_and_comments(grading: FakeCanvas, data_dir: Path) -> None:
    write_feedback(data_dir, "quinn-avery.md", AVERY)
    result = run(grading, data_dir, "upload", "bana4080-002", "Lab 1", answer="y\n")
    assert result.exit_code == 0, result.output
    assert "hidden" in result.stdout
    policy, grade = sent(grading)
    assert policy[1] == "/api/graphql"
    assert "setAssignmentPostPolicy" in policy[2]["query"]
    assert policy[2]["variables"] == {"assignmentId": "5001", "postManually": True}
    assert grade == (
        "PUT",
        "/courses/102/assignments/5001/submissions/11",
        {
            "submission": {"posted_grade": "17.5"},
            "rubric_assessment": {
                "_c1": {"points": 10.0, "comments": "Runs cleanly."},
                "_c2": {"points": 7.5, "comments": "Say what the spread means."},
            },
            "comment": {"text_comment": "Solid first lab.\n\nWhat Comes Next\n\nTry a second dataset."},
        },
    )
    assert "Uploaded 1 Draft grade" in result.stdout


def test_declining_the_upload_sends_nothing(grading: FakeCanvas, data_dir: Path) -> None:
    write_feedback(data_dir, "quinn-avery.md", AVERY)
    result = run(grading, data_dir, "upload", "bana4080-002", "Lab 1", answer="n\n")
    assert result.exit_code == 0, result.output
    assert grading.writes() == []
    assert "Nothing uploaded." in result.stdout


def test_every_problem_in_every_feedback_file_is_reported_and_nothing_is_sent(
    grading: FakeCanvas, data_dir: Path
) -> None:
    write_feedback(
        data_dir,
        "quinn-avery.md",
        AVERY.replace("score: 17.5", "score: 18").replace("Code runs (10/10)", "Code runs (12/10)"),
    )
    write_feedback(
        data_dir,
        "ellis-jordan.md",
        "---\nassignment: Lab 2\nstudent: Ellis, Jordan\ncanvas_user_id: 99\nscore: 5\n---\n\n"
        "## Code run (5/10)\n\n## Overall Feedback\n",
    )
    result = run(grading, data_dir, "upload", "bana4080-002", "Lab 1", answer="y\n")
    assert result.exit_code != 0
    for problem in (
        "quinn-avery.md: 'Code runs' gives 12, outside 0-10",
        "quinn-avery.md: score is 18 but its criteria add up to 19.5",
        "ellis-jordan.md: is for 'Lab 2', not 'Lab 1: Exploring Data'",
        "ellis-jordan.md: 'Code run' is not a criterion of the rubric (Code runs; Interpretation)",
        "ellis-jordan.md: has no section for the criterion 'Code runs'",
        "ellis-jordan.md: has no section for the criterion 'Interpretation'",
    ):
        assert problem in result.output
    assert grading.writes() == []


def test_a_blank_feedback_file_cannot_be_uploaded(grading: FakeCanvas, data_dir: Path) -> None:
    run(grading, data_dir, "feedback", "bana4080-002", "Lab 1")
    result = run(grading, data_dir, "upload", "bana4080-002", "Lab 1", answer="y\n")
    assert result.exit_code != 0
    assert "quinn-avery.md: has no score" in result.output
    assert "quinn-avery.md: has no points for 'Code runs'" in result.output
    assert grading.writes() == []


def test_a_numbered_heading_matches_its_criterion(grading: FakeCanvas, data_dir: Path) -> None:
    write_feedback(data_dir, "quinn-avery.md", AVERY.replace("## Code runs", "## 1. Code runs"))
    result = run(grading, data_dir, "upload", "bana4080-002", "Lab 1", "--dry-run")
    assert result.exit_code == 0, result.output


TEAM = """---
assignment: Team Project Proposal
group: Team 1
canvas_group_id: 401
score: 44
---

## Overall Feedback

Clear plan.
"""


def test_a_group_grade_is_uploaded_once_with_a_comment_for_the_whole_group(grading: FakeCanvas, data_dir: Path) -> None:
    write_feedback(data_dir, "team-1.md", TEAM, "team-project-proposal")
    result = run(grading, data_dir, "upload", "bana4080-002", "Team Project", answer="y\n")
    assert result.exit_code == 0, result.output
    assert "(2 students)" in result.stdout
    grades = [s for s in sent(grading) if s[0] == "PUT"]
    assert grades == [
        (
            "PUT",
            "/courses/102/assignments/5002/submissions/11",
            {"submission": {"posted_grade": "44"}, "comment": {"text_comment": "Clear plan.", "group_comment": True}},
        )
    ]


def test_a_group_assignment_refuses_a_per_student_feedback_file(grading: FakeCanvas, data_dir: Path) -> None:
    write_feedback(
        data_dir, "quinn-avery.md", TEAM.replace("group: Team 1\ncanvas_group_id: 401", "canvas_user_id: 11"),
        "team-project-proposal",
    )
    result = run(grading, data_dir, "upload", "bana4080-002", "Team Project", answer="y\n")
    assert result.exit_code != 0
    assert "is graded per group: use canvas_group_id" in result.output
    assert grading.writes() == []


def test_an_assignment_without_a_rubric_gets_a_score_and_comment(grading: FakeCanvas, data_dir: Path) -> None:
    grading.routes["/courses/102/assignments/5004/submissions"] = saved("submissions_5004")
    grading.routes["PUT /courses/102/assignments/5004/submissions/11"] = {}
    write_feedback(
        data_dir, "quinn-avery.md",
        "---\nassignment: Reflection\nstudent: Quinn, Avery\ncanvas_user_id: 11\nscore: 9\n---\n\n"
        "## Overall Feedback\n\nThoughtful.\n",
        "reflection",
    )
    result = run(grading, data_dir, "upload", "bana4080-002", "Reflection", answer="y\n")
    assert result.exit_code == 0, result.output
    assert [s for s in sent(grading) if s[0] == "PUT"] == [
        (
            "PUT",
            "/courses/102/assignments/5004/submissions/11",
            {"submission": {"posted_grade": "9"}, "comment": {"text_comment": "Thoughtful."}},
        )
    ]


def graded(score: float, posted: bool, rubric: dict[str, Any], comments: list[str]) -> list[dict[str, Any]]:
    """Lab 1's submissions with Avery already graded in Canvas."""
    subs: list[dict[str, Any]] = saved("submissions_5001")
    subs[0] = {
        **subs[0],
        "score": score,
        "posted_at": "2026-09-10T12:00:00Z" if posted else None,
        "rubric_assessment": rubric,
        "submission_comments": [{"comment": c, "author_name": "Brad"} for c in comments],
    }
    return subs


AVERY_IN_CANVAS = {
    "_c1": {"points": 10.0, "comments": "Runs cleanly."},
    "_c2": {"points": 7.5, "comments": "Say what the spread means."},
}
AVERY_COMMENT = "Solid first lab.\n\nWhat Comes Next\n\nTry a second dataset."


def test_uploading_an_unchanged_grade_again_sends_nothing(grading: FakeCanvas, data_dir: Path) -> None:
    grading.routes["/courses/102/assignments/5001/submissions"] = graded(17.5, False, AVERY_IN_CANVAS, [AVERY_COMMENT])
    write_feedback(data_dir, "quinn-avery.md", AVERY)
    result = run(grading, data_dir, "upload", "bana4080-002", "Lab 1", answer="y\n")
    assert result.exit_code == 0, result.output
    assert "Quinn, Avery: 17.5 / 20 (unchanged)" in result.stdout
    assert "Nothing to upload" in result.stdout
    assert grading.writes() == []


def test_a_changed_draft_grade_is_resent_without_repeating_its_comment(grading: FakeCanvas, data_dir: Path) -> None:
    grading.routes["/courses/102/assignments/5001/submissions"] = graded(15, False, AVERY_IN_CANVAS, [AVERY_COMMENT])
    write_feedback(data_dir, "quinn-avery.md", AVERY)
    result = run(grading, data_dir, "upload", "bana4080-002", "Lab 1", answer="y\n")
    assert result.exit_code == 0, result.output
    assert "(Draft, was 15)" in result.stdout
    (_, _, body), = [s for s in sent(grading) if s[0] == "PUT"]
    assert body["submission"] == {"posted_grade": "17.5"}
    assert "comment" not in body


def test_changing_a_released_grade_shows_old_and_new_and_needs_its_own_confirmation(
    grading: FakeCanvas, data_dir: Path
) -> None:
    grading.routes["/courses/102/assignments/5001/submissions"] = graded(15, True, AVERY_IN_CANVAS, [AVERY_COMMENT])
    write_feedback(data_dir, "quinn-avery.md", AVERY)
    declined = run(grading, data_dir, "upload", "bana4080-002", "Lab 1", answer="n\n")
    assert "Quinn, Avery's grade is already Released. Change it from 15 to 17.5" in declined.stdout
    assert grading.writes() == []
    accepted = run(grading, data_dir, "upload", "bana4080-002", "Lab 1", answer="y\n")
    assert accepted.exit_code == 0, accepted.output
    assert [s[1] for s in sent(grading) if s[0] == "PUT"] == ["/courses/102/assignments/5001/submissions/11"]
    assert "1 change to Released grades" in accepted.stdout


def test_an_assignment_that_already_hides_grades_is_left_as_it_is(grading: FakeCanvas, data_dir: Path) -> None:
    assignments = saved("assignments")
    assignments[0]["post_manually"] = True
    grading.routes["/courses/102/assignments"] = assignments
    write_feedback(data_dir, "quinn-avery.md", AVERY)
    result = run(grading, data_dir, "upload", "bana4080-002", "Lab 1", answer="y\n")
    assert result.exit_code == 0, result.output
    assert [s[1] for s in sent(grading)] == ["/courses/102/assignments/5001/submissions/11"]


# --- release-grades ----------------------------------------------------------


@pytest.fixture
def hidden_grades(grading: FakeCanvas) -> FakeCanvas:
    subs = graded(17.5, False, AVERY_IN_CANVAS, [AVERY_COMMENT])
    subs[1] = {**subs[1], "score": 12.0, "posted_at": None}
    grading.routes["/courses/102/assignments/5001/submissions"] = subs
    return grading


def test_release_grades_names_the_course_and_how_many_students_will_see_them(
    hidden_grades: FakeCanvas, data_dir: Path
) -> None:
    result = run(hidden_grades, data_dir, "release-grades", "bana4080-002", "Lab 1", answer="y\n")
    assert result.exit_code == 0, result.output
    assert "Release grades for Lab 1: Exploring Data in bana4080-002-full? 2 students will see their grade" in result.stdout
    (_, path, body), = sent(hidden_grades)
    assert path == "/api/graphql"
    assert "postAssignmentGrades" in body["query"]
    assert body["variables"] == {"assignmentId": "5001"}
    assert "Released" in result.stdout


def test_declining_release_sends_nothing(hidden_grades: FakeCanvas, data_dir: Path) -> None:
    result = run(hidden_grades, data_dir, "release-grades", "bana4080-002", "Lab 1", answer="n\n")
    assert result.exit_code == 0, result.output
    assert hidden_grades.writes() == []
    assert "Nothing released." in result.stdout


def test_release_dry_run_sends_nothing(hidden_grades: FakeCanvas, data_dir: Path) -> None:
    result = run(hidden_grades, data_dir, "release-grades", "bana4080-002", "Lab 1", "--dry-run")
    assert result.exit_code == 0, result.output
    assert "2 students would see their grade" in result.stdout
    assert hidden_grades.writes() == []


def test_release_with_no_hidden_grades_does_nothing(grading: FakeCanvas, data_dir: Path) -> None:
    result = run(grading, data_dir, "release-grades", "bana4080-002", "Lab 1", answer="y\n")
    assert result.exit_code == 0, result.output
    assert "No hidden grades to Release" in result.stdout
    assert grading.writes() == []
