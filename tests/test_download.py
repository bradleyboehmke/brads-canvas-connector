"""`canvas download`, run end to end against a fake Canvas and a real folder."""

from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import pytest
from click.testing import CliRunner, Result

from canvas_connector.cli import cli
from fake_canvas import FakeCanvas, saved

NOW = datetime(2026, 12, 11, 14, 30, tzinfo=ZoneInfo("America/New_York"))


def file_body(content: bytes) -> object:
    return lambda _request: httpx.Response(200, content=content)


@pytest.fixture
def fake() -> FakeCanvas:
    return FakeCanvas(
        {
            "/courses": saved("courses"),
            "/courses/102/assignments": saved("assignments"),
            "/courses/102/assignments/5001/submissions": saved("submissions_5001"),
            "/files/7001/download": file_body(b'{"cells": []}'),
            "/files/7002/download": file_body(b"%PDF-1.7 report"),
            "/files/7003/download": file_body(b"a,b\n1,2\n"),
        }
    )


@pytest.fixture
def data_dir(tmp_path: Path) -> Path:
    return tmp_path / "canvas-data"


def download(fake: FakeCanvas, data_dir: Path, *args: str) -> Result:
    return CliRunner().invoke(
        cli,
        ["download", *args],
        obj={"client": fake.client(), "now": NOW},
        env={"CANVAS_DATA_DIR": str(data_dir)},
    )


def lab1(data_dir: Path) -> Path:
    return data_dir / "26FS" / "bana4080-002-full" / "lab-1-exploring-data"


def test_uploaded_files_are_saved_as_submitted_under_term_course_and_assignment(
    fake: FakeCanvas, data_dir: Path
) -> None:
    result = download(fake, data_dir, "bana4080-002", "Lab 1")
    assert result.exit_code == 0, result.output
    avery = lab1(data_dir) / "submissions" / "quinn-avery"
    assert (avery / "lab1.ipynb").read_bytes() == b'{"cells": []}'
    assert str(lab1(data_dir)) in result.stdout


def test_each_submission_is_labeled_with_the_student_time_and_lateness(fake: FakeCanvas, data_dir: Path) -> None:
    download(fake, data_dir, "bana4080-002", "Lab 1")
    jordan = lab1(data_dir) / "submissions" / "ellis-jordan"
    label = (jordan / "submission.md").read_text()
    assert "# Ellis, Jordan" in label
    assert "Canvas user id: 12" in label
    assert "Submitted: Sun 2026-09-06 10:40 EDT" in label
    assert "Late: yes" in label
    assert "Attempt: 1" in label
    assert "- Lab 1 report.pdf" in label
    on_time = (lab1(data_dir) / "submissions" / "quinn-avery" / "submission.md").read_text()
    assert "Late: no" in on_time


def test_a_file_name_cannot_escape_the_students_folder(fake: FakeCanvas, data_dir: Path) -> None:
    fake.routes["/courses/102/assignments/5001/submissions"] = [
        {**saved("submissions_5001")[0],
         "attachments": [{"id": 7001, "display_name": "../../escape.txt", "url": "https://canvas.example.edu/files/7001/download"}]}
    ]
    download(fake, data_dir, "bana4080-002", "Lab 1")
    avery = lab1(data_dir) / "submissions" / "quinn-avery"
    assert sorted(p.name for p in avery.iterdir()) == ["_.._escape.txt", "submission.md"]
    submitters = sorted(p.name for p in (lab1(data_dir) / "submissions").iterdir())
    assert submitters == ["quinn-avery"]


def test_students_with_no_submission_are_listed_as_missing(fake: FakeCanvas, data_dir: Path) -> None:
    result = download(fake, data_dir, "bana4080-002", "Lab 1")
    assert "Missing (1): Moss, Riley" in result.stdout
    assert not (lab1(data_dir) / "submissions" / "moss-riley").exists()
    index = (lab1(data_dir) / "submissions.md").read_text()
    assert "## Missing\n\n- Moss, Riley (Canvas user id 13)" in index


