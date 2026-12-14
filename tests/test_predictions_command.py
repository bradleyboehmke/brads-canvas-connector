"""Scoring a Predictions question: `canvas predictions` reads each student's
predictions file from the downloaded submissions and records its ROC AUC in
their quiz Feedback file, and `canvas curve` turns a Course's AUCs into
points, end to end against a fake Canvas and a real Student data folder.
Every student and value here is invented."""

import subprocess
from collections.abc import Sequence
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


# Question 3 is the Predictions question; question 4 is the 0-point notebook upload.
QUESTIONS = [
    question(60, "multiple_choice_question", "Best metric", 1),
    question(61, "essay_question", "Feature correlation", 6),
    question(63, "file_upload_question", "Predictions", 30),
    question(64, "file_upload_question", "Notebook", 0),
]
STUDENTS = [(11, "Quinn", "Avery"), (12, "Ellis", "Jordan"), (14, "Park", "Casey"), (15, "Lane", "Drew"),
            (16, "Hart", "Sam"), (17, "Ward", "Toni")]

# Eight test customers: 1, 3 and 6 left.
LABELS = "Status,Tenure\nLeft,3\nCurrent,40\nLeft,2\nCurrent,12\nCurrent,30\nLeft,5\nCurrent,22\nCurrent,9\n"
PERFECT = [0.9, 0.1, 0.8, 0.2, 0.3, 0.7, 0.1, 0.2]  # AUC 1
ONE_SWAP = [0.9, 0.75, 0.8, 0.2, 0.3, 0.7, 0.1, 0.2]  # customer 2 above customer 6: 14 of 15 pairs, AUC 0.9333
INVERTED = [1 - p for p in PERFECT]  # AUC 0


def submission(uid: int, last: str, first: str, *answers: dict[str, Any]) -> dict[str, Any]:
    return {"id": 9000 + uid, "user_id": uid, "assignment_id": 5005, "workflow_state": "pending_review",
            "submission_type": "online_quiz", "submitted_at": "2026-12-05T01:12:00Z", "late": False, "attempt": 1,
            "user": {"id": uid, "name": f"{first} {last}", "sortable_name": f"{last}, {first}"},
            "attachments": [], "score": 50, "posted_at": None,
            "submission_history": [{"attempt": 1, "submission_data": list(answers)}]}


def unscored(qid: int) -> dict[str, Any]:
    return {"question_id": qid, "correct": "undefined", "points": 0, "text": ""}


def scored(qid: int, points: float) -> dict[str, Any]:
    return {"question_id": qid, "correct": "defined", "points": points, "text": "", "more_comments": ""}


@pytest.fixture
def fake() -> FakeCanvas:
    return FakeCanvas({
        "/courses": saved("courses"),
        "/courses/102/assignments": [*saved("assignments"), QUIZ],
        "/courses/102/quizzes/6001/questions": QUESTIONS,
        "/courses/102/assignments/5005/submissions": [
            submission(uid, last, first, scored(60, 1), unscored(61), unscored(63), unscored(64))
            for uid, last, first in STUDENTS
        ],
        "/courses/102/quizzes/6001/submissions": {"quiz_submissions": [
            {"id": 7000 + uid, "user_id": uid, "attempt": 1, "workflow_state": "pending_review"}
            for uid, _, _ in STUDENTS
        ]},
    })


@pytest.fixture
def data_dir(tmp_path: Path) -> Path:
    return tmp_path / "canvas-data"


@pytest.fixture
def labels(tmp_path: Path) -> Path:
    path = tmp_path / "instructor" / "test_labels_hidden.csv"
    path.parent.mkdir()
    path.write_text(LABELS)
    return path


def run(fake: FakeCanvas, data_dir: Path, *args: str) -> Result:
    return CliRunner().invoke(cli, list(args), obj={"client": fake.client(), "now": NOW},
                              env={"CANVAS_DATA_DIR": str(data_dir)})


@pytest.fixture
def folder(fake: FakeCanvas, data_dir: Path) -> Path:
    for command in ("download", "feedback"):
        result = run(fake, data_dir, command, "bana4080-002", "Final Project Quiz")
        assert result.exit_code == 0, result.output
    return data_dir / "26FS" / "bana4080-002-full" / "final-project-quiz"


def put(folder: Path, student: str, name: str, content: str | bytes) -> None:
    path = folder / "submissions" / student / name
    path.write_bytes(content if isinstance(content, bytes) else content.encode())


def csv(values: Sequence[object], header: str = "id,prediction", ids: list[int] | None = None, eol: str = "\n") -> str:
    rows = [header] + [f"{i},{v}" for i, v in zip(ids or range(1, len(values) + 1), values)]
    return eol.join(rows) + eol


def predictions(fake: FakeCanvas, data_dir: Path, labels: Path, *options: str) -> Result:
    return run(fake, data_dir, "predictions", "bana4080-002", "Final Project Quiz", "--question", "3",
               "--labels", str(labels), *options)


