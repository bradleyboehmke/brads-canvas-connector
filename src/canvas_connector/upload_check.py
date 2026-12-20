"""The Upload check: after a homework due date, score each quiz's notebook
upload questions. A file that opens as a Jupyter notebook with at least one
code cell earns the question's points; a wrong file scores zero and gets a comment
asking for the notebook within the Fix window; no file scores zero. The
sources gather each quiz from Canvas; this module plans what to do and renders
the report, without calling Canvas."""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from pathlib import PurePosixPath
from typing import Any

from canvas_connector.course_desk import SavedReport, report_fields, report_file
from canvas_connector.courses import EASTERN, Course, offering_key
from canvas_connector.digest import course_labels
from canvas_connector.eastern import day, day_time, stamp
from canvas_connector.roster import Student
from canvas_connector.wording import plural

POINT = "point"
ZERO_WITH_COMMENT = "zero_with_comment"
ZERO_NO_FILE = "zero_no_file"
FIX_ACCEPTED = "fix_accepted"
FIX_LATE = "fix_late"
FIX_BAD = "fix_bad"
AWAITING_FIX = "awaiting_fix"
WINDOW_CLOSED = "window_closed"  # no reply by the end of the Fix window: the zero stands
HELD_PART_B = "held_part_b"
HELD_IDENTICAL = "held_identical"
FIX_THANKS = "Got it, thanks!\nBrad"
FIX_WINDOW = timedelta(days=7)
CLOSED_SHOWN = timedelta(days=7)  # how long a closed window stays in the report
EMPTY = "is empty"  # a notebook with no cells
NO_CODE = "has no code cells"  # a notebook with only markdown or raw cells


@dataclass(frozen=True)
class UploadedFile:
    name: str
    data: bytes


@dataclass(frozen=True)
class Reply:
    """A comment on the student's submission: by Brad, the student or anyone."""

    author_id: int
    when: datetime
    text: str
    files: tuple[UploadedFile, ...] = ()


@dataclass(frozen=True)
class UploadQuestion:
    """A file-upload question: its Canvas id, number in the quiz, points and the lab week its text names."""

    id: int
    number: int
    points: float
    week: int | None


@dataclass(frozen=True)
class Answer:
    files: tuple[UploadedFile, ...]
    score: float | None  # None: nobody has scored it yet


@dataclass(frozen=True)
class Taker:
    """A student who submitted the quiz: their latest attempt's upload answers
    by question id (a question they skipped is missing) and their submission's comments."""

    student: Student
    quiz_submission_id: int
    attempt: int
    answers: dict[int, Answer]
    comments: tuple[Reply, ...] = ()


@dataclass(frozen=True)
class QuizRun:
    """One quiz in one Course, as the sources gathered it."""

    course: Course
    assignment_id: int
    quiz_id: int
    title: str
    questions: list[UploadQuestion]
    takers: list[Taker]
    section_due: datetime | None = None  # the latest per-section due date, when the quiz has no main one


@dataclass(frozen=True)
class Outcome:
    kind: str
    quiz: QuizRun
    taker: Taker
    question: UploadQuestion
    score: float | None = None  # the score to write, or None for none
    comment: str = ""  # the comment to add to the submission, or "" for none
    detail: str = ""
    notebook: UploadedFile | None = field(default=None, repr=False)  # the notebook earning a point


@dataclass
class UploadCheck:
    now: datetime
    courses: list[Course]
    quizzes: list[QuizRun]
    failed: list[tuple[Course, str]]  # Courses Canvas couldn't read, with the error
    outcomes: list[Outcome] = field(default_factory=list)
    write_errors: list[str] = field(default_factory=list)  # writes Canvas refused in an applied run
    unwritten: list[Outcome] = field(default_factory=list)  # outcomes whose score Canvas refused
    uncommented: list[Outcome] = field(default_factory=list)  # outcomes scored but whose comment Canvas refused


def read_notebook(data: bytes) -> dict[str, Any] | None:
    """The notebook in a file's bytes, or None when they aren't JSON with a cells list."""
    try:
        found = json.loads(data)
    except (ValueError, UnicodeDecodeError, RecursionError):
        return None
    return found if isinstance(found, dict) and isinstance(found.get("cells"), list) else None


