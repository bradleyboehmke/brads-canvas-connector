"""Live tests: the same `canvas` commands, with real HTTP, in a Sandbox.

Opt in by naming the Sandbox:

    CANVAS_LIVE_SANDBOX=boehmkbcs-sandbox-001 uv run pytest tests/test_live.py

They stop before sending anything if that Course is not a Sandbox or has any
student, and delete what they create. Grading needs submissions, which a
Sandbox without students cannot have, except from its Student View student:
to check that a quiz's question scores stay Drafts, take a quiz with an essay
question and a 0-point file upload question in Student View, with the quiz
set to post grades manually so the attempt stays hidden, then also name it:

    CANVAS_LIVE_QUIZ="Live grading quiz" CANVAS_LIVE_SANDBOX=... uv run pytest tests/test_live.py"""

import os
import re
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from click.testing import CliRunner, Result

from canvas_connector.client import CanvasClient
from canvas_connector.courses import Course
from canvas_connector.cli import cli
from live_sandbox import NotASafeSandbox, safe_sandbox
from test_push_quiz import KEY, QUIZ

SANDBOX = os.environ.get("CANVAS_LIVE_SANDBOX", "")
LIVE_QUIZ = os.environ.get("CANVAS_LIVE_QUIZ", "")

pytestmark = pytest.mark.skipif(not SANDBOX, reason="live tests run only with CANVAS_LIVE_SANDBOX set")

STAMP = time.strftime("%Y%m%d-%H%M%S")


@pytest.fixture(scope="module")
def client() -> CanvasClient:
    return CanvasClient.from_env(os.environ)


@pytest.fixture(scope="module")
def sandbox(client: CanvasClient) -> Course:
    try:
        return safe_sandbox(client, SANDBOX)
    except NotASafeSandbox as refusal:
        pytest.exit(str(refusal), returncode=1)


@pytest.fixture
def data_dir(tmp_path: Path) -> Path:
    return tmp_path / "canvas-data"


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    folder = tmp_path / "course-repo"
    (folder / ".git").mkdir(parents=True)
    return folder


def run(data_dir: Path, *args: str, answer: str | None = None) -> Result:
    env = {"CANVAS_DATA_DIR": str(data_dir)}
    return CliRunner().invoke(cli, list(args), env=env, input=answer)


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def titled(client: CanvasClient, course: Course, kind: str, title: str) -> list[Any]:
    found = client.get_all(f"/courses/{course.id}/{kind}", {"search_term": title})
    return [item for item in found if item.get("title") == title]


def test_read_commands_answer_from_the_sandbox(sandbox: Course, data_dir: Path) -> None:
    for args in (["courses"], ["assignments", SANDBOX], ["roster", SANDBOX, "--json"], ["groups", SANDBOX]):
        result = run(data_dir, *args)
        assert result.exit_code == 0, result.output
    assert run(data_dir, "roster", SANDBOX, "--json").stdout.strip() == "[]"


@pytest.fixture
def page_title(client: CanvasClient, sandbox: Course) -> Iterator[str]:
    title = f"Live test page {STAMP}"
    yield title
    for page in titled(client, sandbox, "pages", title):
        client.delete(f"/courses/{sandbox.id}/pages/{page['url']}")


def test_a_page_is_pushed_as_a_draft_updated_and_released(
    client: CanvasClient, sandbox: Course, page_title: str, repo: Path, data_dir: Path
) -> None:
    page = write(repo / "page.md", f"# {page_title}\n\nFirst **draft**.\n\n```python\nx = 1\n```\n")
    created = run(data_dir, "push", SANDBOX, str(page))
    assert created.exit_code == 0, created.output
    assert "Created Draft page" in created.stdout
    (in_canvas,) = titled(client, sandbox, "pages", page_title)
    assert in_canvas["published"] is False

    assert "unchanged" in run(data_dir, "push", SANDBOX, str(page)).stdout.lower()
    write(page, f"# {page_title}\n\nSecond draft.\n")
    updated = run(data_dir, "push", SANDBOX, str(page))
    assert "Updated Draft page" in updated.stdout, updated.output

    declined = run(data_dir, "release", SANDBOX, str(page), answer="n\n")
    assert declined.exit_code == 0, declined.output
    assert titled(client, sandbox, "pages", page_title)[0]["published"] is False
    released = run(data_dir, "release", SANDBOX, str(page), answer="y\n")
    assert released.exit_code == 0, released.output
    assert titled(client, sandbox, "pages", page_title)[0]["published"] is True


