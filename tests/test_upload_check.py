import json
from dataclasses import replace
from datetime import datetime, timezone

from canvas_connector.course_desk import SavedReport
from canvas_connector.courses import EASTERN, Course
from canvas_connector.roster import Student
from canvas_connector.upload_check import (
    Answer,
    Outcome,
    QuizRun,
    Reply,
    Taker,
    UploadedFile,
    UploadQuestion,
    plan_check,
    render_json,
    render_markdown,
)

ME = 1
NOW = datetime(2027, 1, 26, 14, 0, tzinfo=timezone.utc)  # Tue Jan 26, 9:00 AM ET
C1 = Course(1932720, "(27SS-Full) DATA MINING AND ANALYSIS (001)", "2271-1_22BANA4080001", True,
            term="27SS", part_of_term="Full", offering="bana4080", section="001")
C2 = Course(1932740, "(27SS-Full) DATA MINING AND ANALYSIS (002)", "2271-1_22BANA4080002", True,
            term="27SS", part_of_term="Full", offering="bana4080", section="002")
ADA = Student(11, "Ada Lovelace", "Lovelace, Ada")
GRACE = Student(12, "Grace Hopper", "Hopper, Grace")
ALAN = Student(13, "Alan Turing", "Turing, Alan")
PART_B = "## Part B: Challenges"


def et(month: int, day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2027, month, day, hour, minute, tzinfo=EASTERN)


def md(text: str) -> dict[str, object]:
    return {"cell_type": "markdown", "source": text, "metadata": {}}


def code(text: str, **metadata: object) -> dict[str, object]:
    return {"cell_type": "code", "source": text, "metadata": metadata, "outputs": [], "execution_count": None}


def cells_notebook(*cells: dict[str, object], **metadata: object) -> bytes:
    return json.dumps({"cells": list(cells), "metadata": metadata, "nbformat": 4, "nbformat_minor": 5}).encode()


def notebook(*source: str, markdown: tuple[str, ...] = (), **metadata: object) -> bytes:
    """A notebook with the markdown cells, then a Part B heading and the code cells (when there are any)."""
    head = [md(m) for m in markdown] + ([md(PART_B)] if source else [])
    return cells_notebook(*head, *(code(c, **metadata) for c in source), **metadata)


def question(qid: int = 501, number: int = 12, points: float = 1.0, week: int | None = 2) -> UploadQuestion:
    return UploadQuestion(qid, number, points, week)


def taker(student: Student, files: tuple[UploadedFile, ...] | None, *, score: float | None = None,
          comments: tuple[Reply, ...] = (), qid: int = 501) -> Taker:
    answers = {} if files is None and score is None else {qid: Answer(files or (), score)}
    return Taker(student, 900 + student.id, 1, answers, comments)


def quiz(*takers: Taker, course: Course = C1, questions: tuple[UploadQuestion, ...] | None = None) -> QuizRun:
    return QuizRun(course, 24432710, 6122825, "Week 2 Homework Quiz", list(questions or (question(),)), list(takers))


def outcomes(*quizzes: QuizRun, now: datetime = NOW) -> list[tuple[str, str, float | None]]:
    return [(o.kind, o.taker.student.name, o.score) for o in plan_check(list(quizzes), ME, now).outcomes]


def one(*quizzes: QuizRun, now: datetime = NOW) -> Outcome:
    found = plan_check(list(quizzes), ME, now).outcomes
    assert len(found) == 1, found
    return found[0]


def test_a_notebook_with_cells_earns_the_points_whatever_its_name() -> None:
    q = quiz(taker(ADA, (UploadedFile("Copy of lab (1).txt", notebook("x = 1")),)))
    assert outcomes(q) == [("point", "Ada Lovelace", 1.0)]


def test_a_wrong_file_scores_zero_with_a_comment_asking_for_the_notebook() -> None:
    found = one(quiz(taker(ADA, (UploadedFile("lab2.html", b"<!DOCTYPE html>\n<html><body>Lab</body></html>"),))))
    assert (found.kind, found.score) == ("zero_with_comment", 0)
    assert found.comment == (
        "Hi Ada,\n\n"
        "For question 12 on the Week 2 Homework Quiz, the file you uploaded (lab2.html) is an HTML file, "
        "not the .ipynb notebook the question asked for, so that question is a zero for now.\n\n"
        "Reply to this comment with your Week 2 Lab notebook (.ipynb) attached by Tuesday, February 2, "
        "and I'll give you the point.\n\n"
        "Thanks,\nBrad"
    )


