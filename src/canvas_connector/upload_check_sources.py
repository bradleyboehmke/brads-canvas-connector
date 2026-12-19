"""The Upload check's sources: each due quiz's notebook upload questions and
answers read from Canvas, the starter notebooks read from the Course repos,
and the writes an applied run makes."""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path
from typing import Any

from canvas_connector.client import CanvasClient, CanvasError
from canvas_connector.courses import EASTERN, Course
from canvas_connector.digest_sources import parse_time
from canvas_connector.notebooks import TEST_STUDENT
from canvas_connector.quiz_answers import is_scored, plain
from canvas_connector.roster import Student
from canvas_connector.submissions import DATA_DIR_VAR, course_folder, latest_attempt
from canvas_connector.upload_check import (
    FIX_ACCEPTED,
    ZERO_NO_FILE,
    Answer,
    Outcome,
    QuizRun,
    Reply,
    Taker,
    UploadCheck,
    UploadedFile,
    UploadQuestion,
    code_cells,
)

REPOS_VAR = "CANVAS_REPOS_DIR"  # the folder holding the Course repos, such as uc-bana-4080
_WEEK_LAB = re.compile(r"\bWeek\s+(\d+)\s+Lab\b", re.IGNORECASE)
_OFFERING = re.compile(r"^([a-z]+)(\d+)$")


def gather_course(
    client: CanvasClient, course: Course, me: int, now: datetime, repos: Path | None, quiz: str | None = None
) -> list[QuizRun]:
    """Every published quiz in the Course past its due date with a notebook
    upload question (only those matching ``quiz``, when given), with each
    submitted attempt's upload answers. Raises CanvasError when Canvas can't be read."""
    runs = []
    for raw in client.get_all(f"/courses/{course.id}/quizzes"):
        if not raw.get("published") or not raw.get("due_at") or parse_time(raw["due_at"]) > now:
            continue
        if not raw.get("assignment_id") or (quiz is not None and not _matches(raw, quiz)):
            continue
        questions = _upload_questions(client, course, int(raw["id"]), repos)
        if questions:
            runs.append(QuizRun(course, int(raw["assignment_id"]), int(raw["id"]), str(raw.get("title") or "").strip(),
                                questions, _takers(client, course, raw, questions, me)))
    return runs


def _matches(raw: dict[str, Any], quiz: str) -> bool:
    """A quiz by Canvas quiz or assignment id, or by whole words of its title ("Week 1" is not "Week 10")."""
    ref = quiz.strip()
    if ref in (str(raw["id"]), str(raw.get("assignment_id"))):
        return True
    return re.search(rf"(?<!\w){re.escape(ref)}(?!\w)", str(raw.get("title") or ""), re.IGNORECASE) is not None


def _upload_questions(client: CanvasClient, course: Course, quiz_id: int, repos: Path | None) -> list[UploadQuestion]:
    found = []
    # Canvas numbers every question but text-only ones, which are just text between questions
    numbered = [q for q in client.get_all(f"/courses/{course.id}/quizzes/{quiz_id}/questions")
                if q.get("question_type") != "text_only_question"]
    for number, q in enumerate(numbered, start=1):
        if q.get("question_type") != "file_upload_question":
            continue
        week = _WEEK_LAB.search(plain(str(q.get("question_text") or "")))
        n = int(week.group(1)) if week else None
        starter, note = find_starter(course, n, repos)
        found.append(UploadQuestion(int(q["id"]), number, float(q.get("points_possible") or 0), n, starter, note))
    return found