def section(folder: Path, student: str, number: int = 3) -> str:
    text = (folder / "feedback" / f"{student}.md").read_text()
    return text.split(f"## Question {number}:")[1].split("\n## ")[0]


def lines(folder: Path, student: str) -> dict[str, str]:
    found = {}
    for line in section(folder, student).splitlines():
        key, sep, value = line.partition(":")
        if sep and key in ("ROC AUC", "Status", "Format penalty", "Notes"):
            found[key] = value.strip()
    return found


# --- Scoring each student --------------------------------------------------------


def test_predictions_scores_each_student_writes_a_report_and_prints_counts_only(
    fake: FakeCanvas, data_dir: Path, labels: Path, folder: Path
) -> None:
    put(folder, "quinn-avery", "question-3-predictions.csv", csv(PERFECT))
    put(folder, "ellis-jordan", "question-3-predictions.csv", csv(ONE_SWAP))
    put(folder, "park-casey", "question-3-predictions.xlsx", b"PK\x03\x04\x00\x00binary")
    put(folder, "lane-drew", "question-4-notebook.ipynb", "{}")
    put(folder, "hart-sam", "question-3-predictions.csv", csv(INVERTED))
    put(folder, "ward-toni", "question-3-predictions.csv", csv([1, 0, 1, 0, 0, 1, 0, 0]))
    before = len(fake.requests)
    result = predictions(fake, data_dir, labels)
    assert result.exit_code == 0, result.output
    assert fake.writes() == []
    assert not any("/files/" in r.url.path for r in fake.requests[before:]), "reads downloaded files only"
    assert lines(folder, "quinn-avery") == {"ROC AUC": "1.0000", "Status": "valid", "Format penalty": "0"}
    assert lines(folder, "ellis-jordan") == {"ROC AUC": "0.9333", "Status": "valid", "Format penalty": "0"}
    casey = lines(folder, "park-casey")
    assert casey["Status"] == "needs recovery" and casey["ROC AUC"] == "" and ".xlsx" in casey["Notes"]
    assert lines(folder, "lane-drew") == {"ROC AUC": "", "Status": "missing", "Format penalty": "0"}
    sam = lines(folder, "hart-sam")
    assert sam["ROC AUC"] == "0.0000" and "below 0.5" in sam["Notes"], "scored as is, never flipped"
    assert "hard labels, not probabilities" in lines(folder, "ward-toni")["Notes"]
    assert "Scored 6 submissions: 4 valid, 0 recovered, 1 needs recovery, 0 unrecoverable, 1 missing." in result.output
    for name in ("Quinn", "Ellis", "Park", "Lane", "Hart", "Ward", "quinn", "park"):
        assert name not in result.output
    report = (folder / "q3-predictions.md").read_text()
    needs = report.split("## Needs recovery")[1].split("\n## ")[0]
    assert "Park, Casey" in needs and "Quinn, Avery" not in needs
    assert report.index("## Needs recovery") < report.index("Quinn, Avery")
    for name in ("Quinn, Avery", "Ellis, Jordan", "Lane, Drew", "Hart, Sam", "Ward, Toni"):
        assert name in report


def test_the_filled_section_keeps_the_heading_unscored_so_upload_refuses_it_until_curved(
    fake: FakeCanvas, data_dir: Path, labels: Path, folder: Path
) -> None:
    put(folder, "quinn-avery", "question-3-predictions.csv", csv(PERFECT))
    assert predictions(fake, data_dir, labels).exit_code == 0
    assert (folder / "feedback" / "quinn-avery.md").read_text().count("## Question 3: Predictions (/30)\n") == 1
    upload = run(fake, data_dir, "upload", "bana4080-002", "Final Project Quiz", "--dry-run")
    assert upload.exit_code != 0
    assert "Question 3 has no score" in upload.output


def test_the_section_goes_after_the_other_questions_and_before_fudge_points_and_nothing_else_changes(
    fake: FakeCanvas, data_dir: Path, labels: Path, folder: Path
) -> None:
    head = ("---\nassignment: Final Project Quiz\nstudent: Quinn, Avery\ncanvas_user_id: 11\n---\n\n# Quinn, Avery\n\n"
            "## Question 2: Feature correlation (5/6)\n\n- Evidence: 5/6\n\n### Comment to student\n\nGood.\n\n"
            "### Notes for Brad\n\n  odd   spacing kept  \n\n"
            "## Question 4: Notebook (0/0)\n\n### Comment to student\n\nTidy notebook.\n\n### Notes for Brad\n\n")
    tail = "## Fudge points: -3\n\nTwo unlabeled questions.\n"
    path = folder / "feedback" / "quinn-avery.md"
    path.write_text(head + tail)
    put(folder, "quinn-avery", "question-3-predictions.csv", csv(PERFECT))
    assert predictions(fake, data_dir, labels).exit_code == 0
    text = path.read_text()
    assert text.startswith(head) and text.endswith(tail)
    assert text[len(head):-len(tail)] == (
        "## Question 3: Predictions (/30)\n\nROC AUC: 1.0000\nStatus: valid\nFormat penalty: 0\n\n"
        "### Comment to student\n\n### Notes for Brad\n\n"
    )


