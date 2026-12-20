import json
from datetime import date, datetime, timezone

from canvas_connector.course_desk import SavedReport
from canvas_connector.courses import EASTERN, Course
from canvas_connector.digest_sources import Item
from canvas_connector.roster import Student
from canvas_connector.todos import Todo
from canvas_connector.week import (CourseWeek, Posting, Unread, Work, build_week, render_json, render_markdown, report_name,
                                  week_bounds)

UTC = timezone.utc
NOW = datetime(2027, 1, 13, 12, 5, tzinfo=UTC)  # Wed Jan 13, 7:05 AM ET
START, END = week_bounds(date(2027, 1, 13))  # Mon Jan 11 to Mon Jan 18, Eastern
C1 = Course(1932720, "(27SS-Full) DATA MINING AND ANALYSIS (001)", "2271-1_22BANA4080001", True,
            term="27SS", part_of_term="Full", offering="bana4080", section="001")
C2 = Course(1932740, "(27SS-Full) DATA MINING AND ANALYSIS (002)", "2271-1_22BANA4080002", True,
            term="27SS", part_of_term="Full", offering="bana4080", section="002")


def et(month: int, day: int, hour: int, minute: int = 0) -> datetime:
    """A 2027 time in Eastern time."""
    return datetime(2027, month, day, hour, minute, tzinfo=EASTERN)


ADA = Student(11, "Ada Lovelace", "Lovelace, Ada")
GRACE = Student(12, "Grace Hopper", "Hopper, Grace")


def work(title: str, due: datetime | None, **kw: object) -> Work:
    return Work(id=abs(hash(title)) % 10000, title=title, due=due, url=f"https://c/a/{title}", **kw)  # type: ignore[arg-type]


def section(md: str, heading: str) -> str:
    """One section's text, from its heading to the next."""
    body = md.split(f"## {heading}\n", 1)[1]
    return body.split("\n## ", 1)[0]


def report(*weeks: CourseWeek, now: datetime = NOW) -> str:
    return render_markdown(build_week(list(weeks), [], [], START, now))


def test_the_week_runs_monday_to_monday_eastern() -> None:
    assert START == datetime(2027, 1, 11, 5, 0, tzinfo=UTC)
    assert END == datetime(2027, 1, 18, 5, 0, tzinfo=UTC)
    assert week_bounds(date(2027, 1, 11)) == (START, END)
    assert week_bounds(date(2027, 1, 17)) == (START, END)


def test_the_week_ends_at_monday_midnight_across_daylight_saving() -> None:
    start, end = week_bounds(date(2027, 3, 10))  # clocks go forward Sun Mar 14
    assert start == datetime(2027, 3, 8, 5, 0, tzinfo=UTC)
    assert end == datetime(2027, 3, 15, 4, 0, tzinfo=UTC)
    last_minute = CourseWeek(C1, [work("Lab 9", datetime(2027, 3, 15, 3, 59, tzinfo=UTC)),
                                  work("Lab 10", datetime(2027, 3, 15, 4, 0, tzinfo=UTC))])
    due = section(render_markdown(build_week([last_minute], [], [], start, datetime(2027, 3, 8, 12, tzinfo=UTC))), "Due this week")
    assert "Lab 9: Sun Mar 14 11:59 PM" in due and "Lab 10" not in due


def test_matching_courses_show_one_line_marked_both() -> None:
    hw = et(1, 13, 23, 59)
    due = section(report(CourseWeek(C1, [work("Homework 2", hw)]), CourseWeek(C2, [work("Homework 2", hw)])), "Due this week")
    assert "### bana4080" in due
    assert "- Homework 2: Wed Jan 13 11:59 PM (both)" in due


def test_courses_that_differ_show_each_value() -> None:
    weeks = [CourseWeek(C1, [work("Homework 2", et(1, 13, 23, 59))]), CourseWeek(C2, [work("Homework 2", et(1, 14, 23, 59))])]
    assert "- Homework 2: 001 Wed Jan 13 11:59 PM; 002 Thu Jan 14 11:59 PM" in section(report(*weeks), "Due this week")


def test_an_item_already_due_is_marked_passed() -> None:
    due = section(report(CourseWeek(C1, [work("Quiz 1", et(1, 11, 23, 59)), work("Quiz 9", et(1, 25, 23, 59))])), "Due this week")
    assert "- Quiz 1: Mon Jan 11 11:59 PM, passed" in due and "Quiz 9" not in due


