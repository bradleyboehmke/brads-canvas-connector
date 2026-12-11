"""`canvas announce`, run end to end against a fake Canvas."""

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


def created_topic(request: httpx.Request) -> httpx.Response:
    """Canvas's reply to creating an announcement: the new topic."""
    sent = json.loads(request.content)
    course_path = request.url.path.removeprefix("/api/v1")
    return httpx.Response(
        200,
        json={
            "id": 7001,
            "title": sent["title"],
            "message": sent["message"],
            "delayed_post_at": sent.get("delayed_post_at"),
            "html_url": f"https://canvas.example.edu{course_path}/7001",
        },
    )


@pytest.fixture
def fake() -> FakeCanvas:
    return FakeCanvas(
        {
            "/courses": saved("courses"),
            "/courses/101": saved("course_101"),
            "/courses/102": saved("course_102"),
            "POST /courses/101/discussion_topics": created_topic,
            "POST /courses/102/discussion_topics": created_topic,
        }
    )


def posted(fake: FakeCanvas) -> list[tuple[str, Any]]:
    return [(r.url.path.removeprefix("/api/v1"), json.loads(r.content)) for r in fake.writes()]


def announce(fake: FakeCanvas, *args: str, answer: str | None = None) -> Result:
    return CliRunner().invoke(
        cli, ["announce", *args], obj={"client": fake.client(), "now": NOW}, input=answer
    )


def test_dry_run_previews_the_announcement_and_sends_nothing(fake: FakeCanvas) -> None:
    result = announce(fake, "bana4080-001", "--title", "Exam 2 moved", "--message", "Exam 2 is now **Friday**.", "--dry-run")

    assert result.exit_code == 0, result.output
    assert "Exam 2 moved" in result.stdout
    assert "Exam 2 is now **Friday**." in result.stdout
    assert "bana4080-001-full" in result.stdout
    assert "42 students" in result.stdout
    assert "Dry run: nothing released." in result.stdout
    assert fake.writes() == []


def test_confirming_posts_the_announcement_as_html(fake: FakeCanvas) -> None:
    result = announce(fake, "bana4080-001", "--title", "Exam 2 moved", "--message", "Exam 2 is now **Friday**.", answer="y\n")

    assert result.exit_code == 0, result.output
    [(path, body)] = posted(fake)
    assert path == "/courses/101/discussion_topics"
    assert body["is_announcement"] is True
    assert body["title"] == "Exam 2 moved"
    assert body["message"] == "<p>Exam 2 is now <strong>Friday</strong>.</p>\n"
    assert "delayed_post_at" not in body
    assert "Released to bana4080-001-full: https://canvas.example.edu/courses/101/discussion_topics/7001" in result.stdout


def test_declining_posts_nothing(fake: FakeCanvas) -> None:
    result = announce(fake, "bana4080-001", "--title", "Exam 2 moved", "--message", "Friday.", answer="n\n")

    assert result.exit_code == 0, result.output
    assert "Nothing released." in result.stdout
    assert fake.writes() == []


def test_an_offering_gets_the_announcement_in_every_course_with_one_confirmation(fake: FakeCanvas) -> None:
    result = announce(fake, "bana4080", "--title", "Exam 2 moved", "--message", "Friday.", answer="y\n")

    assert result.exit_code == 0, result.output
    assert "Release this announcement to 2 Courses (80 students) now?" in result.stdout
    assert [path for path, _ in posted(fake)] == [
        "/courses/101/discussion_topics",
        "/courses/102/discussion_topics",
    ]
    assert "Released to bana4080-001-full" in result.stdout
    assert "Released to bana4080-002-full" in result.stdout