def test_with_no_fudge_points_the_section_goes_at_the_end(
    fake: FakeCanvas, data_dir: Path, labels: Path, folder: Path
) -> None:
    head = ("---\nassignment: Final Project Quiz\nstudent: Quinn, Avery\ncanvas_user_id: 11\n---\n\n# Quinn, Avery\n\n"
            "## Question 2: Feature correlation (5/6)\n\n### Comment to student\n\nGood.\n\n### Notes for Brad\n")
    path = folder / "feedback" / "quinn-avery.md"
    path.write_text(head)
    put(folder, "quinn-avery", "question-3-predictions.csv", csv(PERFECT))
    assert predictions(fake, data_dir, labels).exit_code == 0
    text = path.read_text()
    assert text.startswith(head)
    assert text[len(head):] == (
        "\n## Question 3: Predictions (/30)\n\nROC AUC: 1.0000\nStatus: valid\nFormat penalty: 0\n\n"
        "### Comment to student\n\n### Notes for Brad\n"
    )


def test_a_score_canvas_already_holds_gets_use_existing(
    fake: FakeCanvas, data_dir: Path, labels: Path, folder: Path
) -> None:
    fake.routes["/courses/102/assignments/5005/submissions"][0]["submission_history"][0]["submission_data"][2] = (
        scored(63, 22))
    path = folder / "feedback" / "quinn-avery.md"
    path.write_text("---\nassignment: Final Project Quiz\nstudent: Quinn, Avery\ncanvas_user_id: 11\n---\n\n"
                    "# Quinn, Avery\n")
    put(folder, "quinn-avery", "question-3-predictions.csv", csv(PERFECT))
    assert predictions(fake, data_dir, labels).exit_code == 0
    assert "Format penalty: 0\n\nExisting score: 22\nUse: existing\n\n### Comment to student" in section(
        folder, "quinn-avery")


# --- Refusals ------------------------------------------------------------------------


def test_labels_inside_a_repo_that_does_not_ignore_them_are_refused(
    fake: FakeCanvas, data_dir: Path, labels: Path, folder: Path
) -> None:
    subprocess.run(["git", "init", "-q", str(labels.parent)], check=True)
    before = (folder / "feedback" / "quinn-avery.md").read_text()
    result = predictions(fake, data_dir, labels)
    assert result.exit_code != 0
    assert str(labels) in result.output and "ignore" in result.output
    assert (folder / "feedback" / "quinn-avery.md").read_text() == before
    assert not (folder / "q3-predictions.md").exists()
    (labels.parent / ".gitignore").write_text("*.csv\n")
    assert predictions(fake, data_dir, labels).exit_code == 0, "labels the repo ignores are fine"


def test_predictions_needs_a_download_first(fake: FakeCanvas, data_dir: Path, labels: Path) -> None:
    result = predictions(fake, data_dir, labels)
    assert result.exit_code != 0
    assert "Run `canvas download bana4080-002 5005` first" in result.output


def test_the_question_must_be_a_hand_graded_question(
    fake: FakeCanvas, data_dir: Path, labels: Path, folder: Path
) -> None:
    result = run(fake, data_dir, "predictions", "bana4080-002", "Final Project Quiz", "--question", "1",
                 "--labels", str(labels))
    assert result.exit_code != 0
    assert "Question 1 is not a Hand-graded question" in result.output


# --- What a file costs -----------------------------------------------------------------


def score_one(fake: FakeCanvas, data_dir: Path, labels: Path, folder: Path, name: str,
              content: str | bytes) -> dict[str, str]:
    put(folder, "quinn-avery", name, content)
    result = predictions(fake, data_dir, labels)
    assert result.exit_code == 0, result.output
    return lines(folder, "quinn-avery")


@pytest.mark.parametrize("name, content", [
    ("question-3-predictions (1).csv", csv(PERFECT)),
    ("question-3-predictions.csv (part 3)", csv(PERFECT)),
    ("question-3-predictions.csv (1)", csv(PERFECT)),
    ("question-3-Quinn Avery predictions .CSV", csv(PERFECT)),
    ("question-3-predictions.csv", csv(PERFECT, header="ID,Prediction")),
    ("question-3-predictions.csv", "prediction,id\n" + "".join(f"{v},{i}\n" for i, v in enumerate(PERFECT, start=1))),
    ("question-3-predictions.csv", "﻿" + csv(PERFECT, eol="\r\n")),
    ("question-3-predictions.csv", csv([PERFECT[i - 1] for i in (3, 1, 8, 2, 7, 4, 6, 5)], ids=[3, 1, 8, 2, 7, 4, 6, 5])),
], ids=["copy-number", "part-after-extension", "copy-after-extension", "own-name", "column-case", "columns-by-name", "bom-crlf", "shuffled-ids"])
def test_files_that_need_no_fixing_cost_nothing(
    fake: FakeCanvas, data_dir: Path, labels: Path, folder: Path, name: str, content: str
) -> None:
    assert score_one(fake, data_dir, labels, folder, name, content) == {
        "ROC AUC": "1.0000", "Status": "valid", "Format penalty": "0"}