def find_starter(course: Course, week: int | None, repos: Path | None) -> tuple[tuple[str, ...] | None, str]:
    """The code cells of the week's starter notebook (labs/lab-0N-*.ipynb in
    the Offering's Course repo), or None with why the starter check is skipped."""
    if week is None:
        return None, "the question names no Week N Lab"
    if repos is None:
        return None, f"{REPOS_VAR} is not set"
    named = _OFFERING.match(course.offering or "")
    if named is None:
        return None, f"no Course repo for {course.short_name}"
    repo = f"uc-{named.group(1)}-{named.group(2)}"
    pattern = f"lab-{week:02d}-*.ipynb"
    found = sorted((repos / repo / "labs").glob(pattern))
    if len(found) != 1:
        count = f"{len(found)} lab-{week:02d} notebooks" if found else f"no lab-{week:02d} notebook"
        return None, f"{count} in {repo}/labs"
    code = code_cells(found[0].read_bytes())
    return (code, "") if code is not None else (None, f"{repo}/labs/{found[0].name} won't open as a notebook")


def _takers(
    client: CanvasClient, course: Course, quiz: dict[str, Any], questions: list[UploadQuestion], me: int
) -> list[Taker]:
    raw = client.get_all(
        f"/courses/{course.id}/assignments/{quiz['assignment_id']}/submissions",
        {"include[]": ["user", "submission_history", "submission_comments"]},
    )
    submitted = [r for r in raw if r.get("submitted_at") and (r.get("user") or {}).get("sortable_name") != TEST_STUDENT]
    if not submitted:
        return []
    attempts = {
        int(s["user_id"]): s
        for s in client.get_all(f"/courses/{course.id}/quizzes/{quiz['id']}/submissions", key="quiz_submissions")
    }
    ids = {q.id for q in questions}
    answered = {int(r["user_id"]): [a for a in latest_attempt(r).get("submission_data") or [] if int(a["question_id"]) in ids]
                for r in submitted}
    # Scored notebooks are read only when some upload is still open, to match it against them
    anything_open = any(not is_scored(a) for found in answered.values() for a in found) or any(
        len(answered[int(r["user_id"])]) < len(ids) for r in submitted)
    takers = []
    for r in submitted:
        uid = int(r["user_id"])
        if uid not in attempts:
            continue
        user = r.get("user") or {}
        name = str(user.get("name") or f"Student {uid}")
        answers = {}
        for a in answered[uid]:
            scored = is_scored(a)
            files = tuple(_answer_file(client, f) for f in a.get("attachment_ids") or []) if anything_open or not scored else ()
            answers[int(a["question_id"])] = Answer(files, float(a.get("points") or 0) if scored else None)
        takers.append(Taker(Student(uid, name, str(user.get("sortable_name") or name)), int(attempts[uid]["id"]),
                            int(attempts[uid]["attempt"]), answers, _comments(client, r, uid, me)))
    return takers


def _answer_file(client: CanvasClient, file_id: Any) -> UploadedFile:
    file = client.get(f"/files/{file_id}")
    return UploadedFile(str(file.get("display_name") or file.get("filename") or ""), client.download(str(file["url"])))


def _comments(client: CanvasClient, raw: dict[str, Any], uid: int, me: int) -> tuple[Reply, ...]:
    """The submission's comments. The student's attachments are read only once
    Brad has commented, since only a reply to his comment can be a fix."""
    comments = raw.get("submission_comments") or []
    brad_commented = any(int(c.get("author_id") or 0) == me for c in comments)
    replies = []
    for c in comments:
        author = int(c.get("author_id") or 0)
        files: tuple[UploadedFile, ...] = ()
        if brad_commented and author == uid:
            files = tuple(UploadedFile(str(a.get("display_name") or a.get("filename") or ""), client.download(str(a["url"])))
                          for a in c.get("attachments") or [])
        replies.append(Reply(author, parse_time(c["created_at"]), str(c.get("comment") or ""), files))
    return tuple(replies)


# --- applying the plan ---


