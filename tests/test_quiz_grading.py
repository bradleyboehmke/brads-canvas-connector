"""Grading a quiz's Hand-graded questions: Feedback files with a section per
question, uploading their scores and comments as Draft grades, and the
Matching answers check, run end to end against a fake Canvas and a real
Student data folder."""

from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from click.testing import CliRunner, Result

from canvas_connector.cli import cli
from fake_canvas import FakeCanvas, saved

NOW = datetime(2026, 12, 11, 14, 30, tzinfo=ZoneInfo("America/New_York"))

QUIZ = {"id": 5005, "name": "Final Project Quiz", "points_possible": 100, "due_at": None,
        "submission_types": ["online_quiz"], "published": True, "quiz_id": 6001}


def question(qid: int, kind: str, name: str, points: float) -> dict[str, Any]:
    return {"id": qid, "question_type": kind, "question_name": name, "question_text": f"<p>{name}?</p>",
            "points_possible": points}


QUESTIONS = [
    question(60, "multiple_choice_question", "Best metric", 1),
    question(61, "essay_question", "Feature correlation", 6),
    question(62, "essay_question", "Limitations", 6),
    question(63, "file_upload_question", "Predictions", 30),
    question(64, "file_upload_question", "Notebook", 0),
]


def unscored(qid: int, text: str = "") -> dict[str, Any]:
    return {"question_id": qid, "correct": "undefined", "points": 0, "text": text}


def scored(qid: int, points: float, comment: str = "", text: str = "") -> dict[str, Any]:
    return {"question_id": qid, "correct": "defined", "points": points, "text": text, "more_comments": comment}


def quiz_submission(raw: dict[str, Any], *answers: dict[str, Any], posted: bool = False) -> dict[str, Any]:
    return {**raw, "attachments": [], "score": 50, "posted_at": "2026-12-01T12:00:00Z" if posted else None,
            "submission_history": [{"attempt": raw["attempt"], "submission_data": list(answers)}]}