def plan_check(
    quizzes: Sequence[QuizRun], me: int, now: datetime, failed: Sequence[tuple[Course, str]] = (),
    courses: Sequence[Course] | None = None,
) -> UploadCheck:
    """One outcome per student and upload question still to settle. ``me`` is
    Brad's Canvas user id, the author of the wrong-file comments. ``courses``
    are the Courses checked (by default, those of the quizzes and failures)."""
    if courses is None:
        courses = list({c.id: c for c in [*(q.course for q in quizzes), *(c for c, _ in failed)]}.values())
    check = UploadCheck(now, list(courses), list(quizzes), list(failed))
    for q in quizzes:
        for t in q.takers:
            used: set[tuple[int, int]] = set()  # reply files already given to a question, as (comment, file) positions
            thanked = False
            for question in sorted(q.questions, key=lambda x: x.number):
                found = _settle(q, t, question, me, now, used)
                if found is None:
                    continue
                if found.kind == FIX_ACCEPTED:
                    found = found if not thanked else replace(found, comment="")  # one thank-you per student
                    thanked = True
                check.outcomes.append(found)
    _hold_identical(check)
    return check


def _hold_identical(check: UploadCheck) -> None:
    """Hold every notebook earning a point whose cells match another's for the
    same question in the same Offering, naming the others in each. A notebook
    already scored counts as a match, so a group stays held until each member
    is scored."""
    groups: dict[tuple[Any, ...], list[tuple[str, int | None]]] = {}  # (who, outcome index, or None when scored)

    def key(q: QuizRun, question: UploadQuestion, file: UploadedFile) -> tuple[Any, ...]:
        return (offering_key(q.course), q.title, question.number, _cells(file))

    for q in check.quizzes:
        for t in q.takers:
            for question in q.questions:
                answer = t.answers.get(question.id)
                if answer is None or answer.score is None:
                    continue
                scored = next((f for f in answer.files if wrong_file(f) is None), None)
                if scored is not None:
                    groups.setdefault(key(q, question, scored), []).append((_label(q.course, t.student), None))
    for i, o in enumerate(check.outcomes):
        if o.kind == POINT and o.notebook is not None:
            groups.setdefault(key(o.quiz, o.question, o.notebook), []).append((_who(o), i))
    for members in groups.values():
        if len(members) < 2:
            continue
        for _name, index in members:
            if index is not None:
                others = ", ".join(w for w, m in members if m != index)
                check.outcomes[index] = replace(check.outcomes[index], kind=HELD_IDENTICAL, score=None,
                                                detail=f"same cells as {others}")


def _label(course: Course, student: Student) -> str:
    return f"{course.section or course.short_name} {student.name}"


def _who(o: Outcome) -> str:
    return _label(o.quiz.course, o.taker.student)


def _source(cell: Any) -> str:
    source = cell.get("source", "") if isinstance(cell, dict) else ""
    return ("".join(source) if isinstance(source, list) else str(source)).strip()


def _cells(file: UploadedFile) -> tuple[tuple[str, str], ...]:
    """Each cell's type and source, leaving out outputs and metadata."""
    found = read_notebook(file.data) or {"cells": []}
    return tuple((str(c.get("cell_type")) if isinstance(c, dict) else "", _source(c)) for c in found["cells"])


_PART_B = re.compile(r"^##\s*Part\s+B\b", re.IGNORECASE)
_SECTION = re.compile(r"^#{1,2}\s")  # a level-1 or level-2 heading ends Part B
_CHALLENGE = re.compile(r"^###\s+(.+?)\s*$")
_BLANK = re.compile(r"_{3,}")
HOMEWORK_MARKER = "📝 Homework question"  # how a lab marks a Part B challenge that's graded