def test_the_index_lists_every_submission_with_its_time_and_lateness(fake: FakeCanvas, data_dir: Path) -> None:
    download(fake, data_dir, "bana4080-002", "Lab 1")
    index = (lab1(data_dir) / "submissions.md").read_text()
    assert index.startswith("# Lab 1: Exploring Data in bana4080-002-full\n")
    assert "Downloaded Fri 2026-12-11 14:30 EST: 2 submitted, 1 missing." in index
    assert "| Ellis, Jordan | Sun 2026-09-06 10:40 EDT | yes | [ellis-jordan](submissions/ellis-jordan/submission.md) |  |" in index
    assert "| Quinn, Avery | Fri 2026-09-04 21:12 EDT | no | [quinn-avery](submissions/quinn-avery/submission.md) |  |" in index


def reflection(data_dir: Path) -> Path:
    return data_dir / "26FS" / "bana4080-002-full" / "reflection" / "submissions"


@pytest.fixture
def mixed(fake: FakeCanvas) -> FakeCanvas:
    fake.routes["/courses/102/assignments/5004/submissions"] = saved("submissions_5004")
    return fake


def test_a_text_entry_is_saved_as_a_readable_file(mixed: FakeCanvas, data_dir: Path) -> None:
    download(mixed, data_dir, "bana4080-002", "Reflection")
    label = (reflection(data_dir) / "quinn-avery" / "submission.md").read_text()
    assert "## Text\n\n<p>I learned that <strong>tidy data</strong> saves time.</p>" in label


def test_a_link_submission_is_recorded_in_the_label_and_the_index(mixed: FakeCanvas, data_dir: Path) -> None:
    download(mixed, data_dir, "bana4080-002", "Reflection")
    label = (reflection(data_dir) / "ellis-jordan" / "submission.md").read_text()
    assert "## Link\n\nhttps://github.com/jellis/reflection" in label
    index = (reflection(data_dir).parent / "submissions.md").read_text()
    assert "https://github.com/jellis/reflection" in index


def test_a_media_recording_is_recorded_as_a_link_not_downloaded(mixed: FakeCanvas, data_dir: Path) -> None:
    download(mixed, data_dir, "bana4080-002", "Reflection")
    riley = reflection(data_dir) / "moss-riley"
    assert [p.name for p in riley.iterdir()] == ["submission.md"]
    assert "## Media recording\n\nreflection.mp4 (video): https://canvas.example.edu/users/13/media_download" in (
        riley / "submission.md"
    ).read_text()
    assert not any("media_download" in path for path in mixed.paths())


@pytest.fixture
def grouped(fake: FakeCanvas) -> FakeCanvas:
    fake.routes["/courses/102/assignments/5002/submissions"] = saved("submissions_5002")
    return fake


def proposal(data_dir: Path) -> Path:
    return data_dir / "26FS" / "bana4080-002-full" / "team-project-proposal"


def test_a_group_submission_is_saved_once_and_labeled_with_its_members(grouped: FakeCanvas, data_dir: Path) -> None:
    result = download(grouped, data_dir, "bana4080-002", "Team Project")
    assert result.exit_code == 0, result.output
    folders = [p.name for p in (proposal(data_dir) / "submissions").iterdir()]
    assert folders == ["team-1"]
    label = (proposal(data_dir) / "submissions" / "team-1" / "submission.md").read_text()
    assert label.startswith("# Team 1\n")
    assert "- Canvas group id: 401" in label
    assert "- Members: Ellis, Jordan (Canvas user id 12); Quinn, Avery (Canvas user id 11)" in label
    assert "Saved 1 submission" in result.stdout


def test_a_group_with_no_submission_is_missing_with_its_members(grouped: FakeCanvas, data_dir: Path) -> None:
    result = download(grouped, data_dir, "bana4080-002", "Team Project")
    assert "Missing (1): Team 2" in result.stdout
    index = (proposal(data_dir) / "submissions.md").read_text()
    assert "- Team 2 (Canvas group id 402): Moss, Riley (Canvas user id 13)" in index


def test_each_students_discussion_posts_are_saved_as_text(fake: FakeCanvas, data_dir: Path) -> None:
    fake.routes["/courses/102/assignments/5003/submissions"] = saved("submissions_5003")
    download(fake, data_dir, "bana4080-002", "Week 2 Discussion")
    label = (data_dir / "26FS" / "bana4080-002-full" / "week-2-discussion" / "submissions" / "ellis-jordan"
             / "submission.md").read_text()
    assert (
        "## Discussion posts\n\n"
        "### Thu 2026-09-10 09:00 EDT\n\n<p>My main point is that sampling matters.</p>\n\n"
        "### Fri 2026-09-11 12:30 EDT (reply)\n\n<p>I agree with Avery's example.</p>"
    ) in label


