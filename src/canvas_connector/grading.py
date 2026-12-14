"""Grading: Feedback files, uploading them as Draft grades, and Releasing grades.

A Feedback file is markdown with a short header between ``---`` lines (the
assignment, who the grade is for, and the total score), one ``## Criterion
(earned/possible)`` section per rubric criterion, and an ``## Overall
Feedback`` section. They live in the Student data folder, one per submission,
under ``<assignment>/feedback/``, named like the submission's own folder.
Writing the Draft grades and the Grading summary is Claude's job; this module
writes blank Feedback files, checks them, and uploads them.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from canvas_connector.assignments import Assignment, Criterion
from canvas_connector.client import CanvasClient, CanvasError, error_messages
from canvas_connector.courses import Course
from canvas_connector.submissions import Submitter, assignment_folder, list_submissions

OVERALL = "Overall Feedback"


@dataclass(frozen=True)
class WrittenFeedback:
    folder: Path
    written: list[Path]
    kept: list[Path]  # already there, left as they were


def feedback_folder(root: Path, course: Course, assignment: Assignment) -> Path:
    return assignment_folder(root, course, assignment) / "feedback"


def write_blank_feedback(client: CanvasClient, course: Course, assignment: Assignment, root: Path) -> WrittenFeedback:
    """A blank Feedback file for each submission that has been submitted,
    never replacing one that already exists."""
    folder = feedback_folder(root, course, assignment)
    folder.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    kept: list[Path] = []
    for submission in list_submissions(client, course, assignment, None):
        if submission.submitted_at is None:
            continue
        path = folder / f"{submission.submitter.folder}.md"
        if path.exists():
            kept.append(path)
            continue
        path.write_text(_blank(assignment, submission.submitter), encoding="utf-8")
        written.append(path)
    return WrittenFeedback(folder, written, kept)


def _blank(assignment: Assignment, submitter: Submitter) -> str:
    if submitter.group_id is None:
        who = [f"student: {submitter.name}", f"canvas_user_id: {submitter.canvas_id}"]
    else:
        who = [f"group: {submitter.name}", f"canvas_group_id: {submitter.canvas_id}"]
    lines = ["---", f"assignment: {assignment.name}", *who, "score:", "---", "", f"# {submitter.name}", ""]
    for criterion in assignment.rubric:
        lines += [f"## {criterion.description} (/{criterion.points:g})", ""]
    lines.append(f"## {OVERALL}")
    return "\n".join(lines) + "\n"


# --- reading Feedback files ---------------------------------------------------


class GradeProblems(ValueError):
    """Grades that can't be uploaded as written (a Feedback file that doesn't
    match the rubric, a CSV row that matches no student): every problem, so
    they can all be fixed at once. Nothing is uploaded while any remain."""

    def __init__(self, problems: list[str], where: str = "in the Feedback files") -> None:
        self.problems = problems
        super().__init__(
            f"{len(problems)} problem{'s' if len(problems) != 1 else ''} {where}; "
            "nothing was uploaded:\n" + "\n".join(f"  - {p}" for p in problems)
        )


@dataclass(frozen=True)
class CriterionGrade:
    criterion: Criterion
    points: float
    comments: str


@dataclass(frozen=True)
class FeedbackFile:
    path: Path
    name: str
    canvas_id: int
    for_group: bool
    score: float
    criteria: list[CriterionGrade]
    comment: str  # Overall Feedback and any sections after it


POINTS_HEADING = re.compile(r"^(?P<name>.*?)\s*\(\s*(?P<earned>[^()/]*?)\s*/\s*(?P<possible>[^()/]*?)\s*\)\s*$")
_NUMBERED = re.compile(r"^\d+[.)]\s*")


def read_feedback_file(path: Path, assignment: Assignment) -> tuple[FeedbackFile | None, list[str]]:
    """One Feedback file, checked against the assignment and its rubric: the
    file, or every problem found in it."""
    problems: list[str] = []
    text = path.read_text(encoding="utf-8")
    header, body = split_header(text)
    if header is None:
        return None, [f"{path.name}: has no header between '---' lines at the top"]
    if header.get("assignment", "").strip() != assignment.name:
        problems.append(f"{path.name}: is for '{header.get('assignment', '')}', not '{assignment.name}'")
    score = read_number(header.get("score", ""), "score", problems, path.name)
    if score is not None and (out_of_range := score_problem(score, assignment)):
        problems.append(f"{path.name}: {out_of_range}")
    who = [k for k in ("canvas_user_id", "canvas_group_id") if header.get(k, "").strip()]
    if len(who) != 1:
        problems.append(f"{path.name}: needs one of canvas_user_id or canvas_group_id in its header")
        canvas_id = None
    else:
        canvas_id = read_canvas_id(header[who[0]], who[0], problems, path.name)
    criteria, comment = _sections(body, assignment, problems, path.name)
    if score is not None and assignment.has_rubric and len(criteria) == len(assignment.rubric):
        total = sum(c.points for c in criteria)
        if abs(total - score) > 1e-6:
            problems.append(f"{path.name}: score is {score:g} but its criteria add up to {total:g}")
    if problems or score is None or canvas_id is None:
        return None, problems
    name = header.get("group" if who[0] == "canvas_group_id" else "student", "").strip() or path.stem
    return FeedbackFile(path, name, canvas_id, who[0] == "canvas_group_id", score, criteria, comment), []


def split_header(text: str) -> tuple[dict[str, str] | None, str]:
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return None, text
    for end, line in enumerate(lines[1:], start=1):
        if line.strip() == "---":
            header = {}
            for entry in lines[1:end]:
                key, _, value = entry.partition(":")
                header[key.strip().lower()] = value.strip()
            return header, "\n".join(lines[end + 1 :])
    return None, text


def _sections(
    body: str, assignment: Assignment, problems: list[str], file: str
) -> tuple[list[CriterionGrade], str]:
    """The criterion sections, in rubric order, and the comment: Overall
    Feedback plus any sections after it. Text before the first ``##`` heading
    (a title, the team) is for Brad and is not uploaded."""
    graded: dict[str, CriterionGrade] = {}
    overall: list[str] | None = None
    for heading, content in split_sections(body):
        points = POINTS_HEADING.match(heading)
        if heading.lower() == OVERALL.lower():
            overall = [content] if content else []
        elif overall is not None:
            overall.append(f"{heading}\n\n{content}" if content else heading)
        elif points:
            grade = _criterion_grade(points, content, assignment, problems, file)
            if grade is not None:
                if grade.criterion.id in graded:
                    problems.append(f"{file}: has two sections for '{grade.criterion.description}'")
                graded[grade.criterion.id] = grade
        else:
            problems.append(f"{file}: section '{heading}' has no (earned/possible) points and comes before {OVERALL}")
    for criterion in assignment.rubric:
        if criterion.id not in graded:
            problems.append(f"{file}: has no section for the criterion '{criterion.description}'")
    if overall is None:
        problems.append(f"{file}: has no '## {OVERALL}' section")
    ordered = [graded[c.id] for c in assignment.rubric if c.id in graded]
    return ordered, "\n\n".join(overall or [])


def split_sections(body: str) -> list[tuple[str, str]]:
    sections: list[tuple[str, list[str]]] = []
    for line in body.splitlines():
        if line.startswith("## "):
            sections.append((line[3:].strip(), []))
        elif sections:
            sections[-1][1].append(line)
    return [(heading, "\n".join(lines).strip()) for heading, lines in sections]


def _criterion_grade(
    heading: re.Match[str], content: str, assignment: Assignment, problems: list[str], file: str
) -> CriterionGrade | None:
    name = heading["name"]
    if not assignment.has_rubric:
        problems.append(f"{file}: gives points for '{name}', but {assignment.name} has no rubric")
        return None
    criterion = _find_criterion(name, assignment.rubric)
    if criterion is None:
        known = "; ".join(c.description for c in assignment.rubric)
        problems.append(f"{file}: '{name}' is not a criterion of the rubric ({known})")
        return None
    earned = read_number(heading["earned"], f"points for '{name}'", problems, file)
    possible = read_number(heading["possible"], f"possible points for '{name}'", problems, file)
    if possible is not None and abs(possible - criterion.points) > 1e-6:
        problems.append(f"{file}: '{name}' is out of {possible:g}, but the rubric gives it {criterion.points:g}")
    if earned is None:
        return None
    if not 0 <= earned <= criterion.points:
        problems.append(f"{file}: '{name}' gives {earned:g}, outside 0-{criterion.points:g}")
    return CriterionGrade(criterion, earned, content)


def _find_criterion(name: str, rubric: list[Criterion]) -> Criterion | None:
    def key(text: str) -> str:
        return " ".join(text.lower().split())

    for candidate in (key(name), key(_NUMBERED.sub("", name))):
        for criterion in rubric:
            if key(criterion.description) == candidate:
                return criterion
    return None


def read_number(text: str, what: str, problems: list[str], file: str) -> float | None:
    text = text.strip()
    if not text:
        problems.append(f"{file}: has no {what}")
        return None
    try:
        return float(text)
    except ValueError:
        problems.append(f"{file}: {what} '{text}' is not a number")
        return None


def read_canvas_id(text: str, what: str, problems: list[str], file: str) -> int | None:
    try:
        return int(text.strip())
    except ValueError:
        problems.append(f"{file}: {what} '{text.strip()}' is not a Canvas id")
        return None


# --- planning and sending grades -------------------------------------------


@dataclass(frozen=True)
class Grade:
    """A score, rubric scores and a comment for one student's or group's submission."""

    name: str
    user_id: int  # whose submission to grade; on a group assignment, any member's
    student_count: int  # how many students the grade reaches
    score: float
    rubric: list[CriterionGrade] = field(default_factory=list)
    comment: str = ""
    group_comment: bool = False


@dataclass(frozen=True)
class PlannedGrade:
    """A grade set against what Canvas holds now."""

    grade: Grade
    old_score: float | None
    released: bool  # posted: students see the grade in Canvas, or will the moment it has one
    changed: bool
    adds_comment: bool
    earlier_comments: int  # comments already on the submission, which a new comment doesn't replace

    @property
    def is_regrade(self) -> bool:
        return self.released and self.changed


def plan_feedback_upload(
    client: CanvasClient, course: Course, assignment: Assignment, root: Path
) -> list[PlannedGrade]:
    """Every Feedback file for the assignment, checked against the rubric and
    the assignment's submissions, set against the grades Canvas holds now.
    Raises GradeProblems listing every problem when any file is wrong."""
    folder = feedback_folder(root, course, assignment)
    paths = sorted(p for p in folder.glob("*.md") if not p.name.startswith(".")) if folder.is_dir() else []
    if not paths:
        raise LookupError(
            f"No Feedback files in {folder}. Run `canvas feedback {course.short_name} {assignment.id}` to start them."
        )
    problems: list[str] = []
    files: list[FeedbackFile] = []
    for path in paths:
        found, file_problems = read_feedback_file(path, assignment)
        problems += file_problems
        if found is not None:
            files.append(found)
    current = current_submissions(client, course, assignment)
    grades = _feedback_grades(files, assignment, current, problems)
    if problems:
        raise GradeProblems(problems)
    return [plan_grade(g, current[g.user_id]) for g in grades]


def current_submissions(client: CanvasClient, course: Course, assignment: Assignment) -> dict[int, dict[str, Any]]:
    """Canvas's submission for each student, as it stands, by Canvas user id."""
    raw = client.get_all(
        f"/courses/{course.id}/assignments/{assignment.id}/submissions",
        {"include[]": ["group", "rubric_assessment", "submission_comments"]},
    )
    return {int(r["user_id"]): r for r in raw}


