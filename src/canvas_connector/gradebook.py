"""Grade files: a Course's gradebook as CSV, and one assignment's scores
uploaded from a CSV as hidden Draft grades.

Gradebooks are Student data, so they are saved in the Student data folder as
``<term>/<course>/gradebook.csv``. A scores CSV matches each row to a student
by its ``login_id`` column and reads the ``score`` column.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path

from canvas_connector.assignments import Assignment, list_assignments
from canvas_connector.client import CanvasClient
from canvas_connector.courses import Course
from canvas_connector.grading import GradeProblems, Grade, PlannedGrade, current_submissions, plan_grade
from canvas_connector.roster import list_students
from canvas_connector.submissions import course_folder

LOGIN = "login_id"
SCORE = "score"


def download_gradebook(client: CanvasClient, course: Course, root: Path) -> Path:
    """Save the Course's gradebook: one row per student, one column per assignment."""
    assignments = list_assignments(client, course)
    students = list_students(client, course)
    scores: dict[tuple[int, int], str] = {}
    for raw in client.get_all(f"/courses/{course.id}/students/submissions", {"student_ids[]": ["all"]}):
        if raw.get("excused"):
            value = "EX"
        elif raw.get("score") is not None:
            value = f"{float(raw['score']):g}"
        else:
            value = ""
        scores[int(raw["user_id"]), int(raw["assignment_id"])] = value
    path = course_folder(root, course) / "gradebook.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        out = csv.writer(f)
        out.writerow(["name", "sortable_name", "canvas_user_id", LOGIN, "section", *(f"{a.name} ({a.id})" for a in assignments)])
        for s in students:
            out.writerow(
                [s.name, s.sortable_name, s.id, s.login_id or "", course.section or "",
                 *(scores.get((s.id, a.id), "") for a in assignments)]
            )
    return path


@dataclass(frozen=True)
class ScoreUpload:
    planned: list[PlannedGrade]
    skipped: list[str]  # rows with no score, as "row N (login)"


def plan_score_upload(client: CanvasClient, course: Course, assignment: Assignment, path: Path) -> ScoreUpload:
    """Each row's score set against Canvas. Raises GradeProblems listing
    every row that matches no student or has a bad score."""
    if assignment.graded_as_group:
        raise ValueError(
            f"{assignment.name} is graded per group, so one student's score would go to their whole group. "
            "Upload its grades with Feedback files (`canvas upload`) instead."
        )
    with path.open(newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        columns = {c.strip().lower(): c for c in reader.fieldnames or []}
        if LOGIN not in columns or SCORE not in columns:
            raise ValueError(f"{path.name} needs {LOGIN} and {SCORE} columns; it has: {', '.join(columns) or 'none'}")
        lines = [(n, (r[columns[LOGIN]] or "").strip(), (r[columns[SCORE]] or "").strip()) for n, r in enumerate(reader, start=2)]
    by_login = {s.login_id.lower(): s for s in list_students(client, course) if s.login_id}
    problems: list[str] = []
    skipped: list[str] = []
    seen: dict[str, int] = {}
    grades: list[Grade] = []
    for row, login, text in lines:
        student = by_login.get(login.lower())
        if student is None:
            problems.append(f"row {row}: {LOGIN} '{login}' matches no student in {course.short_name}")
            continue
        if not text:
            skipped.append(f"row {row} ({login})")
            continue
        if login.lower() in seen:
            problems.append(f"row {row}: {login} already has a score on row {seen[login.lower()]}")
            continue
        seen[login.lower()] = row
        try:
            score = float(text)
        except ValueError:
            problems.append(f"row {row}: score '{text}' is not a number")
            continue
        if assignment.points_possible is not None and not 0 <= score <= assignment.points_possible:
            problems.append(f"row {row}: score {score:g} is outside 0-{assignment.points_possible:g}")
            continue
        grades.append(Grade(name=student.sortable_name, user_id=student.id, students=1, score=score))
    if problems:
        raise GradeProblems(problems, f"in {path.name}")
    current = current_submissions(client, course, assignment)
    ordered = sorted(grades, key=lambda g: (g.name.lower(), g.user_id))
    return ScoreUpload([plan_grade(g, current.get(g.user_id, {})) for g in ordered], skipped)