def first_sentence(file: UploadedFile) -> str:
    text: str = one(quiz(taker(ADA, (file,)))).comment
    return text.split("\n\n")[1]


def test_a_broken_notebook_wont_open() -> None:
    assert first_sentence(UploadedFile("lab2.ipynb", b'{"cells": [{"cell_type": "code", "sou')) == (
        "For question 12 on the Week 2 Homework Quiz, the file you uploaded (lab2.ipynb) won't open as a notebook, "
        "so that question is a zero for now.")


def test_a_notebook_with_no_cells_is_empty() -> None:
    assert first_sentence(UploadedFile("lab2.ipynb", notebook())) == (
        "For question 12 on the Week 2 Homework Quiz, the notebook you uploaded (lab2.ipynb) is empty, "
        "so that question is a zero for now.")


def test_other_files_are_named_by_kind() -> None:
    assert "(lab2.pdf) is a PDF, not the .ipynb" in first_sentence(UploadedFile("lab2.pdf", b"%PDF-1.7\n"))
    assert "(lab2.py) is a .py file, not the .ipynb" in first_sentence(UploadedFile("lab2.py", b"import pandas\n"))
    assert "(lab2.docx) is a Word document, not" in first_sentence(UploadedFile("lab2.docx", b"PK\x03\x04"))


def test_a_taker_with_no_file_scores_zero_and_gets_no_comment() -> None:
    skipped = taker(ADA, None)
    empty_answer = taker(GRACE, ())
    found = plan_check([quiz(skipped, empty_answer)], ME, NOW).outcomes
    assert [(o.kind, o.taker.student.name, o.score, o.comment) for o in found] == [
        ("zero_no_file", "Ada Lovelace", 0, ""), ("zero_no_file", "Grace Hopper", 0, "")]


def test_a_question_that_already_has_a_score_is_left_alone() -> None:
    html = (UploadedFile("lab2.html", b"<html></html>"),)
    assert outcomes(quiz(taker(ADA, html, score=1.0), taker(GRACE, None, score=0.5))) == []


def test_each_upload_question_is_scored_on_its_own() -> None:
    week1, week2 = question(501, 12, 0.5, week=1), question(502, 13, 0.5, week=2)
    ada = Taker(ADA, 911, 1, {501: Answer((UploadedFile("lab1.ipynb", notebook("x = 1")),), None),
                               502: Answer((UploadedFile("lab2.html", b"<html></html>"),), None)})
    found = plan_check([quiz(ada, questions=(week1, week2))], ME, NOW).outcomes
    assert [(o.kind, o.question.number, o.score) for o in found] == [("point", 12, 0.5), ("zero_with_comment", 13, 0)]
    assert "your Week 2 Lab notebook" in found[1].comment


COMMENTED = et(1, 26, 9)  # Tue Jan 26: the reply-by date is Tue Feb 2
ASKED = Reply(ME, COMMENTED, "Hi Ada,\n\nFor question 12 on the Week 2 Homework Quiz, the file you uploaded (lab2.html) "
              "is an HTML file, not the .ipynb notebook the question asked for, so that question is a zero for now.\n\n"
              "Reply to this comment with your Week 2 Lab notebook (.ipynb) attached by Tuesday, February 2, "
              "and I'll give you the point.\n\nThanks,\nBrad")


def after_comment(*replies: Reply, score: float | None = 0, now: datetime = et(2, 10, 9)) -> list[tuple[str, float | None, str]]:
    ada = taker(ADA, (UploadedFile("lab2.html", b"<html></html>"),), score=score, comments=(ASKED, *replies))
    return [(o.kind, o.score, o.comment) for o in plan_check([quiz(ada)], ME, now).outcomes]


def reply(when: datetime, *files: UploadedFile, author: int = ADA.id) -> Reply:
    return Reply(author, when, "here it is", files)


GOOD = UploadedFile("lab2.ipynb", notebook("x = 1"))


def test_a_notebook_sent_by_the_last_day_of_the_fix_window_earns_the_point() -> None:
    assert after_comment(reply(et(2, 2, 23, 30), GOOD)) == [("fix_accepted", 1.0, "Got it, thanks!\nBrad")]


def test_a_notebook_sent_the_day_after_the_window_is_late() -> None:
    assert after_comment(reply(et(2, 3, 0, 30), GOOD)) == [("fix_late", None, "")]


def test_a_reply_that_is_still_the_wrong_file_keeps_the_zero_with_no_second_comment() -> None:
    assert after_comment(reply(et(1, 27, 9), UploadedFile("lab2.pdf", b"%PDF-1.7"))) == [("fix_bad", None, "")]