def _feedback_grades(
    files: list[FeedbackFile], assignment: Assignment, current: dict[int, dict[str, Any]], problems: list[str]
) -> list[Grade]:
    members: dict[int, list[int]] = {}
    for user_id, raw in current.items():
        group_id = (raw.get("group") or {}).get("id")
        if group_id is not None:
            members.setdefault(int(group_id), []).append(user_id)
    grades: list[Grade] = []
    seen: dict[tuple[bool, int], Path] = {}
    for f in files:
        kind = "canvas_group_id" if f.for_group else "canvas_user_id"
        if f.for_group != assignment.graded_as_group:
            per = "per group: use canvas_group_id" if assignment.graded_as_group else "per student: use canvas_user_id"
            problems.append(f"{f.path.name}: {assignment.name} is graded {per}")
            continue
        if (f.for_group, f.canvas_id) in seen:
            problems.append(f"{f.path.name}: grades the same {kind} {f.canvas_id} as {seen[f.for_group, f.canvas_id].name}")
            continue
        seen[f.for_group, f.canvas_id] = f.path
        users = sorted(members.get(f.canvas_id, [])) if f.for_group else [f.canvas_id] if f.canvas_id in current else []
        if not users:
            problems.append(f"{f.path.name}: {kind} {f.canvas_id} has no submission for {assignment.name}")
            continue
        grades.append(
            Grade(
                name=f.name,
                user_id=users[0],
                student_count=len(users),
                score=f.score,
                rubric=f.criteria,
                comment=f.comment,
                group_comment=f.for_group,
            )
        )
    return grades


