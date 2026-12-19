import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from canvas_connector.courses import Course
from canvas_connector.digest import Digest, parse_since, remember, render_json, render_markdown, report_path, window_start
from canvas_connector.digest_memory import CourseMemory, Memory
from canvas_connector.digest_sources import Item
from canvas_connector.roster import Student

UTC = timezone.utc
NOW = datetime(2027, 1, 13, 12, 5, tzinfo=UTC)  # Wed Jan 13, 7:05 AM ET
C1 = Course(1932720, "(27SS-Full) DATA MINING AND ANALYSIS (001)", "2271-1_22BANA4080001", True,
            term="27SS", part_of_term="Full", offering="bana4080", section="001")
C2 = Course(1932740, "(27SS-Full) DATA MINING AND ANALYSIS (002)", "2271-1_22BANA4080002", True,
            term="27SS", part_of_term="Full", offering="bana4080", section="002")
ADA = Student(11, "Ada Lovelace", "Lovelace, Ada")


def test_first_run_looks_back_24_hours() -> None:
    assert window_start(Memory(), None, NOW) == NOW - timedelta(hours=24)


def test_next_day_starts_at_the_last_full_run() -> None:
    last = datetime(2027, 1, 11, 13, 0, tzinfo=UTC)  # Monday; Tuesday was skipped
    memory = Memory(last_full_run=last, window_start=last - timedelta(days=1))
    assert window_start(memory, None, NOW) == last


def test_a_same_day_rerun_covers_the_whole_day() -> None:
    earlier_today = datetime(2027, 1, 13, 11, 0, tzinfo=UTC)
    started = datetime(2027, 1, 12, 12, 0, tzinfo=UTC)
    assert window_start(Memory(last_full_run=earlier_today, window_start=started), None, NOW) == started


def test_since_overrides_the_memory() -> None:
    memory = Memory(last_full_run=NOW - timedelta(hours=2), window_start=NOW - timedelta(days=1))
    since = datetime(2027, 1, 1, 5, tzinfo=UTC)
    assert window_start(memory, since, NOW) == since


def test_parse_since_reads_hours_days_and_dates() -> None:
    assert parse_since("48h", NOW) == NOW - timedelta(hours=48)
    assert parse_since("3d", NOW) == NOW - timedelta(days=3)
    assert parse_since("2026-12-01", NOW) == datetime(2026, 12, 1, 5, tzinfo=UTC)  # midnight ET
    with pytest.raises(ValueError):
        parse_since("yesterday", NOW)


def digest(items: list[Item] | None = None, courses: list[Course] | None = None) -> Digest:
    return Digest(start=NOW - timedelta(hours=24), end=NOW, courses=courses or [C1], items=items or [],
                  rosters={C1.id: [ADA]})


def test_remember_moves_the_roster_baseline_only_on_a_new_day() -> None:
    old = [{"id": 12, "name": "Grace Hopper"}]
    yesterday = Memory(last_full_run=NOW - timedelta(days=1), courses={C1.id: CourseMemory("bana4080-001-full", [], old, [])})
    moved = remember(yesterday, digest(), NOW).courses[C1.id]
    assert moved.baseline == old and moved.latest == [{"id": 11, "name": "Ada Lovelace"}]

    today = Memory(last_full_run=NOW - timedelta(hours=1), courses={C1.id: CourseMemory("bana4080-001-full", old, [], [])})
    kept = remember(today, digest(), NOW)
    assert kept.courses[C1.id].baseline == old
    assert kept.last_full_run == NOW and kept.window_start == NOW - timedelta(hours=24)


def test_remember_drops_courses_that_are_no_longer_active_and_keeps_cleared() -> None:
    memory = Memory(courses={C1.id: CourseMemory("bana4080-001-full", [], [], [777]), 999: CourseMemory("old", [], [], [])})
    saved = remember(memory, digest(), NOW)
    assert set(saved.courses) == {C1.id} and saved.courses[C1.id].cleared == [777]


SECTIONS = ["## Inbox", "## New discussions", "## Still unanswered",
            "## Submission comments", "## Tomorrow's announcements", "## Roster changes"]


def test_report_lists_every_section_and_says_nothing_new_when_empty() -> None:
    md = render_markdown(digest())
    positions = [md.index(h) for h in SECTIONS]
    assert positions == sorted(positions)
    assert md.count("Nothing new.") == len(SECTIONS)
    assert md.startswith("# Daily digest, Wed Jan 13, 2027 7:05 AM ET")
    assert "Since Tue Jan 12, 2027 7:05 AM ET. Courses: bana4080-001." in md


