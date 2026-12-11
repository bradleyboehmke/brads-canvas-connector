"""Reading a Course's students and groups."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from canvas_connector.client import CanvasClient
from canvas_connector.courses import Course


class StudentNotFound(LookupError):
    """A student name or id matched no student, or more than one."""


@dataclass(frozen=True)
class Student:
    id: int
    name: str
    sortable_name: str
    login_id: str | None = None
    email: str | None = None


@dataclass(frozen=True)
class Group:
    id: int
    name: str
    group_set: str
    members: list[Student]


def list_students(client: CanvasClient, course: Course) -> list[Student]:
    raw = client.get_all(f"/courses/{course.id}/users", {"enrollment_type[]": ["student"]})
    return _sorted([_student(r) for r in raw])


def find_student(client: CanvasClient, course: Course, ref: str) -> Student:
    """A student by Canvas user id, or a piece of their name (case ignored)."""
    students = list_students(client, course)
    key = ref.strip().lower()
    matches = [s for s in students if str(s.id) == key] or [
        s for s in students if key in s.sortable_name.lower() or key in s.name.lower()
    ]
    if len(matches) == 1:
        return matches[0]
    if not matches:
        raise StudentNotFound(
            f"No student matching '{ref}' in {course.short_name}. "
            f"Run `canvas roster {course.short_name}` to see them."
        )
    listing = "\n".join(f"  - {s.sortable_name} (Canvas user id {s.id})" for s in matches)
    raise StudentNotFound(
        f"'{ref}' matches {len(matches)} students in {course.short_name}; use more of the name or the Canvas user id:\n{listing}"
    )


def list_groups(client: CanvasClient, course: Course) -> list[Group]:
    group_sets = {
        int(s["id"]): str(s.get("name") or "") for s in client.get_all(f"/courses/{course.id}/group_categories")
    }
    groups = []
    for raw in client.get_all(f"/courses/{course.id}/groups"):
        members = [_student(r) for r in client.get_all(f"/groups/{raw['id']}/users")]
        groups.append(
            Group(
                id=int(raw["id"]),
                name=str(raw.get("name") or ""),
                group_set=group_sets.get(int(raw.get("group_category_id") or 0), ""),
                members=_sorted(members),
            )
        )
    return sorted(groups, key=lambda g: (g.group_set, g.name))


def _student(raw: dict[str, Any]) -> Student:
    name = str(raw.get("name") or "")
    return Student(
        id=int(raw["id"]),
        name=name,
        sortable_name=str(raw.get("sortable_name") or name),
        login_id=raw.get("login_id"),
        email=raw.get("email"),
    )


def _sorted(students: list[Student]) -> list[Student]:
    return sorted(students, key=lambda s: (s.sortable_name.lower(), s.id))
