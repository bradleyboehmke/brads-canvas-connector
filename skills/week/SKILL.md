---
name: week
description: Brad's Monday Week ahead. Runs `canvas week`, then writes a triage of the week across every active Course: the top priorities, what the TA can take, and draft weekly overview announcements for any announcement gaps. Posts nothing and changes nothing in Canvas.
disable-model-invocation: true
argument-hint: "[--week DATE] [--course NAME] [--term TERM]"
---

Turn the Week ahead into a short plan Brad can work from on Monday. The vocabulary (Week ahead, Offering, Grading backlog, To-do, Released, Student data) is in the repo's `GLOSSARY.md`. Nothing is Released, sent to students or changed in a Course.

## Ground rules

- **Student data stays in its folder.** The report and the triage live in `course-desk/week/` in Brad's own Canvas files, with copies in `$CANVAS_DATA_DIR/week/` when that's set (ADR 0005). Repos and memory get only what identifies no student.
- **Nothing reaches students.** Draft announcements stay in the triage file. Posting one is a separate request: run `canvas announce <course> <file> --dry-run` and show Brad the full text first. A change to one section of an Offering goes to the other section too.
- **Fixes are Brad's call.** The report points out hidden items, out-of-step dates and gaps. Don't Release items, move dates or send announcements to fix them.

## Steps

1. **Run the Week ahead.** Run `canvas week --json` with any arguments Brad passed, and read the JSON. `markdown` is the whole report, `sections` has its lines by section and Offering, `gaps` lists each Course and week with no announcement posting, `report` is the path in Brad's Canvas files and `local` the local copy (null without `CANVAS_DATA_DIR`). When `partial` is true (`--week`, `--course` or `--term`), say so. Done when you have the JSON.

2. **Pick the top priorities**, at most five, most urgent first. Usually that means anything in "Needs a fix" that students will hit this week (a hidden item due in the next few days, a gap this week), then backlog items more than a week past due, then To-dos dated this week or overdue, then "Still open" posts marked overdue. Give each one line: what it is, the Course or Offering, and the next step. Done when the list is written.

3. **Sort what the TA can take.** Grading backlog items with a rubric or an answer key, nudging students who owe peer reviews, and Open Forum content questions go to the TA. Anything about grades, extensions, missing work patterns (students missing two or more), accommodations or out-of-step dates stays with Brad. Done when every backlog, peer review and "Still open" line is in one of the two lists.

4. **Draft announcements for gaps.** For each entry in `gaps`, draft a weekly overview for that Course and week in Brad's voice (the brads-voice skill), titled like "Week 3: Decision trees", using what's due that week from the report. When both sections of an Offering have the same gap, write one draft for both. Write `[Brad: ...]` for anything only he knows, such as the week's topic, if the report doesn't show it. Done when every gap has a draft.

5. **Write the triage** as the report's file name with `-triage` before `.md` (e.g. `2027-01-11-triage.md`): top priorities, then "Brad", then "The TA can take it", then the draft announcements. Write it beside `local` when there is one, otherwise in a scratch folder, and save it with `canvas desk save <file> --kind week`. Show Brad the top priorities and the Canvas path. Done when `canvas desk save` has printed the path.

6. **Stop.** The only writes are the report and the triage, in Brad's own files. To-dos are marked done only when Brad asks (`canvas todo done <id>`).
