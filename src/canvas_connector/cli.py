"""The `canvas` command: a thin layer over the library."""

from __future__ import annotations

import json
import os
from collections.abc import Callable, Sequence
from datetime import datetime, tzinfo
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import click

from canvas_connector.announcements import Announcement, parse_post_time, recipients, release
from canvas_connector.assignments import Assignment, Criterion, find_assignment, list_assignments
from canvas_connector.client import CanvasClient, CanvasError, ConfigError
from canvas_connector.content import PlannedPush, plan_push, plan_release, send_push, send_release
from canvas_connector.courses import Course, CourseCatalog
from canvas_connector.gradebook import download_gradebook, plan_score_upload
from canvas_connector.grading import (
    PlannedGrade,
    draft_grade_count,
    format_score,
    keep_grades_as_drafts,
    plan_feedback_upload,
    release_grades,
    send_comment,
    send_grade,
    write_blank_feedback,
)
from canvas_connector import notebooks as nb
from canvas_connector.matches import DEFAULT_THRESHOLD, REPORT_FILE, Answer, find_matches, read_answers, report
from canvas_connector.quiz_grading import (
    PlannedQuizGrade,
    plan_quiz_upload,
    send_quiz_grade,
    write_blank_quiz_feedback,
)
from canvas_connector.roster import find_student, list_groups, list_students
from canvas_connector.submissions import assignment_folder, download_submissions, student_data_folder

# Errors the user can act on: shown as one clear line, never a traceback.
USER_ERRORS: tuple[type[Exception], ...] = (ConfigError, CanvasError, LookupError, ValueError)


class ConnectorGroup(click.Group):
    def invoke(self, ctx: click.Context) -> Any:
        try:
            return super().invoke(ctx)
        except USER_ERRORS as exc:
            raise click.ClickException(str(exc)) from exc


class CommandContext:
    """What a command needs: a Canvas client and the Course catalog, each made on first use, and the time."""

    def __init__(self, client: CanvasClient | None = None, now: datetime | None = None) -> None:
        self._client = client
        self._catalog: CourseCatalog | None = None
        self.now = now or datetime.now(local_zone())

    @property
    def client(self) -> CanvasClient:
        if self._client is None:
            self._client = CanvasClient.from_env(os.environ)
        return self._client

    @property
    def catalog(self) -> CourseCatalog:
        if self._catalog is None:
            self._catalog = CourseCatalog.load(self.client)
        return self._catalog


def local_zone() -> tzinfo | None:
    """The computer's time zone with its daylight-saving rules, so a post time
    in summer gets summer time. Falls back to today's fixed offset."""
    try:
        with open("/etc/localtime", "rb") as zone_file:
            return ZoneInfo.from_file(zone_file)
    except (OSError, ZoneInfoNotFoundError, ValueError):
        return datetime.now().astimezone().tzinfo


pass_context = click.make_pass_decorator(CommandContext)


@click.group(cls=ConnectorGroup)
@click.pass_context
def cli(ctx: click.Context) -> None:
    """Manage UC courses on Canvas."""
    # Tests pass a client in; otherwise it is built from the environment
    # when a command first needs Canvas, so `--help` works without a token.
    given = ctx.ensure_object(dict)
    ctx.obj = CommandContext(given.get("client"), given.get("now"))


def term_option(f: Callable[..., Any]) -> Callable[..., Any]:
    return click.option(
        "--term",
        metavar="TERM",
        help="Term short code, e.g. 27SS. Default: the latest Term with a published Course.",
    )(f)


def json_option(f: Callable[..., Any]) -> Callable[..., Any]:
    return click.option("--json", "as_json", is_flag=True, help="Print JSON instead of a table.")(f)


@cli.command()
@term_option
@json_option
@pass_context
def courses(context: CommandContext, term: str | None, as_json: bool) -> None:
    """List your Courses for a Term, with their Offerings, plus your Sandboxes."""
    term = context.catalog.term_or_default(term)
    found = context.catalog.courses(term)
    if as_json:
        emit_json([course_json(c) for c in found])
        return
    click.echo(f"Courses in {term}:")
    emit_table(
        ["NAME", "OFFERING", "PART OF TERM", "PUBLISHED", "CANVAS ID", "TITLE"],
        [
            [c.short_name, c.offering or "(sandbox)", c.part_of_term or "-", yes_no(c.published), str(c.id), c.name]
            for c in found
        ],
    )


