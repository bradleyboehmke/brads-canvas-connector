import json
from datetime import datetime, timezone
from typing import Any

import httpx

from canvas_connector.courses import Course
from canvas_connector.digest_sources import inbox_items, staff_ids
from fake_canvas import FakeCanvas

BRAD, TA, ADA, GRACE = 1, 2, 11, 12
C4080 = Course(1932720, "(27SS-Full) DATA MINING AND ANALYSIS (001)", "2271-1_22BANA4080001", True,
               term="27SS", part_of_term="Full", offering="bana4080", section="001")
SINCE = datetime(2027, 1, 12, 12, 0, tzinfo=timezone.utc)


def at(hour: int, day: int = 12) -> str:
    return f"2027-01-{day:02d}T{hour:02d}:00:00Z"


def test_staff_are_teachers_and_tas() -> None:
    fake = FakeCanvas({"/courses/1932720/users": [{"id": BRAD}, {"id": TA}]})
    assert staff_ids(fake.client(), C4080) == {BRAD, TA}
    assert set(fake.requests[0].url.params.get_list("enrollment_type[]")) == {"teacher", "ta"}


# --- Inbox ---

def conversation(cid: int, messages: list[dict[str, Any]], context: str | None = "course_1932720",
                 state: str = "unread") -> tuple[dict[str, Any], dict[str, Any]]:
    people = [{"id": BRAD, "name": "Brad Boehmke"}, {"id": TA, "name": "Tara Assistant"},
              {"id": ADA, "name": "Ada Lovelace"}, {"id": GRACE, "name": "Grace Hopper"}]
    summary = {"id": cid, "subject": f"Subject {cid}", "workflow_state": state, "context_code": context,
               "last_message_at": max(m["created_at"] for m in messages), "participants": people}
    full = {**summary, "messages": sorted(messages, key=lambda m: m["created_at"], reverse=True)}
    return summary, full


def msg(mid: int, author: int, when: str, body: str = "Hello") -> dict[str, Any]:
    return {"id": mid, "author_id": author, "created_at": when, "body": body}


def inbox(*convs: tuple[dict[str, Any], dict[str, Any]]) -> FakeCanvas:
    routes: dict[str, Any] = {"/conversations": [s for s, _ in convs]}
    for s, f in convs:
        routes[f"/conversations/{s['id']}"] = f
    return FakeCanvas(routes)


def test_inbox_lists_new_messages_from_others_and_never_marks_them_read() -> None:
    fake = inbox(
        conversation(5, [msg(1, ADA, at(10), "old"), msg(2, BRAD, at(13), "mine"), msg(3, ADA, at(14), "Can I get an extension?")]),
        conversation(6, [msg(4, GRACE, at(9))], state="read"),  # nothing new: not opened
    )
    items = inbox_items(fake.client(), BRAD, SINCE, [C4080])
    assert [(i.who, i.body) for i in items] == [("Ada Lovelace", "Can I get an extension?")]
    assert items[0].kind == "inbox" and items[0].course == C4080 and "unread" in items[0].note
    opened = [r for r in fake.requests if r.url.path.startswith("/api/v1/conversations/")]
    assert [r.url.path for r in opened] == ["/api/v1/conversations/5"]
    assert all(r.url.params["auto_mark_as_read"] == "false" for r in opened)
    assert fake.writes() == []


def test_inbox_message_from_the_ta_is_an_item() -> None:
    fake = inbox(conversation(7, [msg(1, TA, at(15), "Grace asked about Q3")]))
    assert [i.who for i in inbox_items(fake.client(), BRAD, SINCE, [C4080])] == ["Tara Assistant"]


def test_inbox_marks_conversations_brad_already_answered() -> None:
    fake = inbox(conversation(8, [msg(1, ADA, at(13)), msg(2, BRAD, at(16))], state="read"))
    items = inbox_items(fake.client(), BRAD, SINCE, [C4080])
    assert len(items) == 1 and items[0].note == "you replied"


def test_inbox_message_without_a_course_has_course_none() -> None:
    fake = inbox(conversation(9, [msg(1, GRACE, at(13))], context=None))
    items = inbox_items(fake.client(), BRAD, SINCE, [C4080])
    assert items[0].course is None
    assert items[0].url == "https://canvas.example.edu/conversations#filter=type=inbox&conversation_id=9"


# --- Discussions ---

from canvas_connector.client import CanvasError  # noqa: E402
from canvas_connector.digest_sources import discussion_items, open_forum_entry_ids  # noqa: E402
import pytest  # noqa: E402

