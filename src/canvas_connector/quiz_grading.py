"""Grading a quiz's Hand-graded questions: Feedback files with one section per
question, and uploading each question's score and comment as a Draft grade.

A quiz's Feedback file has the same header as an assignment's (the
assignment, the student, their Canvas user id) and one section per
Hand-graded question::

    ## Question 16: Feature correlation (5/6)

    - Quantitative evidence: 2/2        (optional: the Grading guide's criteria)
    - Business communication: 1/2

    Existing score: 6                   (only when Canvas held a score when
    Use: existing                        the file was written: existing or draft)

    ### Comment to student
    ...
    ### Notes for Brad
    ...                                 (never uploaded)

    ## Fudge points: -3                 (optional: added to the quiz's total,
                                         as SpeedGrader's Fudge Points box)

A 0-point Hand-graded question, such as a notebook upload, takes a section
too, scored 0/0, to carry a comment. The blank files leave such questions out.
Canvas doesn't know a Grading guide's criteria, so they are only checked to
add up to the question's score; only the score and the comment reach Canvas.
A section with no Use line had no score in Canvas when it was written, so any
score Canvas holds now came from an earlier upload, and the file's replaces it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from canvas_connector.assignments import Assignment
from canvas_connector.client import CanvasClient
from canvas_connector.courses import Course
from canvas_connector.grading import (
    POINTS_HEADING,
    GradeProblems,
    WrittenFeedback,
    feedback_folder,
    format_score,
    read_canvas_id,
    read_number,
    split_header,
    split_sections,
)
from canvas_connector.quiz_answers import is_hand_graded, is_scored, plain
from canvas_connector.submissions import Submission, latest_attempt, parse_submissions

COMMENT_HEADING = "Comment to student"
NOTES_HEADING = "Notes for Brad"
USE_EXISTING = "existing"  # keep the score Canvas already holds
USE_DRAFT = "draft"  # replace it with the Feedback file's


@dataclass(frozen=True)
class QuizQuestion:
    """A Hand-graded question: its number in the quiz, Canvas id, name and points."""

    number: int
    id: int
    name: str
    points: float


@dataclass(frozen=True)
class QuestionNow:
    """A student's answer to one question as Canvas holds it now."""

    scored: bool
    points: float
    comment: str


@dataclass(frozen=True)
class QuizAttempt:
    """A student's latest quiz attempt as Canvas holds it now."""

    submission: Submission
    raw: dict[str, Any]
    questions: dict[int, QuestionNow]  # by question id


def hand_graded_questions(client: CanvasClient, course: Course, assignment: Assignment) -> list[QuizQuestion]:
    """The quiz's Hand-graded questions, in quiz order, including any worth 0 points."""
    questions = client.get_all(f"/courses/{course.id}/quizzes/{_quiz_id(assignment)}/questions")
    return [
        QuizQuestion(number, int(q["id"]), plain(str(q.get("question_name") or "")), float(q.get("points_possible") or 0))
        for number, q in enumerate(questions, start=1)
        if is_hand_graded(q)
    ]


def quiz_attempts(client: CanvasClient, course: Course, assignment: Assignment) -> list[QuizAttempt]:
    """Every submitted attempt, in name order, with each question's score and comment."""
    raw = client.get_all(
        f"/courses/{course.id}/assignments/{assignment.id}/submissions",
        {"include[]": ["user", "submission_history"]},
    )
    by_user = {int(r["user_id"]): r for r in raw}
    attempts: list[QuizAttempt] = []
    for submission in parse_submissions(raw, None, by_group=False):
        if submission.submitted_at is None:
            continue
        r = by_user[submission.submitter.canvas_id]
        answers = latest_attempt(r).get("submission_data") or []
        questions = {
            int(a["question_id"]): QuestionNow(is_scored(a), float(a.get("points") or 0), str(a.get("more_comments") or "").strip())
            for a in answers
        }
        attempts.append(QuizAttempt(submission, r, questions))
    return attempts


