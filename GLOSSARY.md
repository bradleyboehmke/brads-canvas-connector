# Canvas Connector

The vocabulary for managing Brad's UC courses on Canvas: what the connector acts on, and the states a change moves through before students see it.

## Where things live

**Term**:
A UC academic term, written as its short code (e.g., `26FS` for Fall 2026, `27SS` for Spring 2027).
_Avoid_: Semester, session

**Part of term**:
The portion of a Term a Course runs in: the full Term (`Full`) or its first or second half (`1st`, `2nd`). One section can run in more than one part of the same Term, as separate Courses.
_Avoid_: Session, half, block

**Course**:
One Canvas course: a single section of a UC course in a single Term (e.g., 26FS BANA 4080 section 001).
_Avoid_: Class, course shell, section (as a synonym)

**Offering**:
All Courses for the same course number in the same Term (e.g., 26FS BANA 4080 = sections 001 and 002).
_Avoid_: Course group, cross-list, class

**Sandbox**:
A practice Course with no students, used to try a change before making it in a real Course.
_Avoid_: Test course, dev course

**Course repo**:
The git repository holding one UC course's materials (e.g., `uc-bana-4080`); the master copy of the pages and quizzes pushed to its Courses.
_Avoid_: Content repo, course site

**Answer key**:
The private companion to a quiz in a Course repo that marks the correct answers; never committed.
_Avoid_: Solutions, key file

**Push**:
Copying a page or quiz from a Course repo into one or more Courses, creating or updating it as a Draft. Matched to the existing item by title.
_Avoid_: Sync, deploy, upload (reserved for grades)

## Visibility to students

**Draft**:
Anything the connector has put in Canvas that students cannot yet see: an unpublished item or a hidden grade.
_Avoid_: Unpublished, hidden, pending

**Release**:
Making a Draft visible to students, whether by publishing an item or posting grades. Never happens without Brad's explicit confirmation.
_Avoid_: Publish, post, go live

## Grading

**Draft grade**:
A score and feedback for one submission, drafted against the assignment's rubric or Grading guide, that Brad has not yet approved.
_Avoid_: AI grade, suggested grade, proposed score

**Grading guide**:
The instructor-only guide for grading a quiz's hand-graded questions: for each question, a rubric, the reference results and scored example answers. Never committed or shown to students.
_Avoid_: Eval set, answer key (the auto-graded quiz's key), rubric (the Canvas rubric)

**Hand-graded question**:
A quiz question Canvas can't score by itself, such as an essay or a file upload, so a person gives it a score and a comment.
_Avoid_: Manual question, open-ended question

**Fudge points**:
Points added to or taken off a quiz's total score, outside any question, as in SpeedGrader's Fudge Points box. A Notebook check deduction on a quiz goes here.
_Avoid_: Adjustment, penalty, bonus

**Format penalty**:
Points taken off one question's score because the student's file had to be fixed before it could be scored, such as predictions recovered from a spreadsheet or sent in the wrong layout. It stays inside that question's score and is never Fudge points. When a competition waives it (`canvas curve --no-penalty`), it is still recorded but costs nothing.
_Avoid_: Deduction (the Notebook check's word for Fudge points), fudge

**Predictions question**:
A quiz file-upload question where each student uploads predicted probabilities for a hidden test set, scored by the ROC AUC against hidden labels and then curved across the Offering, with a cutoff above which an AUC scores at least the base (ADR 0004).
_Avoid_: Competition question, leaderboard

**Recovery**:
Getting a student's predictions out of a file in the wrong format, such as a spreadsheet, a PDF or a notebook, with evidence that the rows line up with the test set. A recovered file costs the Format penalty.
_Avoid_: Fixing, conversion

**Matching answers**:
Two or more students' answers to the same question whose wording overlaps far beyond what shared results explain. Flagged for Brad to look at; what it means is his decision.
_Avoid_: Plagiarism, cheating, copy

**Notebook check**:
Reading every student's uploaded notebook, without running it, for the assignment's minimal requirements (headers, executed cells, labeled questions, no errors), and listing who uploaded none. Clear failures go to Brad, who decides any deduction.
_Avoid_: Notebook grading, notebook audit

**Upload check**:
The routine run after a homework due date that scores each quiz's notebook upload question: full points for a file that opens as a Jupyter notebook with at least one code cell, zero for a wrong file (a markdown-only notebook included) or no file. A wrong file gets a comment asking for the notebook, and the student has 7 days to reply with it attached. A notebook whose Part B homework questions (the challenges marked 📝) aren't all filled in (a cell still holding a `____` blank or only comments), or one identical to another student's, is held for Brad. Unlike the Notebook check, it never judges whether the code is right.
_Avoid_: Notebook check (the deep review), notebook grading, file check

**Fix window**:
The 7 days after an Upload check comment in which a student can reply with the right notebook attached and still get the point.
_Avoid_: Grace period, resubmission window

**Feedback file**:
The record of one submission's grade: total score, points and comments per rubric criterion, and overall feedback. For a group assignment there is one per group.
_Avoid_: Grade sheet, comments file

**Grading summary**:
Brad's private overview of one assignment's grading (deductions, open decisions, class-wide themes); never shown to students.
_Avoid_: Report, overview

**Student data**:
Anything that identifies a student or their work: rosters, submissions, scores, and feedback.
_Avoid_: PII (too narrow), course data

## Daily work

**Digest**:
The morning report of what came in since the last full run, across every active Course: inbox messages, new discussion threads and posts, Open Forum posts no Staff member has answered, students' submission comments, tomorrow's scheduled announcements and roster changes. Written by `canvas digest`; the `/digest` skill sorts it into what needs Brad, what the TA can take, and FYI.
_Avoid_: Daily summary, briefing, report (alone)

**Staff**:
The people enrolled as Teacher or TA in a Course. Their posts and comments are never Digest items, and their replies are what mark an Open Forum post answered.
_Avoid_: Instructors, admins

**Week ahead**:
The Monday report for the calendar week (Monday through Sunday, Eastern) across every active Course: what's due and which announcements post, the grading backlog, peer reviews students still owe, what's hidden from students but due, where the Courses of an Offering are out of step, last week's missing work, unanswered Open Forum posts and old unread messages, and Brad's To-dos.
_Avoid_: Weekly summary (Grading summary is something else), weekly digest

**Grading backlog**:
Submissions past their due date that still need a score from Staff, including quizzes with Hand-graded questions, plus scores given but not yet Released.
_Avoid_: Ungraded queue, to-grade list

**To-do**:
A dated reminder Brad sets for himself, optionally tied to a Course, kept as a Canvas planner note that students never see (e.g., "Place unassigned students in teams", Feb 8).
_Avoid_: Task, reminder, note

**Memory file**:
The Digest's small private record (`course-desk/digest-state.json` in Brad's personal Canvas files): when the last full run happened, each Course's student list, and the Open Forum posts Brad cleared. Never in a Course's Files.
_Avoid_: State file, cache

**Scheduled run**:
A Digest, Week ahead or Upload check preview started by the cloud schedule rather than by Brad. It saves the report and its triage to `course-desk/` and never writes to a Course on its own; any write (clearing an Open Forum post, applying the Upload check) waits for Brad to ask in a follow-up.
_Avoid_: Routine, cron job, automation