def plan_grade(grade: Grade, raw: dict[str, Any]) -> PlannedGrade:
    """The grade set against the student's submission as Canvas holds it now."""
    old_score = raw.get("score")
    old_rubric = raw.get("rubric_assessment") or {}
    rubric_changed = any(
        _score_or_none(old_rubric.get(c.criterion.id, {}).get("points")) != c.points
        or str(old_rubric.get(c.criterion.id, {}).get("comments") or "").strip() != c.comments.strip()
        for c in grade.rubric
    )
    earlier = {str(c.get("comment") or "").strip() for c in raw.get("submission_comments") or []}
    adds_comment = bool(grade.comment.strip()) and grade.comment.strip() not in earlier
    return PlannedGrade(
        grade=grade,
        old_score=_score_or_none(old_score),
        released=raw.get("posted_at") is not None,  # posted: any score shows at once, even a first one
        changed=_score_or_none(old_score) != grade.score or rubric_changed or adds_comment,
        adds_comment=adds_comment,
        earlier_comments=len(earlier),
    )


def score_problem(score: float, assignment: Assignment) -> str | None:
    """Why a score can't be given for the assignment, if it can't."""
    possible = assignment.points_possible
    if possible == 0:  # Extra credit: any score adds to what the student earned, nothing to what's possible
        return f"score {format_score(score)} is below 0" if score < 0 else None
    if possible is not None and not 0 <= score <= possible:
        return f"score {format_score(score)} is outside 0-{format_score(possible)}"
    return None