@cli.command()
@click.argument("course")
@term_option
@json_option
@pass_context
def assignments(context: CommandContext, course: str, term: str | None, as_json: bool) -> None:
    """List a Course's assignments."""
    found_course = context.catalog.resolve_one(course, term)
    found = list_assignments(context.client, found_course)
    if as_json:
        emit_json([assignment_json(a) for a in found])
        return
    click.echo(f"Assignments in {found_course.short_name} ({found_course.name}):")
    emit_table(
        ["CANVAS ID", "NAME", "POINTS", "DUE", "SUBMISSION TYPES", "GRADED AS", "RUBRIC", "PUBLISHED"],
        [
            [
                str(a.id),
                a.name,
                format_points(a.points_possible),
                a.due_at or "-",
                ", ".join(a.submission_types),
                graded_as(a),
                yes_no(a.has_rubric),
                yes_no(a.published),
            ]
            for a in found
        ],
    )


@cli.command()
@click.argument("course")
@click.argument("assignment")
@term_option
@json_option
@pass_context
def rubric(context: CommandContext, course: str, assignment: str, term: str | None, as_json: bool) -> None:
    """Show an assignment's rubric criteria and point values.

    ASSIGNMENT is the assignment's Canvas id, its name, or part of its name.
    """
    found_course = context.catalog.resolve_one(course, term)
    found = find_assignment(context.client, found_course, assignment)
    if as_json:
        emit_json(
            {
                "assignment": {"canvas_id": found.id, "name": found.name, "points_possible": found.points_possible},
                "criteria": [criterion_json(c) for c in found.rubric],
            }
        )
        return
    click.echo(f"{found.name} ({format_points(found.points_possible)} pts) in {found_course.short_name}")
    if not found.has_rubric:
        click.echo("  No rubric attached: graded by score and comment only.")
        return
    for criterion in found.rubric:
        click.echo(f"\n  {criterion.description} ({format_points(criterion.points)} pts)")
        if criterion.long_description:
            click.echo(f"    {criterion.long_description}")
        for rating in criterion.ratings:
            click.echo(f"    - {rating.description}: {format_points(rating.points)}")


@cli.command()
@click.argument("course")
@term_option
@json_option
@pass_context
def roster(context: CommandContext, course: str, term: str | None, as_json: bool) -> None:
    """List a Course's students."""
    found_course = context.catalog.resolve_one(course, term)
    students = list_students(context.client, found_course)
    if as_json:
        emit_json(
            [
                {
                    "canvas_id": s.id,
                    "name": s.name,
                    "sortable_name": s.sortable_name,
                    "login_id": s.login_id,
                    "email": s.email,
                }
                for s in students
            ]
        )
        return
    click.echo(f"{len(students)} students in {found_course.short_name} ({found_course.name}):")
    emit_table(
        ["CANVAS ID", "NAME", "LOGIN", "EMAIL"],
        [[str(s.id), s.sortable_name, s.login_id or "-", s.email or "-"] for s in students],
    )


@cli.command()
@click.argument("course")
@term_option
@json_option
@pass_context
def groups(context: CommandContext, course: str, term: str | None, as_json: bool) -> None:
    """List a Course's groups and who is in each one."""
    found_course = context.catalog.resolve_one(course, term)
    found = list_groups(context.client, found_course)
    if as_json:
        emit_json(
            [
                {
                    "canvas_id": g.id,
                    "name": g.name,
                    "group_set": g.group_set,
                    "members": [{"canvas_id": m.id, "name": m.name} for m in g.members],
                }
                for g in found
            ]
        )
        return
    if not found:
        click.echo(f"No groups in {found_course.short_name}.")
        return
    current_set = None
    for group in found:
        if group.group_set != current_set:
            current_set = group.group_set
            click.echo(f"{current_set or '(no group set)'} in {found_course.short_name}:")
        members = ", ".join(m.name for m in group.members) or "(no members)"
        click.echo(f"  {group.name}: {members}")


