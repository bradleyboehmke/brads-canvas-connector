"""The `canvas` command: a thin layer over the library."""

from __future__ import annotations

import json
import os
from collections.abc import Callable, Sequence
from typing import Any

import click

from canvas_connector.assignments import Assignment, Criterion, find_assignment, list_assignments
from canvas_connector.client import CanvasClient, CanvasError, ConfigError
from canvas_connector.courses import Course, CourseCatalog
from canvas_connector.roster import list_groups, list_students

# Errors the user can act on: shown as one clear line, never a traceback.
USER_ERRORS: tuple[type[Exception], ...] = (ConfigError, CanvasError, LookupError, ValueError)


class ConnectorGroup(click.Group):
    def invoke(self, ctx: click.Context) -> Any:
        try:
            return super().invoke(ctx)
        except USER_ERRORS as exc:
            raise click.ClickException(str(exc)) from exc


class CommandContext:
    """What a command needs: a Canvas client and the Course catalog, each made on first use."""

    def __init__(self, client: CanvasClient | None = None) -> None:
        self._client = client
        self._catalog: CourseCatalog | None = None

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


pass_context = click.make_pass_decorator(CommandContext)


@click.group(cls=ConnectorGroup)
@click.pass_context
def cli(ctx: click.Context) -> None:
    """Manage UC courses on Canvas."""
    # Tests pass a client in; otherwise it is built from the environment
    # when a command first needs Canvas, so `--help` works without a token.
    ctx.obj = CommandContext(ctx.ensure_object(dict).get("client"))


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


def yes_no(flag: bool) -> str:
    return "yes" if flag else "no"


def main() -> None:
    cli(obj={})