def format_score(score: float) -> str:
    """A score as written, with no float noise or rounding: 17.5, 9, 17.33333."""
    return f"{score:.6f}".rstrip("0").rstrip(".")


def _score_or_none(value: Any) -> float | None:
    return float(value) if value is not None else None


_SET_POST_POLICY = """
mutation SetPostPolicy($assignmentId: ID!, $postManually: Boolean!) {
  setAssignmentPostPolicy(input: {assignmentId: $assignmentId, postManually: $postManually}) {
    postPolicy { postManually }
    errors { message }
  }
}
"""

_POST_GRADES = """
mutation PostGrades($assignmentId: ID!) {
  postAssignmentGrades(input: {assignmentId: $assignmentId, gradedOnly: true}) {
    progress { _id state }
    errors { message }
  }
}
"""


def keep_grades_as_drafts(client: CanvasClient, assignment: Assignment) -> None:
    """Set the assignment's grades to wait for a Release, so grades sent to it
    stay Drafts (Canvas's manual post policy)."""
    if not assignment.post_manually:
        _mutate(client, "setAssignmentPostPolicy", _SET_POST_POLICY, assignment.id, postManually=True)


@dataclass(frozen=True)
class ReleasePlan:
    """The students with a Draft grade (a score nobody can see yet), by name."""

    ready: list[str]  # marked graded in Canvas: a Release shows them
    waiting: list[str]  # not marked graded, such as a quiz pending review: a Release leaves them hidden


