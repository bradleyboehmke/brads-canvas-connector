"""Grade files: downloading gradebooks as CSV and uploading one assignment's
scores from a CSV, run end to end against a fake Canvas and real files."""

import csv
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

SCORES_102 = [
    {"user_id": 11, "assignment_id": 5001, "score": 18.0, "excused": False},
    {"user_id": 11, "assignment_id": 5003, "score": None, "excused": True},
    {"user_id": 12, "assignment_id": 5001, "score": 12.5, "excused": False},
    {"user_id": 13, "assignment_id": 5001, "score": None, "excused": False},
]


@pytest.fixture
def fake() -> FakeCanvas:
    return FakeCanvas(
        {
            "/courses": saved("courses"),
            "/courses/101/users": [saved("students")[0]],
            "/courses/102/users": saved("students"),
            "/courses/101/assignments": saved("assignments")[:1],
            "/courses/102/assignments": saved("assignments"),
            "/courses/101/students/submissions": [{"user_id": 11, "assignment_id": 5001, "score": 20.0}],
            "/courses/102/students/submissions": SCORES_102,
            "/courses/102/assignments/5004/submissions": saved("submissions_5004"),
            "POST /api/graphql": lambda _r: httpx.Response(200, json={"data": {}}),
            "PUT /courses/102/assignments/5004/submissions/11": {},
            "PUT /courses/102/assignments/5004/submissions/12": {},
            "PUT /courses/102/assignments/5004/submissions/13": {},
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


def rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="") as f:
        return list(csv.DictReader(f))


def test_gradebook_saves_a_course_as_csv_in_the_student_data_folder(fake: FakeCanvas, data_dir: Path) -> None:
    result = run(fake, data_dir, "gradebook", "bana4080-002")
    assert result.exit_code == 0, result.output
    path = data_dir / "26FS" / "bana4080-002-full" / "gradebook.csv"
    assert str(path) in result.stdout
    saved_rows = rows(path)
    assert list(saved_rows[0]) == [
        "name", "sortable_name", "canvas_user_id", "login_id", "section",
        "Lab 1: Exploring Data (5001)", "Team Project Proposal (5002)", "Week 2 Discussion (5003)", "Reflection (5004)",
    ]
    assert [r["sortable_name"] for r in saved_rows] == ["Ellis, Jordan", "Moss, Riley", "Quinn, Avery"]
    avery = saved_rows[2]
    assert avery["login_id"] == "quinnav"
    assert avery["section"] == "002"
    assert avery["Lab 1: Exploring Data (5001)"] == "18"
    assert avery["Week 2 Discussion (5003)"] == "EX"
    assert saved_rows[1]["Lab 1: Exploring Data (5001)"] == ""


def test_gradebook_for_an_offering_saves_one_csv_per_course(fake: FakeCanvas, data_dir: Path) -> None:
    result = run(fake, data_dir, "gradebook", "bana4080")
    assert result.exit_code == 0, result.output
    first = rows(data_dir / "26FS" / "bana4080-001-full" / "gradebook.csv")
    second = rows(data_dir / "26FS" / "bana4080-002-full" / "gradebook.csv")
    assert [r["section"] for r in first] == ["001"]
    assert first[0]["Lab 1: Exploring Data (5001)"] == "20"
    assert len(second) == 3
    assert fake.writes() == []


def test_gradebook_refuses_a_folder_inside_a_git_repository(fake: FakeCanvas, tmp_path: Path) -> None:
    (tmp_path / ".git").mkdir()
    result = run(fake, tmp_path / "data", "gradebook", "bana4080-002")
    assert result.exit_code != 0
    assert "inside the git repository" in result.output
    assert not (tmp_path / "data").exists()


# --- upload-scores -----------------------------------------------------------


def scores_csv(tmp_path: Path, text: str) -> str:
    path = tmp_path / "participation.csv"
    path.write_text(text)
    return str(path)


def sent(fake: FakeCanvas) -> list[tuple[str, str, Any]]:
    return [(r.method, r.url.path.removeprefix("/api/v1"), json.loads(r.content)) for r in fake.writes()]


def test_upload_scores_matches_students_by_login_id_and_uploads_draft_grades(
    fake: FakeCanvas, data_dir: Path, tmp_path: Path
) -> None:
    path = scores_csv(tmp_path, "login_id,score,notes\nquinnav,9,\nELLISJR,7.5,late\n")
    result = run(fake, data_dir, "upload-scores", "bana4080-002", "Reflection", path, answer="y\n")
    assert result.exit_code == 0, result.output
    assert "Upload 2 Draft grades to bana4080-002-full (2 students)?" in result.stdout
    policy, *grades = sent(fake)
    assert "setAssignmentPostPolicy" in policy[2]["query"]
    assert grades == [
        ("PUT", "/courses/102/assignments/5004/submissions/12", {"submission": {"posted_grade": "7.5"}}),
        ("PUT", "/courses/102/assignments/5004/submissions/11", {"submission": {"posted_grade": "9"}}),
    ]


def test_rows_that_match_no_student_block_the_upload_and_are_listed(
    fake: FakeCanvas, data_dir: Path, tmp_path: Path
) -> None:
    path = scores_csv(tmp_path, "login_id,score\nquinnav,9\nnobody,8\nmossry,ten\nquinnav,7\n")
    result = run(fake, data_dir, "upload-scores", "bana4080-002", "Reflection", path, answer="y\n")
    assert result.exit_code != 0
    assert "row 3: login_id 'nobody' matches no student in bana4080-002" in result.output
    assert "row 4: score 'ten' is not a number" in result.output
    assert "row 5: quinnav already has a score on row 2" in result.output
    assert fake.writes() == []


def test_rows_with_no_score_are_reported_not_uploaded(fake: FakeCanvas, data_dir: Path, tmp_path: Path) -> None:
    path = scores_csv(tmp_path, "login_id,score\nquinnav,9\nmossry,\n")
    result = run(fake, data_dir, "upload-scores", "bana4080-002", "Reflection", path, "--dry-run")
    assert result.exit_code == 0, result.output
    assert "Skipped row 3 (mossry): no score" in result.stdout
    assert "Quinn, Avery: 9 / 10 (new)" in result.stdout
    assert fake.writes() == []


def test_a_csv_without_login_id_and_score_columns_is_refused(fake: FakeCanvas, data_dir: Path, tmp_path: Path) -> None:
    path = scores_csv(tmp_path, "email,points\nquinnav@example.edu,9\n")
    result = run(fake, data_dir, "upload-scores", "bana4080-002", "Reflection", path)
    assert result.exit_code != 0
    assert "needs login_id and score columns" in result.output


def test_a_score_above_the_points_possible_is_refused(fake: FakeCanvas, data_dir: Path, tmp_path: Path) -> None:
    path = scores_csv(tmp_path, "login_id,score\nquinnav,12\n")
    result = run(fake, data_dir, "upload-scores", "bana4080-002", "Reflection", path, "--dry-run")
    assert result.exit_code != 0
    assert "score 12 is outside 0-10" in result.output


def test_a_zero_point_assignment_takes_any_score_as_extra_credit(
    fake: FakeCanvas, data_dir: Path, tmp_path: Path
) -> None:
    fake.routes["/courses/102/assignments"] = [
        {**a, "points_possible": 0.0} if a["id"] == 5004 else a for a in saved("assignments")
    ]
    path = scores_csv(tmp_path, "login_id,score\nquinnav,16\nmossry,-1\n")
    result = run(fake, data_dir, "upload-scores", "bana4080-002", "Reflection", path, "--dry-run")
    assert "row 3: score -1 is below 0" in result.output
    assert fake.writes() == []

    path = scores_csv(tmp_path, "login_id,score\nquinnav,16\n")
    result = run(fake, data_dir, "upload-scores", "bana4080-002", "Reflection", path, answer="y\n")
    assert result.exit_code == 0, result.output
    _policy, *grades = sent(fake)
    assert grades == [
        ("PUT", "/courses/102/assignments/5004/submissions/11", {"submission": {"posted_grade": "16"}}),
    ]


def test_upload_scores_refuses_an_assignment_graded_per_group(
    fake: FakeCanvas, data_dir: Path, tmp_path: Path
) -> None:
    path = scores_csv(tmp_path, "login_id,score\nquinnav,40\n")
    result = run(fake, data_dir, "upload-scores", "bana4080-002", "Team Project", path)
    assert result.exit_code != 0
    assert "graded per group" in result.output
    assert fake.writes() == []
