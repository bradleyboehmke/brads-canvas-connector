"""The daily digest's sources: one function per kind of thing that came in,
each reading Canvas without changing it and returning Items."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from typing import Any

from canvas_connector.client import CanvasClient, CanvasError, CanvasUnavailable
from canvas_connector.courses import EASTERN, Course
from canvas_connector.markup import html_to_text
from canvas_connector.roster import Student


@dataclass(frozen=True)
class Item:
    kind: str  # inbox | discussion | topic | graded | unanswered | comment | announcement | added | dropped
    course: Course | None
    when: datetime
    who: str
    title: str
    body: str
    url: str
    context: str = ""  # the post replied to, or the staff comment it follows
    entry_id: int | None = None  # the Canvas entry id of an unanswered post, for clearing
    note: str = ""


def parse_time(value: Any) -> datetime:
    return datetime.fromisoformat(str(value).replace("Z", "+00:00"))


def staff_ids(client: CanvasClient, course: Course) -> set[int]:
    """Users enrolled as Teacher or TA in the Course."""
    users = client.get_all(f"/courses/{course.id}/users", {"enrollment_type[]": ["teacher", "ta"]})
    return {int(u["id"]) for u in users}


def inbox_items(client: CanvasClient, me: int, since: datetime, courses: Sequence[Course]) -> list[Item]:
    """Messages from anyone but me in my Canvas inbox since ``since``. Each
    conversation is opened with auto_mark_as_read=false, so nothing is marked read."""
    by_code = {f"course_{c.id}": c for c in courses}
    items: list[Item] = []
    for summary in client.get_all("/conversations", {"scope": "inbox"}):
        if not summary.get("last_message_at") or parse_time(summary["last_message_at"]) < since:
            continue
        cid = int(summary["id"])
        full = client.get(f"/conversations/{cid}", {"auto_mark_as_read": "false"})
        names = {int(p["id"]): str(p.get("name") or "") for p in full.get("participants") or summary.get("participants") or []}
        messages = sorted(full.get("messages") or [], key=lambda m: str(m["created_at"]))
        replied = bool(messages) and int(messages[-1]["author_id"]) == me
        notes = []
        if summary.get("workflow_state") == "unread":
            notes.append("unread")
        if replied:
            notes.append("you replied")
        for m in messages:
            when = parse_time(m["created_at"])
            if when < since or int(m["author_id"]) == me:
                continue
            items.append(
                Item(
                    kind="inbox",
                    course=by_code.get(str(summary.get("context_code") or "")),
                    when=when,
                    who=names.get(int(m["author_id"]), f"User {m['author_id']}"),
                    title=str(summary.get("subject") or "(no subject)"),
                    body=html_to_text(str(m.get("body") or "")),
                    url=f"{client.web_url}/conversations#filter=type=inbox&conversation_id={cid}",
                    note=", ".join(notes),
                )
            )
    return items


# --- Discussions ---

VIEW_RETRIES = 3
OPEN_FORUM = "open forum"


def _topics(client: CanvasClient, course: Course) -> list[dict[str, Any]]:
    return list(client.get_all(f"/courses/{course.id}/discussion_topics"))


def _open_forum(topics: Sequence[dict[str, Any]]) -> dict[str, Any] | None:
    return next((t for t in topics if OPEN_FORUM in str(t.get("title") or "").lower()), None)


def _view(client: CanvasClient, course: Course, topic: dict[str, Any]) -> dict[str, Any]:
    """The topic's full thread. Canvas answers 503 while it builds the thread, so retry."""
    path = f"/courses/{course.id}/discussion_topics/{topic['id']}/view"
    for attempt in range(VIEW_RETRIES + 1):
        try:
            return dict(client.get(path))
        except CanvasUnavailable:
            if attempt == VIEW_RETRIES:
                break
            client.pause(2)
    raise CanvasError(
        f"Canvas couldn't show the discussion \"{topic.get('title')}\" in {course.short_name} yet. Try again in a minute."
    )


def _walk(entries: Sequence[dict[str, Any]], parent: dict[str, Any] | None = None) -> list[tuple[dict[str, Any], dict[str, Any] | None]]:
    """Every entry with its parent, depth first."""
    found: list[tuple[dict[str, Any], dict[str, Any] | None]] = []
    for e in entries:
        found.append((e, parent))
        found.extend(_walk(e.get("replies") or [], e))
    return found


