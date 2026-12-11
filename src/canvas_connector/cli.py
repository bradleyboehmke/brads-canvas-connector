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
from canvas_connector.courses import Course, CourseCatalog
from canvas_connector.roster import list_groups, list_students
from canvas_connector.submissions import download_submissions, student_data_folder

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


def read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError as exc:
        raise click.FileError(str(path), exc.strerror) from exc


def plural(count: int, noun: str) -> str:
    return f"{count} {noun}" if count == 1 else f"{count} {noun}s"


def yes_no(flag: bool) -> str:
    return "yes" if flag else "no"


def main() -> None:
    cli(obj={})