@pytest.fixture
def fake() -> FakeCanvas:
    avery, jordan, riley = saved("submissions_5001")
    return FakeCanvas(
        {
            "/courses": saved("courses"),
            "/courses/102/assignments": [*saved("assignments"), QUIZ],
            "/courses/102/quizzes/6001/questions": QUESTIONS,
            "/courses/102/assignments/5005/submissions": [
                quiz_submission(avery, scored(60, 1), scored(61, 4, "Cite the correlation."), unscored(62)),
                quiz_submission(jordan, scored(60, 0), unscored(61), unscored(62)),
                {**riley, "submission_history": []},
            ],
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


def feedback_dir(data_dir: Path, course: str = "bana4080-002-full") -> Path:
    return data_dir / "26FS" / course / "final-project-quiz" / "feedback"


def test_feedback_on_a_quiz_writes_a_section_per_hand_graded_question_with_any_existing_score(
    fake: FakeCanvas, data_dir: Path
) -> None:
    result = run(fake, data_dir, "feedback", "bana4080-002", "Final Project Quiz")
    assert result.exit_code == 0, result.output
    assert (feedback_dir(data_dir) / "quinn-avery.md").read_text() == (
        "---\n"
        "assignment: Final Project Quiz\n"
        "student: Quinn, Avery\n"
        "canvas_user_id: 11\n"
        "---\n"
        "\n"
        "# Quinn, Avery\n"
        "\n"
        "## Question 2: Feature correlation (/6)\n"
        "\n"
        "Existing score: 4\n"
        "Use: existing\n"
        "\n"
        "### Comment to student\n"
        "\n"
        "### Notes for Brad\n"
        "\n"
        "## Question 3: Limitations (/6)\n"
        "\n"
        "### Comment to student\n"
        "\n"
        "### Notes for Brad\n"
        "\n"
        "## Question 4: Predictions (/30)\n"
        "\n"
        "### Comment to student\n"
        "\n"
        "### Notes for Brad\n"
    )
    assert (feedback_dir(data_dir) / "ellis-jordan.md").exists()
    assert not (feedback_dir(data_dir) / "moss-riley.md").exists()
    assert "Wrote 2 Feedback files" in result.stdout
    assert fake.writes() == []


# --- upload ------------------------------------------------------------------


def section(number: int, name: str, score: str, possible: int, *body: str, comment: str = "") -> str:
    return "\n".join(
        [f"## Question {number}: {name} ({score}/{possible})", "", *body, "", f"### Comment to student", "", comment,
         "", "### Notes for Brad", "", "Checked the numbers; 210 words.", ""]
    )


def quiz_feedback(name: str, user_id: int, *sections: str) -> str:
    header = f"---\nassignment: Final Project Quiz\nstudent: {name}\ncanvas_user_id: {user_id}\n---\n\n# {name}\n\n"
    return header + "\n".join(sections)


AVERY = quiz_feedback(
    "Quinn, Avery", 11,
    section(2, "Feature correlation", "5", 6, "- Evidence: 2/2", "- Communication: 1/2", "- Recommendation: 2/2", "",
            "Existing score: 4", "Use: existing", comment="Strong evidence."),
    section(3, "Limitations", "5", 6, "- Dataset: 3/4", "- Next step: 2/2", comment="Name a second limitation."),
    section(4, "Predictions", "25", 30, comment="Good AUC."),
)
JORDAN = quiz_feedback(
    "Ellis, Jordan", 12,
    section(2, "Feature correlation", "4", 6, comment="Add numbers."),
    section(3, "Limitations", "6", 6, comment="Thorough."),
)


def graphql(request: Any) -> Any:
    import httpx

    return httpx.Response(200, json={"data": {"setAssignmentPostPolicy": {"errors": None}}})


@pytest.fixture
def grading(fake: FakeCanvas, data_dir: Path) -> FakeCanvas:
    fake.routes["POST /api/graphql"] = graphql
    fake.routes["/courses/102/quizzes/6001/submissions"] = {
        "quiz_submissions": [
            {"id": 7011, "user_id": 11, "attempt": 2, "workflow_state": "pending_review"},
            {"id": 7012, "user_id": 12, "attempt": 1, "workflow_state": "pending_review"},
        ]
    }
    fake.routes["PUT /courses/102/quizzes/6001/submissions/7011"] = {"quiz_submissions": []}
    fake.routes["PUT /courses/102/quizzes/6001/submissions/7012"] = {"quiz_submissions": []}
    feedback_dir(data_dir).mkdir(parents=True)
    (feedback_dir(data_dir) / "quinn-avery.md").write_text(AVERY)
    (feedback_dir(data_dir) / "ellis-jordan.md").write_text(JORDAN)
    return fake


def sent(fake: FakeCanvas) -> dict[str, Any]:
    import json

    return {r.url.path.removeprefix("/api/v1"): json.loads(r.content) for r in fake.writes() if r.method == "PUT"}


def test_upload_sends_each_changed_questions_score_and_comment_to_the_quiz_submission(
    grading: FakeCanvas, data_dir: Path
) -> None:
    result = run(grading, data_dir, "upload", "bana4080-002", "Final Project Quiz", answer="y\n")
    assert result.exit_code == 0, result.output
    assert sent(grading) == {
        "/courses/102/quizzes/6001/submissions/7011": {"quiz_submissions": [{"attempt": 2, "questions": {
            "62": {"score": 5.0, "comment": "Name a second limitation."},
            "63": {"score": 25.0, "comment": "Good AUC."},
        }}]},
        "/courses/102/quizzes/6001/submissions/7012": {"quiz_submissions": [{"attempt": 1, "questions": {
            "61": {"score": 4.0, "comment": "Add numbers."},
            "62": {"score": 6.0, "comment": "Thorough."},
        }}]},
    }, "Avery's question 2 keeps the TA's existing score, and no notes for Brad are sent"
    first_write = grading.writes()[0]
    assert first_write.url.path == "/api/graphql", "the quiz is switched to manual posting before any score is sent"
    assert "Uploaded Draft grades for 2 students" in result.stdout


def test_a_dry_run_shows_each_questions_score_and_comment_says_posting_will_switch_and_sends_nothing(
    grading: FakeCanvas, data_dir: Path
) -> None:
    result = run(grading, data_dir, "upload", "bana4080-002", "Final Project Quiz", "--dry-run")
    assert result.exit_code == 0, result.output
    assert grading.writes() == []
    assert "  Quinn, Avery (Draft):\n    Question 3: 5 / 6 (new)\n      Name a second limitation.\n" in result.stdout
    assert "    Question 2: keeps the existing score\n" in result.stdout
    assert "  Ellis, Jordan (Draft):\n    Question 2: 4 / 6 (new)\n      Add numbers.\n" in result.stdout
    assert "Checked the numbers" not in result.stdout, "notes for Brad are never shown as if they'd be sent"
    assert "posts grades automatically: the upload first switches it to manual posting" in result.stdout
    assert "Dry run: nothing uploaded." in result.stdout


def test_uploading_again_once_canvas_matches_sends_nothing(grading: FakeCanvas, data_dir: Path) -> None:
    avery, jordan, _ = grading.routes["/courses/102/assignments/5005/submissions"]
    avery["submission_history"][0]["submission_data"] = [
        scored(61, 4, "Cite the correlation."), scored(62, 5, "Name a second limitation."), scored(63, 25, "Good AUC.")]
    jordan["submission_history"][0]["submission_data"] = [scored(61, 4, "Add numbers."), scored(62, 6, "Thorough.")]
    (feedback_dir(data_dir) / "ellis-jordan.md").write_text(JORDAN.replace("Add numbers.", "Add numbers.\n"))
    result = run(grading, data_dir, "upload", "bana4080-002", "Final Project Quiz", "--yes")
    assert result.exit_code == 0, result.output
    assert grading.writes() == []
    assert "Nothing to upload" in result.stdout


def test_use_draft_replaces_an_existing_score(grading: FakeCanvas, data_dir: Path) -> None:
    (feedback_dir(data_dir) / "quinn-avery.md").write_text(AVERY.replace("Use: existing", "Use: draft"))
    result = run(grading, data_dir, "upload", "bana4080-002", "Final Project Quiz", "--yes")
    assert result.exit_code == 0, result.output
    questions = sent(grading)["/courses/102/quizzes/6001/submissions/7011"]["quiz_submissions"][0]["questions"]
    assert questions["61"] == {"score": 5.0, "comment": "Strong evidence."}
    assert "Question 2: 5 / 6 (was 4)" in result.stdout


def test_every_problem_in_every_quiz_feedback_file_is_reported_and_nothing_is_sent(
    grading: FakeCanvas, data_dir: Path
) -> None:
    (feedback_dir(data_dir) / "quinn-avery.md").write_text(
        AVERY.replace("(5/6)\n\n- Evidence: 2/2", "(5/6)\n\n- Evidence: 3/2")
        .replace("Use: existing", "Use: ta")
        .replace("Question 4: Predictions (25/30)", "Question 4: Predictions (/30)")
    )
    (feedback_dir(data_dir) / "ellis-jordan.md").write_text(
        JORDAN.replace("(6/6)", "(7/6)").replace("## Question 2:", "## Question 1:")
    )
    result = run(grading, data_dir, "upload", "bana4080-002", "Final Project Quiz", "--yes")
    assert result.exit_code != 0
    assert grading.writes() == []
    for problem in (
        "quinn-avery.md: 'Evidence' in Question 2 gives 3, outside 0-2",
        "quinn-avery.md: Question 2 scores 5 but its criteria add up to 6",
        "quinn-avery.md: Question 2 says 'Use: ta'; use 'existing' or 'draft'",
        "quinn-avery.md: Question 4 has no score; give it one, or delete the section",
        "ellis-jordan.md: Question 1 is not a Hand-graded question (those are 2, 3, 4, 5)",
        "ellis-jordan.md: Question 3 gives 7, outside 0-6",
    ):
        assert problem in result.output
    assert "6 problems" in result.output


def test_a_change_to_a_released_quiz_grade_is_confirmed_on_its_own_and_skipped_with_yes(
    grading: FakeCanvas, data_dir: Path
) -> None:
    avery, jordan, riley = grading.routes["/courses/102/assignments/5005/submissions"]
    grading.routes["/courses/102/assignments/5005/submissions"] = [{**avery, "posted_at": "2026-12-01T12:00:00Z"}, jordan, riley]
    result = run(grading, data_dir, "upload", "bana4080-002", "Final Project Quiz", "--yes")
    assert result.exit_code == 0, result.output
    assert list(sent(grading)) == ["/courses/102/quizzes/6001/submissions/7012"]
    assert "Skipped Quinn, Avery's Released grade" in result.stdout


def test_a_posted_quiz_submission_with_no_score_yet_counts_as_released(grading: FakeCanvas, data_dir: Path) -> None:
    # Posted when submitted, under automatic posting, and still pending review: any score
    # uploaded to it shows at once, so --yes must skip it like any grade the student can see.
    avery, jordan, riley = grading.routes["/courses/102/assignments/5005/submissions"]
    grading.routes["/courses/102/assignments/5005/submissions"] = [
        {**avery, "posted_at": "2026-12-01T12:00:00Z", "score": None}, jordan, riley]
    dry = run(grading, data_dir, "upload", "bana4080-002", "Final Project Quiz", "--dry-run")
    assert "Quinn, Avery (Released)" in dry.stdout
    result = run(grading, data_dir, "upload", "bana4080-002", "Final Project Quiz", "--yes")
    assert result.exit_code == 0, result.output
    assert list(sent(grading)) == ["/courses/102/quizzes/6001/submissions/7012"]
    assert "Skipped Quinn, Avery's Released grade" in result.stdout


def fudge(points: str, notes: str = "Notebook check: no Part 3.") -> str:
    return f"## Fudge points: {points}\n\n### Notes for Brad\n\n{notes}\n"


def test_fudge_points_are_sent_with_the_question_scores_and_a_0_point_upload_question_takes_a_comment(
    grading: FakeCanvas, data_dir: Path
) -> None:
    (feedback_dir(data_dir) / "ellis-jordan.md").write_text(
        JORDAN + "\n" + section(5, "Notebook", "0", 0, comment="Part 3 is missing.") + "\n" + fudge("-3")
    )
    result = run(grading, data_dir, "upload", "bana4080-002", "Final Project Quiz", "--yes")
    assert result.exit_code == 0, result.output
    assert sent(grading)["/courses/102/quizzes/6001/submissions/7012"] == {"quiz_submissions": [{
        "attempt": 1,
        "fudge_points": -3.0,
        "questions": {
            "61": {"score": 4.0, "comment": "Add numbers."},
            "62": {"score": 6.0, "comment": "Thorough."},
            "64": {"score": 0.0, "comment": "Part 3 is missing."},
        },
    }]}
    avery = sent(grading)["/courses/102/quizzes/6001/submissions/7011"]["quiz_submissions"][0]
    assert "fudge_points" not in avery, "a file with no Fudge points section leaves Canvas's fudge points alone"


def test_a_dry_run_shows_the_fudge_points_against_what_canvas_holds(grading: FakeCanvas, data_dir: Path) -> None:
    grading.routes["/courses/102/quizzes/6001/submissions"]["quiz_submissions"][1]["fudge_points"] = -1
    (feedback_dir(data_dir) / "ellis-jordan.md").write_text(JORDAN + "\n" + fudge("-3"))
    result = run(grading, data_dir, "upload", "bana4080-002", "Final Project Quiz", "--dry-run")
    assert result.exit_code == 0, result.output
    assert "    Fudge points: -3 (was -1)\n" in result.stdout
    assert "Notebook check" not in result.stdout


def test_fudge_points_alone_are_sent_without_questions_and_once_canvas_matches_nothing_is_sent(
    grading: FakeCanvas, data_dir: Path
) -> None:
    avery, jordan, _ = grading.routes["/courses/102/assignments/5005/submissions"]
    jordan["submission_history"][0]["submission_data"] = [scored(61, 4, "Add numbers."), scored(62, 6, "Thorough.")]
    (feedback_dir(data_dir) / "quinn-avery.md").unlink()
    (feedback_dir(data_dir) / "ellis-jordan.md").write_text(JORDAN + "\n" + fudge("-5"))
    result = run(grading, data_dir, "upload", "bana4080-002", "Final Project Quiz", "--yes")
    assert result.exit_code == 0, result.output
    assert sent(grading) == {
        "/courses/102/quizzes/6001/submissions/7012": {"quiz_submissions": [{"attempt": 1, "fudge_points": -5.0}]}
    }
    grading.routes["/courses/102/quizzes/6001/submissions"]["quiz_submissions"][1]["fudge_points"] = -5.0
    again = run(grading, data_dir, "upload", "bana4080-002", "Final Project Quiz", "--yes")
    assert "Nothing to upload" in again.stdout


def test_a_fudge_points_section_without_a_number_or_given_twice_is_a_problem(
    grading: FakeCanvas, data_dir: Path
) -> None:
    (feedback_dir(data_dir) / "ellis-jordan.md").write_text(JORDAN + "\n" + fudge("three") + "\n" + fudge("-3"))
    (feedback_dir(data_dir) / "quinn-avery.md").write_text(
        AVERY + "\n" + section(5, "Notebook", "1", 0) + "\n" + fudge("-3") + "\n" + fudge("-2")
    )
    result = run(grading, data_dir, "upload", "bana4080-002", "Final Project Quiz", "--yes")
    assert result.exit_code != 0
    assert grading.writes() == []
    for problem in (
        "ellis-jordan.md: 'Fudge points: three' needs a number of points, like 'Fudge points: -3'",
        "quinn-avery.md: has two Fudge points sections",
        "quinn-avery.md: Question 5 gives 1, outside 0-0",
    ):
        assert problem in result.output


def test_fudge_points_on_a_released_grade_are_confirmed_on_their_own(grading: FakeCanvas, data_dir: Path) -> None:
    avery, jordan, riley = grading.routes["/courses/102/assignments/5005/submissions"]
    avery["submission_history"][0]["submission_data"] = [
        scored(61, 4, "Cite the correlation."), scored(62, 5, "Name a second limitation."), scored(63, 25, "Good AUC.")]
    grading.routes["/courses/102/assignments/5005/submissions"] = [{**avery, "posted_at": "2026-12-01T12:00:00Z"}, jordan, riley]
    (feedback_dir(data_dir) / "quinn-avery.md").write_text(AVERY + "\n" + fudge("-3"))
    (feedback_dir(data_dir) / "ellis-jordan.md").unlink()
    result = run(grading, data_dir, "upload", "bana4080-002", "Final Project Quiz", answer="y\n")
    assert result.exit_code == 0, result.output
    assert "is already Released. Change the fudge points the student can see?" in result.stdout
    assert sent(grading) == {
        "/courses/102/quizzes/6001/submissions/7011": {"quiz_submissions": [{"attempt": 2, "fudge_points": -3.0}]}
    }


# --- matches -------------------------------------------------------------------

ORIGINAL = (
    "Customers on month to month contracts churn far more often than customers on annual plans, "
    "which suggests that contract length is the strongest lever we have. I would recommend that "
    "Regork offer a discount for switching to an annual contract during the first ninety days, "
    "because that is when most of the churners in our data leave the company."
)
NEAR_COPY = ORIGINAL.replace("far more often", "much more often").replace("first ninety days", "first three months")
LIGHT_EDIT = ORIGINAL.replace("strongest lever", "biggest lever")
SAME_RESULTS = (
    "Contract type matters most: month to month customers churn at 42 percent while annual customers churn "
    "at 3 percent. Regork should push new customers toward annual plans early, for example with a "
    "discount in their first quarter, since early tenure is where the losses concentrate."
)


def essay_answers(raw: dict[str, Any], first: str, second: str) -> dict[str, Any]:
    return quiz_submission(raw, unscored(61, f"<p>{first}</p>"), unscored(62, f"<p>{second}</p>"))


def student(raw: dict[str, Any], user_id: int, name: str, sortable: str) -> dict[str, Any]:
    return {**raw, "user_id": user_id, "user": {"id": user_id, "name": name, "sortable_name": sortable}}


@pytest.fixture
def offering(fake: FakeCanvas, data_dir: Path) -> FakeCanvas:
    avery, jordan, riley = saved("submissions_5001")
    sky, lee = student(avery, 21, "Sky Park", "Park, Sky"), student(jordan, 22, "Lee Chen", "Chen, Lee")
    fake.routes |= {
        "/courses/101/assignments": [QUIZ],
        "/courses/101/quizzes/6001/questions": QUESTIONS,
        "/courses/101/assignments/5005/submissions": [
            essay_answers(sky, NEAR_COPY, "Our model misses quiet churners who never call support."),
            essay_answers(lee, LIGHT_EDIT, "The data covers one year, so seasonality is invisible to us."),
        ],
        "/courses/102/assignments/5005/submissions": [
            essay_answers(avery, ORIGINAL, "Tenure is censored for current customers, which biases it."),
            essay_answers(jordan, SAME_RESULTS, "We lack pricing data, so the discount's cost is unknown."),
            {**riley, "submission_history": []},
        ],
    }
    for course in ("bana4080-001", "bana4080-002"):
        assert run(fake, data_dir, "download", course, "Final Project Quiz").exit_code == 0
    return fake


def test_matches_lists_near_copies_across_the_offering_in_student_data_and_prints_counts_only(
    offering: FakeCanvas, data_dir: Path
) -> None:
    before = len(offering.requests)
    result = run(offering, data_dir, "matches", "bana4080", "Final Project Quiz")
    assert result.exit_code == 0, result.output
    assert offering.writes() == []
    assert not any("/submissions" in r.url.path for r in offering.requests[before:]), "matches reads Student data only"
    reports = [data_dir / "26FS" / c / "final-project-quiz" / "matches.md" for c in ("bana4080-001-full", "bana4080-002-full")]
    report = reports[0].read_text()
    assert reports[1].read_text() == report
    assert "## Question 2: Feature correlation" in report
    group = report.split("## Question 2: Feature correlation")[1].split("\n## ")[0]
    for name in ("Quinn, Avery (bana4080-002)", "Park, Sky (bana4080-001)", "Chen, Lee (bana4080-001)"):
        assert name in group
    assert "Ellis, Jordan" not in report, "sharing the same results and structure isn't a match"
    assert "Question 3" not in report
    for name in ("Quinn", "Park", "Chen"):
        assert name not in result.stdout
    assert "Compared 8 answers to 2 essay questions across 2 Courses" in result.stdout
    assert "3 pairs over the threshold, in 1 group" in result.stdout


def test_the_threshold_moves_the_cutoff(offering: FakeCanvas, data_dir: Path) -> None:
    result = run(offering, data_dir, "matches", "bana4080", "Final Project Quiz", "--threshold", "0.8")
    assert result.exit_code == 0, result.output
    report = (data_dir / "26FS" / "bana4080-002-full" / "final-project-quiz" / "matches.md").read_text()
    assert "Quinn, Avery" in report and "Chen, Lee" in report, "a one-word edit overlaps 0.89"
    assert "Park, Sky" not in report, "two edits overlap 0.76 and 0.65"
    assert "1 pair over the threshold, in 1 group" in result.stdout


def test_a_comment_canvas_stored_with_different_spacing_still_matches(grading: FakeCanvas, data_dir: Path) -> None:
    avery, jordan, _ = grading.routes["/courses/102/assignments/5005/submissions"]
    avery["submission_history"][0]["submission_data"] = [
        scored(61, 4), scored(62, 5, "Name a second\r\nlimitation. "), scored(63, 25, "Good AUC.")]
    jordan["submission_history"][0]["submission_data"] = [scored(61, 4, "Add numbers."), scored(62, 6, "Thorough.")]
    result = run(grading, data_dir, "upload", "bana4080-002", "Final Project Quiz", "--yes")
    assert result.exit_code == 0, result.output
    assert grading.writes() == [], result.output


def test_a_criteria_line_that_cannot_be_read_is_a_problem(grading: FakeCanvas, data_dir: Path) -> None:
    (feedback_dir(data_dir) / "ellis-jordan.md").write_text(JORDAN.replace("(4/6)\n", "(4/6)\n\n- Evidence 2/2\n"))
    result = run(grading, data_dir, "upload", "bana4080-002", "Final Project Quiz", "--yes")
    assert result.exit_code != 0
    assert "ellis-jordan.md: Question 2 has a line it can't read: '- Evidence 2/2'" in result.output
    assert grading.writes() == []


def test_matches_compares_the_same_question_even_when_courses_order_it_differently(
    offering: FakeCanvas, data_dir: Path
) -> None:
    reordered = [QUESTIONS[0], QUESTIONS[2], QUESTIONS[1], *QUESTIONS[3:]]
    offering.routes["/courses/101/quizzes/6001/questions"] = reordered
    assert run(offering, data_dir, "download", "bana4080-001", "Final Project Quiz").exit_code == 0
    result = run(offering, data_dir, "matches", "bana4080", "Final Project Quiz")
    assert result.exit_code == 0, result.output
    report = (data_dir / "26FS" / "bana4080-002-full" / "final-project-quiz" / "matches.md").read_text()
    assert "Park, Sky (bana4080-001)" in report and "Quinn, Avery (bana4080-002)" in report
    assert "3 pairs over the threshold, in 1 group" in result.stdout


def test_matches_keeps_a_students_own_quoted_lines(offering: FakeCanvas, data_dir: Path) -> None:
    answers = data_dir / "26FS" / "bana4080-001-full" / "final-project-quiz" / "submissions"
    for path in answers.glob("*/quiz-answers.md"):
        path.write_text(path.read_text().replace(NEAR_COPY, "Intro line.\n\n> " + NEAR_COPY))
    result = run(offering, data_dir, "matches", "bana4080", "Final Project Quiz")
    assert "3 pairs over the threshold" in result.stdout, result.output


def test_a_comment_edited_after_an_upload_is_sent_again(grading: FakeCanvas, data_dir: Path) -> None:
    _, jordan, _ = grading.routes["/courses/102/assignments/5005/submissions"]
    jordan["submission_history"][0]["submission_data"] = [scored(61, 4, "Add numbers."), scored(62, 6, "Thorugh.")]
    result = run(grading, data_dir, "upload", "bana4080-002", "Final Project Quiz", "--yes")
    assert result.exit_code == 0, result.output
    questions = sent(grading)["/courses/102/quizzes/6001/submissions/7012"]["quiz_submissions"][0]["questions"]
    assert questions == {"62": {"score": 6.0, "comment": "Thorough."}}, "a section with no Use line was ours to change"