@cli.command()
@click.argument("course")
@click.option("--title", help="The announcement's title. Default: the file's leading '# ' heading.")
@click.option("--message", help="The announcement's text, in markdown.")
@click.option(
    "--file",
    "message_file",
    type=click.Path(dir_okay=False, path_type=Path),
    help="A markdown file holding the announcement.",
)
@click.option("--at", "post_at", metavar="WHEN", help="Post later, at a local time such as '2026-12-15 09:00'.")
@term_option
@click.option("--dry-run", is_flag=True, help="Show what would be posted where, and post nothing.")
@pass_context
def announce(
    context: CommandContext,
    course: str,
    title: str | None,
    message: str | None,
    message_file: Path | None,
    post_at: str | None,
    term: str | None,
    dry_run: bool,
) -> None:
    """Release an announcement to a Course, or to every Course in an Offering.

    Write the text with --message or in a markdown file with --file. Shows a
    preview and releases it only after you confirm.
    """
    if message is not None and message_file is not None:
        raise click.UsageError("Use --message or --file, not both.")
    if message_file is not None:
        message = read_text(message_file)
    if message is None:
        raise click.UsageError("Give the announcement's text with --message or --file.")
    when = parse_post_time(post_at, context.now) if post_at is not None else None
    announcement = Announcement.from_markdown(message, title, when)
    audience = recipients(context.client, context.catalog.resolve(course, term))
    click.echo(f"Announcement: {announcement.title}")
    when_text = f"at {when.strftime('%a %Y-%m-%d %H:%M %Z')}" if when else "now"
    click.echo(f"When: {when_text.removeprefix('at ')}")
    click.echo("To:")
    for r in audience:
        click.echo(f"  {r.course.qualified_name} ({r.course.name}): {plural(r.students, 'student')}")
    click.echo("-" * 60)
    click.echo(announcement.message)
    click.echo("-" * 60)
    if dry_run:
        click.echo("Dry run: nothing released.")
        return
    students = sum(r.students for r in audience)
    reach = f"{plural(len(audience), 'Course')} ({plural(students, 'student')})"
    if not click.confirm(f"Release this announcement to {reach} {when_text}?"):
        click.echo("Nothing released.")
        return
    for done in release(context.client, [r.course for r in audience], announcement):
        click.echo(f"{'Scheduled for' if when else 'Released to'} {done.course.qualified_name}: {done.url}")


@cli.command()
@click.argument("course")
@click.argument("assignment")
@term_option
@pass_context
def download(context: CommandContext, course: str, assignment: str, term: str | None) -> None:
    """Download an assignment's latest submissions into the Student data folder.

    ASSIGNMENT is the assignment's Canvas id, its name, or part of its name.
    Files go under $CANVAS_DATA_DIR/<term>/<course>/<assignment>/.
    """
    root = student_data_folder(os.environ)
    found_course = context.catalog.resolve_one(course, term)
    found_assignment = find_assignment(context.client, found_course, assignment)
    result = download_submissions(context.client, found_course, found_assignment, root, context.now)
    click.echo(f"Saved {plural(len(result.saved), 'submission')} for {found_assignment.name} to {result.folder}")
    if result.missing:
        click.echo(f"Missing ({len(result.missing)}): {'; '.join(s.submitter.name for s in result.missing)}")


@cli.command()
@click.argument("course")
@click.argument("assignment")
@term_option
@pass_context
def feedback(context: CommandContext, course: str, assignment: str, term: str | None) -> None:
    """Write a blank Feedback file for each submission, following the rubric.

    On a quiz, each file has a section per Hand-graded question instead, with
    any score Canvas already holds for it.

    Files go under $CANVAS_DATA_DIR/<term>/<course>/<assignment>/feedback/,
    one per student or group. An existing Feedback file is never replaced.
    """
    root = student_data_folder(os.environ)
    found_course = context.catalog.resolve_one(course, term)
    found_assignment = find_assignment(context.client, found_course, assignment)
    if found_assignment.quiz_id is not None:
        result = write_blank_quiz_feedback(context.client, found_course, found_assignment, root)
    else:
        result = write_blank_feedback(context.client, found_course, found_assignment, root)
    click.echo(f"Wrote {plural(len(result.written), 'Feedback file')} for {found_assignment.name} to {result.folder}")
    if result.kept:
        click.echo(f"Kept {plural(len(result.kept), 'existing Feedback file')} as they were.")


@cli.command()
@click.argument("course")
@click.argument("assignment")
@term_option
@click.option("--dry-run", is_flag=True, help="Show each score and comment, and upload nothing.")
@click.option(
    "--yes",
    is_flag=True,
    help="Upload the Draft grades without asking. A change to a grade students can already see is skipped.",
)
@pass_context
def upload(
    context: CommandContext, course: str, assignment: str, term: str | None, dry_run: bool, yes: bool
) -> None:
    """Upload an assignment's Feedback files as Draft grades.

    Every Feedback file is checked against the rubric first; any problem stops
    the whole upload. On a quiz, each Hand-graded question's score and comment
    go to the student's quiz submission; a question whose section says
    'Use: existing' keeps the score Canvas already holds. Students see nothing until you Release the grades with
    `canvas release-grades`.
    """
    root = student_data_folder(os.environ)
    found_course = context.catalog.resolve_one(course, term)
    found_assignment = find_assignment(context.client, found_course, assignment)
    if found_assignment.quiz_id is not None:
        planned_quiz = plan_quiz_upload(context.client, found_course, found_assignment, root)
        confirm_and_send_quiz(context, found_course, found_assignment, planned_quiz, dry_run, yes)
        return
    planned = plan_feedback_upload(context.client, found_course, found_assignment, root)
    confirm_and_send(context, found_course, found_assignment, planned, dry_run, yes)