def test_downloading_again_refreshes_without_duplicating(fake: FakeCanvas, data_dir: Path) -> None:
    download(fake, data_dir, "bana4080-002", "Lab 1")
    avery, jordan, riley = saved("submissions_5001")
    jordan_resubmits = {
        **jordan,
        "attempt": 2,
        "attachments": [{"id": 7004, "display_name": "Lab 1 report v2.pdf", "url": "https://canvas.example.edu/files/7004/download"}],
    }
    riley_submits_late = {**avery, "id": 9003, "user_id": 13, "user": riley["user"], "late": True}
    fake.routes["/courses/102/assignments/5001/submissions"] = [avery, jordan_resubmits, riley_submits_late]
    fake.routes["/files/7004/download"] = file_body(b"%PDF-1.7 v2")

    result = download(fake, data_dir, "bana4080-002", "Lab 1")

    assert result.exit_code == 0, result.output
    submissions = lab1(data_dir) / "submissions"
    assert sorted(p.name for p in submissions.iterdir()) == ["ellis-jordan", "moss-riley", "quinn-avery"]
    assert sorted(p.name for p in (submissions / "ellis-jordan").iterdir()) == ["Lab 1 report v2.pdf", "submission.md"]
    assert "Missing" not in result.stdout
    assert "3 submitted, 0 missing" in (lab1(data_dir) / "submissions.md").read_text()


def test_refuses_to_write_student_data_inside_a_git_repository(fake: FakeCanvas, tmp_path: Path) -> None:
    repo = tmp_path / "uc-bana-4080"
    (repo / ".git").mkdir(parents=True)
    data_dir = repo / "grading"
    result = download(fake, data_dir, "bana4080-002", "Lab 1")
    assert result.exit_code == 1
    assert f"{data_dir.resolve()} is inside the git repository at {repo.resolve()}" in result.stderr
    assert not data_dir.exists()
    assert not any("submissions" in path for path in fake.paths())


def test_a_worktree_counts_as_a_git_repository(fake: FakeCanvas, tmp_path: Path) -> None:
    worktree = tmp_path / "worktree"
    worktree.mkdir()
    (worktree / ".git").write_text("gitdir: /elsewhere/.git/worktrees/worktree\n")
    result = download(fake, worktree / "data", "bana4080-002", "Lab 1")
    assert result.exit_code == 1
    assert "inside the git repository" in result.stderr


def test_a_missing_student_data_folder_setting_is_a_clear_error(fake: FakeCanvas) -> None:
    result = CliRunner().invoke(
        cli, ["download", "bana4080-002", "Lab 1"], obj={"client": fake.client(), "now": NOW},
        env={"CANVAS_DATA_DIR": ""},
    )
    assert result.exit_code == 1
    assert "CANVAS_DATA_DIR is not set" in result.stderr


def test_two_files_with_the_same_name_are_both_kept(fake: FakeCanvas, data_dir: Path) -> None:
    fake.routes["/courses/102/assignments/5001/submissions"] = [
        {**saved("submissions_5001")[0],
         "attachments": [
             {"id": 7001, "display_name": "notes.txt", "url": "https://canvas.example.edu/files/7001/download"},
             {"id": 7002, "display_name": "notes.txt", "url": "https://canvas.example.edu/files/7002/download"},
         ]}
    ]
    download(fake, data_dir, "bana4080-002", "Lab 1")
    avery = lab1(data_dir) / "submissions" / "quinn-avery"
    assert (avery / "notes.txt").read_bytes() == b'{"cells": []}'
    assert (avery / "notes (2).txt").read_bytes() == b"%PDF-1.7 report"


def test_students_with_the_same_name_get_separate_folders(fake: FakeCanvas, data_dir: Path) -> None:
    avery, _jordan, _riley = saved("submissions_5001")
    other_avery = {**avery, "id": 9004, "user_id": 14, "user": {**avery["user"], "id": 14}, "attachments": []}
    nameless = {**avery, "id": 9005, "user_id": 15, "user": {"id": 15, "name": "李华", "sortable_name": "李华"}, "attachments": []}
    fake.routes["/courses/102/assignments/5001/submissions"] = [avery, other_avery, nameless]
    download(fake, data_dir, "bana4080-002", "Lab 1")
    submissions = lab1(data_dir) / "submissions"
    assert sorted(p.name for p in submissions.iterdir()) == ["quinn-avery-11", "quinn-avery-14", "student-15"]
    assert (submissions / "quinn-avery-11" / "lab1.ipynb").exists()
    assert "Canvas user id: 14" in (submissions / "quinn-avery-14" / "submission.md").read_text()