def apply_check(client: CanvasClient, check: UploadCheck) -> None:
    """Write each student's planned scores (one update per quiz submission),
    then their comments; a comment goes only once its zero is in Canvas. A
    write Canvas refuses is noted in the check's write_errors, and in
    unwritten or uncommented, and the rest still go through."""
    by_taker: dict[tuple[int, int, int], list[Outcome]] = {}
    for o in check.outcomes:
        if o.score is not None or o.comment:
            by_taker.setdefault((o.quiz.course.id, o.quiz.quiz_id, o.taker.student.id), []).append(o)
    for found in by_taker.values():
        first = found[0]
        where = f"{first.quiz.course.short_name} {first.taker.student.name}, {first.quiz.title}"
        scores = {str(o.question.id): {"score": o.score} for o in found if o.score is not None}
        try:
            if scores:
                client.put(f"/courses/{first.quiz.course.id}/quizzes/{first.quiz.quiz_id}/submissions/{first.taker.quiz_submission_id}",
                           {"quiz_submissions": [{"attempt": first.taker.attempt, "questions": scores}]})
        except CanvasError as exc:
            check.write_errors.append(f"{where}: {exc}")
            check.unwritten += found
            continue
        for o in (o for o in found if o.comment):
            try:
                client.put(f"/courses/{o.quiz.course.id}/assignments/{o.quiz.assignment_id}/submissions/{o.taker.student.id}",
                           {"comment": {"text_comment": o.comment}})
            except CanvasError as exc:
                check.write_errors.append(f"{where}: comment not added: {exc}")
                check.uncommented.append(o)


def _count(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def log_changes(environ: Mapping[str, str], check: UploadCheck, report: str) -> list[Path]:
    """Add an entry to each changed Course's change log under CANVAS_DATA_DIR,
    one line per quiz. Returns the logs written; none when the folder isn't set."""
    if not environ.get(DATA_DIR_VAR, "").strip():
        return []
    root = Path(environ[DATA_DIR_VAR]).expanduser()
    written = []
    for course in check.courses:
        lines = []
        for run in (r for r in check.quizzes if r.course.id == course.id):
            done = [o for o in check.outcomes if o.quiz is run and (o.score is not None or o.comment)
                    and not any(o is u for u in check.unwritten)]
            if not done:
                continue
            points = sum(1 for o in done if o.kind != FIX_ACCEPTED and o.score)
            wrong = [o for o in done if o.score == 0 and o.kind != ZERO_NO_FILE]
            commented = sum(1 for o in wrong if o.comment and not any(o is u for u in check.uncommented))
            parts = [_count(points, "point", "points")] if points else []
            if wrong:
                said = "commented" if commented == len(wrong) else f"{commented} commented"
                parts.append(f"{_count(len(wrong), 'zero', 'zeros')} for a wrong file ({said})")
            no_file = sum(1 for o in done if o.kind == ZERO_NO_FILE)
            if no_file:
                parts.append(f"{_count(no_file, 'zero', 'zeros')} for no file")
            fixed = sum(1 for o in done if o.kind == FIX_ACCEPTED)
            if fixed:
                parts.append(f"{_count(fixed, 'fix', 'fixes')} accepted (point given, thanked)")
            lines.append(f"- {run.title} (quiz {run.quiz_id}): {', '.join(parts)}")
        if not lines:
            continue
        path = course_folder(root, course) / "course-log" / "CHANGELOG.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        header = "" if path.exists() else f"# {course.qualified_name} course change log\n"
        today = check.now.astimezone(EASTERN).date().isoformat()
        entry = (f"\n## {today}: Upload check\n\n"
                 "**Why:** scored the homework notebook upload questions after the due date with "
                 f"`canvas upload-check --apply`, after Brad saw the preview. Report: {report}.\n\n" + "\n".join(lines) + "\n")
        with path.open("a", encoding="utf-8") as log:
            log.write(header + entry)
        written.append(path)
    return written


def repos_folder(environ: Mapping[str, str]) -> Path | None:
    raw = environ.get(REPOS_VAR, "").strip()
    return Path(raw).expanduser() if raw else None