def unfinished_part_b(file: UploadedFile) -> str | None:
    """Why the notebook's Part B isn't finished, or None when it is. Part B
    runs from its "## Part B" heading to the next level-1 or level-2 heading.
    When it marks challenges as homework questions ("📝 Homework question"),
    only their code cells are checked; otherwise every Part B code cell is.
    A cell is unfinished when it still has a ____ blank or holds only comments."""
    inside, found, challenge, n = False, False, "", 0
    marked: set[str] = set()
    cells: list[tuple[str, bool]] = []  # (challenge, unfinished) for each Part B code cell
    for kind, source in _cells(file):
        lines = source.splitlines()
        if kind == "markdown":
            for line in lines:
                if _PART_B.match(line):
                    inside, found = True, True
                elif inside and _SECTION.match(line):
                    inside = False
                elif inside and (heading := _CHALLENGE.match(line)):
                    challenge = heading.group(1)
            if inside and HOMEWORK_MARKER in source:
                marked.add(challenge)
            continue
        if not inside or kind != "code":
            continue
        n += 1
        written = [line for line in lines if line.strip() and not line.strip().startswith("#")]
        cells.append((challenge or f"cell {n}", not written or _BLANK.search(source) is not None))
    if not found:
        return "no Part B section found"
    checked = [(c, unfinished) for c, unfinished in cells if not marked or c in marked]
    open_ = list(dict.fromkeys(c for c, unfinished in checked if unfinished))
    return f"Part B unfinished: {', '.join(open_)}" if open_ else None


def _settle(
    q: QuizRun, t: Taker, question: UploadQuestion, me: int, now: datetime, used: set[tuple[int, int]]
) -> Outcome | None:
    answer = t.answers.get(question.id, Answer((), None))
    asked = next((c for c in t.comments if c.author_id == me and _asks_for_fix(c.text, question)), None)
    if asked is not None and answer.score in (None, 0):
        return _fix(q, t, question, asked, answer, now, used)
    if answer.score is not None:
        return None
    if not answer.files:
        return Outcome(ZERO_NO_FILE, q, t, question, 0)
    notebook = next((f for f in answer.files if wrong_file(f) is None), None)
    if notebook is not None:
        if (unfinished := unfinished_part_b(notebook)) is not None:
            return Outcome(HELD_PART_B, q, t, question, detail=f"{notebook.name}: {unfinished}")
        return Outcome(POINT, q, t, question, question.points, detail=notebook.name, notebook=notebook)
    problem = wrong_file(answer.files[0])
    assert problem is not None
    comment = wrong_file_comment(t.student, q, question, answer.files[0].name, problem, now)
    return Outcome(ZERO_WITH_COMMENT, q, t, question, 0, comment, f"{answer.files[0].name} {problem.split(',')[0]}")


def _asks_for_fix(text: str, question: UploadQuestion) -> bool:
    """Whether a comment is this routine's wrong-file comment for the question.
    The comment sits on this quiz's own submission, so the quiz's title isn't
    matched: renaming the quiz after commenting doesn't lose it."""
    return re.search(rf"For question {question.number} on the [^\n]*,", text) is not None and "Reply to this comment with" in text


def _fix(
    q: QuizRun, t: Taker, question: UploadQuestion, asked: Reply, answer: Answer, now: datetime,
    used: set[tuple[int, int]],
) -> Outcome | None:
    """A wrong-file question after its comment: what the student's replies with
    files add up to. Each notebook in a reply fixes one question, in question order."""
    deadline = reply_by(asked.when)
    missing_zero = 0.0 if answer.score is None else None  # the zero to write, if it never reached Canvas
    replies = [(n, c) for n, c in enumerate(t.comments) if c.author_id == t.student.id and c.when > asked.when and c.files]
    good = [((n, m), c, f) for n, c in replies for m, f in enumerate(c.files)
            if wrong_file(f) is None and (n, m) not in used]
    on_time = [(at, c, f) for at, c, f in good if c.when <= deadline]
    if on_time:
        at, c, f = on_time[0]
        used.add(at)
        if (unfinished := unfinished_part_b(f)) is not None:
            return Outcome(HELD_PART_B, q, t, question, missing_zero, detail=f"fix {f.name}, sent {day_time(c.when)}: {unfinished}")
        return Outcome(FIX_ACCEPTED, q, t, question, question.points, FIX_THANKS, f"{f.name}, sent {day_time(c.when)}")
    if good:
        _at, c, f = good[0]
        return Outcome(FIX_LATE, q, t, question, missing_zero, detail=f"{f.name}, sent {day_time(c.when)}; reply-by was {day(deadline)}")
    wrong = [c for _n, c in replies if all(wrong_file(f) is not None for f in c.files)]
    if wrong:
        last = wrong[-1]
        names = ", ".join(f.name for f in last.files)
        return Outcome(FIX_BAD, q, t, question, missing_zero, detail=f"{names}, sent {day_time(last.when)}: still not a notebook")
    if now <= deadline:
        return Outcome(AWAITING_FIX, q, t, question, missing_zero, detail=f"reply by {day(deadline)}")
    if missing_zero is not None:
        return Outcome(ZERO_WITH_COMMENT, q, t, question, 0, detail="commented earlier")
    if now <= deadline + CLOSED_SHOWN:
        return Outcome(WINDOW_CLOSED, q, t, question, detail=f"no reply by {day(deadline)}; the zero stands")
    return None




