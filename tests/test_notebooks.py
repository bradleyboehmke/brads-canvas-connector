"""The Notebook check: `canvas notebooks` reads the notebooks `canvas download`
saved, never runs them, and reports who uploaded none and each notebook's
mechanical facts, end to end against a fake Canvas and a real Student data
folder."""

import json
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
QUESTIONS = [{"id": 64, "question_type": "file_upload_question", "question_name": "Notebook",
              "question_text": "<p>Upload your notebook.</p>", "points_possible": 0}]


def answered(raw: dict[str, Any]) -> dict[str, Any]:
    return {**raw, "attachments": [], "score": 0, "posted_at": None,
            "submission_history": [{"attempt": raw["attempt"], "submission_data": [
                {"question_id": 64, "correct": "undefined", "points": 0, "text": ""}]}]}


@pytest.fixture
def fake() -> FakeCanvas:
    avery, jordan, riley = saved("submissions_5001")
    return FakeCanvas({
        "/courses": saved("courses"),
        "/courses/102/assignments": [*saved("assignments"), QUIZ],
        "/courses/102/quizzes/6001/questions": QUESTIONS,
        "/courses/102/assignments/5005/submissions": [answered(avery), answered(jordan),
                                                      {**riley, "submission_history": []}],
    })


@pytest.fixture
def data_dir(tmp_path: Path) -> Path:
    return tmp_path / "canvas-data"


def run(fake: FakeCanvas, data_dir: Path, *args: str) -> Result:
    return CliRunner().invoke(cli, list(args), obj={"client": fake.client(), "now": NOW},
                              env={"CANVAS_DATA_DIR": str(data_dir)})


@pytest.fixture
def folder(fake: FakeCanvas, data_dir: Path) -> Path:
    result = run(fake, data_dir, "download", "bana4080-002", "Final Project Quiz")
    assert result.exit_code == 0, result.output
    return data_dir / "26FS" / "bana4080-002-full" / "final-project-quiz"


def md(source: str) -> dict[str, Any]:
    return {"cell_type": "markdown", "metadata": {}, "source": source.splitlines(keepends=True)}


def code(source: str, count: int | None, *outputs: dict[str, Any]) -> dict[str, Any]:
    return {"cell_type": "code", "metadata": {}, "execution_count": count,
            "outputs": list(outputs), "source": source.splitlines(keepends=True)}


def notebook(*cells: dict[str, Any]) -> str:
    return json.dumps({"nbformat": 4, "nbformat_minor": 5, "metadata": {}, "cells": list(cells)})


TIDY = notebook(md("# Part 1\n## Question 1: Churn"), code("x = 1", 1), md("# Part 2"), code("x", 2))


def put(folder: Path, student: str, name: str, content: str | bytes) -> None:
    path = folder / "submissions" / student / name
    path.write_bytes(content if isinstance(content, bytes) else content.encode())


def section(report: str, heading: str) -> str:
    return report.split(f"## {heading}")[1].split("\n## ")[0]


def notebooks(fake: FakeCanvas, data_dir: Path, folder: Path, *options: str) -> tuple[Result, str]:
    result = run(fake, data_dir, "notebooks", "bana4080-002", "Final Project Quiz", *options)
    assert result.exit_code == 0, result.output
    return result, (folder / "notebooks.md").read_text()


# --- Who has a notebook --------------------------------------------------------


def test_notebooks_reports_who_has_a_notebook_and_who_has_none_and_prints_counts_only(
    fake: FakeCanvas, data_dir: Path, folder: Path
) -> None:
    put(folder, "quinn-avery", "question-64-quinn_avery_final_project.ipynb", TIDY)
    put(folder, "ellis-jordan", "question-63-predictions.csv", "id,churn\n1,0\n")
    before = len(fake.requests)
    result, report = notebooks(fake, data_dir, folder)
    assert fake.writes() == []
    assert not any("/submissions" in r.url.path for r in fake.requests[before:]), "reads Student data only"
    assert "question-64-quinn_avery_final_project.ipynb" in section(report, "Notebooks")
    not_notebook = section(report, "Not a notebook file")
    assert "Ellis, Jordan" in not_notebook and "question-63-predictions.csv" in not_notebook
    assert "Moss, Riley" in section(report, "Did not submit")
    for name in ("Quinn", "Ellis", "Moss"):
        assert name not in result.stdout
    assert "Checked 2 submissions: 1 with a notebook, 1 with no notebook file, 1 did not submit." in result.stdout