@pytest.mark.parametrize("content, note", [
    (csv(PERFECT, header="customer,churn_prob"), "columns named customer and churn_prob"),
    (csv(PERFECT, header="id,churn"), "columns named id and churn"),
    ("prediction\n" + "".join(f"{v}\n" for v in PERFECT), "no ID column"),
    (",id,prediction\n" + "".join(f"{i - 1},{i},{v}\n" for i, v in enumerate(PERFECT, start=1)), "leftover index column"),
    ("index,id,prediction\n" + "".join(f"{i - 1},{i},{v}\n" for i, v in enumerate(PERFECT, start=1)),
     "leftover index column"),
    ("Unnamed: 0,id,prediction\n" + "".join(f"{i - 1},{i},{v}\n" for i, v in enumerate(PERFECT, start=1)),
     "leftover index column"),
    (csv(PERFECT, ids=list(range(8))), "IDs counted from 0"),
], ids=["other-names", "other-prediction-name", "one-column", "blank-index", "named-index", "unnamed-index", "zero-based"])
def test_files_whose_contents_had_to_be_fixed_cost_the_format_penalty(
    fake: FakeCanvas, data_dir: Path, labels: Path, folder: Path, content: str, note: str
) -> None:
    found = score_one(fake, data_dir, labels, folder, "question-3-predictions.csv", content)
    assert (found["ROC AUC"], found["Status"], found["Format penalty"]) == ("1.0000", "valid", "2")
    assert note in found["Notes"]


def test_the_format_penalty_is_two_points_however_many_problems(
    fake: FakeCanvas, data_dir: Path, labels: Path, folder: Path
) -> None:
    content = ",customer,churn\n" + "".join(f"{i},{i},{v}\n" for i, v in enumerate(PERFECT))
    found = score_one(fake, data_dir, labels, folder, "question-3-predictions.csv", content)
    assert found["Format penalty"] == "2" and found["ROC AUC"] == "1.0000"
    assert "leftover index column" in found["Notes"] and "IDs counted from 0" in found["Notes"]


@pytest.mark.parametrize("content, reason", [
    (csv(PERFECT[:7]), "rows"),
    (csv([*PERFECT[:7], "high"]), "not a number"),
    (csv(PERFECT[:7]) + "8,\n", "missing"),
    (csv([*PERFECT[:7], 1.2]), "between 0 and 1"),
    ("a,b,c\n" + "".join(f"{i},{v},x\n" for i, v in enumerate(PERFECT, start=1)), "columns"),
    (b"PK\x03\x04\x14\x00\x06\x00", "CSV"),
], ids=["row-count", "not-a-number", "blank-value", "out-of-range", "three-columns", "binary"])
def test_files_that_cannot_be_scored_need_recovery_with_the_reason(
    fake: FakeCanvas, data_dir: Path, labels: Path, folder: Path, content: str | bytes, reason: str
) -> None:
    found = score_one(fake, data_dir, labels, folder, "question-3-predictions.csv", content)
    assert (found["ROC AUC"], found["Status"]) == ("", "needs recovery")
    assert reason in found["Notes"]


@pytest.mark.parametrize("name", ["question-3-predictions.xlsx (1)", "question-3-predictions.csv.xlsx",
                                  "question-3-predictions.csv notes.txt"])
def test_a_name_that_only_mentions_csv_is_not_a_csv(
    fake: FakeCanvas, data_dir: Path, labels: Path, folder: Path, name: str
) -> None:
    found = score_one(fake, data_dir, labels, folder, name, csv(PERFECT))
    assert (found["Status"], found["Notes"]) == ("needs recovery", f"uploaded {name} (.{name.rsplit('.', 1)[1]}), not a CSV")


# --- Which file counts ------------------------------------------------------------------


def test_a_comment_csv_is_used_when_the_upload_is_missing_or_unusable_and_costs_the_penalty(
    fake: FakeCanvas, data_dir: Path, labels: Path, folder: Path
) -> None:
    put(folder, "quinn-avery", "comment-predictions.csv", csv(PERFECT))
    put(folder, "ellis-jordan", "question-3-predictions.pdf", b"%PDF-1.4\x00")
    put(folder, "ellis-jordan", "comment-predictions.csv", csv(ONE_SWAP))
    assert predictions(fake, data_dir, labels).exit_code == 0
    for student, auc in (("quinn-avery", "1.0000"), ("ellis-jordan", "0.9333")):
        found = lines(folder, student)
        assert (found["ROC AUC"], found["Status"], found["Format penalty"]) == (auc, "valid", "2")
        assert "comment" in found["Notes"]