POSTED = [Posting("Week 2: Logistic regression", et(1, 11, 9), "https://c/ann/1"),
          Posting("Week 3: Decision trees", et(1, 18, 9), "https://c/ann/2")]
HW = Work(1, "Homework 2", et(1, 13, 23, 59), "https://c/a/1")
LATER = Work(2, "Final Project", et(4, 30, 23, 59), "https://c/a/2")  # with HW: the Course has started and not ended


def test_due_dates_that_differ_anywhere_in_the_term_need_a_fix() -> None:
    weeks = [CourseWeek(C1, [work("Final Project", et(4, 30, 23, 59))], POSTED),
             CourseWeek(C2, [work("Final Project", et(4, 30, 23, 58))], POSTED)]
    fix = section(report(*weeks), "Needs a fix")
    assert "- Final Project due dates differ: 001 Fri Apr 30 11:59 PM; 002 Fri Apr 30 11:58 PM" in fix


def test_a_title_in_only_one_course_needs_a_fix() -> None:
    weeks = [CourseWeek(C1, [work("Bonus Lab", et(2, 1, 23, 59))], POSTED), CourseWeek(C2, [], POSTED)]
    assert "- Bonus Lab is only in 001" in section(report(*weeks), "Needs a fix")


def test_matching_courses_need_no_fix() -> None:
    hw = et(1, 13, 23, 59)
    weeks = [CourseWeek(C1, [work("Homework 2", hw)], POSTED), CourseWeek(C2, [work("Homework 2", hw)], POSTED)]
    assert section(report(*weeks), "Needs a fix").strip() == "Nothing this week."


def test_an_unpublished_item_due_this_week_is_hidden_from_students() -> None:
    weeks = [CourseWeek(C1, [work("Homework 2", et(1, 13, 23, 59), hidden="unpublished")], POSTED)]
    assert "- Homework 2 (due Wed Jan 13 11:59 PM) is hidden from students: unpublished" in section(report(*weeks), "Needs a fix")


def test_an_item_hidden_in_one_course_names_that_course() -> None:
    hw = et(1, 13, 23, 59)
    weeks = [CourseWeek(C1, [work("Homework 2", hw)], POSTED),
             CourseWeek(C2, [work("Homework 2", hw, hidden="in module \"Week 2\", locked until Fri Jan 15 8:00 AM")], POSTED)]
    fix = section(report(*weeks), "Needs a fix")
    assert '- Homework 2 (due Wed Jan 13 11:59 PM) is hidden from students: 002 in module "Week 2", locked until Fri Jan 15 8:00 AM' in fix


def test_a_hidden_item_due_another_week_is_left_alone() -> None:
    weeks = [CourseWeek(C1, [work("Homework 9", et(3, 13, 23, 59), hidden="unpublished")], POSTED)]
    assert "Homework 9" not in section(report(*weeks), "Needs a fix")


def test_a_week_with_no_announcement_is_a_gap() -> None:
    fix = section(report(CourseWeek(C1, [HW, LATER], [POSTED[0]]), CourseWeek(C2, [HW, LATER], [POSTED[0]])), "Needs a fix")
    assert "- No announcement posts next week, Mon Jan 18 to Sun Jan 24 (both)" in fix
    assert "this week" not in fix


def test_an_announcement_gap_this_week_in_one_course() -> None:
    fix = section(report(CourseWeek(C1, [HW, LATER], POSTED), CourseWeek(C2, [HW, LATER], [POSTED[1]])), "Needs a fix")
    assert "- No announcement posts this week, Mon Jan 11 to Sun Jan 17: 002" in fix


def test_a_course_that_failed_to_load_is_marked_not_checked() -> None:
    weeks = [CourseWeek(C1, [work("Bonus Lab", et(2, 1, 23, 59))], POSTED), CourseWeek(C2, error="Canvas answered 500")]
    fix = section(report(*weeks), "Needs a fix")
    assert "- 002 was not checked: Canvas answered 500" in fix
    assert "only in 001" not in fix and "002" not in fix.replace("- 002 was not checked", "")