def test_a_group_assignment_graded_per_student_keeps_each_students_work(grouped: FakeCanvas, data_dir: Path) -> None:
    assignments = saved("assignments")
    assignments[1]["grade_group_students_individually"] = True
    grouped.routes["/courses/102/assignments"] = assignments
    download(grouped, data_dir, "bana4080-002", "Team Project")
    folders = sorted(p.name for p in (proposal(data_dir) / "submissions").iterdir())
    assert folders == ["ellis-jordan", "quinn-avery"]


def test_same_name_folders_do_not_depend_on_order(fake: FakeCanvas, data_dir: Path) -> None:
    avery, _jordan, _riley = saved("submissions_5001")
    other_avery = {**avery, "id": 9004, "user_id": 14, "user": {**avery["user"], "id": 14}, "attachments": []}
    fake.routes["/courses/102/assignments/5001/submissions"] = [other_avery, avery]
    download(fake, data_dir, "bana4080-002", "Lab 1")
    folders = sorted(p.name for p in (lab1(data_dir) / "submissions").iterdir())
    assert folders == ["quinn-avery-11", "quinn-avery-14"]


def test_submission_comments_are_saved_once_per_group(grouped: FakeCanvas, data_dir: Path) -> None:
    download(grouped, data_dir, "bana4080-002", "Team Project")
    label = (proposal(data_dir) / "submissions" / "team-1" / "submission.md").read_text()
    assert label.endswith(
        "## Comments\n\n"
        "### Brad Boehmke, Mon 2026-09-21 10:00 EDT\n\nNice scope; narrow the data question.\n\n"
        "### Jordan Ellis, Mon 2026-09-21 11:30 EDT\n\nThanks, will do.\n"
    )
    assert any("submission_comments" in str(r.url) for r in grouped.requests)


QUIZ = {"id": 5005, "name": "Final Project Quiz", "points_possible": 100, "due_at": None,
        "submission_types": ["online_quiz"], "published": True, "quiz_id": 6001}


def quiz_answer(question_id: int, *file_ids: int) -> dict[str, object]:
    return {"question_id": question_id, "correct": "undefined", "points": 0, "attachment_ids": [str(i) for i in file_ids]}


@pytest.fixture
def quiz(fake: FakeCanvas) -> FakeCanvas:
    avery, jordan, riley = saved("submissions_5001")
    first_try = {"attempt": 1, "submission_data": [quiz_answer(62, 8009)]}
    fake.routes |= {
        "/courses/102/assignments": [*saved("assignments"), QUIZ],
        "/courses/102/quizzes/6001/questions": [
            {"id": 60, "question_type": "multiple_choice_question"},
            {"id": 61, "question_type": "file_upload_question"},
            {"id": 62, "question_type": "file_upload_question"},
        ],
        "/courses/102/assignments/5005/submissions": [
            {**avery, "attachments": [], "attempt": 2, "submission_history": [
                first_try,
                {"attempt": 2, "submission_data": [
                    {"question_id": 60, "correct": True, "points": 1, "text": "b"},
                    quiz_answer(61, 8001),
                    quiz_answer(62, 8002),
                ]},
            ]},
            {**jordan, "attachments": [], "submission_history": [{"attempt": 1, "submission_data": [quiz_answer(61)]}]},
            {**riley, "submission_history": []},
        ],
        "/files/8001": {"id": 8001, "display_name": "final.ipynb", "url": "https://canvas.example.edu/files/8001/download"},
        "/files/8002": {"id": 8002, "display_name": "predictions.csv", "url": "https://canvas.example.edu/files/8002/download"},
        "/files/8001/download": file_body(b'{"cells": [1]}'),
        "/files/8002/download": file_body(b"id,pred\n1,0.4\n"),
    }
    return fake


