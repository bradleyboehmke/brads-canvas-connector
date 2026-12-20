"""The daily digest: what came in since the last run, from every active
Course, gathered into one plain-text report (and JSON for the /digest skill)."""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
from pathlib import Path
from typing import Any

from canvas_connector.client import CanvasClient
from canvas_connector.courses import EASTERN, Course
from canvas_connector.digest_memory import CourseMemory, Memory
from canvas_connector.digest_sources import (
    Item,
    announcement_items,
    comment_items,
    discussion_items,
    inbox_items,
    roster_items,
    staff_ids,
)
from canvas_connector.roster import Student, list_students

# (item kinds, heading, short-id prefix), in report order
SECTIONS: list[tuple[tuple[str, ...], str, str]] = [
    (("inbox",), "Inbox", "I"),
    (("topic", "discussion", "graded"), "New discussions", "D"),
    (("unanswered",), "Still unanswered", "U"),
    (("comment",), "Submission comments", "C"),
    (("announcement",), "Tomorrow's announcements", "A"),
    (("added", "dropped"), "Roster changes", "R"),
]
FIRST_RUN_LOOKBACK = timedelta(hours=24)


@dataclass
class Digest:
    start: datetime
    end: datetime
    courses: list[Course]
    items: list[Item]
    rosters: dict[int, list[Student]] = field(default_factory=dict)


def _eastern_day(moment: datetime) -> Any:
    return moment.astimezone(EASTERN).date()


def _new_day(memory: Memory, now: datetime) -> bool:
    return memory.last_full_run is None or _eastern_day(memory.last_full_run) < _eastern_day(now)


def window_start(memory: Memory, since: datetime | None, now: datetime) -> datetime:
    """Where the digest starts: --since; else the last full run on an earlier
    day; else, for a rerun today, where today's first full run started."""
    if since is not None:
        return since
    if memory.last_full_run is None:
        return now - FIRST_RUN_LOOKBACK
    if _new_day(memory, now) or memory.window_start is None:
        return memory.last_full_run
    return memory.window_start


def parse_since(text: str, now: datetime) -> datetime:
    """``48h``, ``3d``, or a date like ``2026-12-01`` (midnight Eastern)."""
    value = text.strip().lower()
    if m := re.fullmatch(r"(\d+)\s*h", value):
        return now - timedelta(hours=int(m.group(1)))
    if m := re.fullmatch(r"(\d+)\s*d", value):
        return now - timedelta(days=int(m.group(1)))
    try:
        day = datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        raise ValueError(f"'{text}' is not a --since value. Use hours (48h), days (3d) or a date (2026-12-01).") from None
    return datetime.combine(day, time(0), tzinfo=EASTERN)


def _baseline(memory: Memory, course: Course, new_day: bool) -> list[dict[str, Any]] | None:
    kept = memory.courses.get(course.id)
    if kept is None:
        return None
    return kept.latest if new_day else kept.baseline


def build_digest(
    client: CanvasClient, courses: Sequence[Course], memory: Memory, start: datetime, now: datetime, me: int
) -> Digest:
    new_day = _new_day(memory, now)
    digest = Digest(start=start, end=now, courses=list(courses), items=[])
    digest.items.extend(inbox_items(client, me, start, courses))
    for course in courses:
        staff = staff_ids(client, course)
        kept = memory.courses.get(course.id)
        digest.items.extend(discussion_items(client, course, staff, start, now, set(kept.cleared) if kept else set()))
        digest.items.extend(comment_items(client, course, staff, start))
        digest.items.extend(announcement_items(client, course, now))
        students = list_students(client, course)
        digest.rosters[course.id] = students
        digest.items.extend(roster_items(course, students, _baseline(memory, course, new_day), now))
    return digest


def remember(memory: Memory, digest: Digest, now: datetime) -> Memory:
    """The memory a full run saves."""
    new_day = _new_day(memory, now)
    courses: dict[int, CourseMemory] = {}
    for course in digest.courses:
        old = memory.courses.get(course.id)
        latest = [{"id": s.id, "name": s.name} for s in digest.rosters.get(course.id, [])]
        if old is None or old.latest is None:
            baseline = latest
        else:
            baseline = (old.latest if new_day else old.baseline) or latest
        courses[course.id] = CourseMemory(course.qualified_name, baseline, latest, list(old.cleared) if old else [])
    return Memory(last_full_run=now, window_start=digest.start, courses=courses)


def report_name(now: datetime, partial: bool) -> str:
    day = _eastern_day(now).isoformat()
    return f"{day}-partial.md" if partial else f"{day}.md"


# --- Rendering ---


def stamp(moment: datetime) -> str:
    local = moment.astimezone(EASTERN)
    return f"{local:%a %b} {local.day}, {local.year} {local.hour % 12 or 12}:{local:%M %p} ET"


