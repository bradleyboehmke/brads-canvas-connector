"""Announcements: compose one, see who it reaches, and post it to one or more Courses.

Announcements have no Draft state in Canvas, so posting (or scheduling) one is
its Release: callers must preview and confirm before calling `post`.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from markdown_it import MarkdownIt

from canvas_connector.client import CanvasClient, CanvasError
from canvas_connector.courses import Course


@dataclass(frozen=True)
class Announcement:
    title: str
    message: str  # markdown, as written
    post_at: datetime | None = None  # None: post now

    @classmethod
    def from_markdown(cls, text: str, title: str | None = None, post_at: datetime | None = None) -> Announcement:
        """Build an announcement from markdown. Without a title, a leading `# heading` is the title."""
        if title is None:
            first, _, rest = text.lstrip().partition("\n")
            if first.startswith("# "):
                title, text = first[2:].strip(), rest
        if not title or not title.strip():
            raise ValueError("Give the announcement a title with --title, or start its file with a '# ' heading.")
        if not text.strip():
            raise ValueError("The announcement has no text.")
        return cls(title.strip(), text.strip(), post_at)

    @property
    def html(self) -> str:
        return str(_MARKDOWN.render(self.message))


@dataclass(frozen=True)
class Recipient:
    course: Course
    students: int


def recipients(client: CanvasClient, courses: Sequence[Course]) -> list[Recipient]:
    """Each Course an announcement would go to, with how many students would see it."""
    found: list[Recipient] = []
    for course in courses:
        raw = client.get(f"/courses/{course.id}", {"include[]": "total_students"})
        found.append(Recipient(course, int(raw.get("total_students") or 0)))
    return found


class PartlyPosted(CanvasError):
    """Posting failed after the announcement already went to some Courses."""


@dataclass(frozen=True)
class Posted:
    course: Course
    url: str


def post(client: CanvasClient, courses: Sequence[Course], announcement: Announcement) -> list[Posted]:
    """Create the announcement in each Course. This is a Release: confirm first."""
    done: list[Posted] = []
    for course in courses:
        body: dict[str, Any] = {"title": announcement.title, "message": announcement.html, "is_announcement": True}
        if announcement.post_at is not None:
            body["delayed_post_at"] = announcement.post_at.isoformat()
        try:
            topic = client.post(f"/courses/{course.id}/discussion_topics", body)
        except CanvasError as exc:
            if not done:
                raise
            missed = [c.short_name for c in courses[len(done) :]]
            raise PartlyPosted(
                f"{exc}\nAlready posted to {', '.join(d.course.short_name for d in done)}; "
                f"not posted to {', '.join(missed)}."
            ) from exc
        done.append(Posted(course, str(topic.get("html_url", ""))))
    return done


def parse_post_time(text: str, now: datetime) -> datetime:
    """Read a post time such as `2026-12-15 09:00`, in local time unless it names an offset.

    It must be later than `now`.
    """
    try:
        when = datetime.fromisoformat(text.strip())
    except ValueError:
        raise ValueError(f"Can't read the post time '{text}'. Write it as YYYY-MM-DD HH:MM, e.g. 2026-12-15 09:00.") from None
    if when.tzinfo is None:
        # A named zone applies its own daylight-saving rules; otherwise use the system's.
        when = when.replace(tzinfo=now.tzinfo) if isinstance(now.tzinfo, ZoneInfo) else when.astimezone()
    if when <= now:
        raise ValueError(f"The post time '{text}' is in the past.")
    return when


_MARKDOWN = MarkdownIt("commonmark").enable("table")