@pytest.fixture
def quiz_title(client: CanvasClient, sandbox: Course) -> Iterator[str]:
    title = f"Live test quiz {STAMP}"
    yield title
    for quiz in titled(client, sandbox, "quizzes", title):
        client.delete(f"/courses/{sandbox.id}/quizzes/{quiz['id']}")


def test_a_quiz_is_pushed_as_a_draft_with_its_answer_key(
    client: CanvasClient, sandbox: Course, quiz_title: str, repo: Path, data_dir: Path
) -> None:
    quiz = write(repo / "assignments" / "quizzes" / "live-quiz.md", QUIZ.replace("Week 1 Reading Quiz", quiz_title))
    write(repo / "instructor" / "answer-keys" / "live-quiz-key.md", KEY.replace("Week 1 Reading Quiz", quiz_title))
    created = run(data_dir, "push", SANDBOX, str(quiz))
    assert created.exit_code == 0, created.output
    (in_canvas,) = titled(client, sandbox, "quizzes", quiz_title)
    assert in_canvas["published"] is False
    assert in_canvas["due_at"] is None
    assert in_canvas["points_possible"] == 6
    assert "unchanged" in run(data_dir, "push", SANDBOX, str(quiz)).stdout.lower()


@pytest.fixture
def announcements(client: CanvasClient, sandbox: Course) -> Iterator[list[str]]:
    urls: list[str] = []
    yield urls
    for url in urls:
        topic = re.search(r"/discussion_topics/(\d+)", url)
        if topic:
            client.delete(f"/courses/{sandbox.id}/discussion_topics/{topic.group(1)}")


def test_an_announcement_is_scheduled_only_after_confirming(
    sandbox: Course, announcements: list[str], data_dir: Path
) -> None:
    args = ["announce", SANDBOX, "--title", f"Live test {STAMP}", "--message", "Scheduled, then deleted.", "--at", "2030-01-01 09:00"]
    declined = run(data_dir, *args, answer="n\n")
    assert "Nothing released." in declined.stdout, declined.output
    scheduled = run(data_dir, *args, answer="y\n")
    assert scheduled.exit_code == 0, scheduled.output
    announcements.extend(re.findall(r"https?://\S+", scheduled.stdout))
    assert "Scheduled for" in scheduled.stdout
    assert announcements


@pytest.mark.skipif(not LIVE_QUIZ, reason="needs CANVAS_LIVE_QUIZ: a Sandbox quiz taken in Student View")
def test_question_scores_uploaded_to_a_quiz_stay_hidden_until_released(
    client: CanvasClient, sandbox: Course, data_dir: Path
) -> None:
    from canvas_connector.assignments import find_assignment
    from canvas_connector.courses import slug

    quiz = find_assignment(client, sandbox, LIVE_QUIZ)
    assert quiz.quiz_id is not None, f"{LIVE_QUIZ} is not a quiz"
    before = client.get_all(f"/courses/{sandbox.id}/assignments/{quiz.id}/submissions")
    taken = [s for s in before if s.get("submitted_at")]
    if not taken or any(s.get("posted_at") for s in taken):
        pytest.skip(f"take {LIVE_QUIZ} in Student View, with its grades hidden, before running this")
    assert run(data_dir, "feedback", SANDBOX, str(quiz.id)).exit_code == 0
    files = list(data_dir.glob(f"**/{slug(quiz.name)}/feedback/*.md"))
    assert files, "feedback wrote no files"
    for f in files:
        text = re.sub(r"\(/(\d+(?:\.\d+)?)\)", r"(1/\1)", f.read_text()).replace("Use: existing", "Use: draft")
        f.write_text(text.replace("### Comment to student\n", f"### Comment to student\n\nLive test {STAMP}.\n"))
    uploaded = run(data_dir, "upload", SANDBOX, str(quiz.id), "--yes")
    assert uploaded.exit_code == 0, uploaded.output
    assert "Uploaded Draft grades" in uploaded.stdout
    after = client.get_all(
        f"/courses/{sandbox.id}/assignments/{quiz.id}/submissions", {"include[]": ["submission_history"]}
    )
    for s in (s for s in after if s.get("submitted_at")):
        assert s.get("posted_at") is None, "a question score sent by upload was shown to the student"
        answers = s["submission_history"][-1]["submission_data"]
        assert any(f"Live test {STAMP}." in str(a.get("more_comments")) for a in answers)