def test_a_later_good_reply_wins_over_an_earlier_bad_one() -> None:
    bad = reply(et(1, 27, 9), UploadedFile("lab2.pdf", b"%PDF-1.7"))
    assert after_comment(bad, reply(et(1, 28, 9), GOOD))[0][0] == "fix_accepted"


def test_no_reply_yet_inside_the_window_is_awaiting() -> None:
    assert after_comment(reply(et(1, 27, 9)), now=et(2, 1, 9)) == [("awaiting_fix", None, "")]


def test_a_window_that_closed_with_no_reply_is_listed_for_a_week_then_dropped() -> None:
    assert after_comment(now=et(2, 3, 9)) == [("window_closed", None, "")]
    assert after_comment(now=et(2, 9, 23)) == [("window_closed", None, "")]
    assert after_comment(now=et(2, 10, 9)) == []


def test_files_on_someone_elses_comments_are_not_a_fix() -> None:
    assert after_comment(reply(et(1, 27, 9), GOOD, author=ME), now=et(2, 1, 9)) == [("awaiting_fix", None, "")]


def test_a_score_brad_changed_after_the_comment_is_left_alone() -> None:
    assert after_comment(reply(et(1, 27, 9), GOOD), score=0.5) == []


def test_a_comment_whose_zero_never_reached_canvas_gets_the_zero_but_no_second_comment() -> None:
    assert after_comment(score=None, now=et(2, 1, 9)) == [("awaiting_fix", 0, "")]
    assert after_comment(score=None, now=et(2, 3, 9)) == [("zero_with_comment", 0, "")]


def test_a_part_b_with_a_blank_or_a_comment_only_cell_is_held_naming_the_challenges() -> None:
    unfinished = cells_notebook(
        md("## Part A: Guided practice"), code("# Your code here"),  # Part A isn't checked
        md(PART_B), md("### Challenge 1: Ticket revenue"), code("total_revenue = ______ * ______"),
        md("### Challenge 2: Budget"), code("budget = 500\nprint(budget > 400)"),
        md("### Challenge 3: Pizza"), code("# Your code here\n\n"),
        md("## Extension (optional)"), code("# Your code here"),  # nor the Extension
    )
    found = one(quiz(taker(ADA, (UploadedFile("lab2.ipynb", unfinished),))))
    assert (found.kind, found.score) == ("held_part_b", None)
    assert found.detail == "lab2.ipynb: Part B unfinished: Challenge 1: Ticket revenue, Challenge 3: Pizza"


def test_a_finished_part_b_earns_the_point() -> None:
    finished = cells_notebook(
        md("## Part A: Guided practice"), code("# Your code here"),
        md(PART_B), md("### Challenge 1"), code("total_revenue = 56 * 10.50"),
        md("### Challenge 3"), code("# area of a pizza\narea = 3.14 * 7 ** 2"),
        md("## Wrap-up"),
    )
    assert outcomes(quiz(taker(ADA, (UploadedFile("lab2.ipynb", finished),)))) == [("point", "Ada Lovelace", 1.0)]


def test_a_notebook_with_no_part_b_is_held() -> None:
    found = one(quiz(taker(ADA, (UploadedFile("lab2.ipynb", cells_notebook(md("## Part A"), code("x = 1"))),))))
    assert (found.kind, found.detail) == ("held_part_b", "lab2.ipynb: no Part B section found")


def test_a_fix_with_an_unfinished_part_b_is_held_not_scored() -> None:
    blank = UploadedFile("lab2.ipynb", notebook("x = ____"))
    assert after_comment(reply(et(1, 27, 9), blank))[0][:2] == ("held_part_b", None)


def test_identical_notebooks_across_both_sections_are_all_held() -> None:
    same = notebook("df = load()", "df.describe()", markdown=("Q1",))
    same_but_metadata = notebook("df = load()", "df.describe()", markdown=("Q1",), colab={"name": "x"})
    other = notebook("df = load()", "df.head()", markdown=("Q1",))
    q1 = quiz(taker(ADA, (UploadedFile("a.ipynb", same),)), taker(ALAN, (UploadedFile("c.ipynb", other),)))
    q2 = quiz(taker(GRACE, (UploadedFile("b.ipynb", same_but_metadata),)), course=C2)
    found = plan_check([q1, q2], ME, NOW).outcomes
    assert [(o.kind, o.taker.student.name, o.score) for o in found] == [
        ("held_identical", "Ada Lovelace", None), ("point", "Alan Turing", 1.0), ("held_identical", "Grace Hopper", None)]
    assert found[0].detail == "same cells as 002 Grace Hopper"
    assert found[2].detail == "same cells as 001 Ada Lovelace"