@cli.command()
@click.argument("course")
@click.argument("assignment")
@term_option
@click.option(
    "--threshold",
    type=click.FloatRange(0, 1),
    default=DEFAULT_THRESHOLD,
    show_default=True,
    help="List pairs whose overlap is at least this: the share of the shorter answer's word runs the other has.",
)
@pass_context
def matches(context: CommandContext, course: str, assignment: str, term: str | None, threshold: float) -> None:
    """List pairs of quiz answers whose wording overlaps, across an Offering.

    Compares every student's answer to each essay question with every other
    student's, from the quiz answers `canvas download` saved for each Course.
    The pairs go to matches.md in each Course's assignment folder; only counts
    are printed.
    """
    root = student_data_folder(os.environ)
    found_courses = context.catalog.resolve(course, term)
    answers: list[Answer] = []
    folders: list[Path] = []
    name = assignment
    for found_course in found_courses:
        found_assignment = find_assignment(context.client, found_course, assignment)
        if found_assignment.quiz_id is None:
            raise click.ClickException(f"{found_assignment.name} is not a quiz; matches compares quiz answers.")
        name = found_assignment.name
        folder = assignment_folder(root, found_course, found_assignment)
        if not (folder / "submissions").is_dir():
            raise click.ClickException(
                f"No downloaded submissions in {folder}. Run `canvas download {found_course.short_name} "
                f"{found_assignment.id}` first."
            )
        folders.append(folder)
        answers += read_answers(folder / "submissions", found_assignment.name, found_course.short_name)
    groups = find_matches(answers, threshold)
    text = report(groups, name, threshold, len(answers))
    for folder in folders:
        (folder / REPORT_FILE).write_text(text, encoding="utf-8")
    questions = len({a.question for a in answers})
    pairs = sum(len(g.pairs) for g in groups)
    click.echo(
        f"Compared {plural(len(answers), 'answer')} to {plural(questions, 'essay question')} across "
        f"{plural(len(found_courses), 'Course')}: {plural(pairs, 'pair')} over the threshold, "
        f"in {plural(len(groups), 'group')}."
    )
    for folder in folders:
        click.echo(f"Wrote {folder / REPORT_FILE}")


@cli.command()
@click.argument("course")
@click.argument("assignment")
@term_option
@click.option("--questions", metavar="RANGE", help="The question numbers a notebook should label, e.g. 1-36.")
@click.option("--json", "as_json", is_flag=True, help="Print each student's notebook facts as JSON instead of counts.")
@pass_context
def notebooks(
    context: CommandContext, course: str, assignment: str, term: str | None, questions: str | None, as_json: bool
) -> None:
    """Check every downloaded notebook of an assignment, without running any.

    Lists who uploaded no notebook and, for each notebook, the facts a tidy
    notebook gets right. Reads what `canvas download` saved; the report goes
    to notebooks.md in the assignment folder, and only counts are printed.
    """
    root = student_data_folder(os.environ)
    found_course = context.catalog.resolve_one(course, term)
    found_assignment = find_assignment(context.client, found_course, assignment)
    folder = assignment_folder(root, found_course, found_assignment)
    submissions = folder / "submissions"
    if not submissions.is_dir():
        raise click.ClickException(
            f"No downloaded submissions in {folder}. Run `canvas download {found_course.short_name} "
            f"{found_assignment.id}` first."
        )
    expected = question_range(questions)
    students = [
        nb.read_student(d, expected)
        for d in sorted(submissions.iterdir())
        if d.is_dir() and not d.name.startswith(".")
    ]
    missing = nb.missing_students(folder / nb.SUMMARY_FILE)
    (folder / nb.REPORT_FILE).write_text(
        nb.report(students, missing, found_assignment.name, found_course.short_name, expected), encoding="utf-8"
    )
    if as_json:
        facts = nb.as_json(students, missing, found_assignment.name, found_course.short_name)
        click.echo(json.dumps(facts, indent=2))
        return
    with_notebook = sum(1 for s in students if s.notebooks)
    click.echo(
        f"Checked {plural(len(students), 'submission')}: {with_notebook} with a notebook, "
        f"{len(students) - with_notebook} with no notebook file, {len(missing)} did not submit."
    )
    click.echo(f"Wrote {folder / nb.REPORT_FILE}")


