"""To-dos: dated reminders Brad sets for himself, kept as Canvas planner
notes, which students never see. A To-do for an Offering is one note per
Course; it is listed, and marked done, as one."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from canvas_connector.courses import Course, offering_key


@dataclass(frozen=True)
class Todo:
    id: int  # the planner note's id
    title: str
    day: date | None  # Eastern date; None for an undated To-do
    course: Course | None
    done: bool


def group_todos(todos: Sequence[Todo]) -> list[list[Todo]]:
    """Notes with the same text and date in Courses of one Offering, together.
    Each group is in id order, so its first id names it."""
    groups: dict[tuple[object, ...], list[Todo]] = {}
    for t in sorted(todos, key=lambda t: t.id):
        key = (t.title, t.day, offering_key(t.course) if t.course else None)
        groups.setdefault(key, []).append(t)
    return list(groups.values())