def test_the_backlog_counts_only_past_due_work() -> None:
    weeks = [CourseWeek(C1, [work("Homework 1", et(1, 4, 23, 59), needs_grading=12, unreleased=3),
                             work("Homework 2", et(1, 13, 23, 59), needs_grading=5)])]
    backlog = section(report(*weeks), "Grading backlog")
    assert "- Homework 1, due Mon Jan 4 11:59 PM (8 days ago): 12 to grade, 3 not released" in backlog
    assert "Homework 2" not in backlog


def test_the_backlog_shows_each_courses_counts() -> None:
    due = et(1, 4, 23, 59)
    weeks = [CourseWeek(C1, [work("Homework 1", due, needs_grading=12)]), CourseWeek(C2, [work("Homework 1", due, unreleased=4)])]
    assert "- Homework 1, due Mon Jan 4 11:59 PM (8 days ago): 001 12 to grade; 002 4 not released" in section(report(*weeks), "Grading backlog")


def test_announcements_posting_this_week() -> None:
    weeks = [CourseWeek(C1, [], POSTED), CourseWeek(C2, [], POSTED)]
    posting = section(report(*weeks), "Announcements posting")
    assert "- Week 2: Logistic regression: Mon Jan 11 9:00 AM, posted (both)" in posting
    assert "Week 3" not in posting


def test_peer_reviews_owed_for_work_due_this_week_or_last() -> None:
    weeks = [CourseWeek(C1, [work("Week 3 Graded Discussion", et(1, 8, 23, 59), peer_reviews=(14, 72)),
                             work("Midterm Project", et(3, 5, 23, 59), peer_reviews=(60, 60)),
                             work("Week 2 Graded Discussion", et(1, 13, 23, 59), peer_reviews=(0, 70))])]
    owed = section(report(*weeks), "Peer reviews owed")
    assert "- Week 3 Graded Discussion, due Fri Jan 8 11:59 PM: 14 of 72 not done" in owed
    assert "Midterm" not in owed and "Week 2" not in owed


def test_missing_work_last_week_and_students_missing_two_this_term() -> None:
    weeks = [CourseWeek(C1, [work("Quiz 1", et(1, 1, 23, 59), missing=(ADA,)),
                             work("Quiz 2", et(1, 8, 23, 59), missing=(ADA, GRACE)),
                             work("Quiz 3", et(1, 12, 23, 59), missing=(GRACE,))])]
    missing = section(report(*weeks), "Missing work last week")
    assert "- Quiz 2, due Fri Jan 8 11:59 PM: 2 missing" in missing
    assert "Quiz 1," not in missing and "Quiz 3," not in missing
    assert "- Missing 2 or more this term: Grace Hopper (2), Ada Lovelace (2)" in missing


def test_missing_students_are_named_per_course() -> None:
    weeks = [CourseWeek(C1, [work("Quiz 1", et(1, 1, 23, 59), missing=(ADA,)), work("Quiz 2", et(1, 8, 23, 59), missing=(ADA,))]),
             CourseWeek(C2, [work("Quiz 1", et(1, 1, 23, 59)), work("Quiz 2", et(1, 8, 23, 59), missing=(GRACE,))])]
    missing = section(report(*weeks), "Missing work last week")
    assert "- Quiz 2, due Fri Jan 8 11:59 PM: 1 missing (each)" in missing
    assert "- Missing 2 or more this term: 001 Ada Lovelace (2)" in missing and "Grace" not in missing


def unanswered(course: Course, entry: int) -> Item:
    return Item("unanswered", course, et(1, 8, 10), "Ada Lovelace", "Course Open Forum", "Where is lab 2?\nThanks",
                f"https://c/forum#entry-{entry}", entry_id=entry, note="overdue 5 days")


def test_still_open_lists_unanswered_posts_and_old_unread_messages() -> None:
    weeks = [CourseWeek(C1, unanswered=[unanswered(C1, 100)]), CourseWeek(C2, unanswered=[unanswered(C2, 200)])]
    unread = [Unread("Grace Hopper", "Grades", et(1, 9, 8), C2, "https://c/conv/7"),
              Unread("A Colleague", "Lunch?", et(1, 10, 8), None, "https://c/conv/8")]
    md = render_markdown(build_week(weeks, [], unread, START, NOW))
    still = section(md, "Still open")
    assert "- 001 Ada Lovelace, overdue 5 days: Where is lab 2? (clear id: 100)\n  https://c/forum#entry-100" in still
    assert "- 002 Ada Lovelace, overdue 5 days: Where is lab 2? (clear id: 200)" in still
    assert "- 002 unread message from Grace Hopper, Sat Jan 9 8:00 AM: Grades\n  https://c/conv/7" in still
    assert "### No course\n\n- Unread message from A Colleague, Sun Jan 10 8:00 AM: Lunch?" in still