def release_plan(client: CanvasClient, course: Course, assignment: Assignment) -> ReleasePlan:
    """Who a Release would show, and who has a score that it would still leave
    hidden. Canvas releases only submissions it marks graded; a quiz with any
    question unscored, even a 0-point upload question, stays pending review."""
    raw = client.get_all(f"/courses/{course.id}/assignments/{assignment.id}/submissions", {"include[]": ["user"]})
    ready: list[str] = []
    waiting: list[str] = []
    for r in raw:
        if r.get("score") is None or r.get("posted_at") is not None:
            continue
        user = r.get("user") or {}
        name = user.get("sortable_name") or user.get("name") or str(r["user_id"])
        (ready if r.get("workflow_state") == "graded" else waiting).append(name)
    return ReleasePlan(sorted(ready), sorted(waiting))


RELEASE_DONE = "completed"
RELEASE_FAILED = "failed"


def release_grades(client: CanvasClient, assignment: Assignment, polls: int = 60, every: float = 2.0) -> str:
    """Release every graded Draft on the assignment, then wait for Canvas's
    background job. Returns its last state: completed, failed, or still
    queued or running if it outlasts the wait."""
    data = _mutate(client, "postAssignmentGrades", _POST_GRADES, assignment.id)
    progress = (data.get("postAssignmentGrades") or {}).get("progress") or {}
    if not progress.get("_id"):
        return RELEASE_DONE
    state = str(progress.get("state") or "queued")
    for attempt in range(polls):
        state = str(client.get(f"/progress/{progress['_id']}").get("workflow_state") or state)
        if state in (RELEASE_DONE, RELEASE_FAILED):
            break
        if attempt < polls - 1:
            client.pause(every)
    return state


def send_grade(client: CanvasClient, course: Course, assignment: Assignment, planned: PlannedGrade) -> None:
    grade = planned.grade
    body: dict[str, Any] = {"submission": {"posted_grade": format_score(grade.score)}}
    if grade.rubric:
        body["rubric_assessment"] = {c.criterion.id: {"points": c.points, "comments": c.comments} for c in grade.rubric}
    if planned.adds_comment:
        comment: dict[str, Any] = {"text_comment": grade.comment}
        if grade.group_comment:
            comment["group_comment"] = True
        body["comment"] = comment
    client.put(f"/courses/{course.id}/assignments/{assignment.id}/submissions/{grade.user_id}", body)


def send_comment(client: CanvasClient, course: Course, assignment: Assignment, user_id: int, text: str) -> None:
    """Add a comment to one student's submission, leaving its grade as it is."""
    client.put(
        f"/courses/{course.id}/assignments/{assignment.id}/submissions/{user_id}",
        {"comment": {"text_comment": text}},
    )


def _mutate(client: CanvasClient, name: str, query: str, assignment_id: int, **variables: Any) -> dict[str, Any]:
    data = client.graphql(query, {"assignmentId": str(assignment_id), **variables})
    errors = (data.get(name) or {}).get("errors")
    if errors:
        raise CanvasError(f"Canvas refused {name}: {error_messages(errors)}")
    return data
