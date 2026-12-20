"""The Upload check's writes: an applied run's scores and comments to Canvas,
and its entries in each changed Course's change log. The sources only read;
the planner decides what to write."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from canvas_connector.client import CanvasClient, CanvasError
from canvas_connector.courses import EASTERN
from canvas_connector.submissions import DATA_DIR_VAR, course_folder
from canvas_connector.upload_check import Outcome, UploadCheck, change_log_lines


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


def log_changes(environ: Mapping[str, str], check: UploadCheck, report: str) -> list[Path]:
    """Add an entry to each changed Course's change log under CANVAS_DATA_DIR,
    one line per quiz. Returns the logs written; none when the folder isn't set."""
    if not environ.get(DATA_DIR_VAR, "").strip():
        return []
    root = Path(environ[DATA_DIR_VAR]).expanduser()
    written = []
    for course in check.courses:
        lines = change_log_lines(check, course)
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