def todo_report(*todos: Todo) -> str:
    weeks = [CourseWeek(C1), CourseWeek(C2)]
    return section(render_markdown(build_week(weeks, list(todos), [], START, NOW)), "To-dos")


def test_a_todo_made_for_each_course_of_an_offering_shows_once() -> None:
    teams = "Place unassigned students in teams"
    todos = todo_report(Todo(5, teams, date(2027, 1, 15), C1, False), Todo(6, teams, date(2027, 1, 15), C2, False))
    assert f"- Fri Jan 15: {teams} (both) [id 5]" in todos and "[id 6]" not in todos


def test_todos_this_week_overdue_and_undated() -> None:
    todos = todo_report(Todo(1, "Check Echo360", date(2027, 1, 12), C1, True),
                        Todo(2, "Post office hours", date(2027, 1, 6), None, False),
                        Todo(3, "Old and done", date(2027, 1, 5), None, True),
                        Todo(4, "Read the TA guide", None, None, False),
                        Todo(7, "Next month", date(2027, 2, 8), C1, False))
    assert "- Tue Jan 12: Check Echo360: 001, done [id 1]" in todos
    assert "- Overdue, Wed Jan 6: Post office hours [id 2]" in todos
    assert "- No date: Read the TA guide [id 4]" in todos
    assert "Old and done" not in todos and "Next month" not in todos


def test_the_header_names_the_week_and_the_courses() -> None:
    md = report(CourseWeek(C1, [], POSTED), CourseWeek(C2, [], POSTED))
    assert md.startswith("# Week ahead, Mon Jan 11 to Sun Jan 17, 2027\n")
    assert "Run Wed Jan 13, 2027 7:05 AM ET. Courses: bana4080-001, bana4080-002." in md
    assert md.index("## Needs a fix") < md.index("## Grading backlog") < md.index("## Due this week") \
        < md.index("## Announcements posting") < md.index("## Peer reviews owed") < md.index("## Missing work last week") \
        < md.index("## Still open") < md.index("## To-dos")


def test_json_carries_the_sections_gaps_and_report() -> None:
    week = build_week([CourseWeek(C1, [HW, LATER], [POSTED[0]])], [], [], START, NOW)
    data = json.loads(render_json(week, SavedReport("course-desk/week/2027-01-11.md", None), partial=True))
    assert data["report"] == "course-desk/week/2027-01-11.md" and data["partial"] is True and data["local"] is None
    assert data["week_start"] == "2027-01-11" and data["courses"] == ["bana4080-001-full"]
    assert data["gaps"] == [{"course": "bana4080-001-full", "week": "next week", "week_start": "2027-01-18"}]
    assert data["markdown"] == render_markdown(week)


def test_the_report_is_named_for_the_weeks_monday() -> None:
    assert report_name(START, partial=False) == "2027-01-11.md"
    assert report_name(START, partial=True) == "2027-01-11-partial.md"


def test_a_course_that_has_not_started_has_no_announcement_gap() -> None:
    later = Course(1912480, "(27SS-2nd) MACHINE LEARNING DESIGN (001)", "2271-1_22BANA7075001", True,
                   term="27SS", part_of_term="2nd", offering="bana7075", section="001")
    fix = section(report(CourseWeek(later, [work("Lab 1", et(3, 21, 23, 59))]), CourseWeek(C1, [work("Lab 1", et(1, 24, 23, 59))])), "Needs a fix")
    assert "bana7075" not in fix
    assert "- No announcement posts this week, Mon Jan 11 to Sun Jan 17" in fix


def test_a_course_whose_work_is_all_past_due_has_no_announcement_gap() -> None:
    finished = CourseWeek(C1, [work("Final Project Quiz", et(1, 8, 23, 59))])
    assert "No announcement" not in section(report(finished), "Needs a fix")