NOW = datetime(2027, 1, 13, 12, 0, tzinfo=timezone.utc)
STAFF = {BRAD, TA}
FORUM_URL = "https://canvas.example.edu/courses/1932720/discussion_topics/50"
PEOPLE = [{"id": BRAD, "display_name": "Brad Boehmke"}, {"id": TA, "display_name": "Tara Assistant"},
          {"id": ADA, "display_name": "Ada Lovelace"}, {"id": GRACE, "display_name": "Grace Hopper"}]


def entry(eid: int, user: int | None, when: str, message: str = "<p>Hi</p>", replies: list[Any] | None = None,
          deleted: bool = False) -> dict[str, Any]:
    e: dict[str, Any] = {"id": eid, "created_at": when, "replies": replies or []}
    if user is not None:
        e["user_id"] = user
    if deleted:
        e["deleted"] = True
    else:
        e["message"] = message
    return e


def topic(tid: int, title: str, last_reply: str | None, author: int = BRAD, posted: str = "2027-01-05T12:00:00Z",
          message: str = "") -> dict[str, Any]:
    return {"id": tid, "title": title, "last_reply_at": last_reply, "posted_at": posted, "author": {"id": author},
            "user_name": "", "message": message, "html_url": f"https://canvas.example.edu/courses/1932720/discussion_topics/{tid}"}


def discussions(topics: list[dict[str, Any]], views: dict[int, Any]) -> FakeCanvas:
    routes: dict[str, Any] = {"/courses/1932720/discussion_topics": topics}
    for tid, view in views.items():
        routes[f"/courses/1932720/discussion_topics/{tid}/view"] = (
            view if callable(view) else {"view": view, "participants": PEOPLE}
        )
    return FakeCanvas(routes)


def forum(view: list[Any], last_reply: str = at(14)) -> FakeCanvas:
    return discussions([topic(50, "Course Open Forum", last_reply)], {50: view})


def run(fake: FakeCanvas, cleared: set[int] | None = None) -> Any:
    return discussion_items(fake.client(), C4080, STAFF, SINCE, NOW, cleared or set())


def test_new_open_forum_posts_and_replies_are_items_with_their_parent_as_context() -> None:
    fake = forum([entry(100, ADA, at(9), "<p>Where is lab 2?</p>",
                        replies=[entry(101, GRACE, at(14), "<p>Modules, week 2</p>")])])
    found = [i for i in run(fake) if i.kind == "discussion"]
    assert [(i.who, i.body, i.context) for i in found] == [("Grace Hopper", "Modules, week 2", "Where is lab 2?")]
    assert found[0].url == f"{FORUM_URL}#entry-101"


def test_a_post_with_a_staff_reply_beneath_is_answered() -> None:
    fake = forum([entry(100, ADA, at(14), replies=[entry(101, GRACE, at(15), replies=[entry(102, TA, at(16))])])])
    assert [i for i in run(fake) if i.kind == "unanswered"] == []


def test_an_unanswered_post_stays_listed_however_old_and_is_marked_overdue_after_48_hours() -> None:
    fake = forum([entry(100, ADA, "2026-12-20T12:00:00Z", "<p>Old question?</p>"), entry(103, GRACE, at(14))])
    found = {i.entry_id: i for i in run(fake) if i.kind == "unanswered"}
    assert set(found) == {100, 103}
    assert found[100].note == "overdue 24 days"
    assert found[103].note == "22 hours old"


def test_a_cleared_post_is_not_listed_as_unanswered() -> None:
    fake = forum([entry(100, ADA, at(14)), entry(103, GRACE, at(15))])
    assert [i.entry_id for i in run(fake, cleared={100}) if i.kind == "unanswered"] == [103]


def test_every_new_student_post_in_any_discussion_is_listed() -> None:
    fake = discussions(
        [topic(50, "Course Open Forum", None), topic(60, "Week 2 Graded Discussion", at(15))],
        {50: [], 60: [entry(200, BRAD, at(8), replies=[entry(203, GRACE, at(15), "<p>Thanks!</p>")]),
                      entry(201, ADA, at(14), "<p>Is this due Sunday?</p>"),
                      entry(202, GRACE, at(14), "<p>My chart shows sales.</p>")]},
    )
    found = run(fake)
    assert sorted(i.body for i in found if i.kind == "discussion") == ["Is this due Sunday?", "My chart shows sales.", "Thanks!"]
    assert all(i.title == "Week 2 Graded Discussion" and i.entry_id is None for i in found)