def _is_staff(e: dict[str, Any] | None, staff: set[int]) -> bool:
    return e is not None and e.get("user_id") is not None and int(e["user_id"]) in staff


def _age_note(created: datetime, now: datetime) -> str:
    age = now - created
    hours = int(age.total_seconds() // 3600)
    if hours > 48:
        return f"overdue {age.days} days"
    return f"{hours} hours old"


def discussion_items(
    client: CanvasClient, course: Course, staff: set[int], since: datetime, now: datetime, cleared: set[int]
) -> list[Item]:
    """Every new thread and student post in the Course's discussions since
    ``since``, plus the Open Forum's top-level posts no Staff member has answered.
    A graded discussion shows only replies to Staff, plus one count of its new posts."""
    topics = _topics(client, course)
    forum = _open_forum(topics)
    items: list[Item] = []
    for t in topics:
        is_forum = t is forum
        title = str(t.get("title") or "")
        url = str(t.get("html_url") or "")
        author = (t.get("author") or {}).get("id")
        started_by_student = author is not None and int(author) not in staff
        posted = parse_time(t["posted_at"]) if t.get("posted_at") else None
        if not is_forum and started_by_student and posted is not None and posted >= since:
            items.append(Item("topic", course, posted, str(t.get("user_name") or (t.get("author") or {}).get("display_name") or "A student"),
                              title, html_to_text(str(t.get("message") or "")), url))
        active = t.get("last_reply_at") and parse_time(t["last_reply_at"]) >= since
        if not (is_forum or active):
            continue
        view = _view(client, course, t)
        names = {int(p["id"]): str(p.get("display_name") or "") for p in view.get("participants") or []}

        def who(e: dict[str, Any]) -> str:
            uid = e.get("user_id")
            return names.get(int(uid), f"User {uid}") if uid is not None else "Anonymous"

        graded = t.get("assignment_id") is not None
        new_posts = 0
        entries = _walk(view.get("view") or [])
        for e, parent in entries:
            if e.get("deleted") or _is_staff(e, staff):
                continue
            created = parse_time(e["created_at"])
            if created < since:
                continue
            body = html_to_text(str(e.get("message") or ""))
            context = html_to_text(str(parent.get("message") or ""))[:300] if parent and not parent.get("deleted") else ""
            new_posts += 1
            if graded and not _is_staff(parent, staff):
                continue
            items.append(Item("discussion", course, created, who(e), title, body, f"{url}#entry-{e['id']}", context))
        if graded and new_posts:
            items.append(Item("graded", course, now, "", title, "", url,
                              note=f"{new_posts} new post{'s' if new_posts != 1 else ''}"))
        if is_forum:
            items.extend(_unanswered(course, t, view, staff, now, cleared))
    return items


def _unanswered(
    course: Course, forum: dict[str, Any], view: dict[str, Any], staff: set[int], now: datetime, cleared: set[int]
) -> list[Item]:
    """The Open Forum's top-level posts no Staff member has replied to, less the cleared ones."""
    names = {int(p["id"]): str(p.get("display_name") or "") for p in view.get("participants") or []}
    title, url = str(forum.get("title") or ""), str(forum.get("html_url") or "")
    items: list[Item] = []
    for e in view.get("view") or []:
        if e.get("deleted") or _is_staff(e, staff) or int(e["id"]) in cleared:
            continue
        if any(_is_staff(r, staff) for r, _ in _walk(e.get("replies") or [])):
            continue
        created = parse_time(e["created_at"])
        uid = e.get("user_id")
        who = names.get(int(uid), f"User {uid}") if uid is not None else "Anonymous"
        items.append(Item("unanswered", course, created, who, title, html_to_text(str(e.get("message") or "")),
                          f"{url}#entry-{e['id']}", entry_id=int(e["id"]), note=_age_note(created, now)))
    return items


def unanswered_items(client: CanvasClient, course: Course, staff: set[int], now: datetime, cleared: set[int]) -> list[Item]:
    """The Open Forum's unanswered posts, read on their own (the Week ahead's "Still open")."""
    forum = _open_forum(_topics(client, course))
    return [] if forum is None else _unanswered(course, forum, _view(client, course, forum), staff, now, cleared)


def open_forum_entry_ids(client: CanvasClient, course: Course) -> set[int]:
    """Every entry id in the Course's Open Forum (none if it has no Open Forum)."""
    forum = _open_forum(_topics(client, course))
    if forum is None:
        return set()
    return {int(e["id"]) for e, _ in _walk(_view(client, course, forum).get("view") or [])}


# --- Submission comments, scheduled announcements, roster changes ---



COMMENTS_QUERY = """
query DigestComments($course: ID!, $since: DateTime, $after: String) {
  course(id: $course) {
    submissionsConnection(filter: {updatedSince: $since}, first: 100, after: $after) {
      pageInfo { hasNextPage endCursor }
      nodes {
        assignment { _id name }
        user { _id }
        commentsConnection(filter: {allComments: true}, first: 100) {
          nodes { _id createdAt comment author { _id name } }
        }
      }
    }
  }
}
"""


def comment_items(client: CanvasClient, course: Course, staff: set[int], since: datetime) -> list[Item]:
    """Comments students left on any submission since ``since``. Asks GraphQL
    only for submissions updated in the window (a new comment updates its
    submission), which is many times faster than reading every submission."""
    items: list[Item] = []
    seen: set[tuple[str, str, str, str]] = set()  # a group comment is copied to every member's submission
    after: str | None = None
    while True:
        data = client.graphql(COMMENTS_QUERY, {"course": str(course.id), "since": since.isoformat(), "after": after})
        found = data["course"]["submissionsConnection"]
        for s in found["nodes"]:
            comments = sorted(s["commentsConnection"]["nodes"] or [], key=lambda c: str(c["createdAt"]))
            aid, uid = s["assignment"]["_id"], s["user"]["_id"]
            last_staff = ""
            for c in comments:
                author = (c.get("author") or {}).get("_id")
                if author is not None and int(author) in staff:
                    last_staff = str(c.get("comment") or "")
                    continue
                when = parse_time(c["createdAt"])
                key = (str(aid), str(author), str(c["createdAt"]), str(c.get("comment") or ""))
                if when < since or key in seen:
                    continue
                seen.add(key)
                items.append(
                    Item(
                        "comment", course, when, str((c.get("author") or {}).get("name") or "A student"),
                        str(s["assignment"].get("name") or f"Assignment {aid}"), str(c.get("comment") or "").strip(),
                        f"{client.web_url}/courses/{course.id}/gradebook/speed_grader?assignment_id={aid}&student_id={uid}",
                        context=last_staff,
                    )
                )
        if not found["pageInfo"]["hasNextPage"]:
            return items
        after = str(found["pageInfo"]["endCursor"])


def end_of_tomorrow(now: datetime) -> datetime:
    """Midnight at the end of tomorrow, Eastern time."""
    today = now.astimezone(EASTERN).date()
    return datetime.combine(today + timedelta(days=2), time(0), tzinfo=EASTERN)


def announcement_items(client: CanvasClient, course: Course, now: datetime) -> list[Item]:
    """Announcements scheduled to post between now and the end of tomorrow."""
    limit = end_of_tomorrow(now)
    items: list[Item] = []
    for a in client.get_all(f"/courses/{course.id}/discussion_topics", {"only_announcements": "true"}):
        if not a.get("delayed_post_at"):
            continue
        when = parse_time(a["delayed_post_at"])
        if now < when < limit:
            items.append(Item("announcement", course, when, "", str(a.get("title") or ""),
                              html_to_text(str(a.get("message") or "")), str(a.get("html_url") or "")))
    return sorted(items, key=lambda i: i.when)


def roster_items(
    course: Course, current: Sequence[Student], baseline: Sequence[dict[str, Any]] | None, now: datetime
) -> list[Item]:
    """Students added or dropped since the baseline; nothing on a first run."""
    if baseline is None:
        return []
    before = {int(s["id"]): str(s.get("name") or "") for s in baseline}
    after = {s.id: s.name for s in current}
    added = [Item("added", course, now, after[i], "Added", "", "") for i in after if i not in before]
    dropped = [Item("dropped", course, now, before[i], "Dropped", "", "") for i in before if i not in after]
    return sorted(added, key=lambda i: i.who) + sorted(dropped, key=lambda i: i.who)