def write_blank_quiz_feedback(
    client: CanvasClient, course: Course, assignment: Assignment, root: Path
) -> WrittenFeedback:
    """A blank Feedback file for each submitted attempt, with a section per
    Hand-graded question, never replacing one that already exists."""
    folder = feedback_folder(root, course, assignment)
    folder.mkdir(parents=True, exist_ok=True)
    questions = hand_graded_questions(client, course, assignment)
    written: list[Path] = []
    kept: list[Path] = []
    for attempt in quiz_attempts(client, course, assignment):
        path = folder / f"{attempt.submission.submitter.folder}.md"
        if path.exists():
            kept.append(path)
            continue
        path.write_text(_blank(assignment, attempt, questions), encoding="utf-8")
        written.append(path)
    return WrittenFeedback(folder, written, kept)


def _blank(assignment: Assignment, attempt: QuizAttempt, questions: list[QuizQuestion]) -> str:
    student = attempt.submission.submitter
    lines = [
        "---",
        f"assignment: {assignment.name}",
        f"student: {student.name}",
        f"canvas_user_id: {student.canvas_id}",
        "---",
        "",
        f"# {student.name}",
    ]
    for q in (q for q in questions if q.points > 0):
        lines += ["", f"## Question {q.number}: {q.name} (/{q.points:g})", ""]
        now = attempt.questions.get(q.id)
        if now is not None and now.scored:
            lines += [f"Existing score: {now.points:g}", "Use: existing", ""]
        lines += [f"### {COMMENT_HEADING}", "", f"### {NOTES_HEADING}"]
    return "\n".join(lines) + "\n"


# --- reading quiz Feedback files ----------------------------------------------


@dataclass(frozen=True)
class QuestionGrade:
    question: QuizQuestion
    score: float
    comment: str
    use: str  # USE_EXISTING or USE_DRAFT: which score wins when Canvas already holds one (draft with no Use line)


@dataclass(frozen=True)
class QuizFeedbackFile:
    path: Path
    name: str
    canvas_id: int
    grades: list[QuestionGrade]
    fudge_points: float | None  # None: the file has no Fudge points section, so Canvas's stays


_QUESTION = re.compile(r"^Question\s+(?P<number>\d+)\b")
_CRITERION = re.compile(r"^[-*]\s+(?P<name>.+?):\s*(?P<earned>[^:/]*?)\s*/\s*(?P<possible>[^:/]*?)\s*$")
FUDGE_HEADING = re.compile(r"^fudge points\s*:\s*(?P<points>.*?)\s*$", re.IGNORECASE)
_USE = re.compile(r"^use:\s*(?P<use>.*?)\s*$", re.IGNORECASE)


def read_quiz_feedback_file(
    path: Path, assignment: Assignment, questions: list[QuizQuestion]
) -> tuple[QuizFeedbackFile | None, list[str]]:
    """One quiz Feedback file, checked against the quiz's Hand-graded
    questions: the file, or every problem found in it."""
    problems: list[str] = []
    header, body = split_header(path.read_text(encoding="utf-8"))
    if header is None:
        return None, [f"{path.name}: has no header between '---' lines at the top"]
    if header.get("assignment", "").strip() != assignment.name:
        problems.append(f"{path.name}: is for '{header.get('assignment', '')}', not '{assignment.name}'")
    canvas_id = None
    if not header.get("canvas_user_id", "").strip():
        problems.append(f"{path.name}: needs canvas_user_id in its header")
    else:
        canvas_id = read_canvas_id(header["canvas_user_id"], "canvas_user_id", problems, path.name)
    by_number = {q.number: q for q in questions}
    grades: dict[int, QuestionGrade] = {}
    fudge_points: float | None = None
    fudge_sections = 0
    for heading, content in split_sections(body):
        if fudge := FUDGE_HEADING.match(heading.strip()):
            fudge_sections += 1
            if fudge_sections == 2:
                problems.append(f"{path.name}: has two Fudge points sections")
            try:
                fudge_points = float(fudge["points"])
            except ValueError:
                problems.append(
                    f"{path.name}: '{heading.strip()}' needs a number of points, like 'Fudge points: -3'"
                )
            continue
        grade = _question_grade(heading, content, by_number, problems, path.name)
        if grade is not None:
            if grade.question.number in grades:
                problems.append(f"{path.name}: has two sections for Question {grade.question.number}")
            grades[grade.question.number] = grade
    if problems or canvas_id is None:
        return None, problems
    name = header.get("student", "").strip() or path.stem
    return QuizFeedbackFile(path, name, canvas_id, [grades[n] for n in sorted(grades)], fudge_points), []