def test_notebooks_for_different_questions_are_never_identical() -> None:
    same = notebook("df = load()")
    q1 = quiz(taker(ADA, (UploadedFile("a.ipynb", same),)))
    other_quiz = QuizRun(C2, 1, 2, "Week 4 Homework Quiz", [question()], [taker(GRACE, (UploadedFile("b.ipynb", same),))])
    assert [o.kind for o in plan_check([q1, other_quiz], ME, NOW).outcomes] == ["point", "point"]


def test_the_report_lists_each_question_by_outcome_with_the_comments_to_post() -> None:
    edsger = Student(14, "Edsger Dijkstra", "Dijkstra, Edsger")
    q1 = quiz(taker(ADA, (UploadedFile("lab2.ipynb", notebook("x = 1")),)),
              taker(ALAN, (UploadedFile("lab2.html", b"<html></html>"),)),
              taker(edsger, None))
    q2 = quiz(taker(GRACE, (UploadedFile("lab2.ipynb", notebook("y = 2")),)), course=C2)
    md = render_markdown(plan_check([q1, q2], ME, NOW, failed=[(C2, "Canvas said no")]), applied=False)
    assert md == """# Upload check, Tue Jan 26, 2027 9:00 AM ET

Preview: nothing was written to Canvas. Run `canvas upload-check --apply` to write the scores and comments below.

Courses: bana4080-001, bana4080-002.

## bana4080: Week 2 Homework Quiz

### Question 12: Week 2 Lab (1 pt)

- Point (2): 001 Ada Lovelace, 002 Grace Hopper
- Zero, wrong file (1):
  - 001 Alan Turing: lab2.html is an HTML file
- Zero, no file (1): 001 Edsger Dijkstra

## Comments

### 001 Alan Turing: Week 2 Homework Quiz, question 12

Hi Alan,

For question 12 on the Week 2 Homework Quiz, the file you uploaded (lab2.html) is an HTML file, not the .ipynb notebook the question asked for, so that question is a zero for now.

Reply to this comment with your Week 2 Lab notebook (.ipynb) attached by Tuesday, February 2, and I'll give you the point.

Thanks,
Brad

## Not checked

- bana4080-002: Canvas said no
"""


def test_held_cases_and_fixes_have_a_line_each_with_the_reason() -> None:
    ada = taker(ADA, (UploadedFile("lab2.html", b"<html></html>"),), score=0,
                comments=(ASKED, reply(et(1, 27, 9), GOOD)))
    grace = taker(GRACE, (UploadedFile("lab2.ipynb", notebook("# Your code here")),))
    md = render_markdown(plan_check([quiz(ada, grace)], ME, NOW), applied=True)
    assert "Applied: the scores and comments below were written to Canvas." in md
    assert "- Fix accepted (1):\n  - 001 Ada Lovelace: lab2.ipynb, sent Wed Jan 27 9:00 AM\n" in md
    assert "- Held, Part B unfinished (1):\n  - 001 Grace Hopper: lab2.ipynb: Part B unfinished: cell 1\n" in md
    assert "### 001 Ada Lovelace: Week 2 Homework Quiz, question 12\n\nGot it, thanks!\nBrad\n" in md


def test_a_run_with_nothing_open_says_so() -> None:
    md = render_markdown(plan_check([], ME, NOW), applied=False)
    assert "No upload questions to score." in md and "## Comments" not in md


def test_the_json_has_every_outcome() -> None:
    check = plan_check([quiz(taker(ALAN, (UploadedFile("lab2.html", b"<html></html>"),)))], ME, NOW)
    data = json.loads(render_json(check, applied=False, saved=SavedReport("course-desk/upload-check/x.md", None), partial=True))
    assert data["applied"] is False and data["partial"] is True and data["report"] == "course-desk/upload-check/x.md"
    assert data["outcomes"] == [{
        "course": "bana4080-001", "quiz": "Week 2 Homework Quiz", "assignment_id": 24432710, "question": 12,
        "student": "Alan Turing", "user_id": 13, "kind": "zero_with_comment", "score": 0,
        "detail": "lab2.html is an HTML file", "comment": check.outcomes[0].comment}]
    assert data["markdown"].startswith("# Upload check")