@pytest.mark.skipif(not LIVE_QUIZ, reason="needs CANVAS_LIVE_QUIZ: a Sandbox quiz taken in Student View")
def test_fudge_points_replace_the_quiz_total_adjustment_and_a_0_point_upload_takes_a_comment(
    client: CanvasClient, sandbox: Course, data_dir: Path
) -> None:
    from canvas_connector.assignments import find_assignment
    from canvas_connector.courses import slug

    quiz = find_assignment(client, sandbox, LIVE_QUIZ)
    assert quiz.quiz_id is not None, f"{LIVE_QUIZ} is not a quiz"
    questions = client.get_all(f"/courses/{sandbox.id}/quizzes/{quiz.quiz_id}/questions")
    uploads = [(n, q) for n, q in enumerate(questions, start=1)
               if q["question_type"] == "file_upload_question" and not q.get("points_possible")]
    if not uploads:
        pytest.skip(f"give {LIVE_QUIZ} a 0-point file upload question to check its comment")
    number, upload = uploads[0]
    taken = [s for s in client.get_all(f"/courses/{sandbox.id}/assignments/{quiz.id}/submissions") if s.get("submitted_at")]
    if not taken or any(s.get("posted_at") for s in taken):
        pytest.skip(f"take {LIVE_QUIZ} in Student View, with its grades hidden, before running this")
    assert run(data_dir, "feedback", SANDBOX, str(quiz.id)).exit_code == 0
    files = list(data_dir.glob(f"**/{slug(quiz.name)}/feedback/*.md"))
    assert files, "feedback wrote no files"

    def fudge_points() -> list[float]:
        found = client.get_all(f"/courses/{sandbox.id}/quizzes/{quiz.quiz_id}/submissions", key="quiz_submissions")
        return [float(s.get("fudge_points") or 0) for s in found if s.get("workflow_state") in ("complete", "pending_review")]

    blank = {f: re.sub(r"\n## Question .*", "", f.read_text(), flags=re.DOTALL) for f in files}
    try:
        for points in ("-2", "-3"):
            for f, header in blank.items():
                f.write_text(
                    f"{header}\n## Question {number}: Notebook (0/0)\n\n### Comment to student\n\nLive test {STAMP}.\n"
                    f"\n## Fudge points: {points}\n"
                )
            uploaded = run(data_dir, "upload", SANDBOX, str(quiz.id), "--yes")
            assert uploaded.exit_code == 0, uploaded.output
            assert set(fudge_points()) == {float(points)}, "fudge points replace the old value, never add to it"
        after = client.get_all(
            f"/courses/{sandbox.id}/assignments/{quiz.id}/submissions", {"include[]": ["submission_history"]}
        )
        for s in (s for s in after if s.get("submitted_at")):
            assert s.get("posted_at") is None, "fudge points sent by upload were shown to the student"
            answers = {a["question_id"]: a for a in s["submission_history"][-1]["submission_data"]}
            assert f"Live test {STAMP}." in str(answers[upload["id"]].get("more_comments"))
    finally:
        for f, header in blank.items():
            f.write_text(f"{header}\n## Fudge points: 0\n")
        run(data_dir, "upload", SANDBOX, str(quiz.id), "--yes")
