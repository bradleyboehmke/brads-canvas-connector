"""Submissions: download the latest submission for an assignment into the
Student data folder, laid out as Term / Course / assignment.

Each student (or group, on a group assignment) gets a folder under
``submissions/`` holding the files they submitted and a ``submission.md``
labeling who submitted what, when.
"""

from __future__ import annotations

import shutil
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime, tzinfo
from pathlib import Path
from typing import Any

from canvas_connector.assignments import Assignment
from canvas_connector.client import CanvasClient, ConfigError
from canvas_connector.courses import Course, slug
from canvas_connector.quiz_answers import render_answers
from canvas_connector.roster import Student

DATA_DIR_VAR = "CANVAS_DATA_DIR"
QUIZ_ANSWERS_FILE = "quiz-answers.md"


@dataclass(frozen=True)
class Attachment:
    name: str
    url: str


@dataclass(frozen=True)
class Submitter:
    """Who a submission belongs to: one student, or a group and its members."""

    name: str
    members: list[Student]
    group_id: int | None = None
    folder: str = ""  # its folder under submissions/, unique within the assignment

    @property
    def canvas_id(self) -> int:
        return self.group_id if self.group_id is not None else self.members[0].id

    def describe(self) -> str:
        if self.group_id is None:
            return _member(self.members[0])
        return f"{self.name} (Canvas group id {self.group_id}): {'; '.join(_member(m) for m in self.members)}"

    def id_lines(self) -> list[str]:
        if self.group_id is None:
            return [f"- Canvas user id: {self.members[0].id}"]
        return [f"- Canvas group id: {self.group_id}", f"- Members: {'; '.join(_member(m) for m in self.members)}"]


@dataclass(frozen=True)
class Post:
    posted_at: datetime | None
    message: str  # as Canvas's HTML
    is_reply: bool


@dataclass(frozen=True)
class Comment:
    author: str
    posted_at: datetime | None
    text: str


@dataclass(frozen=True)
class Submission:
    """One student's or group's latest attempt."""

    submitter: Submitter
    submitted_at: datetime | None
    late: bool
    attempt: int | None
    files: list[Attachment] = field(default_factory=list)
    text: str | None = None  # a text entry, as Canvas's HTML
    link: str | None = None
    media: str | None = None  # a media recording: its name, kind and link
    posts: list[Post] = field(default_factory=list)  # a graded discussion's posts
    comments: list[Comment] = field(default_factory=list)
    quiz_answers: str | None = None  # a quiz attempt's answers, as Markdown


@dataclass(frozen=True)
class SavedSubmissions:
    folder: Path
    saved: list[Submission]
    missing: list[Submission]


def student_data_folder(environ: Mapping[str, str]) -> Path:
    """The Student data folder, from the CANVAS_DATA_DIR environment variable."""
    raw = environ.get(DATA_DIR_VAR, "").strip()
    if not raw:
        raise ConfigError(
            f"{DATA_DIR_VAR} is not set. Export the Student data folder, a folder outside every repo, "
            f"e.g. {DATA_DIR_VAR}=~/canvas-data"
        )
    folder = Path(raw).expanduser().resolve()
    refuse_inside_repo(folder)
    return folder


class InsideRepoError(ValueError):
    """Student data was headed into a git repository, where it could be committed."""


def refuse_inside_repo(folder: Path) -> None:
    """Refuse a folder that is, or would be, inside a git working tree (ADR 0001)."""
    for parent in [folder, *folder.parents]:
        if (parent / ".git").exists():
            raise InsideRepoError(
                f"Student data can't be saved in {folder}: {folder} is inside the git repository at {parent}. "
                f"Set {DATA_DIR_VAR} to a folder outside every repo."
            )


def course_folder(root: Path, course: Course) -> Path:
    return root / (course.term or "sandbox") / course.qualified_name


def assignment_folder(root: Path, course: Course, assignment: Assignment) -> Path:
    return course_folder(root, course) / slug(assignment.name)