def test_a_notebook_identical_to_one_already_scored_is_still_held() -> None:
    same = notebook("df = load()", "df.describe()")
    scored = taker(ADA, (UploadedFile("a.ipynb", same),), score=1.0)
    late = taker(GRACE, (UploadedFile("b.ipynb", same),))
    found = plan_check([quiz(scored, late)], ME, NOW).outcomes
    assert [(o.kind, o.taker.student.name, o.detail) for o in found] == [
        ("held_identical", "Grace Hopper", "same cells as 001 Ada Lovelace")]


def test_one_notebook_in_a_reply_fixes_one_question_not_two() -> None:
    week1, week2 = question(501, 12, 0.5, week=1), question(502, 13, 0.5, week=2)
    html = (UploadedFile("lab.html", b"<html></html>"),)
    q = quiz(questions=(week1, week2))
    asked = [Reply(ME, COMMENTED, f"For question {n} on the Week 2 Homework Quiz, ... Reply to this comment with ...")
             for n in (12, 13)]
    one_file = Taker(ADA, 911, 1, {501: Answer(html, 0), 502: Answer(html, 0)},
                     (*asked, reply(et(1, 27, 9), GOOD)))
    found = plan_check([QuizRun(C1, q.assignment_id, q.quiz_id, q.title, q.questions, [one_file])], ME, et(1, 28, 9)).outcomes
    assert [(o.kind, o.question.number) for o in found] == [("fix_accepted", 12), ("awaiting_fix", 13)]
    two_files = Taker(ADA, 911, 1, one_file.answers, (*asked, reply(et(1, 27, 9), GOOD, GOOD)))
    found = plan_check([QuizRun(C1, q.assignment_id, q.quiz_id, q.title, q.questions, [two_files])], ME, et(1, 28, 9)).outcomes
    assert [(o.kind, o.question.number) for o in found] == [("fix_accepted", 12), ("fix_accepted", 13)]


def test_a_notebook_with_only_markdown_cells_has_no_code_and_scores_zero() -> None:
    found = one(quiz(taker(ADA, (UploadedFile("lab2.ipynb", notebook(markdown=("My answers",))),))))
    assert (found.kind, found.score) == ("zero_with_comment", 0)
    assert found.comment.split("\n\n")[1] == (
        "For question 12 on the Week 2 Homework Quiz, the notebook you uploaded (lab2.ipynb) has no code cells, "
        "so that question is a zero for now.")


HOMEWORK = "> **📝 Homework question.** You'll be asked: what is the total revenue?"


def test_only_the_homework_question_challenges_must_be_finished_when_the_lab_marks_them() -> None:
    marked = cells_notebook(
        md(PART_B),
        md(f"### Challenge 1: Ticket revenue\n\n{HOMEWORK}"), code("total_revenue = 56 * 10.50"),
        md("### Challenge 2: Pizza"), md(HOMEWORK), code("# Your code here"),
        md("### Challenge 3: Store performance check"), code("# Your code here"),  # not a homework question
        md("## Extension (optional)"),
    )
    found = one(quiz(taker(ADA, (UploadedFile("lab2.ipynb", marked),))))
    assert (found.kind, found.detail) == ("held_part_b", "lab2.ipynb: Part B unfinished: Challenge 2: Pizza")


def test_a_skipped_challenge_that_isnt_homework_still_earns_the_point() -> None:
    marked = cells_notebook(
        md(PART_B), md(f"### Challenge 1: Ticket revenue\n\n{HOMEWORK}"), code("total_revenue = 56 * 10.50"),
        md("### Challenge 2: Store performance check"), code("# Your code here"),
    )
    assert outcomes(quiz(taker(ADA, (UploadedFile("lab2.ipynb", marked),)))) == [("point", "Ada Lovelace", 1.0)]


def test_renaming_the_quiz_after_the_comment_still_finds_the_fix() -> None:
    ada = taker(ADA, (UploadedFile("lab2.html", b"<html></html>"),), score=0, comments=(ASKED, reply(et(1, 28, 9), GOOD)))
    renamed = replace(quiz(ada), title="Week 2 Homework")
    assert [o.kind for o in plan_check([renamed], ME, et(2, 1, 9)).outcomes] == ["fix_accepted"]


def test_a_comment_for_question_1_is_not_one_for_question_12() -> None:
    asked_1 = Reply(ME, COMMENTED, ASKED.text.replace("For question 12 ", "For question 1 "))
    ada = taker(ADA, (UploadedFile("lab2.html", b"<html></html>"),), score=0, comments=(asked_1,))
    assert outcomes(quiz(ada), now=et(2, 1, 9)) == []