def test_a_comment_csv_is_ignored_when_the_upload_was_already_valid(
    fake: FakeCanvas, data_dir: Path, labels: Path, folder: Path
) -> None:
    put(folder, "quinn-avery", "question-3-predictions.csv", csv(ONE_SWAP))
    put(folder, "quinn-avery", "comment-better.csv", csv(PERFECT))
    assert predictions(fake, data_dir, labels).exit_code == 0
    found = lines(folder, "quinn-avery")
    assert (found["ROC AUC"], found["Format penalty"]) == ("0.9333", "0")
    assert "ignored comment-better.csv" in found["Notes"]
    assert "ignored comment-better.csv" in (folder / "q3-predictions.md").read_text()


def test_a_recovered_file_scores_with_the_penalty_and_a_comment_csv_comes_first(
    fake: FakeCanvas, data_dir: Path, labels: Path, folder: Path
) -> None:
    put(folder, "quinn-avery", "question-3-predictions.xlsx", b"PK\x03\x04")
    put(folder, "ellis-jordan", "question-3-predictions.xlsx", b"PK\x03\x04")
    put(folder, "ellis-jordan", "comment-predictions.csv", csv(PERFECT))
    assert predictions(fake, data_dir, labels).exit_code == 0
    assert lines(folder, "quinn-avery")["Status"] == "needs recovery"
    recovered = folder / "grading-work" / "q3-recovered"
    recovered.mkdir(parents=True)
    (recovered / "quinn-avery.csv").write_text(csv(ONE_SWAP))
    (recovered / "ellis-jordan.csv").write_text(csv(INVERTED))
    result = predictions(fake, data_dir, labels)
    assert result.exit_code == 0
    assert lines(folder, "quinn-avery") == {"ROC AUC": "0.9333", "Status": "recovered", "Format penalty": "2"}
    jordan = lines(folder, "ellis-jordan")
    assert (jordan["ROC AUC"], jordan["Status"]) == ("1.0000", "valid"), "the student's own comment CSV wins"
    assert "1 recovered, 0 need recovery" in result.output


@pytest.mark.parametrize("names", [
    ("question-3-predictions.csv", "question-3-predictions (2).csv"),
    ("comment-a.csv", "comment-b.csv"),
], ids=["two-uploads", "two-comment-files"])
def test_two_csvs_at_one_step_need_recovery_so_brad_picks(
    fake: FakeCanvas, data_dir: Path, labels: Path, folder: Path, names: tuple[str, str]
) -> None:
    put(folder, "quinn-avery", names[0], csv(PERFECT))
    put(folder, "quinn-avery", names[1], csv(ONE_SWAP))
    assert predictions(fake, data_dir, labels).exit_code == 0
    found = lines(folder, "quinn-avery")
    assert found["Status"] == "needs recovery" and "more than one CSV" in found["Notes"]


# --- Reruns ------------------------------------------------------------------------------


def test_a_rerun_rewrites_only_the_result_lines(fake: FakeCanvas, data_dir: Path, labels: Path, folder: Path) -> None:
    put(folder, "quinn-avery", "question-3-predictions.csv", csv(ONE_SWAP, header="customer,p"))
    assert predictions(fake, data_dir, labels).exit_code == 0
    path = folder / "feedback" / "quinn-avery.md"
    edited = path.read_text().replace("(/30)", "(27.1234/30)").replace(
        "### Comment to student\n", "### Comment to student\n\nNice work on the model.\n").replace(
        "### Notes for Brad\n", "### Notes for Brad\n\nChecked by hand.\n")
    path.write_text(edited)
    put(folder, "quinn-avery", "question-3-predictions.csv", csv(PERFECT))
    assert predictions(fake, data_dir, labels).exit_code == 0
    assert path.read_text() == edited.replace("ROC AUC: 0.9333\n", "ROC AUC: 1.0000\n").replace(
        "Format penalty: 2\nNotes: columns named customer and p\n", "Format penalty: 0\n")


def test_a_rerun_keeps_status_unrecoverable(fake: FakeCanvas, data_dir: Path, labels: Path, folder: Path) -> None:
    put(folder, "quinn-avery", "question-3-notebook.ipynb", "{}")
    assert predictions(fake, data_dir, labels).exit_code == 0
    path = folder / "feedback" / "quinn-avery.md"
    path.write_text(path.read_text().replace("Status: needs recovery", "Status: unrecoverable"))
    result = predictions(fake, data_dir, labels)
    assert lines(folder, "quinn-avery")["Status"] == "unrecoverable"
    assert "0 need recovery, 1 unrecoverable" in result.output


# --- The curve ------------------------------------------------------------------------------

# Customers 2 and 8 both above customer 6: 13 of 15 pairs, AUC 0.8667.
TWO_SWAPS = [0.9, 0.75, 0.8, 0.2, 0.3, 0.7, 0.1, 0.72]


def curve(fake: FakeCanvas, data_dir: Path, labels: Path, *options: str) -> Result:
    return run(fake, data_dir, "curve", "bana4080-002", "Final Project Quiz", "--question", "3",
               "--labels", str(labels), *options)