@cli.command("release-grades")
@click.argument("course")
@click.argument("assignment")
@term_option
@click.option("--dry-run", is_flag=True, help="Show how many students would see their grade, and Release nothing.")
@click.option("--yes", is_flag=True, help="Release without asking, once you have already confirmed it.")
@pass_context
def release_grades_command(
    context: CommandContext, course: str, assignment: str, term: str | None, dry_run: bool, yes: bool
) -> None:
    """Release an assignment's Draft grades, so every student sees theirs at once."""
    found_course = context.catalog.resolve_one(course, term)
    found_assignment = find_assignment(context.client, found_course, assignment)
    drafts = draft_grade_count(context.client, found_course, found_assignment)
    where = f"{found_assignment.name} in {found_course.qualified_name}"
    if not drafts:
        click.echo(f"No Draft grades to Release for {where}.")
        return
    if dry_run:
        click.echo(f"Dry run: releasing {where}, {plural(drafts, 'student')} would see their grade. Nothing released.")
        return
    if not yes and not click.confirm(f"Release grades for {where}? {plural(drafts, 'student')} will see their grade"):
        click.echo("Nothing released.")
        return
    release_grades(context.client, found_assignment)
    click.echo(f"Released grades for {where} to {plural(drafts, 'student')}.")


@cli.command()
@click.argument("course")
@click.argument("assignment")
@click.argument("student")
@click.argument("message", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@term_option
@click.option("--dry-run", is_flag=True, help="Show the student, the assignment and the message, and send nothing.")
@click.option("--yes", is_flag=True, help="Send without asking, once you have already confirmed it.")
@pass_context
def comment(
    context: CommandContext,
    course: str,
    assignment: str,
    student: str,
    message: Path,
    term: str | None,
    dry_run: bool,
    yes: bool,
) -> None:
    """Add a comment to one student's submission, leaving the grade as it is.

    STUDENT is the student's Canvas user id or part of their name. MESSAGE is
    a file holding the comment's text.
    """
    text = message.read_text(encoding="utf-8").strip()
    if not text:
        raise click.ClickException(f"{message.name} is empty; write the comment in it first.")
    found_course = context.catalog.resolve_one(course, term)
    found_assignment = find_assignment(context.client, found_course, assignment)
    found_student = find_student(context.client, found_course, student)
    where = f"{found_assignment.name} in {found_course.qualified_name}"
    seen = (
        "Canvas holds it until the grades are Released."
        if found_assignment.post_manually
        else "The student can see it as soon as it is sent."
    )
    click.echo(f"To: {found_student.sortable_name} (Canvas user id {found_student.id})\nOn: {where}\n{seen}\n\n{text}\n")
    if dry_run:
        click.echo("Dry run: nothing sent.")
        return
    if not yes and not click.confirm(f"Add this comment to {found_student.sortable_name}'s submission"):
        click.echo("Nothing sent.")
        return
    send_comment(context.client, found_course, found_assignment, found_student.id, text)
    click.echo(f"Commented on {found_student.sortable_name}'s submission for {where}.")


@cli.command()
@click.argument("course")
@term_option
@pass_context
def gradebook(context: CommandContext, course: str, term: str | None) -> None:
    """Save a Course's gradebook as CSV, or one per Course for an Offering.

    Each goes to $CANVAS_DATA_DIR/<term>/<course>/gradebook.csv.
    """
    root = student_data_folder(os.environ)
    for found in context.catalog.resolve(course, term):
        path = download_gradebook(context.client, found, root)
        click.echo(f"Saved the gradebook for {found.qualified_name} to {path}")


@cli.command("upload-scores")
@click.argument("course")
@click.argument("assignment")
@click.argument("scores", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@term_option
@click.option("--dry-run", is_flag=True, help="Show each student's score, and upload nothing.")
@pass_context
def upload_scores(
    context: CommandContext, course: str, assignment: str, scores: Path, term: str | None, dry_run: bool
) -> None:
    """Upload one assignment's scores from a CSV as Draft grades.

    SCORES is a CSV with login_id and score columns. Any row that matches no
    student stops the whole upload. Students see nothing until you Release the grades.
    """
    found_course = context.catalog.resolve_one(course, term)
    found_assignment = find_assignment(context.client, found_course, assignment)
    planned = plan_score_upload(context.client, found_course, found_assignment, scores)
    for row in planned.skipped:
        click.echo(f"Skipped {row}: no score")
    confirm_and_send(context, found_course, found_assignment, planned.planned, dry_run, yes=False)


@cli.command()
@click.argument("course")
@click.argument("file", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@term_option
@click.option("--force", is_flag=True, help="Overwrite edits made in Canvas since the last Push.")
@click.option("--rename-from", metavar="OLD_TITLE", help="Rename the page titled OLD_TITLE instead of making a new one.")
@click.option(
    "--key",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    help="A quiz's Answer key. Default: instructor/answer-keys/<quiz name>-key.md in its Course repo.",
)
@click.option("--dry-run", is_flag=True, help="Show what would be created or updated in each Course, and push nothing.")
@pass_context
def push(
    context: CommandContext,
    course: str,
    file: Path,
    term: str | None,
    force: bool,
    rename_from: str | None,
    key: Path | None,
    dry_run: bool,
) -> None:
    """Push a page or quiz from a Course repo into a Course, or every Course in an Offering, as a Draft.

    FILE is a markdown or Quarto file; its leading '# ' heading (or Quarto
    title) is the item's title. A file with '**Question 1** — *Type*'
    headings is a quiz, merged with its Answer key. An item with the same
    title is updated. If someone edited it in Canvas since your last Push,
    nothing is pushed until you rerun with --force. A page students can
    already see is updated only after you confirm; a Released quiz is refused.
    Due dates are never set or changed.
    """
    root = student_data_folder(os.environ)
    planned = plan_push(context.client, context.catalog.resolve(course, term), file, root, rename_from, key)
    blocked = [p for p in planned if p.action in ("edited", "unknown")]
    if blocked and not force:
        for p in blocked:
            if p.action == "edited":
                click.echo(f"{push_target(p)} was edited in Canvas since your last Push:")
            else:
                click.echo(
                    f"{push_target(p)} already exists in Canvas and was never pushed from here. "
                    f"Canvas (-) against the repo (+):"
                )
            click.echo(indent(p.differences, 2))
        raise click.ClickException("Nothing pushed. Bring the Canvas edits into the repo, or rerun with --force to overwrite them.")
    for p in planned:
        if p.action == "unchanged":
            click.echo(f"{push_target(p)} is unchanged.")
            continue
        if dry_run:
            click.echo(push_outcome(p, done=False))
            continue
        if p.released:
            students = recipients(context.client, [p.course])[0].students
            if not click.confirm(
                f"{push_target(p)} is already Released: {plural(students, 'student')} will see the change at once. Update it?"
            ):
                click.echo(f"Skipped {push_target(p)}.")
                continue
        send_push(context.client, p, root)
        click.echo(push_outcome(p, done=True))
    if dry_run:
        click.echo("Dry run: nothing pushed.")


@cli.command("release")
@click.argument("course")
@click.argument("file", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@term_option
@click.option("--dry-run", is_flag=True, help="Show where it would be Released and to how many students, and Release nothing.")
@pass_context
def release_command(context: CommandContext, course: str, file: Path, term: str | None, dry_run: bool) -> None:
    """Release a pushed page or quiz, so students can see it.

    FILE is the page or quiz file it was pushed from; the item with its title
    is Released in the Course, or every Course in an Offering, after one confirmation.
    """
    planned = plan_release(context.client, context.catalog.resolve(course, term), file)
    for p in planned:
        if p.released:
            click.echo(f"'{p.content.title}' in {p.course.qualified_name} is already Released.")
    pending = [p for p in planned if not p.released]
    if not pending:
        return
    content = pending[0].content
    students = sum(r.students for r in recipients(context.client, [p.course for p in pending]))
    where = f"{content.noun} '{content.title}' in {', '.join(p.course.qualified_name for p in pending)}"
    if dry_run:
        click.echo(f"Would release {where}: {plural(students, 'student')} would see it.")
        click.echo("Dry run: nothing released.")
        return
    if not click.confirm(f"Release {where}? {plural(students, 'student')} will see it"):
        click.echo("Nothing released.")
        return
    for p in pending:
        send_release(context.client, p)
    click.echo(f"Released {where}.")


def push_outcome(p: PlannedPush, done: bool) -> str:
    """What a Push does to one item, e.g. "Created Draft page 'Week 6' in bana4080-001-full"."""
    noun = p.content.noun
    state = "Released" if p.released else "Draft"
    if p.action == "create":
        verb, what = ("Created" if done else "Would create"), f"Draft {noun} {push_target(p)}"
    elif p.renaming is not None:
        verb, what = ("Renamed" if done else "Would rename"), f"{state} {noun} '{p.renaming}' to {push_target(p)}"
    else:
        verb, what = ("Updated" if done else "Would update"), f"{state} {noun} {push_target(p)}"
    return f"{verb} {what}."


def push_target(p: PlannedPush) -> str:
    return f"'{p.title}' in {p.course.qualified_name}"


def confirm_and_send(
    context: CommandContext,
    course: Course,
    assignment: Assignment,
    planned: list[PlannedGrade],
    dry_run: bool,
    yes: bool,
) -> None:
    """Show the grades, then send them as Drafts once confirmed. A
    change to a grade students can already see is confirmed one by one;
    `yes` confirms the Drafts only and skips those changes."""
    points = format_points(assignment.points_possible)
    click.echo(f"Grades for {assignment.name} in {course.qualified_name}:")
    for p in planned:
        click.echo(f"  {p.grade.name}: {format_score(p.grade.score)} / {points} ({grade_status(p)})")
        if dry_run:
            for c in p.grade.rubric:
                click.echo(f"    {c.criterion.description}: {format_score(c.points)} / {format_score(c.criterion.points)}")
                if c.comments:
                    click.echo(indent(c.comments, 6))
            if p.adds_comment:
                click.echo("    Comment:")
                click.echo(indent(p.grade.comment, 6))
    drafts = [p for p in planned if p.changed and not p.released]
    regrades = [p for p in planned if p.is_regrade]
    if not drafts and not regrades:
        click.echo("Nothing to upload: every grade already matches Canvas.")
        return
    students = sum(p.grade.student_count for p in drafts)
    if dry_run:
        if drafts:
            click.echo(
                f"Would upload {plural(len(drafts), 'Draft grade')} to {course.qualified_name} "
                f"({plural(students, 'student')})."
            )
        click.echo("Dry run: nothing uploaded.")
        return
    if drafts and not yes and not click.confirm(
        f"Upload {plural(len(drafts), 'Draft grade')} to {course.qualified_name} "
        f"({plural(students, 'student')})? Students see nothing until you Release them."
    ):
        click.echo("Nothing uploaded.")
        return
    if yes:
        term_flag = f" --term {course.term}" if course.term else ""
        for p in regrades:
            click.echo(
                f"Skipped {p.grade.name}'s Released grade ({format_points(p.old_score)} to "
                f"{format_score(p.grade.score)}): run `canvas upload {course.short_name} {assignment.id}"
                f"{term_flag}` without --yes to confirm it."
            )
        regrades = []
    approved = [
        p
        for p in regrades
        if click.confirm(
            f"{p.grade.name}'s grade in {course.qualified_name} is already Released. Change it from "
            f"{format_points(p.old_score)} to {format_score(p.grade.score)} "
            f"({plural(p.grade.student_count, 'student')} can see it)?"
        )
    ]
    if not drafts and not approved:
        click.echo("Nothing uploaded.")
        return
    keep_grades_as_drafts(context.client, assignment)
    for p in [*drafts, *approved]:
        send_grade(context.client, course, assignment, p)
    click.echo(
        f"Uploaded {plural(len(drafts), 'Draft grade')} "
        f"and {plural(len(approved), 'change')} to Released grades."
    )
    if drafts:
        click.echo(f"Check them in SpeedGrader, then run `canvas release-grades {course.short_name} {assignment.id}`.")


def confirm_and_send_quiz(
    context: CommandContext,
    course: Course,
    assignment: Assignment,
    planned: list[PlannedQuizGrade],
    dry_run: bool,
    yes: bool,
) -> None:
    """Show each student's question scores, then send them as Drafts once
    confirmed, as confirm_and_send does for an assignment."""
    click.echo(f"Question grades for {assignment.name} in {course.qualified_name}:")
    for p in planned:
        status = "unchanged" if not p.changed else "Released" if p.released else "Draft"
        click.echo(f"  {p.name} ({status}):")
        for c in p.changes:
            q = c.grade.question
            click.echo(f"    Question {q.number}: {format_score(c.grade.score)} / {q.points:g} ({c.was})")
            if dry_run and c.grade.comment.strip():
                click.echo(indent(c.grade.comment.strip(), 6))
        if p.fudge_points is not None:
            click.echo(f"    Fudge points: {format_score(p.fudge_points)} (was {format_score(p.fudge_was)})")
        for k in p.kept:
            click.echo(f"    Question {k.question.number}: keeps the existing score")
    drafts = [p for p in planned if p.changed and not p.released]
    regrades = [p for p in planned if p.is_regrade]
    if not drafts and not regrades:
        click.echo("Nothing to upload: every question already matches Canvas or keeps its existing score.")
        return
    if not assignment.post_manually:
        click.echo(
            f"{assignment.name} posts grades automatically: the upload first switches it to manual posting, "
            "so these stay Drafts. Grades students can already see stay visible."
        )
    if dry_run:
        if drafts:
            click.echo(f"Would upload Draft grades for {plural(len(drafts), 'student')} to {course.qualified_name}.")
        click.echo("Dry run: nothing uploaded.")
        return
    if drafts and not yes and not click.confirm(
        f"Upload Draft grades for {plural(len(drafts), 'student')} to {course.qualified_name}? "
        "Students see nothing until you Release them."
    ):
        click.echo("Nothing uploaded.")
        return
    if yes:
        term_flag = f" --term {course.term}" if course.term else ""
        for p in regrades:
            click.echo(
                f"Skipped {p.name}'s Released grade: run `canvas upload {course.short_name} {assignment.id}"
                f"{term_flag}` without --yes to confirm it."
            )
        regrades = []
    approved = [
        p
        for p in regrades
        if click.confirm(
            f"{p.name}'s grade in {course.qualified_name} is already Released. Change "
            f"{released_change(p)} the student can see?"
        )
    ]
    if not drafts and not approved:
        click.echo("Nothing uploaded.")
        return
    keep_grades_as_drafts(context.client, assignment)
    for p in [*drafts, *approved]:
        send_quiz_grade(context.client, course, assignment, p)
    click.echo(
        f"Uploaded Draft grades for {plural(len(drafts), 'student')} "
        f"and {plural(len(approved), 'change')} to Released grades."
    )
    if drafts:
        click.echo(f"Check them in SpeedGrader, then run `canvas release-grades {course.short_name} {assignment.id}`.")


def released_change(p: PlannedQuizGrade) -> str:
    """What an upload would change in a Released quiz grade, as words."""
    parts = [plural(len(p.changes), "question")] if p.changes else []
    if p.fudge_points is not None:
        parts.append("the fudge points")
    return " and ".join(parts)


def grade_status(p: PlannedGrade) -> str:
    if not p.changed:
        return "unchanged"
    if p.released:
        status = f"Released, was {format_points(p.old_score)}"
    else:
        status = "new" if p.old_score is None else f"Draft, was {format_points(p.old_score)}"
    if p.adds_comment and p.earlier_comments:
        status += f"; adds a new comment, {plural(p.earlier_comments, 'earlier comment')} stay"
    return status


# --- output helpers --------------------------------------------------------


def criterion_json(c: Criterion) -> dict[str, Any]:
    return {
        "id": c.id,
        "description": c.description,
        "long_description": c.long_description,
        "points": c.points,
        "ratings": [{"description": r.description, "points": r.points} for r in c.ratings],
    }


def assignment_json(a: Assignment) -> dict[str, Any]:
    return {
        "canvas_id": a.id,
        "name": a.name,
        "points_possible": a.points_possible,
        "due_at": a.due_at,
        "submission_types": a.submission_types,
        "graded_as_group": a.graded_as_group,
        "group_set_id": a.group_set_id,
        "graded_individually": a.graded_individually,
        "has_rubric": a.has_rubric,
        "published": a.published,
    }


def graded_as(a: Assignment) -> str:
    if a.graded_as_group:
        return "group"
    return "student (group set)" if a.group_set_id is not None else "student"


def format_points(points: float | None) -> str:
    return "-" if points is None else f"{points:g}"


def course_json(c: Course) -> dict[str, Any]:
    return {
        "name": c.short_name,
        "offering": c.offering,
        "section": c.section,
        "term": c.term,
        "part_of_term": c.part_of_term,
        "published": c.published,
        "sandbox": c.is_sandbox,
        "canvas_id": c.id,
        "title": c.name,
    }


def emit_json(data: Any) -> None:
    click.echo(json.dumps(data, indent=2))


def emit_table(headers: Sequence[str], rows: Sequence[Sequence[str]]) -> None:
    if not rows:
        click.echo("  (none)")
        return
    widths = [max(len(h), *(len(r[i]) for r in rows)) for i, h in enumerate(headers)]
    for row in [list(headers), *rows]:
        click.echo("  " + "  ".join(cell.ljust(w) for cell, w in zip(row, widths)).rstrip())


def indent(text: str, spaces: int) -> str:
    return "\n".join(" " * spaces + line if line else "" for line in text.splitlines())


def read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError as exc:
        raise click.FileError(str(path), exc.strerror) from exc


def question_range(text: str | None) -> range | None:
    if text is None:
        return None
    first, _, last = text.partition("-")
    try:
        start, end = int(first), int(last or first)
    except ValueError:
        raise click.BadParameter(f"{text!r} is not a range like 1-36.", param_hint="--questions") from None
    if start < 1 or end < start:
        raise click.BadParameter(f"{text!r} is not a range like 1-36.", param_hint="--questions")
    return range(start, end + 1)


def plural(count: int, noun: str) -> str:
    return f"{count} {noun}" if count == 1 else f"{count} {noun}s"


def yes_no(flag: bool) -> str:
    return "yes" if flag else "no"


def main() -> None:
    cli(obj={})