def test_files_uploaded_as_quiz_answers_are_saved_under_their_question_number(quiz: FakeCanvas, data_dir: Path) -> None:
    result = download(quiz, data_dir, "bana4080-002", "Final Project Quiz")
    assert result.exit_code == 0, result.output
    avery = data_dir / "26FS" / "bana4080-002-full" / "final-project-quiz" / "submissions" / "quinn-avery"
    assert (avery / "question-2-final.ipynb").read_bytes() == b'{"cells": [1]}'
    assert (avery / "question-3-predictions.csv").read_bytes() == b"id,pred\n1,0.4\n"
    assert "- question-3-predictions.csv" in (avery / "submission.md").read_text()
    assert "/files/8009" not in quiz.paths()  # an earlier attempt's upload
    jordan = avery.parent / "ellis-jordan"
    assert sorted(p.name for p in jordan.iterdir()) == ["quiz-answers.md", "submission.md"]
    assert quiz.writes() == []


def test_files_attached_to_submission_comments_are_saved_as_comment_files(fake: FakeCanvas, data_dir: Path) -> None:
    avery = saved("submissions_5001")[0]
    fake.routes["/courses/102/assignments/5001/submissions"] = [
        {**avery, "submission_comments": [
            {"author_id": 11, "author_name": "Avery Quinn", "created_at": "2026-09-05T12:00:00Z", "comment": "Here it is",
             "attachments": [{"id": 7003, "display_name": "predictions.csv", "url": "https://canvas.example.edu/files/7003/download"}]},
        ]}
    ]
    download(fake, data_dir, "bana4080-002", "Lab 1")
    folder = lab1(data_dir) / "submissions" / "quinn-avery"
    assert (folder / "comment-predictions.csv").read_bytes() == b"a,b\n1,2\n"
    assert "- comment-predictions.csv" in (folder / "submission.md").read_text()


def test_a_file_on_a_group_comment_is_saved_once(grouped: FakeCanvas, data_dir: Path) -> None:
    copies = saved("submissions_5002")
    attached = {"id": 7003, "display_name": "notes.csv", "url": "https://canvas.example.edu/files/7003/download"}
    grouped.routes["/courses/102/assignments/5002/submissions"] = [
        {**r, "submission_comments": [{**c, "attachments": [attached]} for c in r.get("submission_comments") or []]}
        for r in copies
    ]
    grouped.routes["/files/7003/download"] = file_body(b"a,b\n1,2\n")
    download(grouped, data_dir, "bana4080-002", "Team Project")
    team = proposal(data_dir) / "submissions" / "team-1"
    assert sorted(p.name for p in team.glob("comment-*")) == ["comment-notes.csv"]


def question(qid: int, kind: str, name: str, text: str, points: float, **more: object) -> dict[str, object]:
    return {"id": qid, "question_type": kind, "question_name": name, "question_text": text, "points_possible": points, **more}


@pytest.fixture
def answered_quiz(quiz: FakeCanvas) -> FakeCanvas:
    avery = quiz.routes["/courses/102/assignments/5005/submissions"][0]
    quiz.routes["/courses/102/quizzes/6001/questions"] = [
        question(60, "multiple_choice_question", "Best metric", "<p>Which metric suits <strong>rare</strong> churn?</p>", 1,
                 answers=[{"id": 601, "text": "Accuracy"}, {"id": 602, "text": "F1"}]),
        question(61, "file_upload_question", "Notebook", "<p>Upload your notebook.</p>", 5),
        question(62, "file_upload_question", "Predictions", "<p>Upload predictions.</p>", 5),
        question(63, "essay_question", "Generalization", "<p>Explain generalization.</p>", 2),
        question(64, "matching_question", "Match terms", "<p>Match each term.</p>", 2,
                 answers=[{"id": 641, "left": "Recall"}, {"id": 642, "left": "Precision"}],
                 matches=[{"match_id": 91, "text": "Of actual churners, share caught"},
                          {"match_id": 92, "text": "Of predicted churners, share right"}]),
        question(65, "multiple_answers_question", "Leaks", "<p>Which leak?</p>", 1,
                 answers=[{"id": 651, "text": "Scaling before the split"}, {"id": 652, "text": "Using a pipeline"},
                          {"id": 653, "text": "Tuning on the test set"}]),
        question(66, "numerical_question", "Recall", "<p>Test recall?</p>", 1),
        question(67, "essay_question", "Headings", "<p>Optional.</p>", 1),
        question(68, "essay_question", "Skipped", "<p>Also optional.</p>", 1),
    ]
    avery["score"] = 9.5
    avery["submission_history"][-1]["submission_data"] = [
        {"question_id": 60, "correct": True, "points": 1.0, "text": "602", "answer_id": 602},
        quiz_answer(61, 8001),
        quiz_answer(62, 8002),
        {"question_id": 63, "correct": "defined", "points": 1.5,
         "text": "<p>A model generalizes when it does well on <em>new</em> customers.</p><p>Ours: 0.62 &amp; stable.</p>"},
        {"question_id": 64, "correct": False, "points": 1.0, "text": "", "answer_641": "91", "answer_642": "91"},
        {"question_id": 65, "correct": "partial", "points": 0.5, "text": "", "answer_651": "1", "answer_652": "0", "answer_653": "1"},
        {"question_id": 66, "correct": True, "points": 1.0, "text": "0.62"},
        {"question_id": 67, "correct": "undefined", "points": 0.0, "text": "<p>## Question 9</p>"},
    ]
    return quiz