def _short(moment: datetime) -> str:
    local = moment.astimezone(EASTERN)
    return f"{local:%b} {local.day} {local.hour % 12 or 12}:{local:%M %p}"


def _numbered(digest: Digest) -> list[tuple[str, list[tuple[Course | None, list[tuple[str, Item]]]]]]:
    """Each section's items grouped by Course (catalog order, "No course" last)
    and numbered in report order: [(heading, [(course, [(id, item)])])]."""
    order = {c.id: n for n, c in enumerate(digest.courses)}

    def rank(course: Course | None) -> int:
        return order.get(course.id, len(order)) if course else len(order) + 1

    sections: list[tuple[str, list[tuple[Course | None, list[tuple[str, Item]]]]]] = []
    for kinds, heading, prefix in SECTIONS:
        items = sorted((i for i in digest.items if i.kind in kinds), key=lambda i: (rank(i.course), i.when, i.who))
        groups: dict[int | None, tuple[Course | None, list[tuple[str, Item]]]] = {}
        for n, item in enumerate(items, start=1):
            key = item.course.id if item.course else None
            groups.setdefault(key, (item.course, []))[1].append((f"{prefix}{n}", item))
        sections.append((heading, sorted(groups.values(), key=lambda g: rank(g[0]))))
    return sections


def _indent(text: str) -> list[str]:
    return [f"  {line}" if line else "" for line in text.splitlines()]


def _gist(text: str, limit: int = 200) -> str:
    """The start of a longer text, on one line."""
    flat = " ".join(text.split())
    if len(flat) <= limit:
        return flat
    return flat[:limit].rsplit(" ", 1)[0] + "..."


def course_labels(courses: Sequence[Course]) -> dict[int, str]:
    """Short names, with the Term added when two Courses from different Terms
    share one, and the Part of term when two in the same Term do."""
    labels: dict[int, str] = {}
    for c in courses:
        same = [o for o in courses if o.short_name == c.short_name]
        extra: list[str] = []
        if len({o.term for o in same}) > 1 and c.term:
            extra.append(c.term)
        if len([o for o in same if o.term == c.term]) > 1 and c.part_of_term:
            extra.append(c.part_of_term)
        labels[c.id] = f"{c.short_name} ({', '.join(extra)})" if extra else c.short_name
    return labels


def _item_lines(sid: str, item: Item) -> list[str]:
    if item.kind in ("added", "dropped"):
        return [f"- [{sid}] {item.title}: {item.who}"]
    if item.kind == "graded":
        return [f"- [{sid}] {item.title}: {item.note}", f"  {item.url}"]
    if item.kind == "unanswered":
        first = item.body.splitlines()[0] if item.body else ""
        return [f"- [{sid}] {item.who}, {item.note}: {first} (clear id: {item.entry_id})", f"  {item.url}"]
    note = f" ({item.note})" if item.note else ""
    who = f"{item.who}, " if item.who else ""
    lines = [f"- [{sid}] {who}{_short(item.when)}{note}: {item.title}"]
    if item.context:
        lines.append(f"  Replying to: {_gist(item.context)}")
    lines.extend(_indent(item.body))
    if item.url:
        lines.append(f"  {item.url}")
    return lines


def render_markdown(digest: Digest) -> str:
    labels = course_labels(digest.courses)
    names = ", ".join(labels[c.id] for c in digest.courses) or "none"
    out = [f"# Daily digest, {stamp(digest.end)}", "", f"Since {stamp(digest.start)}. Courses: {names}.", ""]
    for heading, groups in _numbered(digest):
        out += [f"## {heading}", ""]
        if not groups:
            out += ["Nothing new.", ""]
        for course, numbered in groups:
            out += [f"### {labels.get(course.id, course.short_name) if course else 'No course'}", ""]
            for sid, item in numbered:
                out += _item_lines(sid, item)
            out.append("")
    return "\n".join(out).rstrip() + "\n"


def render_json(digest: Digest, report: str | None = None, partial: bool = False, local: Path | None = None) -> str:
    items = [
        {
            "id": sid, "kind": i.kind, "course": i.course.qualified_name if i.course else None,
            "when": i.when.isoformat(), "who": i.who, "title": i.title, "body": i.body, "url": i.url,
            "context": i.context, "entry_id": i.entry_id, "note": i.note,
        }
        for _heading, groups in _numbered(digest)
        for _course, numbered in groups
        for sid, i in numbered
    ]
    return json.dumps({
        "report": report,
        "local": str(local) if local else None,
        "partial": partial,
        "start": digest.start.isoformat(),
        "end": digest.end.isoformat(),
        "courses": [c.qualified_name for c in digest.courses],
        "items": items,
        "markdown": render_markdown(digest),
    }, indent=2)