def _question_grade(
    heading: str, content: str, questions: dict[int, QuizQuestion], problems: list[str], file: str
) -> QuestionGrade | None:
    points = POINTS_HEADING.match(heading)
    numbered = _QUESTION.match(points["name"] if points else heading)
    known = ", ".join(str(n) for n in questions)
    if not numbered:
        problems.append(f"{file}: section '{heading}' is not a 'Question N: name (score/points)' section")
        return None
    question = questions.get(int(numbered["number"]))
    if question is None:
        problems.append(f"{file}: Question {numbered['number']} is not a Hand-graded question (those are {known})")
        return None
    what = f"Question {question.number}"
    if points is None:
        problems.append(f"{file}: {what} has no (score/{question.points:g}) at the end of its heading")
        return None
    possible = read_number(points["possible"], f"possible points for {what}", problems, file)
    if possible is not None and abs(possible - question.points) > 1e-6:
        problems.append(f"{file}: {what} is out of {possible:g}, but the quiz gives it {question.points:g}")
    if not points["earned"].strip():
        problems.append(f"{file}: {what} has no score; give it one, or delete the section to leave the question as it is")
        return None
    score = read_number(points["earned"], f"score for {what}", problems, file)
    if score is None:
        return None
    if not 0 <= score <= question.points:
        problems.append(f"{file}: {what} gives {format_score(score)}, outside 0-{question.points:g}")
    lead, subsections = _subsections(content)
    _check_criteria(lead, score, what, problems, file)
    use = USE_DRAFT
    for line in lead.splitlines():
        if found := _USE.match(line.strip()):
            use = found["use"].lower()
            if use not in (USE_EXISTING, USE_DRAFT):
                problems.append(f"{file}: {what} says 'Use: {found['use']}'; use '{USE_EXISTING}' or '{USE_DRAFT}'")
    return QuestionGrade(question, score, subsections.get(COMMENT_HEADING.lower(), ""), use)


def _subsections(content: str) -> tuple[str, dict[str, str]]:
    """A section's text before its first '###' heading, and each '###' part by its heading."""
    lead: list[str] = []
    parts: dict[str, list[str]] = {}
    current = lead
    for line in content.splitlines():
        if line.startswith("### "):
            current = parts.setdefault(line[4:].strip().lower(), [])
        else:
            current.append(line)
    return "\n".join(lead), {k: "\n".join(v).strip() for k, v in parts.items()}


def _check_criteria(lead: str, score: float, what: str, problems: list[str], file: str) -> None:
    """The Grading guide's criteria lines, if any: each within its points, and
    together adding up to the question's score."""
    total = 0.0
    found = False
    for line in lead.splitlines():
        criterion = _CRITERION.match(line.strip())
        if criterion is None:
            if line.strip().startswith(("- ", "* ")):
                problems.append(f"{file}: {what} has a line it can't read: '{line.strip()}'")
            continue
        found = True
        name = criterion["name"]
        earned = read_number(criterion["earned"], f"points for '{name}' in {what}", problems, file)
        possible = read_number(criterion["possible"], f"possible points for '{name}' in {what}", problems, file)
        if earned is None or possible is None:
            continue
        if not 0 <= earned <= possible:
            problems.append(f"{file}: '{name}' in {what} gives {format_score(earned)}, outside 0-{format_score(possible)}")
        total += earned
    if found and abs(total - score) > 1e-6:
        problems.append(f"{file}: {what} scores {format_score(score)} but its criteria add up to {format_score(total)}")


# --- planning and sending quiz grades ---------------------------------------


@dataclass(frozen=True)
class QuestionChange:
    grade: QuestionGrade
    old: QuestionNow | None  # the answer as Canvas holds it now

    @property
    def was(self) -> str:
        if self.old is None or not self.old.scored:
            return "new"
        return f"was {format_score(self.old.points)}"


@dataclass(frozen=True)
class PlannedQuizGrade:
    """One student's question scores and comments set against Canvas now."""

    name: str
    user_id: int
    quiz_submission_id: int
    attempt: int
    changes: list[QuestionChange]
    kept: list[QuestionGrade]  # questions whose existing score stays, as the file says
    released: bool  # posted: students see this submission's grade, or will the moment it has one
    fudge_points: float | None = None  # the file's fudge points, when they differ from Canvas's
    fudge_was: float = 0  # the fudge points Canvas holds now

    @property
    def changed(self) -> bool:
        return bool(self.changes) or self.fudge_points is not None

    @property
    def is_regrade(self) -> bool:
        return self.released and self.changed