def heading(folder: Path, student: str) -> str:
    text = (folder / "feedback" / f"{student}.md").read_text()
    return next(line for line in text.splitlines() if line.startswith("## Question 3:"))


@pytest.fixture
def scored_course(fake: FakeCanvas, data_dir: Path, labels: Path, folder: Path) -> Path:
    put(folder, "quinn-avery", "question-3-predictions.csv", csv(PERFECT))
    put(folder, "ellis-jordan", "question-3-predictions.csv", csv(ONE_SWAP))
    put(folder, "park-casey", "question-3-predictions.csv", csv(TWO_SWAPS))
    put(folder, "lane-drew", "question-3-predictions.csv", csv(PERFECT, header="customer,p"))  # AUC 1, penalty
    put(folder, "hart-sam", "question-3-notebook.ipynb", "{}")  # marked unrecoverable below
    assert predictions(fake, data_dir, labels).exit_code == 0
    path = folder / "feedback" / "hart-sam.md"
    path.write_text(path.read_text().replace("Status: needs recovery", "Status: unrecoverable"))
    return folder  # ward-toni uploaded nothing: missing


def test_curve_writes_each_score_into_the_heading_and_upload_accepts_every_file(
    fake: FakeCanvas, data_dir: Path, labels: Path, scored_course: Path
) -> None:
    folder = scored_course
    result = curve(fake, data_dir, labels)
    assert result.exit_code == 0, result.output
    # AUCs 1, 0.9333, 0.8667, 1: average 0.95, best 1.
    assert heading(folder, "quinn-avery") == "## Question 3: Predictions (30/30)"
    assert heading(folder, "ellis-jordan") == "## Question 3: Predictions (23.3333/30)"
    assert heading(folder, "park-casey") == "## Question 3: Predictions (16.6667/30)"
    assert heading(folder, "lane-drew") == "## Question 3: Predictions (28/30)"
    assert heading(folder, "hart-sam") == "## Question 3: Predictions (15/30)"
    assert heading(folder, "ward-toni") == "## Question 3: Predictions (0/30)"
    for name in ("Quinn", "Ellis", "Park", "Lane", "Hart", "Ward"):
        assert name not in result.output
    for path in (folder / "feedback").iterdir():  # Question 2, graded with the Grading guide
        path.write_text(path.read_text().replace("Feature correlation (/6)", "Feature correlation (5/6)"))
    upload = run(fake, data_dir, "upload", "bana4080-002", "Final Project Quiz", "--dry-run")
    assert upload.exit_code == 0, upload.output
    assert "Question 3: 23.3333 / 30 (new)" in upload.output
    summary = (folder / "grading-summary.md").read_text()
    curved = summary.split("# Question 3 (curved)")[1]
    assert "0.9500" in curved and "1.0000" in curved
    assert "unrecoverable: 1" in curved and "missing: 1" in curved and "Format penalty: 1" in curved
    for name in ("Quinn", "Ellis", "Park", "Lane", "Hart", "Ward"):
        assert name not in curved


def test_curve_uses_the_full_auc_not_the_rounded_line(
    fake: FakeCanvas, data_dir: Path, labels: Path, scored_course: Path
) -> None:
    folder = scored_course
    # 0.93333 is recorded as 0.9333; with a frozen average 0.9333 and best 0.9334, the
    # full AUC scores 25 + 5 * 0.0000333 / 0.0001 = 26.6667, the rounded one 25.
    assert curve(fake, data_dir, labels, "--average", "0.9333", "--best", "0.9334").exit_code == 0
    assert heading(folder, "ellis-jordan") == "## Question 3: Predictions (26.6667/30)"


def test_curve_refuses_while_any_student_needs_recovery(
    fake: FakeCanvas, data_dir: Path, labels: Path, scored_course: Path
) -> None:
    folder = scored_course
    put(folder, "ward-toni", "question-3-predictions.xlsx", b"PK\x03\x04")
    assert predictions(fake, data_dir, labels).exit_code == 0
    before = {p.name: p.read_text() for p in (folder / "feedback").iterdir()}
    result = curve(fake, data_dir, labels)
    assert result.exit_code != 0
    assert "1 student needs recovery" in result.output and "Ward" not in result.output
    assert {p.name: p.read_text() for p in (folder / "feedback").iterdir()} == before
    assert not (folder / "grading-summary.md").exists()


def test_curve_refuses_files_the_predictions_command_has_not_scored_yet(
    fake: FakeCanvas, data_dir: Path, labels: Path, scored_course: Path
) -> None:
    folder = scored_course
    put(folder, "ward-toni", "question-3-predictions.csv", csv(PERFECT))
    result = curve(fake, data_dir, labels)
    assert result.exit_code != 0
    assert "canvas predictions" in result.output