def download_submissions(
    client: CanvasClient, course: Course, assignment: Assignment, root: Path, now: datetime
) -> SavedSubmissions:
    """Save each student's latest submission and an index of who submitted
    and who is missing. ``now`` stamps the index and sets the time zone."""
    folder = assignment_folder(root, course, assignment)
    found = list_submissions(client, course, assignment, now.tzinfo)
    result = SavedSubmissions(
        folder,
        saved=[s for s in found if s.submitted_at is not None],
        missing=[s for s in found if s.submitted_at is None],
    )
    for submission in result.saved:
        _save(client, folder / "submissions", submission, assignment)
    (folder / "submissions.md").write_text(_index(result, course, assignment, now), encoding="utf-8")
    return result


def list_submissions(
    client: CanvasClient, course: Course, assignment: Assignment, zone: tzinfo | None
) -> list[Submission]:
    """Each student's or group's latest submission, submitted or not, in name
    order, each with its folder name under ``submissions/``."""
    include = ["user", "group", "submission_comments"]
    if assignment.quiz_id is not None:
        include.append("submission_history")
    raw = client.get_all(f"/courses/{course.id}/assignments/{assignment.id}/submissions", {"include[]": include})
    if assignment.quiz_id is not None:
        raw = _with_quiz_attempts(client, course, assignment, assignment.quiz_id, raw)
    return parse_submissions(raw, zone, by_group=assignment.graded_as_group)


def parse_submissions(raw: list[dict[str, Any]], zone: tzinfo | None, by_group: bool) -> list[Submission]:
    """Canvas's submissions, one per student or group, in name order, each with
    its folder name under ``submissions/``."""
    return _with_folders(
        sorted(
            _one_per_submitter(raw, zone, by_group=by_group),
            key=lambda s: (s.submitter.name.lower(), s.submitter.canvas_id),
        )
    )