def sample_items() -> list[Item]:
    t = NOW - timedelta(hours=3)
    return [
        Item("inbox", None, t, "Grace Hopper", "Question", "Hi Brad,\n\nCan I switch sections?", "https://c/conv/9", note="unread"),
        Item("inbox", C1, t, "Ada Lovelace", "Extension", "Can I get an extension?", "https://c/conv/5"),
        Item("unanswered", C1, t, "Ada Lovelace", "Course Open Forum", "Where is lab 2?\nmore", "https://c/f#entry-100",
             entry_id=100, note="3 hours old"),
        Item("added", C1, NOW, "Alan Turing", "Added", "", ""),
    ]


def test_report_groups_items_by_course_with_short_ids() -> None:
    md = render_markdown(digest(sample_items()))
    inbox = md[md.index("## Inbox"): md.index("## New discussions")]
    assert inbox.index("### bana4080-001") < inbox.index("### No course")
    assert "- [I1] Ada Lovelace, Jan 13 4:05 AM: Extension" in inbox
    assert "- [I2] Grace Hopper, Jan 13 4:05 AM (unread): Question" in inbox
    assert "  Can I switch sections?" in inbox and "  https://c/conv/9" in inbox
    assert "- [U1] Ada Lovelace, 3 hours old: Where is lab 2? (clear id: 100)" in md
    assert "- [R1] Added: Alan Turing" in md


def test_report_has_no_tables_or_html() -> None:
    md = render_markdown(digest(sample_items()))
    assert not re.search(r"^\s*\|", md, re.M) and not re.search(r"<[a-z/]", md)


def test_json_ids_match_the_markdown_ids() -> None:
    d = digest(sample_items())
    md, data = render_markdown(d), json.loads(render_json(d))
    for item in data["items"]:
        assert f"[{item['id']}]" in md
    assert {i["id"] for i in data["items"]} == {"I1", "I2", "U1", "R1"}
    assert data["courses"] == ["bana4080-001-full"]
    unanswered = next(i for i in data["items"] if i["id"] == "U1")
    assert unanswered["entry_id"] == 100 and unanswered["course"] == "bana4080-001-full"


def test_partial_runs_write_a_separate_file(tmp_path: Path) -> None:
    late = datetime(2027, 1, 14, 3, 0, tzinfo=UTC)  # still Jan 13 in Eastern time
    assert report_path(tmp_path, late, partial=False) == tmp_path / "2027-01-13.md"
    assert report_path(tmp_path, late, partial=True) == tmp_path / "2027-01-13-partial.md"


def test_inbox_notes_are_shown_once_in_parentheses() -> None:
    item = Item("inbox", C1, NOW, "Ada Lovelace", "Grades", "Hi", "https://c/conv/1", note="unread, you replied")
    assert "- [I1] Ada Lovelace, Jan 13 7:05 AM (unread, you replied): Grades" in render_markdown(digest([item]))


C1_FALL = Course(1901822, "(26FS-Full) DATA MINING AND ANALYSIS (001)", "2268-1_22BANA4080001", True,
                 term="26FS", part_of_term="Full", offering="bana4080", section="001")


def test_courses_from_two_terms_are_labeled_with_their_term() -> None:
    item = Item("comment", C1_FALL, NOW, "Ada Lovelace", "Final Project Quiz", "Thanks", "u")
    md = render_markdown(digest([item], courses=[C1_FALL, C1]))
    assert "Courses: bana4080-001 (26FS), bana4080-001 (27SS)." in md
    assert "### bana4080-001 (26FS)" in md


def test_one_term_keeps_the_short_names() -> None:
    md = render_markdown(digest(courses=[C1, C2]))
    assert "Courses: bana4080-001, bana4080-002." in md


def test_replying_to_shows_the_start_of_the_comment_on_one_line() -> None:
    context = "Hi Ada,\n\nYour notebook is missing Part 3 and the code behind questions 12 to 15. " + "x" * 300
    item = Item("comment", C1, NOW, "Ada Lovelace", "Homework 2", "Re-uploaded.", "u", context=context)
    line = next(l for l in render_markdown(digest([item])).splitlines() if "Replying to:" in l)
    assert line.startswith("  Replying to: Hi Ada, Your notebook is missing Part 3 and the code behind questions 12 to 15.")
    assert line.endswith("...") and len(line) < 240


def test_a_graded_discussion_count_is_one_line() -> None:
    item = Item("graded", C1, NOW, "", "Week 2 Graded Discussion", "", "https://c/d/60", note="14 new posts")
    md = render_markdown(digest([item]))
    section = md[md.index("## New discussions"): md.index("## Still unanswered")]
    assert "- [D1] Week 2 Graded Discussion: 14 new posts" in section
    assert "https://c/d/60" in section