def test_a_topic_a_student_started_is_shown_in_full() -> None:
    fake = discussions([topic(50, "Course Open Forum", None),
                        topic(70, "Study group?", None, author=ADA, posted=at(13), message="<p>Anyone want to meet Friday?</p>")],
                       {50: [], 70: []})
    found = [i for i in run(fake) if i.kind == "topic"]
    assert [(i.title, i.body) for i in found] == [("Study group?", "Anyone want to meet Friday?")]


def test_quiet_topics_are_not_opened() -> None:
    fake = discussions([topic(50, "Course Open Forum", None), topic(60, "Week 2 Graded Discussion", at(8))], {50: []})
    run(fake)
    assert not any(p.endswith("/60/view") for p in fake.paths())


def test_deleted_entries_are_skipped_and_anonymous_entries_count_as_students() -> None:
    fake = forum([entry(100, ADA, at(13), deleted=True, replies=[entry(101, None, at(14), "<p>Me too?</p>")])])
    result = run(fake)
    assert [i.body for i in result if i.kind == "discussion"] == ["Me too?"]
    assert [i.entry_id for i in result if i.kind == "unanswered"] == []  # a deleted top post is not listed


def test_a_course_without_an_open_forum_still_reads_other_discussions() -> None:
    fake = discussions([topic(60, "Week 2 Graded Discussion", at(15))], {60: [entry(201, ADA, at(14), "<p>Due when?</p>")]})
    assert [i.body for i in run(fake)] == ["Due when?"]


def test_a_view_that_stays_unavailable_stops_with_the_topic_named() -> None:
    pauses: list[float] = []
    fake = forum(lambda r: httpx.Response(503, json={"errors": [{"message": "try again"}]}))  # type: ignore[arg-type]
    with pytest.raises(CanvasError) as err:
        discussion_items(fake.client(sleep=pauses.append), C4080, STAFF, SINCE, NOW, set())
    assert "Course Open Forum" in str(err.value) and "bana4080-001" in str(err.value)
    assert len(pauses) == 3


def test_open_forum_entry_ids_lists_every_entry() -> None:
    fake = forum([entry(100, ADA, at(9), replies=[entry(101, GRACE, at(14))])])
    assert open_forum_entry_ids(fake.client(), C4080) == {100, 101}


# --- Submission comments, announcements, roster ---

from canvas_connector.digest_sources import announcement_items, comment_items, roster_items  # noqa: E402
from canvas_connector.roster import Student  # noqa: E402


def comment(cid: int, author: int, when: str, text: str) -> dict[str, Any]:
    name = {BRAD: "Brad Boehmke", ADA: "Ada Lovelace"}.get(author, "X")
    return {"_id": str(cid), "createdAt": when.replace("Z", "+00:00"), "comment": text,
            "author": {"_id": str(author), "name": name}}


def submission(aid: int, user: int, comments: list[dict[str, Any]], name: str = "Homework 2") -> dict[str, Any]:
    return {"assignment": {"_id": str(aid), "name": name}, "user": {"_id": str(user)},
            "commentsConnection": {"nodes": comments}}


def comments_fake(*pages: list[dict[str, Any]]) -> FakeCanvas:
    """GraphQL pages of submissions updated since the window start."""
    replies = [
        {"data": {"course": {"submissionsConnection": {
            "pageInfo": {"hasNextPage": n < len(pages) - 1, "endCursor": f"c{n}"}, "nodes": nodes}}}}
        for n, nodes in enumerate(pages)
    ]
    fake = FakeCanvas()
    fake.routes["POST /api/graphql"] = lambda r: httpx.Response(200, json=replies[len([q for q in fake.requests if q.url.path == "/api/graphql"]) - 1])
    return fake


def test_student_comments_in_the_window_are_items_with_the_staff_comment_they_follow() -> None:
    fake = comments_fake([submission(300, ADA, [
        comment(1, BRAD, at(9), "Your notebook is missing Part 3."),
        comment(2, ADA, at(15), "I re-uploaded it, can you check?"),
    ])])
    items = comment_items(fake.client(), C4080, STAFF, SINCE)
    assert [(i.kind, i.who, i.title, i.body, i.context) for i in items] == [
        ("comment", "Ada Lovelace", "Homework 2", "I re-uploaded it, can you check?", "Your notebook is missing Part 3.")
    ]
    assert items[0].url == ("https://canvas.example.edu/courses/1932720/gradebook/speed_grader"
                            f"?assignment_id=300&student_id={ADA}")
    sent = json.loads(fake.requests[0].content)
    assert sent["variables"]["course"] == "1932720" and sent["variables"]["since"] == SINCE.isoformat()
    assert "allComments: true" in sent["query"] and "updatedSince" in sent["query"]