def test_a_dry_run_prints_the_table_and_writes_nothing(
    fake: FakeCanvas, data_dir: Path, labels: Path, scored_course: Path
) -> None:
    folder = scored_course
    before = {p.name: p.read_text() for p in (folder / "feedback").iterdir()}
    result = curve(fake, data_dir, labels, "--dry-run")
    assert result.exit_code == 0, result.output
    assert "23.3333" in result.output and "0.9333" in result.output and "28" in result.output
    assert "Dry run: nothing written." in result.output
    for name in ("Quinn", "Ellis", "Park", "Lane", "Hart", "Ward"):
        assert name not in result.output
    assert {p.name: p.read_text() for p in (folder / "feedback").iterdir()} == before
    assert not (folder / "grading-summary.md").exists()


def test_a_frozen_curve_scores_a_late_file_without_moving_anyone_else(
    fake: FakeCanvas, data_dir: Path, labels: Path, scored_course: Path
) -> None:
    folder = scored_course
    assert curve(fake, data_dir, labels).exit_code == 0
    summary = (folder / "grading-summary.md").read_text()
    freeze = summary.split("--average ")[1].split("`")[0]
    average, best = freeze.split(" --best ")
    put(folder, "ward-toni", "comment-predictions.csv", csv(INVERTED))  # late, sent by comment
    assert predictions(fake, data_dir, labels).exit_code == 0
    before = {s: heading(folder, s) for s in ("quinn-avery", "ellis-jordan", "park-casey", "lane-drew")}
    assert curve(fake, data_dir, labels, "--average", average, "--best", best).exit_code == 0
    assert {s: heading(folder, s) for s in before} == before
    assert heading(folder, "ward-toni") == "## Question 3: Predictions (15/30)"


def test_average_and_best_go_together(fake: FakeCanvas, data_dir: Path, labels: Path, scored_course: Path) -> None:
    result = curve(fake, data_dir, labels, "--average", "0.9")
    assert result.exit_code != 0 and "--best" in result.output


def test_a_rerun_replaces_the_summary_section_and_keeps_the_rest(
    fake: FakeCanvas, data_dir: Path, labels: Path, scored_course: Path
) -> None:
    folder = scored_course
    (folder / "grading-summary.md").write_text("# Final Project Quiz\n\nBrad's notes.\n\n# Matching answers\n\nNone.\n")
    assert curve(fake, data_dir, labels).exit_code == 0
    assert curve(fake, data_dir, labels).exit_code == 0
    summary = (folder / "grading-summary.md").read_text()
    assert summary.count("# Question 3 (curved)") == 1
    assert summary.startswith("# Final Project Quiz\n\nBrad's notes.\n\n# Matching answers\n\nNone.\n")


def test_the_curve_numbers_are_options(fake: FakeCanvas, data_dir: Path, labels: Path, scored_course: Path) -> None:
    folder = scored_course
    options = ("--base", "8", "--spread", "2", "--floor", "5", "--top", "10", "--unrecoverable", "4")
    assert curve(fake, data_dir, labels, *options).exit_code == 0
    assert heading(folder, "quinn-avery") == "## Question 3: Predictions (10/30)"
    assert heading(folder, "hart-sam") == "## Question 3: Predictions (4/30)"


def test_two_uploaded_csvs_never_fall_through_to_a_comment_csv(
    fake: FakeCanvas, data_dir: Path, labels: Path, folder: Path
) -> None:
    put(folder, "quinn-avery", "question-3-a.csv", csv(ONE_SWAP))
    put(folder, "quinn-avery", "question-3-b.csv", csv(INVERTED))
    put(folder, "quinn-avery", "comment-c.csv", csv(PERFECT))
    assert predictions(fake, data_dir, labels).exit_code == 0
    assert lines(folder, "quinn-avery")["Status"] == "needs recovery"
    recovered = folder / "grading-work" / "q3-recovered"
    recovered.mkdir(parents=True)
    (recovered / "quinn-avery.csv").write_text(csv(ONE_SWAP))  # the one Brad picked
    assert predictions(fake, data_dir, labels).exit_code == 0
    assert lines(folder, "quinn-avery") == {"ROC AUC": "0.9333", "Status": "recovered", "Format penalty": "2"}


# --- The cutoff and an Offering-wide curve ----------------------------------------


def test_the_cutoff_raises_a_good_auc_to_base_and_the_summary_records_it(
    fake: FakeCanvas, data_dir: Path, labels: Path, scored_course: Path
) -> None:
    folder = scored_course
    # Average 0.95, best 1: park-casey's 0.8667 curves to 16.6667; at or above the 0.85 cutoff it gets 25.
    assert curve(fake, data_dir, labels, "--cutoff", "0.85").exit_code == 0
    assert heading(folder, "park-casey") == "## Question 3: Predictions (25/30)"
    assert heading(folder, "ellis-jordan") == "## Question 3: Predictions (25/30)"
    assert heading(folder, "quinn-avery") == "## Question 3: Predictions (30/30)"
    curved = (folder / "grading-summary.md").read_text().split("# Question 3 (curved)")[1]
    assert "an AUC of at least 0.85 scores at least 25" in curved
    assert "--cutoff 0.85`" in curved