def plan_quiz_upload(
    client: CanvasClient, course: Course, assignment: Assignment, root: Path
) -> list[PlannedQuizGrade]:
    """Every quiz Feedback file, checked against the quiz's Hand-graded
    questions and its submissions, set against what Canvas holds now. Raises
    GradeProblems listing every problem when any file is wrong."""
    folder = feedback_folder(root, course, assignment)
    paths = sorted(p for p in folder.glob("*.md") if not p.name.startswith(".")) if folder.is_dir() else []
    if not paths:
        raise LookupError(
            f"No Feedback files in {folder}. Run `canvas feedback {course.short_name} {assignment.id}` to start them."
        )
    questions = hand_graded_questions(client, course, assignment)
    problems: list[str] = []
    files: list[QuizFeedbackFile] = []
    for path in paths:
        found, file_problems = read_quiz_feedback_file(path, assignment, questions)
        problems += file_problems
        if found is not None:
            files.append(found)
    attempts = {a.submission.submitter.canvas_id: a for a in quiz_attempts(client, course, assignment)}
    quiz_submissions = {
        int(s["user_id"]): s
        for s in client.get_all(f"/courses/{course.id}/quizzes/{_quiz_id(assignment)}/submissions", key="quiz_submissions")
    }
    planned: list[PlannedQuizGrade] = []
    seen: dict[int, Path] = {}
    for f in files:
        if f.canvas_id in seen:
            problems.append(f"{f.path.name}: grades the same canvas_user_id {f.canvas_id} as {seen[f.canvas_id].name}")
            continue
        seen[f.canvas_id] = f.path
        attempt = attempts.get(f.canvas_id)
        quiz_submission = quiz_submissions.get(f.canvas_id)
        if attempt is None or quiz_submission is None:
            problems.append(f"{f.path.name}: canvas_user_id {f.canvas_id} has no submitted attempt at {assignment.name}")
            continue
        planned.append(_plan(f, attempt, quiz_submission))
    if problems:
        raise GradeProblems(problems)
    return planned


def _plan(f: QuizFeedbackFile, attempt: QuizAttempt, quiz_submission: dict[str, Any]) -> PlannedQuizGrade:
    changes: list[QuestionChange] = []
    kept: list[QuestionGrade] = []
    fudge_was = float(quiz_submission.get("fudge_points") or 0)
    for grade in f.grades:
        old = attempt.questions.get(grade.question.id)
        if old is not None and old.scored and grade.use == USE_EXISTING:
            kept.append(grade)
        elif old is None or not old.scored or old.points != grade.score or not _same_text(old.comment, grade.comment):
            changes.append(QuestionChange(grade, old))
    return PlannedQuizGrade(
        name=f.name,
        user_id=f.canvas_id,
        quiz_submission_id=int(quiz_submission["id"]),
        attempt=int(quiz_submission["attempt"]),
        changes=changes,
        kept=kept,
        released=attempt.raw.get("posted_at") is not None,  # posted: any score shows at once, even a first one
        fudge_points=f.fudge_points if f.fudge_points is not None and abs(f.fudge_points - fudge_was) > 1e-6 else None,
        fudge_was=fudge_was,
    )


def _same_text(a: str, b: str) -> bool:
    """Whether two comments say the same thing, however Canvas spaced or wrapped them."""
    return a.split() == b.split()


def send_quiz_grade(client: CanvasClient, course: Course, assignment: Assignment, planned: PlannedQuizGrade) -> None:
    """Each changed question's score and comment, and any changed fudge
    points, in one update to the student's quiz submission."""
    update: dict[str, Any] = {"attempt": planned.attempt}
    if planned.fudge_points is not None:
        update["fudge_points"] = planned.fudge_points
    if planned.changes:
        update["questions"] = {
            str(c.grade.question.id): {"score": c.grade.score, "comment": c.grade.comment.strip()}
            for c in planned.changes
        }
    client.put(
        f"/courses/{course.id}/quizzes/{_quiz_id(assignment)}/submissions/{planned.quiz_submission_id}",
        {"quiz_submissions": [update]},
    )


def _quiz_id(assignment: Assignment) -> int:
    if assignment.quiz_id is None:
        raise ValueError(f"{assignment.name} is not a quiz")
    return assignment.quiz_id