# --- wrong files ---


def wrong_file(file: UploadedFile) -> str | None:
    """What's wrong with a file as a notebook, worded to follow "the file you
    uploaded (name) ...", or None when it's a notebook with at least one code cell."""
    found = read_notebook(file.data)
    if found is not None:
        if not found["cells"]:
            return EMPTY
        code = any(isinstance(c, dict) and c.get("cell_type") == "code" for c in found["cells"])
        return None if code else NO_CODE
    if file.name.lower().endswith(".ipynb") or file.data.lstrip()[:1] == b"{":
        return "won't open as a notebook"
    return f"is {_kind(file)}, not the .ipynb notebook the question asked for"


def _kind(file: UploadedFile) -> str:
    head = file.data[:512].lstrip().lower()
    if head.startswith(b"%pdf"):
        return "a PDF"
    if head.startswith((b"<!doctype html", b"<html")):
        return "an HTML file"
    suffix = PurePosixPath(file.name).suffix.lower()
    return _KINDS.get(suffix, f"a {suffix} file" if suffix else "a file with no extension")


_KINDS = {".html": "an HTML file", ".htm": "an HTML file", ".pdf": "a PDF", ".py": "a .py file",
          ".docx": "a Word document", ".doc": "a Word document", ".zip": "a zip file"}


def first_name(student: Student) -> str:
    _last, comma, first = student.sortable_name.partition(",")
    return first.strip() if comma and first.strip() else student.name.split()[0]


def reply_by(commented: datetime) -> datetime:
    """The last moment of the Fix window: the end of the day, Eastern, 7 days after the comment."""
    last = (commented.astimezone(EASTERN) + FIX_WINDOW).date()
    return datetime(last.year, last.month, last.day, 23, 59, 59, tzinfo=EASTERN)


def wrong_file_comment(
    student: Student, quiz: QuizRun, question: UploadQuestion, file_name: str, problem: str, now: datetime
) -> str:
    deadline = reply_by(now)
    lab = f"Week {question.week} Lab notebook" if question.week is not None else "lab notebook"
    noun = "notebook" if problem in (EMPTY, NO_CODE) else "file"
    return (
        f"Hi {first_name(student)},\n\n"
        f"For question {question.number} on the {quiz.title}, the {noun} you uploaded ({file_name}) {problem}, "
        "so that question is a zero for now.\n\n"
        f"Reply to this comment with your {lab} (.ipynb) attached by {deadline:%A, %B} {deadline.day}, "
        "and I'll give you the point.\n\n"
        "Thanks,\nBrad"
    )


# --- the report ---

LABELS = {  # each outcome's line in the report, in report order; True: one line per student
    POINT: ("Point", False),
    ZERO_WITH_COMMENT: ("Zero, wrong file", True),
    ZERO_NO_FILE: ("Zero, no file", False),
    HELD_PART_B: ("Held, Part B unfinished", True),
    HELD_IDENTICAL: ("Held, identical notebooks", True),
    FIX_ACCEPTED: ("Fix accepted", True),
    FIX_LATE: ("Fix sent after the window", True),
    FIX_BAD: ("Fix still the wrong file", True),
    AWAITING_FIX: ("Waiting for a fix", True),
    WINDOW_CLOSED: ("Fix window closed, no reply", True),
}


def _points(points: float) -> str:
    return f"{points:g} pt" if points == 1 else f"{points:g} pts"


def _question_lines(found: list[Outcome], number: int) -> list[str]:
    q = found[0].question
    lab = f": Week {q.week} Lab" if q.week is not None else ""
    lines = [f"### Question {number}{lab} ({_points(q.points)})", ""]
    for kind, (label, each) in LABELS.items():
        mine = [o for o in found if o.kind == kind]
        if not mine:
            continue
        if each:
            lines += [f"- {label} ({len(mine)}):", *(f"  - {_who(o)}: {o.detail}" for o in mine)]
        else:
            lines.append(f"- {label} ({len(mine)}): {', '.join(_who(o) for o in mine)}")
    return lines + [""]


