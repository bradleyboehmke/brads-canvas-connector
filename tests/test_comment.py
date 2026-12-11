"""`canvas comment`: one comment on one student's submission, run end to end
against a fake Canvas."""

import json
from pathlib import Path

import pytest
from click.testing import CliRunner, Result

from canvas_connector.cli import cli
from fake_canvas import FakeCanvas, saved

MESSAGE = "Hi Jordan,\n\nYour predictions file is missing. Please send it as a .csv.\n\nBrad\n"


@pytest.fixture
def fake() -> FakeCanvas:
    return FakeCanvas(
        {
            "/courses": saved("courses"),
            "/courses/102/assignments": saved("assignments"),
            "/courses/102/users": saved("students"),
            "PUT /courses/102/assignments/5001/submissions/12": {"id": 9002},
        }
    )


@pytest.fixture
def message(tmp_path: Path) -> Path:
    path = tmp_path / "message.md"
    path.write_text(MESSAGE)
    return path


def comment(fake: FakeCanvas, *args: str, answer: str | None = None) -> Result:
    return CliRunner().invoke(cli, ["comment", *args], obj={"client": fake.client()}, input=answer)


def test_comment_with_yes_adds_the_message_and_leaves_the_grade_alone(fake: FakeCanvas, message: Path) -> None:
    result = comment(fake, "bana4080-002", "Lab 1", "Ellis", str(message), "--yes")
    assert result.exit_code == 0, result.output
    [put] = fake.writes()
    assert put.url.path.endswith("/courses/102/assignments/5001/submissions/12")
    assert json.loads(put.content) == {"comment": {"text_comment": MESSAGE.strip()}}
    assert "Commented on Ellis, Jordan's submission for Lab 1: Exploring Data in bana4080-002-full." in result.stdout


def test_a_comment_dry_run_shows_who_where_and_the_whole_message(fake: FakeCanvas, message: Path) -> None:
    result = comment(fake, "bana4080-002", "Lab 1", "12", str(message), "--dry-run")
    assert result.exit_code == 0, result.output
    assert "Ellis, Jordan (Canvas user id 12)" in result.stdout
    assert "Lab 1: Exploring Data in bana4080-002-full" in result.stdout
    assert MESSAGE.strip() in result.stdout
    assert "Dry run: nothing sent." in result.stdout
    assert fake.writes() == []


def test_a_comment_asks_first_and_declining_sends_nothing(fake: FakeCanvas, message: Path) -> None:
    result = comment(fake, "bana4080-002", "Lab 1", "Ellis", str(message), answer="n\n")
    assert "Add this comment to Ellis, Jordan's submission" in result.stdout
    assert "Nothing sent." in result.stdout
    assert fake.writes() == []


def test_a_student_that_matches_nobody_or_several_is_refused(fake: FakeCanvas, message: Path) -> None:
    nobody = comment(fake, "bana4080-002", "Lab 1", "Zed", str(message), "--yes")
    assert nobody.exit_code == 1
    assert "No student matching 'Zed' in bana4080-002" in nobody.stderr
    several = comment(fake, "bana4080-002", "Lab 1", "r", str(message), "--yes")
    assert several.exit_code == 1
    assert "'r' matches 3 students" in several.stderr
    assert fake.writes() == []


def test_an_empty_message_is_refused(fake: FakeCanvas, tmp_path: Path) -> None:
    empty = tmp_path / "empty.md"
    empty.write_text("  \n")
    result = comment(fake, "bana4080-002", "Lab 1", "Ellis", str(empty), "--yes")
    assert result.exit_code == 1
    assert "empty.md is empty" in result.stderr
    assert fake.writes() == []