def test_a_quizs_answers_are_saved_as_readable_text_one_section_per_question(
    answered_quiz: FakeCanvas, data_dir: Path
) -> None:
    result = download(answered_quiz, data_dir, "bana4080-002", "Final Project Quiz")
    assert result.exit_code == 0, result.output
    avery = data_dir / "26FS" / "bana4080-002-full" / "final-project-quiz" / "submissions" / "quinn-avery"
    answers = (avery / "quiz-answers.md").read_text()
    assert answers.startswith("# Final Project Quiz: Quinn, Avery\n\nAttempt 2, score 9.5 of 100.\n")
    assert (
        "## Question 1: Best metric\n\n"
        "Multiple choice, 1 of 1 point.\n\n"
        "> Which metric suits rare churn?\n\n"
        "F1\n"
    ) in answers
    assert "## Question 3: Predictions\n\nFile upload, not scored yet, out of 5 points.\n\n> Upload predictions.\n\nquestion-3-predictions.csv\n" in answers
    assert (
        "## Question 4: Generalization\n\n"
        "Essay, 1.5 of 2 points.\n\n"
        "> Explain generalization.\n\n"
        "A model generalizes when it does well on new customers.\n\n"
        "Ours: 0.62 & stable.\n"
    ) in answers
    assert "- Recall: Of actual churners, share caught\n- Precision: Of actual churners, share caught\n" in answers
    assert "- Scaling before the split\n- Tuning on the test set\n" in answers
    assert "Using a pipeline" not in answers
    assert "## Question 7: Recall\n\nNumerical, 1 of 1 point.\n\n> Test recall?\n\n0.62\n" in answers
    assert "## Question 8: Headings\n\nEssay, not scored yet, out of 1 point.\n\n> Optional.\n\n\\## Question 9\n" in answers
    assert answers.endswith("## Question 9: Skipped\n\nEssay, not scored yet, out of 1 point.\n\n> Also optional.\n\n(no answer)\n")
    assert answers.count("\n## Question ") == 9
    assert "- quiz-answers.md" in (avery / "submission.md").read_text()


def test_an_assignment_that_is_not_a_quiz_gets_no_quiz_answers_file(fake: FakeCanvas, data_dir: Path) -> None:
    download(fake, data_dir, "bana4080-002", "Lab 1")
    assert not (lab1(data_dir) / "submissions" / "quinn-avery" / "quiz-answers.md").exists()


def test_quiz_answers_show_each_questions_comment_and_whether_it_has_been_scored(
    answered_quiz: FakeCanvas, data_dir: Path
) -> None:
    avery = answered_quiz.routes["/courses/102/assignments/5005/submissions"][0]
    data = avery["submission_history"][-1]["submission_data"]
    data[3] |= {"points": 0.0, "more_comments": "Name the metric.\n\n# Use numbers."}
    result = download(answered_quiz, data_dir, "bana4080-002", "Final Project Quiz")
    assert result.exit_code == 0, result.output
    answers = (data_dir / "26FS" / "bana4080-002-full" / "final-project-quiz" / "submissions" / "quinn-avery"
               / "quiz-answers.md").read_text()
    assert (
        "## Question 4: Generalization\n\n"
        "Essay, 0 of 2 points.\n\n"
        "> Explain generalization.\n\n"
        "A model generalizes when it does well on new customers.\n\n"
        "Ours: 0.62 & stable.\n\n"
        "Comment:\n\n"
        "> Name the metric.\n>\n> # Use numbers.\n"
    ) in answers, "a scored 0 is a score, and the comment sits under the answer"
    assert "## Question 8: Headings\n\nEssay, not scored yet, out of 1 point.\n" in answers