def test_a_notebook_without_the_ipynb_extension_is_found(fake: FakeCanvas, data_dir: Path, folder: Path) -> None:
    put(folder, "quinn-avery", "question-64-BANA Final", TIDY)
    _, report = notebooks(fake, data_dir, folder)
    row = next(line for line in section(report, "Notebooks").splitlines() if "Quinn, Avery" in line)
    assert "question-64-BANA Final" in row and "not an .ipynb name" in row


def test_files_that_are_not_notebooks_are_listed_not_counted(fake: FakeCanvas, data_dir: Path, folder: Path) -> None:
    put(folder, "quinn-avery", "data.json", '{"a": 1}')
    put(folder, "quinn-avery", "export.pdf", b"%PDF-1.4\x00\xff\xfe")
    result, report = notebooks(fake, data_dir, folder)
    not_notebook = section(report, "Not a notebook file")
    assert "Quinn, Avery" in not_notebook and "data.json" in not_notebook and "export.pdf" in not_notebook
    assert "Quinn, Avery" not in section(report, "Notebooks")
    assert "0 with a notebook" in result.stdout


def test_a_notebook_attached_to_a_comment_is_reported_but_not_the_submission(
    fake: FakeCanvas, data_dir: Path, folder: Path
) -> None:
    put(folder, "ellis-jordan", "comment-quinn_final.ipynb", TIDY)
    _, report = notebooks(fake, data_dir, folder)
    no_upload = section(report, "No file uploaded")
    assert "Ellis, Jordan" in no_upload, "a comment attachment isn't the student's upload"
    assert "notebook attached to a comment: comment-quinn_final.ipynb" in no_upload
    assert "Ellis, Jordan" not in section(report, "Notebooks")


def test_a_submission_with_no_files_is_listed_as_no_upload(fake: FakeCanvas, data_dir: Path, folder: Path) -> None:
    put(folder, "quinn-avery", "nb.ipynb", TIDY)
    _, report = notebooks(fake, data_dir, folder)
    assert "Ellis, Jordan" in section(report, "No file uploaded")
    assert "Quinn, Avery" not in section(report, "No file uploaded")


def test_notebooks_needs_a_download_first(fake: FakeCanvas, data_dir: Path) -> None:
    result = run(fake, data_dir, "notebooks", "bana4080-002", "Final Project Quiz")
    assert result.exit_code != 0
    assert "Run `canvas download bana4080-002 5005` first." in result.output


# --- Each notebook's facts and flags -------------------------------------------


def error(name: str) -> dict[str, Any]:
    return {"output_type": "error", "ename": name, "evalue": "", "traceback": []}


def stream(text: str) -> dict[str, Any]:
    return {"output_type": "stream", "name": "stdout", "text": [text]}


def row(report: str, student: str) -> str:
    return next(line for line in section(report, "Notebooks").splitlines() if student in line)


def test_each_notebooks_facts_and_flags_are_in_its_row(fake: FakeCanvas, data_dir: Path, folder: Path) -> None:
    put(folder, "quinn-avery", "nb.ipynb", notebook(
        md("# Part 1\n## Question 1: Churn"),
        code("x = 1", 1, stream("1")),
        code("y = 2", 2),
        code("z = 3", None),
        code("w = 4", None),
        code("v = 5", None),
        code("", None),
        code("print(q)", 5, error("NameError")),
        code("a", 3),
        code("b", 4),
        code("c", 2),
        md("# Part 2"),
    ))
    _, report = notebooks(fake, data_dir, folder)
    line = row(report, "Quinn, Avery")
    assert "1 error outputs (NameError)" in line
    assert "| 3 | 2 | 1 |" in line, "3 never run (a blank cell doesn't count), 2 order breaks, 1 error"
    assert "headings" not in line.split("|")[-2], "3 headings is enough"


def test_a_tidy_notebook_has_no_flags(fake: FakeCanvas, data_dir: Path, folder: Path) -> None:
    put(folder, "quinn-avery", "nb.ipynb", TIDY)
    _, report = notebooks(fake, data_dir, folder)
    assert row(report, "Quinn, Avery").rstrip().endswith("| none |")


