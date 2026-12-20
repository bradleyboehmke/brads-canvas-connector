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

5. **Write the triage** as the report's file name with `-triage` before `.md` (e.g. `2027-01-11-triage.md`): top priorities, then "Brad", then "The TA can take it", then the draft announcements, then a **Follow-ups** list of ready-made requests, one per line (such as "post the Week 3 draft to bana4080-001 and bana4080-002" or `canvas todo done 6812`). Write it beside `local` when there is one, otherwise in a scratch folder, and save it with `canvas desk save <file> --kind week`. Show Brad the top priorities and the Canvas path. Done when `canvas desk save` has printed the path.

6. **Stop.** The only writes are the report and the triage, in Brad's own files. To-dos are marked done only when Brad asks (`canvas todo done <id>`).

## Scheduled run

A Scheduled run is this Week ahead started by the cloud schedule rather than by Brad (`GLOSSARY.md`). Its cloud prompt is `/week Scheduled run`: the words "Scheduled run" mark it as one and are not arguments for `canvas week`.

- **No one is there to answer.** Follow every step through to saving. Where a step would ask Brad, write the question at the top of the triage instead.
- **Run `canvas` as `uv run canvas`** when `canvas` isn't installed in the cloud environment.
- **End with the file, not a summary.** Your last message is the triage as saved, then the full report (`markdown` from the JSON), word for word, so the session says exactly what the files in Canvas say.
- **Keep a notification short.** If you send one, give counts only (or "failed" and the command), with no student names: it can show on a lock screen.
- **Save and stop.** Save the report and the triage with `canvas desk save` (step 5), then stop. Never post an announcement, Release an item, move a date, mark a To-do done, push to the repo or open a branch.
- **Always save something.** With nothing to flag, the triage says "Nothing to flag" so a missing report means the run didn't happen.
- **On failure**, save a note named like `2027-01-11-0500-failed.md` (Eastern date and time) with `canvas desk save <file> --kind week`, saying which command failed and its error. When Canvas itself can't be reached or rejects the sign-in, the note can't be saved; the run history is the record.

## Following up

When Brad follows up on a Scheduled run, in its cloud session or locally ("post the Week 3 draft"), treat each write as a new request: check Canvas again for what changed since the saved report (an announcement already posted, an item now Released), tell him, show the `--dry-run` preview, and write only on his yes.
