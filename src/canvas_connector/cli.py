"""The `canvas` command: a thin layer over the library."""

from __future__ import annotations

import json
import os
from collections.abc import Callable, Sequence
from datetime import date, datetime, tzinfo
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import click

from canvas_connector.announcements import Announcement, parse_post_time, recipients, release
from canvas_connector.assignments import Assignment, Criterion, find_assignment, list_assignments
from canvas_connector.client import CanvasClient, CanvasError, ConfigError
from canvas_connector.content import PlannedPush, plan_push, plan_release, send_push, send_release
from canvas_connector.courses import EASTERN, Course, CourseCatalog, term_of
from canvas_connector.gradebook import download_gradebook, plan_score_upload
from canvas_connector.grading import (
    PlannedGrade,
    feedback_folder,
    format_score,
    keep_grades_as_drafts,
    plan_feedback_upload,
    RELEASE_DONE,
    RELEASE_FAILED,
    release_grades,
    release_plan,
    send_comment,
    send_grade,
    split_header,
    write_blank_feedback,
)
from canvas_connector import course_desk as desk_store
from canvas_connector import digest as dg
from canvas_connector import digest_memory as dg_memory
from canvas_connector import digest_sources as dg_sources
from canvas_connector import notebooks as nb
from canvas_connector import todos as td
from canvas_connector import upload_check as uc
from canvas_connector import upload_check_sources as uc_sources
from canvas_connector import week as wk
from canvas_connector import week_sources as wk_sources
from canvas_connector import predictions as pr
from canvas_connector.matches import DEFAULT_THRESHOLD, REPORT_FILE, Answer, find_matches, read_answers, report
from canvas_connector.quiz_grading import (
    PlannedQuizGrade,
    QuizQuestion,
    hand_graded_questions,
    plan_quiz_upload,
    quiz_attempts,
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


def labels_options(f: Callable[..., Any]) -> Callable[..., Any]:
    for option in reversed([
        click.option("--question", "question", type=int, required=True,
                     help="The Predictions question's number in the quiz, as `canvas feedback` numbers it."),
        click.option("--labels", type=click.Path(exists=True, dir_okay=False, path_type=Path), required=True,
                     help="The hidden labels: a CSV with one row per test customer, in test-set order."),
        click.option("--label-column", default="Status", show_default=True, help="The labels' column."),
        click.option("--positive", default="Left", show_default=True, help="The label of the positive class."),
    ]):
        f = option(f)
    return f


class PredictionsSetup:
    """What both predictions commands read: the Course, the quiz, the question,
    the labels, and each student's Feedback file and downloaded folder."""

    def __init__(
        self, context: CommandContext, course: Course, assignment: str, question: int,
        labels: Path, label_column: str, positive: str,
    ) -> None:
        if not pr.is_ignored_or_outside_repo(labels):
            raise click.ClickException(
                f"The labels file {labels} is inside a git repository that doesn't ignore it, so it could be "
                "committed. Add it to that repository's .gitignore first."
            )
        root = student_data_folder(os.environ)
        self.course = course
        self.assignment = find_assignment(context.client, self.course, assignment)
        if self.assignment.quiz_id is None:
            raise click.ClickException(f"{self.assignment.name} is not a quiz; a Predictions question is a quiz question.")
        self.folder = assignment_folder(root, self.course, self.assignment)
        if not (self.folder / "submissions").is_dir():
            raise click.ClickException(
                f"No downloaded submissions in {self.folder}. Run `canvas download {self.course.short_name} "
                f"{self.assignment.id}` first."
            )
        questions = hand_graded_questions(context.client, self.course, self.assignment)
        found = next((q for q in questions if q.number == question), None)
        if found is None:
            known = ", ".join(str(q.number) for q in questions)
            raise click.ClickException(
                f"Question {question} is not a Hand-graded question of {self.assignment.name} (those are {known})."
            )
        self.question: QuizQuestion = found
        self.labels = pr.read_labels(labels, label_column, positive)
        feedback = feedback_folder(root, self.course, self.assignment)
        self.feedback = sorted(p for p in feedback.glob("*.md") if not p.name.startswith(".")) if feedback.is_dir() else []
        if not self.feedback:
            raise click.ClickException(
                f"No Feedback files in {feedback}. Run `canvas feedback {self.course.short_name} "
                f"{self.assignment.id}` first."
            )

    def submission(self, feedback_file: Path) -> Path:
        return self.folder / "submissions" / feedback_file.stem

    def score(self, feedback_file: Path) -> pr.Result:
        recovered = pr.recovered_folder(self.folder, self.question.number) / f"{feedback_file.stem}.csv"
        return pr.score_student(self.submission(feedback_file), recovered, self.labels, self.question.number)


@cli.command()
@click.argument("course")
@click.argument("assignment")
@labels_options
@term_option
@pass_context
def predictions(
    context: CommandContext, course: str, assignment: str, question: int, labels: Path, label_column: str,
    positive: str, term: str | None,
) -> None:
    """Score a quiz's Predictions question by ROC AUC against hidden labels.

    For each student, uses the first of: a CSV uploaded to the question; a CSV
    attached to a submission comment; a recovered file in
    grading-work/q<N>-recovered/<student>.csv. The last two cost the Format
    penalty. Records the AUC, status, Format penalty and notes in the question's
    section of each Feedback file, leaving its score, comment and notes alone,
    and writes q<N>-predictions.md in the assignment folder. Only counts are
    printed. Score the section with `canvas curve`.
    """
    setup = PredictionsSetup(context, context.catalog.resolve_one(course, term), assignment, question, labels,
                             label_column, positive)
    q = setup.question
    existing = {
        a.submission.submitter.canvas_id: a.questions.get(q.id)
        for a in quiz_attempts(context.client, setup.course, setup.assignment)
    }
    done: list[pr.StudentResult] = []
    skipped = 0
    for path in setup.feedback:
        if not setup.submission(path).is_dir():
            skipped += 1
            continue
        header, _ = split_header(path.read_text(encoding="utf-8"))
        header = header or {}
        try:
            canvas_id: int | None = int(header.get("canvas_user_id", ""))
        except ValueError:
            canvas_id = None
        canvas_now = existing.get(canvas_id) if canvas_id is not None else None
        written = pr.write_result(path, q, setup.score(path), canvas_now)
        done.append(pr.StudentResult(header.get("student") or path.stem, path.stem, written))
    report_path = setup.folder / pr.REPORT_FILE.format(question=q.number)
    report_path.write_text(
        pr.report(done, setup.assignment.name, setup.course.qualified_name, q), encoding="utf-8"
    )
    click.echo(f"Scored {plural(len(done), 'submission')}: {pr.counts_line([d.result for d in done])}.")
    if skipped:
        click.echo(f"Skipped {plural(skipped, 'Feedback file')} with no downloaded submission.")
    click.echo(f"Wrote {report_path}")


@cli.command("curve")
@click.argument("course")
@click.argument("assignment")
@labels_options
@click.option("--base", type=float, default=pr.CurveSettings.base, show_default=True, help="Points for an AUC at the average.")
@click.option("--spread", type=float, default=pr.CurveSettings.spread, show_default=True, help="Points between the average and the best AUC.")
@click.option("--floor", type=float, default=pr.CurveSettings.floor, show_default=True, help="The fewest points for anyone with an AUC.")
@click.option("--top", type=float, default=pr.CurveSettings.top, show_default=True, help="The most points.")
@click.option("--unrecoverable", type=float, default=pr.CurveSettings.unrecoverable, show_default=True,
              help="Points for a file whose predictions can't be recovered.")
@click.option("--cutoff", type=float,
              help="An AUC at or above this scores at least --base, before the Format penalty. Default: no cutoff.")
@click.option("--no-penalty", "waive_penalty", is_flag=True,
              help="Waive the Format penalty: a penalized file scores as if it had none. The penalty is still recorded.")
@click.option("--average", type=float, help="A frozen average AUC, given with --best, from the Grading summary.")
@click.option("--best", type=float, help="A frozen best AUC, given with --average.")
@click.option("--dry-run", is_flag=True, help="Print the curve's table, and write nothing.")
@term_option
@pass_context
def curve_command(
    context: CommandContext, course: str, assignment: str, question: int, labels: Path, label_column: str,
    positive: str, base: float, spread: float, floor: float, top: float, unrecoverable: float,
    cutoff: float | None, waive_penalty: bool, average: float | None, best: float | None, dry_run: bool,
    term: str | None,
) -> None:
    """Curve a Predictions question and score each Feedback file.

    COURSE is a Course, curved on its own, or an Offering, whose Courses are
    curved together: one average and best from every student in them. Reads
    what `canvas predictions` recorded, recomputes each AUC at full precision
    from the same files, and writes each score into the question's heading:
    min(top, max(floor, base + spread x (AUC - average) / (best - average))),
    raised to base for an AUC at or above --cutoff, less 2 for a Format
    penalty (unless --no-penalty waives it) and never below floor;
    unrecoverable gets --unrecoverable and missing gets 0. Refuses, writing
    nothing in any Course, while any student needs Recovery. Writes the curve
    to each Course's Grading summary; give its --average and --best to score
    a late file without moving anyone else.
    Only counts and an unnamed table are printed.
    """
    if (average is None) != (best is None):
        raise click.UsageError("Give --average and --best together, to reuse a frozen curve.")
    setups = [
        PredictionsSetup(context, found, assignment, question, labels, label_column, positive)
        for found in context.catalog.resolve(course, term)
    ]
    results: dict[Path, pr.Result] = {}
    course_of: dict[Path, PredictionsSetup] = {}
    behind: list[str] = []
    waiting: list[tuple[PredictionsSetup, int]] = []
    for setup in setups:
        command = f"canvas predictions {setup.course.short_name} {setup.assignment.id} --question {question}"
        out_of_date = 0
        needs = 0
        for path in setup.feedback:
            recorded = pr.read_result(path, question)
            if recorded is None or not setup.submission(path).is_dir():
                out_of_date += 1
                continue
            if recorded.status == pr.UNRECOVERABLE:
                results[path] = recorded
            else:
                rescored = setup.score(path)
                if not pr.still_matches(recorded, rescored):
                    out_of_date += 1
                    continue
                results[path] = rescored
            course_of[path] = setup
            needs += results[path].status == pr.NEEDS_RECOVERY
        if out_of_date:
            behind.append(
                f"{plural(out_of_date, 'Feedback file')} {'has' if out_of_date == 1 else 'have'} no up-to-date "
                f"result for Question {question}. Run `{command}` first."
            )
        if needs:
            waiting.append((setup, needs))
    if behind:
        raise click.ClickException("\n".join(behind))
    if waiting:
        raise click.ClickException("\n".join(
            f"{plural(needs, 'student')} {'needs' if needs == 1 else 'need'} recovery: see "
            f"{setup.folder / pr.REPORT_FILE.format(question=question)}. Recover or mark each one, then run "
            f"`canvas predictions {setup.course.short_name} {setup.assignment.id} --question {question}` again."
            for setup, needs in waiting
        ))
    settings = pr.CurveSettings(base, spread, floor, top, unrecoverable, cutoff=cutoff, waive_penalty=waive_penalty)
    frozen = (average, best) if average is not None and best is not None else None
    by_key = {str(p): r for p, r in results.items()}
    found = pr.curve(by_key, settings, frozen)
    names = [setup.course.qualified_name for setup in setups]
    click.echo(f"Curve for Question {question} in {', '.join(names)}: average AUC {found.average:.4f}, "
               f"best {found.best:.4f}{' (frozen)' if frozen else ''}.")
    rows = sorted(results.items(), key=lambda item: (-found.scores[str(item[0])], item[1].status))
    emit_table(
        ["STATUS", "ROC AUC", "PENALTY", "SCORE"],
        [[r.status, f"{r.auc:.4f}" if r.auc is not None else "-", str(r.penalty),
          format_score(found.scores[str(p)])] for p, r in rows],
    )
    if dry_run:
        click.echo("Dry run: nothing written.")
        return
    pooled = sum(1 for r in results.values() if r.auc is not None)
    for setup in setups:
        mine = {str(p): r for p, r in results.items() if course_of[p] is setup}
        for key in mine:
            pr.write_score(Path(key), question, found.scores[key])
        summary = setup.folder / pr.SUMMARY_FILE
        pr.replace_summary_section(
            summary, question,
            pr.curve_section(setup.question, mine, found, settings, frozen is not None, pooled,
                             names if len(setups) > 1 else []),
        )
        click.echo(f"Scored Question {question} in {plural(len(mine), 'Feedback file')} of "
                   f"{setup.course.qualified_name}.")
        click.echo(f"Wrote the curve to {summary}")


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
    """Release an assignment's Draft grades, so every student sees theirs at once.

    Canvas releases only submissions it marks graded: a quiz with any question
    still unscored, even a 0-point upload question, stays pending review and
    hidden. Those are named before anything is released. Afterward, it waits
    for Canvas to finish and reports who can actually see their grade.
    """
    found_course = context.catalog.resolve_one(course, term)
    found_assignment = find_assignment(context.client, found_course, assignment)
    plan = release_plan(context.client, found_course, found_assignment)
    where = f"{found_assignment.name} in {found_course.qualified_name}"
    if not plan.ready:
        click.echo(f"No Draft grades {'Canvas will release' if plan.waiting else 'to Release'} for {where}.")
        _echo_waiting(plan.waiting, more=False)
        return
    _echo_waiting(plan.waiting, more=True)
    if dry_run:
        click.echo(f"Dry run: releasing {where}, {plural(len(plan.ready), 'student')} would see their grade. "
                   "Nothing released.")
        return
    if not yes and not click.confirm(
        f"Release grades for {where}? {plural(len(plan.ready), 'student')} will see their grade"
    ):
        click.echo("Nothing released.")
        return
    state = release_grades(context.client, found_assignment)
    if state == RELEASE_FAILED:
        raise click.ClickException(f"Canvas couldn't finish releasing grades for {where}. Check the assignment in Canvas.")
    after = release_plan(context.client, found_course, found_assignment)
    still = [name for name in plan.ready if name in after.ready]
    shown = len(plan.ready) - len(still)
    click.echo(f"Released grades for {where}: {plural(shown, 'student')} can now see their grade.")
    if state != RELEASE_DONE:
        click.echo(f"Canvas is still releasing. Run `canvas release-grades {found_course.short_name} "
                   f"{found_assignment.id} --dry-run` in a few minutes to see who's left.")
    elif still:
        click.echo(f"{plural(len(still), 'student')} still can't see theirs: {'; '.join(still)}")


def _echo_waiting(names: list[str], more: bool) -> None:
    """Name the students with a score that a Release would leave hidden."""
    if not names:
        return
    who = f"{len(names)} more {'has' if len(names) == 1 else 'have'}" if more else (
        f"{plural(len(names), 'student')} {'has' if len(names) == 1 else 'have'}")
    it = "it" if len(names) == 1 else "them"
    click.echo(f"{who} a score but {'isn' if len(names) == 1 else 'aren'}'t marked graded in Canvas, so a Release "
               f"leaves {it} hidden: {'; '.join(names)}. On a quiz, give every question a score, even a 0-point "
               "upload question, and upload again.")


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


@cli.group(invoke_without_command=True)
@click.option("--since", metavar="WHEN", help="Start here instead of the last run: 48h, 3d or a date (2026-12-01).")
@click.option("--course", "course_names", multiple=True, metavar="NAME", help="Only this Course or Offering (repeatable).")
@term_option
@json_option
@click.pass_context
def digest(
    ctx: click.Context, since: str | None, course_names: tuple[str, ...], term: str | None, as_json: bool
) -> None:
    """What came in since the last digest, from every active Course: inbox,
    Open Forum, other discussions, submission comments, tomorrow's
    announcements and roster changes. Reads Canvas without marking anything
    read; the report goes to course-desk/digest/ in your Canvas files, with a
    copy in $CANVAS_DATA_DIR/digest/ when that is set."""
    if ctx.invoked_subcommand is not None:
        return
    context: CommandContext = ctx.obj
    now = context.now
    partial = bool(since or course_names or term)
    if course_names:
        courses = unique_courses(c for name in course_names for c in context.catalog.resolve(name, term))
    else:
        courses = context.catalog.active(now, term)
    memory = dg_memory.load_memory(context.client)
    start = dg.window_start(memory, dg.parse_since(since, now) if since else None, now)
    me = int(context.client.get("/users/self")["id"])
    found = dg.build_digest(context.client, courses, memory, start, now, me)
    saved = desk_store.save_report(context.client, os.environ, "digest", dg.report_name(now, partial), dg.render_markdown(found))
    if not partial:
        dg_memory.save_memory(context.client, dg.remember(memory, found, now))
    if as_json:
        click.echo(dg.render_json(found, saved.canvas_path, partial, saved.local))
        return
    for kinds, heading, _prefix in dg.SECTIONS:
        click.echo(f"{heading}: {sum(1 for i in found.items if i.kind in kinds)}")
    echo_saved(saved)
    if partial:
        click.echo("Partial run (--since, --course or --term): the digest's memory was not updated.")


@digest.command("clear")
@click.argument("entry_ids", nargs=-1, required=True, type=int)
@pass_context
def digest_clear(context: CommandContext, entry_ids: tuple[int, ...]) -> None:
    """Take Open Forum posts off the "still unanswered" list without replying
    in Canvas. ENTRY_IDS are the clear ids the digest shows."""
    courses = context.catalog.active(context.now)
    owner: dict[int, Course] = {}
    for course in courses:
        for eid in dg_sources.open_forum_entry_ids(context.client, course):
            owner.setdefault(eid, course)
    unknown = [str(e) for e in entry_ids if e not in owner]
    if unknown:
        raise click.ClickException(
            f"No Open Forum post with id {', '.join(unknown)} in your active Courses. Nothing was cleared."
        )
    memory = dg_memory.load_memory(context.client)
    for eid in entry_ids:
        course = owner[eid]
        kept = memory.courses.setdefault(course.id, dg_memory.CourseMemory(course.qualified_name))
        if eid not in kept.cleared:
            kept.cleared.append(eid)
    dg_memory.save_memory(context.client, memory)
    for eid in entry_ids:
        click.echo(f"Cleared {eid} in {owner[eid].short_name}.")


@cli.command()
@click.option("--course", "course_names", multiple=True, metavar="NAME", help="Only this Course or Offering (repeatable).")
@term_option
@click.option("--week", "week_day", metavar="DATE", help="The week containing this date (2027-01-20) instead of this week.")
@json_option
@pass_context
def week(context: CommandContext, course_names: tuple[str, ...], term: str | None, week_day: str | None, as_json: bool) -> None:
    """The Week ahead, Monday to Sunday across every active Course: what needs a
    fix, the grading backlog, what's due, announcements, peer reviews owed,
    last week's missing work, what's still open and your To-dos. Reads Canvas
    without changing it; the report goes to course-desk/week/ in your Canvas
    files, with a copy in $CANVAS_DATA_DIR/week/ when that is set."""
    now = context.now
    partial = bool(course_names or term or week_day)
    start, end = wk.week_bounds(parse_day(week_day, "--week") if week_day else now.astimezone(EASTERN).date())
    if course_names:
        courses = unique_courses(c for name in course_names for c in context.catalog.resolve(name, term))
    else:
        courses = context.catalog.active(now, term)
    memory = dg_memory.load_memory(context.client)
    me = int(context.client.get("/users/self")["id"])
    weeks = [
        wk_sources.gather_course(context.client, c, start, end, now,
                                 set(memory.courses[c.id].cleared) if c.id in memory.courses else set())
        for c in courses
    ]
    built = wk.build_week(weeks, td.list_todos(context.client, courses),
                          wk_sources.unread_messages(context.client, me, now, courses), start, now)
    saved = desk_store.save_report(context.client, os.environ, "week", wk.report_name(start, partial), wk.render_markdown(built))
    if as_json:
        click.echo(wk.render_json(built, saved.canvas_path, saved.local, partial))
        return
    for heading, groups in built.sections:
        click.echo(f"{heading}: {sum(1 for _label, lines in groups for line in lines if line.startswith('- '))}")
    echo_saved(saved)
    if partial:
        click.echo("Partial run (--course, --term or --week): saved under its own name.")


@cli.command("upload-check")
@click.option("--course", "course_names", multiple=True, metavar="NAME", help="Only this Course or Offering (repeatable).")
@term_option
@click.option("--quiz", metavar="QUIZ", help="Only this quiz: its Canvas quiz or assignment id, or part of its title.")
@click.option("--apply", "apply_changes", is_flag=True, help="Write the scores and comments. Without it, nothing is written.")
@json_option
@pass_context
def upload_check(
    context: CommandContext, course_names: tuple[str, ...], term: str | None, quiz: str | None, apply_changes: bool,
    as_json: bool,
) -> None:
    """The Upload check: score each due homework quiz's notebook upload
    questions. A notebook with a code cell earns the points; a wrong file gets a zero
    and a comment asking for the .ipynb within the 7-day Fix window; no file
    gets a zero. A notebook whose Part B homework questions aren't filled in, or identical to another
    student's, is held for you.
    Questions that already have a score are never changed. Previews by
    default; --apply writes. The report goes to course-desk/upload-check/."""
    now = context.now
    partial = bool(course_names or term or quiz)
    if course_names:
        courses = unique_courses(c for name in course_names for c in context.catalog.resolve(name, term))
    else:
        courses = context.catalog.active(now, term)
    me = int(context.client.get("/users/self")["id"])
    quizzes: list[uc.QuizRun] = []
    failed: list[tuple[Course, str]] = []
    for c in courses:
        try:
            quizzes += uc_sources.gather_course(context.client, c, me, now, quiz)
        except CanvasError as exc:
            failed.append((c, str(exc)))
    check = uc.plan_check(quizzes, me, now, failed, courses)
    name = uc.report_name(now, partial)
    logs: list[Path] = []
    if apply_changes:
        uc_sources.apply_check(context.client, check)
        logs = uc_sources.log_changes(os.environ, check, f"{desk_store.DESK_FOLDER}/upload-check/{name}")
    saved = desk_store.save_report(context.client, os.environ, "upload-check", name, uc.render_markdown(check, apply_changes))
    if as_json:
        click.echo(uc.render_json(check, apply_changes, saved.canvas_path, saved.local, partial))
        return
    for kind, (title, _each) in uc.LABELS.items():
        count = sum(1 for o in check.outcomes if o.kind == kind)
        if count:
            click.echo(f"{title}: {count}")
    if not check.outcomes:
        click.echo("No upload questions to score.")
    for c, error in failed:
        click.echo(f"Not checked: {c.short_name}: {error}")
    for problem in check.write_errors:
        click.echo(f"Write failed: {problem}")
    echo_saved(saved)
    for log in logs:
        click.echo(f"Change log: {log}")
    if apply_changes and not logs and any(o.score is not None or o.comment for o in check.outcomes):
        click.echo("No change log written: CANVAS_DATA_DIR is not set.")
    if not apply_changes:
        click.echo("Preview only: nothing was written. Run again with --apply to write it.")
    if partial:
        click.echo("Partial run (--course, --term or --quiz): saved under its own name.")


@cli.group()
def todo() -> None:
    """Your To-dos: dated reminders kept as Canvas planner notes, which students never see."""


@todo.command("add")
@click.argument("title")
@click.option("--date", "day", metavar="DATE", required=True, help="The day it's due, e.g. 2027-02-08 (Canvas needs one).")
@click.option("--course", "course_name", metavar="NAME", help="A Course, or an Offering for one note per Course.")
@term_option
@pass_context
def todo_add(context: CommandContext, title: str, day: str, course_name: str | None, term: str | None) -> None:
    """Add a To-do. With --course, the Course is found in the Term the date
    falls in (Feb 8, 2027 is in 27SS), even before that Term is published."""
    when = parse_day(day, "--date")
    term = term or term_of(when)
    targets: list[Course | None] = list(context.catalog.resolve(course_name, term)) if course_name else [None]
    for course in targets:
        made = td.add_todo(context.client, title, when, course)
        click.echo(f"Added To-do {made.id}: {title} on {when}{f' for {course.short_name}' if course else ''}")


def todo_groups(context: CommandContext) -> list[list[td.Todo]]:
    """Every To-do, in any Term (one for a Term not yet started included), grouped."""
    return td.group_todos(td.list_todos(context.client, context.catalog.every_term()))


def describe_todo(notes: list[td.Todo]) -> str:
    first = notes[0]
    day = f"{first.day:%a %b} {first.day.day}" if first.day else "no date"
    courses = ", ".join(n.course.short_name for n in notes if n.course)
    return f"[id {first.id}] {day}  {first.title}{f' ({courses})' if courses else ''}"


@todo.command("list")
@pass_context
def todo_list(context: CommandContext) -> None:
    """List the To-dos not yet done, by date."""
    groups = [g for g in todo_groups(context) if not all(n.done for n in g)]
    groups.sort(key=lambda g: (g[0].day or date.max, g[0].id))
    for notes in groups:
        click.echo(describe_todo(notes))
    if not groups:
        click.echo("No To-dos.")


@todo.command("done")
@click.argument("todo_ids", nargs=-1, required=True, type=int)
@pass_context
def todo_done(context: CommandContext, todo_ids: tuple[int, ...]) -> None:
    """Mark To-dos done. TODO_IDS are the ids `canvas todo list` and the Week
    ahead show; a To-do made for an Offering is marked done in every Course."""
    groups = todo_groups(context)
    chosen = [next((g for g in groups if any(n.id == i for n in g)), None) for i in todo_ids]
    unknown = [str(i) for i, g in zip(todo_ids, chosen) if g is None]
    if unknown:
        raise click.ClickException(f"No To-do with id {', '.join(unknown)}. Nothing was marked done.")
    for notes in chosen:
        assert notes is not None
        td.mark_done(context.client, notes)
        click.echo(f"Done: {describe_todo(notes)}")


@cli.group()
def desk() -> None:
    """The Course Desk folder (course-desk/ in your Canvas files)."""


@desk.command("save")
@click.argument("file", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--kind", type=click.Choice(desk_store.KINDS), required=True, help="Which report it goes beside.")
@pass_context
def desk_save(context: CommandContext, file: Path, kind: str) -> None:
    """Save a file, such as a triage file, beside its report in course-desk/<kind>/,
    replacing one with the same name, plus a copy in $CANVAS_DATA_DIR/<kind>/."""
    echo_saved(desk_store.save_report(context.client, os.environ, kind, file.name, read_text(file)))


def parse_day(text: str, option: str) -> date:
    try:
        return date.fromisoformat(text.strip())
    except ValueError:
        raise click.BadParameter(f"'{text}' is not a date like 2027-02-08.", param_hint=option) from None


def echo_saved(saved: desk_store.SavedReport) -> None:
    click.echo(f"Report: {saved.canvas_path} (in your Canvas files)")
    if saved.local is not None:
        click.echo(f"Local copy: {saved.local}")


def unique_courses(courses: Any) -> list[Course]:
    seen: dict[int, Course] = {}
    for c in courses:
        seen.setdefault(c.id, c)
    return list(seen.values())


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
