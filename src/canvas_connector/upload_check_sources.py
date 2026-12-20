"""The Upload check's sources: each due quiz's notebook upload questions and
answers, read from Canvas. The writes an applied run makes are in upload_check_apply."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from canvas_connector.client import CanvasClient
from canvas_connector.courses import Course
from canvas_connector.digest_sources import parse_time
from canvas_connector.notebooks import TEST_STUDENT
from canvas_connector.quiz_answers import is_scored, plain
from canvas_connector.roster import Student
from canvas_connector.submissions import latest_attempt
from canvas_connector.upload_check import (
    Answer,
    QuizRun,
    Reply,
    Taker,
    UploadedFile,
    UploadQuestion,
)

_WEEK_LAB = re.compile(r"\bWeek\s+(\d+)\s+Lab\b", re.IGNORECASE)


def gather_course(
    client: CanvasClient, course: Course, me: int, now: datetime, quiz: str | None = None
) -> list[QuizRun]:
    """Every published quiz in the Course past its due date with a notebook
    upload question (only those matching ``quiz``, when given), with each
    submitted attempt's upload answers. Raises CanvasError when Canvas can't be read."""
    runs = []
    for raw in client.get_all(f"/courses/{course.id}/quizzes"):
        if not raw.get("published") or not raw.get("assignment_id") or (quiz is not None and not _matches(raw, quiz)):
            continue
        due = _due(client, course, raw)
        if due is None or due > now:
            continue
        questions = _upload_questions(client, course, int(raw["id"]))
        if questions:
            runs.append(QuizRun(course, int(raw["assignment_id"]), int(raw["id"]), str(raw.get("title") or "").strip(),
                                questions, _takers(client, course, raw, questions, me),
                                section_due=None if raw.get("due_at") else due))
    return runs


def _due(client: CanvasClient, course: Course, raw: dict[str, Any]) -> datetime | None:
    """The quiz's due date or, when it has only per-section ones, the latest of
    those, so every student is past due before anything is scored. None when
    some student has no due date: a section without one, or everyone else when
    the quiz isn't limited to its sections."""
    if raw.get("due_at"):
        return parse_time(raw["due_at"])
    if not raw.get("only_visible_to_overrides"):
        return None
    overrides = client.get_all(f"/courses/{course.id}/assignments/{raw['assignment_id']}/overrides")
    dates = [parse_time(o["due_at"]) for o in overrides if o.get("due_at")]
    return max(dates) if dates and len(dates) == len(overrides) else None


def _matches(raw: dict[str, Any], quiz: str) -> bool:
    """A quiz by Canvas quiz or assignment id, or by whole words of its title ("Week 1" is not "Week 10")."""
    ref = quiz.strip()
    if ref in (str(raw["id"]), str(raw.get("assignment_id"))):
        return True
    return re.search(rf"(?<!\w){re.escape(ref)}(?!\w)", str(raw.get("title") or ""), re.IGNORECASE) is not None


def _upload_questions(client: CanvasClient, course: Course, quiz_id: int) -> list[UploadQuestion]:
    found = []
    # Canvas numbers every question but text-only ones, which are just text between questions
    numbered = [q for q in client.get_all(f"/courses/{course.id}/quizzes/{quiz_id}/questions")
                if q.get("question_type") != "text_only_question"]
    for number, q in enumerate(numbered, start=1):
        if q.get("question_type") != "file_upload_question":
            continue
        week = _WEEK_LAB.search(plain(str(q.get("question_text") or "")))
        n = int(week.group(1)) if week else None
        found.append(UploadQuestion(int(q["id"]), number, float(q.get("points_possible") or 0), n))
    return found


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
    return _downloaded(client, client.get(f"/files/{file_id}"))


def _downloaded(client: CanvasClient, file: dict[str, Any]) -> UploadedFile:
    """A Canvas file (from /files or a comment's attachments) with its bytes."""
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
            files = tuple(_downloaded(client, a) for a in c.get("attachments") or [])
        replies.append(Reply(author, parse_time(c["created_at"]), str(c.get("comment") or ""), files))
    return tuple(replies)
