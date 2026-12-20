"""The Week ahead's sources: what each Course holds for the week, read from
Canvas without changing it."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any

from canvas_connector.client import CanvasClient, CanvasError
from canvas_connector.courses import Course
from canvas_connector.digest_sources import parse_time, staff_ids, unanswered_items
from canvas_connector.eastern import day_time
from canvas_connector.roster import Student, list_students
from canvas_connector.week import WEEK, CourseWeek, Posting, Unread, Work

SUBMISSIONS_QUERY = """
query WeekSubmissions($course: ID!, $after: String) {
  course(id: $course) {
    submissionsConnection(first: 100, after: $after, filter: {states: [unsubmitted, submitted, pending_review, graded]}) {
      pageInfo { hasNextPage endCursor }
      nodes { assignment { _id } user { _id } missing excused score postedAt }
    }
  }
}
"""
UNREAD_AFTER = timedelta(hours=48)
NAMES_SHOWN = 3  # a message to a whole class names the first few


def gather_course(
    client: CanvasClient, course: Course, start: datetime, end: datetime, now: datetime, cleared: set[int]
) -> CourseWeek:
    """Everything the Week ahead needs from one Course. A Course Canvas can't
    read comes back marked with the error, so the rest of the report still runs."""
    try:
        students = {s.id: s for s in list_students(client, course)}
        assignments = client.get_all(f"/courses/{course.id}/assignments")
        hidden = _hidden(client, course, assignments)
        unreleased, missing = _submissions(client, course, students)
        work = []
        for a in assignments:
            aid = int(a["id"])
            due = parse_time(a["due_at"]) if a.get("due_at") else None
            peer = None
            if a.get("peer_reviews") and due is not None and start - WEEK <= due < end:
                peer = _peer_reviews(client, course, aid)
            work.append(Work(aid, str(a.get("name") or f"Assignment {aid}").strip(), due, str(a.get("html_url") or ""),
                             hidden=hidden.get(aid, ""), needs_grading=int(a.get("needs_grading_count") or 0),
                             unreleased=unreleased.get(aid, 0), peer_reviews=peer, missing=tuple(missing.get(aid, []))))
        return CourseWeek(course, work, _announcements(client, course),
                          unanswered_items(client, course, staff_ids(client, course), now, cleared))
    except CanvasError as exc:
        return CourseWeek(course, error=str(exc))


def _hidden(client: CanvasClient, course: Course, assignments: Sequence[dict[str, Any]]) -> dict[int, str]:
    """Why students can't see each hidden assignment: it's unpublished, or a
    module it sits in is unpublished or unlocks after it's due."""
    reasons = {int(a["id"]): "unpublished" for a in assignments if a.get("published") is False}
    by_content: dict[tuple[str, int], dict[str, Any]] = {}
    for a in assignments:
        by_content[("Assignment", int(a["id"]))] = a
        if a.get("quiz_id"):
            by_content[("Quiz", int(a["quiz_id"]))] = a
        if (a.get("discussion_topic") or {}).get("id"):
            by_content[("Discussion", int(a["discussion_topic"]["id"]))] = a
    for module in client.get_all(f"/courses/{course.id}/modules", {"include[]": ["items"]}):
        items = module.get("items")
        if items is None:
            items = client.get_all(f"/courses/{course.id}/modules/{module['id']}/items")
        name = str(module.get("name") or "")
        unlock = parse_time(module["unlock_at"]) if module.get("unlock_at") else None
        for item in items:
            linked = by_content.get((str(item.get("type")), int(item.get("content_id") or 0)))
            if linked is None or int(linked["id"]) in reasons:
                continue
            due = parse_time(linked["due_at"]) if linked.get("due_at") else None
            if module.get("published") is False:
                reasons[int(linked["id"])] = f'in unpublished module "{name}"'
            elif unlock is not None and due is not None and unlock > due:
                reasons[int(linked["id"])] = f'in module "{name}", locked until {day_time(unlock)}'
    return reasons


def _submissions(
    client: CanvasClient, course: Course, students: dict[int, Student]
) -> tuple[dict[int, int], dict[int, list[Student]]]:
    """Per assignment: scores given but not Released, and the students Canvas
    marks missing. Excused submissions and anyone not on the roster (the Test
    Student) are left out."""
    unreleased: dict[int, int] = {}
    missing: dict[int, list[Student]] = {}
    after: str | None = None
    while True:
        data = client.graphql(SUBMISSIONS_QUERY, {"course": str(course.id), "after": after})
        if not data.get("course"):
            raise CanvasError(f"Canvas found no submissions for {course.short_name}.")
        found = data["course"]["submissionsConnection"]
        for s in found["nodes"]:
            aid, uid = int(s["assignment"]["_id"]), int(s["user"]["_id"])
            if s.get("excused") or uid not in students:
                continue
            if s.get("score") is not None and not s.get("postedAt"):
                unreleased[aid] = unreleased.get(aid, 0) + 1
            if s.get("missing"):
                missing.setdefault(aid, []).append(students[uid])
        if not found["pageInfo"]["hasNextPage"]:
            return unreleased, missing
        after = str(found["pageInfo"]["endCursor"])


def _peer_reviews(client: CanvasClient, course: Course, assignment_id: int) -> tuple[int, int]:
    reviews = client.get_all(f"/courses/{course.id}/assignments/{assignment_id}/peer_reviews")
    return sum(1 for r in reviews if r.get("workflow_state") != "completed"), len(reviews)


def _announcements(client: CanvasClient, course: Course) -> list[Posting]:
    found = []
    for a in client.get_all(f"/courses/{course.id}/discussion_topics", {"only_announcements": "true"}):
        moment = a.get("delayed_post_at") or a.get("posted_at")
        if moment:
            found.append(Posting(str(a.get("title") or "").strip(), parse_time(moment), str(a.get("html_url") or "")))
    return found


def unread_messages(client: CanvasClient, me: int, now: datetime, courses: Sequence[Course]) -> list[Unread]:
    """Inbox conversations Brad hasn't read whose last message is over two days
    old. Reads only the inbox list, so nothing is marked read."""
    by_code = {f"course_{c.id}": c for c in courses}
    found = []
    for c in client.get_all("/conversations", {"scope": "unread"}):
        if not c.get("last_message_at") or parse_time(c["last_message_at"]) > now - UNREAD_AFTER:
            continue
        context = str(c.get("context_code") or "")
        if context.startswith("course_") and context not in by_code:
            continue  # from a Course outside this run, such as one from an earlier Term
        others = [str(p.get("name") or "") for p in c.get("participants") or [] if int(p["id"]) != me]
        who = ", ".join(others[:NAMES_SHOWN]) + (f" and {len(others) - NAMES_SHOWN} more" if len(others) > NAMES_SHOWN else "")
        found.append(Unread(who or "(no one)", str(c.get("subject") or "(no subject)"),
                            parse_time(c["last_message_at"]), by_code.get(context),
                            f"{client.web_url}/conversations#filter=type=inbox&conversation_id={c['id']}"))
    return found
