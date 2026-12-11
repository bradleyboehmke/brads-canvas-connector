"""Reading a Course's assignments and their rubrics."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from canvas_connector.client import CanvasClient
from canvas_connector.courses import Course


class AssignmentNotFound(LookupError):
    """An assignment name or id matched no assignment, or more than one."""


@dataclass(frozen=True)
class Rating:
    description: str
    points: float


@dataclass(frozen=True)
class Criterion:
    id: str
    description: str
    long_description: str
    points: float
    ratings: list[Rating] = field(default_factory=list)


@dataclass(frozen=True)
class Assignment:
    id: int
    name: str
    points_possible: float | None
    due_at: str | None
    submission_types: list[str]
    group_set_id: int | None
    graded_individually: bool
    published: bool
    rubric: list[Criterion]
    post_manually: bool = False  # new grades stay Drafts until Released
    quiz_id: int | None = None  # set when the assignment is a quiz

    @property
    def graded_as_group(self) -> bool:
        """One grade per group: it has a group set and isn't graded per student."""
        return self.group_set_id is not None and not self.graded_individually

    @property
    def has_rubric(self) -> bool:
        return bool(self.rubric)


def list_assignments(client: CanvasClient, course: Course) -> list[Assignment]:
    return [_parse(raw) for raw in client.get_all(f"/courses/{course.id}/assignments")]


def find_assignment(client: CanvasClient, course: Course, ref: str) -> Assignment:
    """An assignment by Canvas id, exact name, or a piece of its name (case ignored)."""
    assignments = list_assignments(client, course)
    key = ref.strip().lower()
    for matcher in (
        lambda a: str(a.id) == key,
        lambda a: a.name.lower() == key,
        lambda a: key in a.name.lower(),
    ):
        matches = [a for a in assignments if matcher(a)]
        if len(matches) == 1:
            return matches[0]
        if len(matches) > 1:
            listing = "\n".join(f"  - {a.name} (Canvas id {a.id})" for a in matches)
            raise AssignmentNotFound(
                f"'{ref}' matches {len(matches)} assignments in {course.short_name}; "
                f"use the full name or Canvas id:\n{listing}"
            )
    raise AssignmentNotFound(
        f"No assignment matching '{ref}' in {course.short_name}. "
        f"Run `canvas assignments {course.short_name}` to see them."
    )


def _parse(raw: dict[str, Any]) -> Assignment:
    points = raw.get("points_possible")
    return Assignment(
        id=int(raw["id"]),
        name=str(raw.get("name") or ""),
        points_possible=float(points) if points is not None else None,
        due_at=raw.get("due_at"),
        submission_types=list(raw.get("submission_types") or []),
        group_set_id=int(raw["group_category_id"]) if raw.get("group_category_id") is not None else None,
        graded_individually=bool(raw.get("grade_group_students_individually", False)),
        published=bool(raw.get("published", False)),
        rubric=[_criterion(c) for c in raw.get("rubric") or []],
        post_manually=bool(raw.get("post_manually", False)),
        quiz_id=int(raw["quiz_id"]) if raw.get("quiz_id") is not None else None,
    )


def _criterion(raw: dict[str, Any]) -> Criterion:
    return Criterion(
        id=str(raw["id"]),
        description=str(raw.get("description") or ""),
        long_description=str(raw.get("long_description") or ""),
        points=float(raw.get("points") or 0),
        ratings=[
            Rating(str(r.get("description") or ""), float(r.get("points") or 0)) for r in raw.get("ratings") or []
        ],
    )