def _with_quiz_attempts(
    client: CanvasClient, course: Course, assignment: Assignment, quiz_id: int, raw: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Each quiz submission with its latest attempt read in: the files it
    uploaded as answers added to its attachments, named for their question's
    number, and its answers rendered for ``quiz-answers.md``. Canvas keeps
    both on the attempt, not on the submission."""
    questions = client.get_all(f"/courses/{course.id}/quizzes/{quiz_id}/questions")
    number = {int(q["id"]): n for n, q in enumerate(questions, start=1)}
    with_attempts: list[dict[str, Any]] = []
    for r in raw:
        answers = latest_attempt(r).get("submission_data") or []
        files: list[dict[str, Any]] = []
        uploads: dict[int, list[str]] = {}
        for answer in answers:
            question_id = int(answer["question_id"])
            for file_id in answer.get("attachment_ids") or []:
                file = client.get(f"/files/{file_id}")
                name = f"question-{number.get(question_id, question_id)}-{file.get('display_name') or file.get('filename') or ''}"
                files.append({**file, "display_name": name})
                uploads.setdefault(question_id, []).append(name)
        rendered = (
            render_answers(questions, answers, uploads, r.get("attempt"), r.get("score"), assignment.points_possible)
            if answers
            else None
        )
        with_attempts.append({**r, "attachments": [*(r.get("attachments") or []), *files], QUIZ_ANSWERS: rendered})
    return with_attempts


QUIZ_ANSWERS = "connector_quiz_answers"  # our key on a raw submission: never one Canvas sends


def latest_attempt(raw: dict[str, Any]) -> dict[str, Any]:
    """A quiz submission's latest attempt, from its submission history."""
    history: list[dict[str, Any]] = raw.get("submission_history") or []
    current = [h for h in history if h.get("attempt") == raw.get("attempt")]
    return (current or history or [{}])[-1]


def _index(result: SavedSubmissions, course: Course, assignment: Assignment, now: datetime) -> str:
    lines = [
        f"# {assignment.name} in {course.qualified_name}",
        "",
        f"Downloaded {format_time(now)}: {len(result.saved)} submitted, {len(result.missing)} missing.",
        "",
        "## Submitted",
        "",
        "| Submitted by | When | Late | Folder | Link |",
        "| --- | --- | --- | --- | --- |",
        *(
            f"| {s.submitter.name} | {format_time(s.submitted_at)} | {'yes' if s.late else 'no'} "
            f"| [{s.submitter.folder}](submissions/{s.submitter.folder}/submission.md) | {s.link or ''} |"
            for s in result.saved
        ),
        "",
        "## Missing",
        "",
        *(f"- {s.submitter.describe()}" for s in result.missing),
    ]
    if not result.missing:
        lines.append("None.")
    return "\n".join(lines) + "\n"


def _one_per_submitter(raw: list[dict[str, Any]], zone: tzinfo | None, by_group: bool) -> list[Submission]:
    """Each student's submission, or on a group assignment one per group:
    Canvas gives every member a copy of the group's submission."""
    submissions: list[Submission] = []
    groups: dict[int, list[dict[str, Any]]] = {}
    for r in raw:
        group = r.get("group") or {}
        if by_group and group.get("id") is not None:
            groups.setdefault(int(group["id"]), []).append(r)
        else:
            submissions.append(_parse(r, Submitter(_student(r).sortable_name, [_student(r)]), zone))
    for group_id, copies in groups.items():
        members = sorted((_student(r) for r in copies), key=lambda m: (m.sortable_name.lower(), m.id))
        submitter = Submitter(str(copies[0]["group"].get("name") or f"Group {group_id}"), members, group_id)
        latest = next((r for r in copies if r.get("submitted_at")), copies[0])
        group_submission = _parse(latest, submitter, zone)
        comments = [c for r in copies for c in _comments(r, zone)]
        files = _attachments([*(latest.get("attachments") or []), *_comment_files(copies)])
        submissions.append(replace(group_submission, files=files, comments=_unique_in_time_order(comments)))
    return submissions


def _with_folders(found: list[Submission]) -> list[Submission]:
    """Give each submitter a folder named after them. A name shared by several
    submitters, or with no usable letters, gets their Canvas id added, so a
    folder's owner never depends on the order Canvas lists them in."""
    names = [slug(s.submitter.name) for s in found]
    named: list[Submission] = []
    for s, name in zip(found, names):
        kind = "student" if s.submitter.group_id is None else "group"
        if not name:
            folder = f"{kind}-{s.submitter.canvas_id}"
        elif names.count(name) > 1:
            folder = f"{name}-{s.submitter.canvas_id}"
        else:
            folder = name
        named.append(replace(s, submitter=replace(s.submitter, folder=folder)))
    return named


def _student(raw: dict[str, Any]) -> Student:
    user = raw.get("user") or {}
    name = str(user.get("name") or f"Student {raw['user_id']}")
    return Student(id=int(raw["user_id"]), name=name, sortable_name=str(user.get("sortable_name") or name))


def _member(student: Student) -> str:
    return f"{student.sortable_name} (Canvas user id {student.id})"


def _parse(raw: dict[str, Any], submitter: Submitter, zone: tzinfo | None) -> Submission:
    return Submission(
        submitter=submitter,
        submitted_at=_time(raw.get("submitted_at"), zone),
        late=bool(raw.get("late")),
        attempt=raw.get("attempt"),
        files=_attachments([*(raw.get("attachments") or []), *_comment_files([raw])]),
        text=raw.get("body") or None,
        link=raw.get("url") or None,
        media=_media(raw.get("media_comment")),
        posts=[
            Post(_time(e.get("created_at"), zone), str(e.get("message") or ""), e.get("parent_id") is not None)
            for e in raw.get("discussion_entries") or []
        ],
        comments=_comments(raw, zone),
        quiz_answers=raw.get(QUIZ_ANSWERS),
    )


def _comments(raw: dict[str, Any], zone: tzinfo | None) -> list[Comment]:
    return [
        Comment(str(c.get("author_name") or f"User {c.get('author_id')}"), _time(c.get("created_at"), zone),
                str(c.get("comment") or ""))
        for c in raw.get("submission_comments") or []
    ]


def _comment_files(raws: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Files attached to the submission comments, once each (Canvas copies a
    group's comments to every member), named so they read as comment files."""
    seen: dict[object, dict[str, Any]] = {}
    for r in raws:
        for c in r.get("submission_comments") or []:
            for a in c.get("attachments") or []:
                name = str(a.get("display_name") or a.get("filename") or "")
                seen.setdefault(a["id"], {**a, "display_name": f"comment-{name}"})
    return list(seen.values())


def _unique_in_time_order(comments: list[Comment]) -> list[Comment]:
    """A group's comments, once each: Canvas copies a comment to every member."""
    unique = list(dict.fromkeys(comments))
    return sorted(unique, key=lambda c: c.posted_at.timestamp() if c.posted_at else 0.0)


def _time(text: str | None, zone: tzinfo | None) -> datetime | None:
    return datetime.fromisoformat(text).astimezone(zone) if text else None


def _media(raw: dict[str, Any] | None) -> str | None:
    if not raw or not raw.get("url"):
        return None
    name = raw.get("display_name") or raw.get("media_id") or "recording"
    return f"{name} ({raw.get('media_type') or 'media'}): {raw['url']}"


def _attachments(raw: list[dict[str, Any]]) -> list[Attachment]:
    """The submitted files, each with a distinct, safe name."""
    files: list[Attachment] = []
    taken: set[str] = {"submission.md"}
    for a in raw:
        name = _safe_file_name(str(a.get("display_name") or a.get("filename") or ""), a["id"])
        stem, suffix = Path(name).stem, Path(name).suffix
        copy = 1
        while name.lower() in taken:
            copy += 1
            name = f"{stem} ({copy}){suffix}"
        taken.add(name.lower())
        files.append(Attachment(name, str(a["url"])))
    return files


def _safe_file_name(name: str, file_id: object) -> str:
    """A submitted file's name, kept as submitted but never a path: separators
    become underscores and leading dots are dropped."""
    flat = name.replace("/", "_").replace("\\", "_").lstrip(". ").strip()
    return flat or f"file-{file_id}"


def _save(client: CanvasClient, parent: Path, submission: Submission, assignment: Assignment) -> None:
    """Write the submission into a fresh folder, then swap it in for any
    earlier download, so a resubmission leaves no stale files and a failed
    download leaves the earlier copy whole."""
    target = parent / submission.submitter.folder
    partial = parent / f".{target.name}.partial"
    if partial.exists():
        shutil.rmtree(partial)
    partial.mkdir(parents=True)
    for attachment in submission.files:
        (partial / attachment.name).write_bytes(client.download(attachment.url))
    if submission.quiz_answers:
        title = f"# {assignment.name}: {submission.submitter.name}\n\n"
        (partial / QUIZ_ANSWERS_FILE).write_text(title + submission.quiz_answers, encoding="utf-8")
    (partial / "submission.md").write_text(_label(submission), encoding="utf-8")
    if target.exists():
        shutil.rmtree(target)
    partial.rename(target)


def _label(submission: Submission) -> str:
    lines = [
        f"# {submission.submitter.name}",
        "",
        *submission.submitter.id_lines(),
        f"- Submitted: {format_time(submission.submitted_at)}",
        f"- Late: {'yes' if submission.late else 'no'}",
        f"- Attempt: {submission.attempt}",
    ]
    saved = [a.name for a in submission.files] + ([QUIZ_ANSWERS_FILE] if submission.quiz_answers else [])
    if saved:
        lines += ["", "## Files", "", *(f"- {name}" for name in saved)]
    for heading, content in (
        ("Text", submission.text),
        ("Link", submission.link),
        ("Media recording", submission.media),
    ):
        if content:
            lines += ["", f"## {heading}", "", content]
    if submission.posts:
        lines += ["", "## Discussion posts"]
        for post in submission.posts:
            lines += ["", f"### {format_time(post.posted_at)}{' (reply)' if post.is_reply else ''}", "", post.message]
    if submission.comments:
        lines += ["", "## Comments"]
        for comment in submission.comments:
            lines += ["", f"### {comment.author}, {format_time(comment.posted_at)}", "", comment.text]
    return "\n".join(lines) + "\n"


def format_time(moment: datetime | None) -> str:
    return moment.strftime("%a %Y-%m-%d %H:%M %Z") if moment else "-"