def test_too_few_headings_are_flagged(fake: FakeCanvas, data_dir: Path, folder: Path) -> None:
    put(folder, "quinn-avery", "nb.ipynb", notebook(md("# Analysis"), code("x", 1)))
    _, report = notebooks(fake, data_dir, folder)
    assert "1 headings" in row(report, "Quinn, Avery")


def test_questions_range_flags_missing_labels(fake: FakeCanvas, data_dir: Path, folder: Path) -> None:
    labelled = notebook(md("# Part 1\n# Part 2\n## Q1 churn"), code("# Question 2: tenure\nx = 1", 1), md("# Part 3"))
    put(folder, "quinn-avery", "nb.ipynb", labelled)
    _, report = notebooks(fake, data_dir, folder, "--questions", "1-10")
    assert "labels for 2 of 10 questions" in row(report, "Quinn, Avery")
    _, report = notebooks(fake, data_dir, folder)
    assert "labels for" not in row(report, "Quinn, Avery")


def test_source_as_a_string_and_missing_counts_are_read(fake: FakeCanvas, data_dir: Path, folder: Path) -> None:
    cells = [{"cell_type": "markdown", "metadata": {}, "source": "# Part 1\n# Part 2\n# Part 3"},
             {"cell_type": "code", "metadata": {}, "source": "x = 1", "outputs": [stream("1")]}]
    put(folder, "quinn-avery", "nb.ipynb", json.dumps({"nbformat": 4, "cells": cells}))
    _, report = notebooks(fake, data_dir, folder)
    assert row(report, "Quinn, Avery").rstrip().endswith("| none |"), "a cell with outputs was run"


def test_an_unreadable_notebook_is_reported_and_the_rest_still_checked(
    fake: FakeCanvas, data_dir: Path, folder: Path
) -> None:
    put(folder, "quinn-avery", "broken.ipynb", '{"cells": [')
    put(folder, "ellis-jordan", "nb.ipynb", TIDY)
    result, report = notebooks(fake, data_dir, folder)
    assert "unreadable" in row(report, "Quinn, Avery")
    assert row(report, "Ellis, Jordan").rstrip().endswith("| none |")
    assert "2 with a notebook" in result.stdout


def test_a_flagged_notebook_gets_its_heading_outline(fake: FakeCanvas, data_dir: Path, folder: Path) -> None:
    put(folder, "quinn-avery", "nb.ipynb", notebook(md("# Only heading"), code("x", None)))
    _, report = notebooks(fake, data_dir, folder)
    outline = report.split("### Quinn, Avery")[1]
    assert "# Only heading" in outline


def test_json_prints_the_facts_for_the_skill(fake: FakeCanvas, data_dir: Path, folder: Path) -> None:
    put(folder, "quinn-avery", "nb.ipynb", notebook(
        md("# Part 1\n## Q1"), code("# Question 2\nprint(q)", 1, error("NameError"))))
    result = run(fake, data_dir, "notebooks", "bana4080-002", "Final Project Quiz", "--json")
    assert result.exit_code == 0, result.output
    facts = json.loads(result.stdout)
    assert facts["course"] == "bana4080-002" and facts["assignment"] == "Final Project Quiz"
    assert facts["did_not_submit"] == ["Moss, Riley"]
    avery = next(s for s in facts["students"] if s["student"] == "Quinn, Avery")
    (nb,) = avery["notebooks"]
    assert nb["errors"] == ["NameError"] and nb["labels"] == [1, 2] and nb["readable"] is True
    assert "1 error outputs (NameError)" in avery["flags"]
    jordan = next(s for s in facts["students"] if s["student"] == "Ellis, Jordan")
    assert jordan["notebooks"] == [] and jordan["flags"] == ["no notebook"]
    assert (folder / "notebooks.md").is_file()


# --- Tuned on a real class: what students actually write -----------------------


def test_headings_without_a_space_and_bold_lines_count_as_headings(
    fake: FakeCanvas, data_dir: Path, folder: Path
) -> None:
    put(folder, "quinn-avery", "nb.ipynb", notebook(md("#PART 1: EDA"), md("**Part 2**"), md("__Part 3__"), code("x", 1)))
    _, report = notebooks(fake, data_dir, folder)
    assert row(report, "Quinn, Avery").rstrip().endswith("| none |")