def test_a_markdown_file_supplies_the_title_and_message(fake: FakeCanvas, tmp_path: Path) -> None:
    announcement_file = tmp_path / "week5.md"
    announcement_file.write_text("# Week 5 reminders\n\nBring **laptops** on Tuesday.\n")

    result = announce(fake, "bana4080-001", "--file", str(announcement_file), answer="y\n")

    assert result.exit_code == 0, result.output
    [(_, body)] = posted(fake)
    assert body["title"] == "Week 5 reminders"
    assert body["message"] == "<p>Bring <strong>laptops</strong> on Tuesday.</p>\n"


@pytest.mark.parametrize(
    ("args", "error"),
    [
        (["--title", "Hi"], "Give the announcement's text with --message or --file"),
        (["--message", "Hello"], "Give the announcement a title with --title"),
        (["--title", "Hi", "--message", "Hello", "--file", "x.md"], "Use --message or --file, not both"),
    ],
)
def test_an_incomplete_announcement_is_refused_before_anything_is_sent(
    fake: FakeCanvas, args: list[str], error: str
) -> None:
    result = announce(fake, "bana4080-001", *args)

    assert result.exit_code != 0
    assert error in result.stderr
    assert fake.requests == []


def test_a_scheduled_announcement_is_sent_with_its_local_post_time(fake: FakeCanvas) -> None:
    result = announce(
        fake, "bana4080-001", "--title", "Exam 2 moved", "--message", "Friday.", "--at", "2026-12-15 09:00", answer="y\n"
    )

    assert result.exit_code == 0, result.output
    assert "When: Tue 2026-12-15 09:00 EST" in result.stdout
    assert "Release this announcement to 1 Course (42 students) at Tue 2026-12-15 09:00 EST?" in result.stdout
    [(_, body)] = posted(fake)
    assert body["delayed_post_at"] == "2026-12-15T09:00:00-05:00"
    assert "Scheduled for bana4080-001" in result.stdout


def test_a_post_time_after_daylight_saving_starts_uses_daylight_time(fake: FakeCanvas) -> None:
    result = announce(fake, "bana4080-001", "--title", "Hi", "--message", "Hello", "--at", "2027-03-20 09:00", answer="y\n")

    assert result.exit_code == 0, result.output
    [(_, body)] = posted(fake)
    assert body["delayed_post_at"] == "2027-03-20T09:00:00-04:00"


def test_the_preview_tells_apart_courses_in_different_parts_of_term(fake: FakeCanvas) -> None:
    fake.routes["/courses/202"] = {"id": 202, "total_students": 20}
    fake.routes["/courses/203"] = {"id": 203, "total_students": 21}

    result = announce(fake, "bana7025-002", "--title", "Hi", "--message", "Hello", "--dry-run")

    assert result.exit_code == 0, result.output
    assert "bana7025-002-1st" in result.stdout
    assert "bana7025-002-2nd" in result.stdout


def test_an_unscheduled_announcement_posts_now(fake: FakeCanvas) -> None:
    result = announce(fake, "bana4080-001", "--title", "Exam 2 moved", "--message", "Friday.", "--dry-run")

    assert "When: now" in result.stdout


@pytest.mark.parametrize("when", ["2026-12-11 14:00", "yesterday"])
def test_a_post_time_that_is_past_or_unreadable_is_refused(fake: FakeCanvas, when: str) -> None:
    result = announce(fake, "bana4080-001", "--title", "Hi", "--message", "Hello", "--at", when)

    assert result.exit_code == 1
    assert when in result.stderr
    assert fake.writes() == []


def test_a_failure_part_way_through_an_offering_says_where_it_was_already_posted(fake: FakeCanvas) -> None:
    fake.routes["POST /courses/102/discussion_topics"] = lambda _: httpx.Response(
        500, json={"errors": [{"message": "Internal server error"}]}
    )

    result = announce(fake, "bana4080", "--title", "Exam 2 moved", "--message", "Friday.", answer="y\n")

    assert result.exit_code == 1
    assert "Already released to bana4080-001-full" in result.stderr
    assert "not released to bana4080-002-full" in result.stderr
    assert "Internal server error" in result.stderr