def test_no_penalty_scores_a_penalized_file_without_the_2_points_and_the_summary_records_it(
    fake: FakeCanvas, data_dir: Path, labels: Path, scored_course: Path
) -> None:
    folder = scored_course
    # lane-drew's AUC 1 file had the wrong header: 28 with the penalty, 30 with it waived.
    result = curve(fake, data_dir, labels, "--no-penalty")
    assert result.exit_code == 0, result.output
    assert heading(folder, "lane-drew") == "## Question 3: Predictions (30/30)"
    assert heading(folder, "ellis-jordan") == "## Question 3: Predictions (23.3333/30)"
    assert "Format penalty: 2" in (folder / "feedback" / "lane-drew.md").read_text()  # still recorded
    curved = (folder / "grading-summary.md").read_text().split("# Question 3 (curved)")[1]
    assert "Format penalty waived" in curved
    assert "less 2 for a Format penalty" not in curved
    assert "--no-penalty`" in curved  # the freeze line keeps it, so a late file is scored the same way


# Course 001's two students: one AUC 1, one 0.8667.
STUDENTS_001 = [(21, "Rowe", "Kim"), (22, "Bell", "Ash")]


@pytest.fixture
def offering(fake: FakeCanvas, data_dir: Path, labels: Path, scored_course: Path) -> Path:
    fake.routes |= {
        "/courses/101/assignments": [QUIZ],
        "/courses/101/quizzes/6001/questions": QUESTIONS,
        "/courses/101/assignments/5005/submissions": [
            submission(uid, last, first, scored(60, 1), unscored(61), unscored(63), unscored(64))
            for uid, last, first in STUDENTS_001
        ],
        "/courses/101/quizzes/6001/submissions": {"quiz_submissions": [
            {"id": 7000 + uid, "user_id": uid, "attempt": 1, "workflow_state": "pending_review"}
            for uid, _, _ in STUDENTS_001
        ]},
    }
    for command in ("download", "feedback"):
        assert run(fake, data_dir, command, "bana4080-001", "Final Project Quiz").exit_code == 0
    other = data_dir / "26FS" / "bana4080-001-full" / "final-project-quiz"
    put(other, "rowe-kim", "question-3-predictions.csv", csv(PERFECT))
    put(other, "bell-ash", "question-3-predictions.csv", csv(TWO_SWAPS))
    result = run(fake, data_dir, "predictions", "bana4080-001", "Final Project Quiz", "--question", "3",
                 "--labels", str(labels))
    assert result.exit_code == 0, result.output
    return other


def curve_offering(fake: FakeCanvas, data_dir: Path, labels: Path, *options: str) -> Result:
    return run(fake, data_dir, "curve", "bana4080", "Final Project Quiz", "--question", "3",
               "--labels", str(labels), *options)


def test_an_offering_is_curved_together_and_each_course_gets_its_scores_and_summary(
    fake: FakeCanvas, data_dir: Path, labels: Path, scored_course: Path, offering: Path
) -> None:
    result = curve_offering(fake, data_dir, labels)
    assert result.exit_code == 0, result.output
    # AUCs 1, 0.9333, 0.8667, 1 (002) and 1, 0.8667 (001): average 0.9444, best 1.
    assert "average AUC 0.9444, best 1.0000" in result.output
    assert heading(scored_course, "ellis-jordan") == "## Question 3: Predictions (24/30)"
    assert heading(offering, "rowe-kim") == "## Question 3: Predictions (30/30)"
    assert heading(offering, "bell-ash") == "## Question 3: Predictions (18/30)"
    for name in ("Quinn", "Ellis", "Rowe", "Bell"):
        assert name not in result.output
    for folder, students in ((scored_course, 6), (offering, 2)):
        curved = (folder / "grading-summary.md").read_text().split("# Question 3 (curved)")[1]
        assert "from 6 students with an AUC across bana4080-001-full, bana4080-002-full" in curved
        assert sum(int(row.split("|")[2]) for row in curved.split("## Score distribution")[1]
                   .split("## Counts")[0].splitlines() if row.startswith("| ") and "Score" not in row) == students


def test_an_offering_curve_refuses_and_writes_nothing_while_one_course_needs_recovery(
    fake: FakeCanvas, data_dir: Path, labels: Path, scored_course: Path, offering: Path
) -> None:
    put(offering, "bell-ash", "question-3-predictions.xlsx", b"PK\x03\x04")
    (offering / "submissions" / "bell-ash" / "question-3-predictions.csv").unlink()
    assert run(fake, data_dir, "predictions", "bana4080-001", "Final Project Quiz", "--question", "3",
               "--labels", str(labels)).exit_code == 0
    before = {p: p.read_text() for f in (scored_course, offering) for p in (f / "feedback").iterdir()}
    result = curve_offering(fake, data_dir, labels)
    assert result.exit_code != 0
    assert "1 student needs recovery" in result.output
    assert {p: p.read_text() for p in before} == before
    assert not (scored_course / "grading-summary.md").exists()
    assert not (offering / "grading-summary.md").exists()