def test_a_markdown_cell_starting_with_a_number_labels_that_question(
    fake: FakeCanvas, data_dir: Path, folder: Path
) -> None:
    put(folder, "quinn-avery", "nb.ipynb", notebook(md("# Part 1\n# Part 2\n# Part 3"), md("14. Noise matters"),
                                                    md("15.\nContract"), md("Steps:\n1. load\n2. clean")))
    result = run(fake, data_dir, "notebooks", "bana4080-002", "Final Project Quiz", "--json")
    avery = next(s for s in json.loads(result.stdout)["students"] if s["student"] == "Quinn, Avery")
    assert avery["notebooks"][0]["labels"] == [14, 15], "a numbered list inside a cell isn't a label"


def test_a_few_reruns_and_a_few_unrun_cells_are_not_flagged(fake: FakeCanvas, data_dir: Path, folder: Path) -> None:
    counts = [1, 2, 1, 3, 2, 4, 3, 5, *[None] * 4, *range(6, 46)]
    put(folder, "quinn-avery", "nb.ipynb", notebook(md("# Part 1\n# Part 2\n# Part 3"),
                                                    *[code(f"x{i}", c) for i, c in enumerate(counts)]))
    _, report = notebooks(fake, data_dir, folder)
    assert row(report, "Quinn, Avery").rstrip().endswith("| none |"), "3 reruns and 4 of 52 unrun is normal"


def test_many_reruns_and_many_unrun_cells_are_flagged(fake: FakeCanvas, data_dir: Path, folder: Path) -> None:
    counts = [1, 2, 1, 3, 2, 4, 3, 5, 4, 6, *[None] * 5, *range(7, 47)]
    put(folder, "quinn-avery", "nb.ipynb", notebook(md("# Part 1\n# Part 2\n# Part 3"),
                                                    *[code(f"x{i}", c) for i, c in enumerate(counts)]))
    _, report = notebooks(fake, data_dir, folder)
    line = row(report, "Quinn, Avery")
    assert "run out of order in 4 places" in line and "5 code cells never run" in line


# --- Review fixes ---------------------------------------------------------------


@pytest.mark.parametrize("cells", [
    [{"cell_type": "code", "source": "x", "execution_count": 1, "outputs": 5}],
    [{"cell_type": "markdown", "source": ["# a", None]}],
    [{"cell_type": "code", "source": "x", "execution_count": 1, "outputs": [{"output_type": "error", "ename": 7}]}, 3],
], ids=["outputs-not-a-list", "source-with-null", "odd-cell-values"])
def test_a_malformed_notebook_is_unreadable_and_the_rest_still_checked(
    fake: FakeCanvas, data_dir: Path, folder: Path, cells: list[Any]
) -> None:
    put(folder, "quinn-avery", "nb.ipynb", json.dumps({"nbformat": 4, "cells": cells}))
    put(folder, "ellis-jordan", "nb.ipynb", TIDY)
    _, report = notebooks(fake, data_dir, folder)
    assert "Quinn, Avery" in section(report, "Notebooks"), "a bad notebook is still the student's notebook"
    assert row(report, "Ellis, Jordan").rstrip().endswith("| none |")


def test_deeply_nested_json_is_not_a_notebook_and_does_not_crash(fake: FakeCanvas, data_dir: Path, folder: Path) -> None:
    put(folder, "quinn-avery", "deep.json", "[" * 100000 + "]" * 100000)
    put(folder, "ellis-jordan", "nb.ipynb", TIDY)
    _, report = notebooks(fake, data_dir, folder)
    assert "deep.json" in section(report, "Not a notebook file")


def test_a_leftover_partial_download_folder_is_not_a_student(fake: FakeCanvas, data_dir: Path, folder: Path) -> None:
    leftover = folder / "submissions" / ".quinn-avery.partial"
    leftover.mkdir()
    (leftover / "nb.ipynb").write_text(TIDY)
    result, report = notebooks(fake, data_dir, folder)
    assert ".partial" not in report
    assert "Checked 2 submissions" in result.stdout
