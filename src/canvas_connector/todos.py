"""To-dos: dated reminders Brad sets for himself, kept as Canvas planner
notes, which students never see. A To-do for an Offering is one note per
Course; it is listed, and marked done, as one."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, time
from typing import Any

from canvas_connector.client import CanvasClient
from canvas_connector.courses import EASTERN, Course, offering_key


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


def list_todos(client: CanvasClient, courses: Sequence[Course]) -> list[Todo]:
    """Brad's planner notes for these Courses or for no Course, each marked done
    when its planner override is complete."""
    by_id = {c.id: c for c in courses}
    done = {int(o["plannable_id"]) for o in _overrides(client) if o.get("marked_complete")}
    found = []
    for n in client.get_all("/planner_notes"):
        course = by_id.get(int(n["course_id"])) if n.get("course_id") else None
        if n.get("course_id") and course is None:
            continue
        day = datetime.fromisoformat(str(n["todo_date"]).replace("Z", "+00:00")).astimezone(EASTERN).date() \
            if n.get("todo_date") else None
        found.append(Todo(int(n["id"]), str(n.get("title") or ""), day, course, int(n["id"]) in done))
    return found


def add_todo(client: CanvasClient, title: str, day: date | None, course: Course | None) -> Todo:
    """One planner note. A dated one is set for noon Eastern, so it shows on that day anywhere."""
    body: dict[str, Any] = {"title": title}
    if day is not None:
        body["todo_date"] = datetime.combine(day, time(12), tzinfo=EASTERN).isoformat()
    if course is not None:
        body["course_id"] = course.id
    made = client.post("/planner_notes", body)
    return Todo(int(made["id"]), title, day, course, False)


def mark_done(client: CanvasClient, notes: Sequence[Todo]) -> None:
    """Mark each note complete with its planner override, making one if it has none."""
    existing = {int(o["plannable_id"]): int(o["id"]) for o in _overrides(client)}
    for n in notes:
        if n.id in existing:
            client.put(f"/planner/overrides/{existing[n.id]}", {"marked_complete": True})
        else:
            client.post("/planner/overrides", {"plannable_type": "planner_note", "plannable_id": n.id, "marked_complete": True})


def _overrides(client: CanvasClient) -> list[dict[str, Any]]:
    return [o for o in client.get_all("/planner/overrides") if o.get("plannable_type") == "planner_note"]