def test_comments_follow_every_page_of_updated_submissions() -> None:
    fake = comments_fake([submission(300, ADA, [comment(1, ADA, at(14), "first")])],
                         [submission(301, GRACE, [comment(2, GRACE, at(15), "second")], name="Homework 3")])
    assert [i.body for i in comment_items(fake.client(), C4080, STAFF, SINCE)] == ["first", "second"]
    assert json.loads(fake.requests[1].content)["variables"]["after"] == "c0"


def test_staff_comments_and_older_comments_are_left_out() -> None:
    fake = comments_fake([submission(300, ADA, [comment(1, ADA, at(9), "old"), comment(2, BRAD, at(15), "staff")]),
                          submission(999, GRACE, [])])
    assert comment_items(fake.client(), C4080, STAFF, SINCE) == []


def test_announcements_scheduled_before_the_end_of_tomorrow_eastern_are_listed() -> None:
    now = datetime(2027, 3, 14, 1, 0, tzinfo=timezone.utc)  # Sat Mar 13, 8 PM EST; daylight time starts Mar 14
    fake = FakeCanvas({"/courses/1932720/discussion_topics": [
        {"id": 1, "title": "Week 9", "delayed_post_at": "2027-03-14T09:00:00Z", "message": "<p>Hey students,</p>",
         "html_url": "https://canvas.example.edu/courses/1932720/discussion_topics/1"},
        {"id": 2, "title": "Week 10", "delayed_post_at": "2027-03-15T09:00:00Z", "message": "x", "html_url": "u"},
        {"id": 3, "title": "Posted", "delayed_post_at": None, "message": "x", "html_url": "u"},
    ]})
    items = announcement_items(fake.client(), C4080, now)
    assert [(i.title, i.body, i.when) for i in items] == [
        ("Week 9", "Hey students,", datetime(2027, 3, 14, 9, 0, tzinfo=timezone.utc))
    ]
    assert fake.requests[0].url.params["only_announcements"] == "true"


def test_roster_changes_list_added_and_dropped_students() -> None:
    current = [Student(ADA, "Ada Lovelace", "Lovelace, Ada"), Student(13, "Alan Turing", "Turing, Alan")]
    baseline = [{"id": ADA, "name": "Ada Lovelace"}, {"id": GRACE, "name": "Grace Hopper"}]
    items = roster_items(C4080, current, baseline, NOW)
    assert sorted((i.kind, i.who) for i in items) == [("added", "Alan Turing"), ("dropped", "Grace Hopper")]


def test_the_first_run_reports_no_roster_changes() -> None:
    assert roster_items(C4080, [Student(ADA, "Ada Lovelace", "Lovelace, Ada")], None, NOW) == []


def test_a_group_comment_is_listed_once_not_once_per_team_member() -> None:
    same = [comment(1, ADA, at(14), "Our team uploaded the fix.")]
    twin = [{**same[0], "_id": "2"}]
    fake = comments_fake([submission(300, ADA, same), submission(300, GRACE, twin)])
    assert [i.body for i in comment_items(fake.client(), C4080, STAFF, SINCE)] == ["Our team uploaded the fix."]


def test_graded_discussions_show_only_replies_to_staff_and_a_count_of_new_posts() -> None:
    graded = {**topic(60, "Week 2 Graded Discussion", at(15)), "assignment_id": 999}
    fake = discussions(
        [topic(50, "Course Open Forum", None), graded],
        {50: [], 60: [entry(200, BRAD, at(8), replies=[entry(203, GRACE, at(15), "<p>Thanks!</p>")]),
                      entry(201, ADA, at(14), "<p>Is this due Sunday?</p>"),
                      entry(202, GRACE, at(14), "<p>My chart shows sales.</p>")]},
    )
    found = run(fake)
    assert [i.body for i in found if i.kind == "discussion"] == ["Thanks!"]
    counts = [i for i in found if i.kind == "graded"]
    assert [(i.title, i.note, i.url) for i in counts] == [
        ("Week 2 Graded Discussion", "3 new posts", "https://canvas.example.edu/courses/1932720/discussion_topics/60")]