def render_markdown(check: UploadCheck, applied: bool) -> str:
    labels = course_labels(check.courses)
    out = [f"# Upload check, {stamp(check.now)}", ""]
    out += ["Applied: the scores and comments below were written to Canvas." if applied else
            "Preview: nothing was written to Canvas. Run `canvas upload-check --apply` to write the scores and comments below.",
            "", f"Courses: {', '.join(labels[c.id] for c in check.courses) or 'none'}.", ""]
    groups: dict[tuple[Any, ...], list[Outcome]] = {}
    for o in check.outcomes:
        groups.setdefault((offering_key(o.quiz.course), o.quiz.title), []).append(o)
    if not groups:
        out += ["No upload questions to score.", ""]
    for found in groups.values():
        course = found[0].quiz.course
        dates = [o.quiz.section_due for o in found if o.quiz.section_due is not None]
        due = f" (section due dates, the latest {day(max(dates))})" if dates else ""
        out += [f"## {course.offering or course.short_name}: {found[0].quiz.title}{due}", ""]
        for number in dict.fromkeys(o.question.number for o in found):
            out += _question_lines([o for o in found if o.question.number == number], number)
    commented = [o for o in check.outcomes if o.comment]
    if commented:
        out += ["## Comments", ""]
        for o in commented:
            out += [f"### {_who(o)}: {o.quiz.title}, question {o.question.number}", "", o.comment, ""]
    if check.write_errors:
        out += ["## Writes that failed", "", *(f"- {e}" for e in check.write_errors), ""]
    if check.failed:
        out += ["## Not checked", "", *(f"- {labels[c.id]}: {error}" for c, error in check.failed), ""]
    return "\n".join(out).rstrip() + "\n"


def report_name(now: datetime, partial: bool) -> str:
    return report_file(f"{now.astimezone(EASTERN):%Y-%m-%d-%H%M}", partial)


def render_json(check: UploadCheck, applied: bool, saved: SavedReport | None = None, partial: bool = False) -> str:
    labels = course_labels(check.courses)
    return json.dumps({
        **report_fields(saved, partial),
        "applied": applied,
        "now": check.now.isoformat(),
        "courses": [labels[c.id] for c in check.courses],
        "outcomes": [{
            "course": labels.get(o.quiz.course.id, o.quiz.course.short_name), "quiz": o.quiz.title,
            "assignment_id": o.quiz.assignment_id, "question": o.question.number,
            "student": o.taker.student.name, "user_id": o.taker.student.id, "kind": o.kind, "score": o.score,
            "detail": o.detail, "comment": o.comment,
        } for o in check.outcomes],
        "not_checked": [{"course": labels[c.id], "error": error} for c, error in check.failed],
        "markdown": render_markdown(check, applied),
    }, indent=2)


# --- the change log ---


def change_log_lines(check: UploadCheck, course: Course) -> list[str]:
    """One change-log line per quiz in the Course that an applied run changed,
    counting only what reached Canvas, e.g. ``- Week 2 Homework Quiz (quiz 6122825):
    3 points, 1 zero for a wrong file (commented)``."""
    lines = []
    for run in (r for r in check.quizzes if r.course.id == course.id):
        done = [o for o in check.outcomes if o.quiz is run and (o.score is not None or o.comment)
                and not any(o is u for u in check.unwritten)]
        if not done:
            continue
        points = sum(1 for o in done if o.kind != FIX_ACCEPTED and o.score)
        wrong = [o for o in done if o.score == 0 and o.kind != ZERO_NO_FILE]
        commented = sum(1 for o in wrong if o.comment and not any(o is u for u in check.uncommented))
        parts = [plural(points, "point")] if points else []
        if wrong:
            said = "commented" if commented == len(wrong) else f"{commented} commented"
            parts.append(f"{plural(len(wrong), 'zero')} for a wrong file ({said})")
        no_file = sum(1 for o in done if o.kind == ZERO_NO_FILE)
        if no_file:
            parts.append(f"{plural(no_file, 'zero')} for no file")
        fixed = sum(1 for o in done if o.kind == FIX_ACCEPTED)
        if fixed:
            parts.append(f"{plural(fixed, 'fix', 'fixes')} accepted (point given, thanked)")
        lines.append(f"- {run.title} (quiz {run.quiz_id}): {', '.join(parts)}")
    return lines
