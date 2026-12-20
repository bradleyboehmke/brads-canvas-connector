---
name: upload-check
description: Brad's Upload check after a homework due date. Runs `canvas upload-check` as a preview, shows Brad every score and every wrong-file comment, and writes them to Canvas only when he says yes.
disable-model-invocation: true
argument-hint: "[--course NAME] [--quiz QUIZ] [--term TERM]"
---

Score the notebook upload questions on the homework quizzes that are past due. The vocabulary (Upload check, Fix window, Offering, Notebook check, Student data) is in the repo's `GLOSSARY.md`. The Upload check only checks that a notebook's Part B homework questions (the 📝 challenges) are filled in; whether the code is right is the Notebook check (`/check-notebooks`).

## Ground rules

- **Preview first, always.** The first run has no `--apply`. Canvas gets nothing until Brad has seen the whole plan and said yes.
- **Student data stays in its folder.** The report goes to `course-desk/upload-check/` in Brad's own Canvas files, with a copy in `$CANVAS_DATA_DIR/upload-check/` when that's set (ADR 0005). Repos, issues and memory get nothing that identifies a student.
- **Students see what `--apply` writes.** The scores and comments go straight to each student's quiz submission: students see a comment at once, and the score whenever the quiz's grades are posted (at once unless the quiz is set to post grades manually). That is why Brad sees every score and comment first.
- **Held cases are Brad's call.** A notebook with an unfinished Part B, or a group of identical notebooks, gets no score from this routine. Brad settles each one in SpeedGrader; don't score them for him.
- **The comment text is approved.** Don't reword the wrong-file comments or the "Got it, thanks!" reply. If Brad edits the wording, that is a code change to the planner, not a one-off edit.

## Steps

1. **Preview.** Run `canvas upload-check --json` with any arguments Brad passed, and read the JSON. `outcomes` has one entry per student and question: `kind` (point, zero_with_comment, zero_no_file, held_part_b, held_identical, fix_accepted, fix_late, fix_bad, awaiting_fix), `score` (null means no score is written), `detail` and `comment`. `markdown` is the report, `report` its path in Brad's Canvas files, and `not_checked` any Course Canvas couldn't read. When `partial` is true (`--course`, `--quiz` or `--term`), say so. Done when you have the JSON.

2. **Show Brad the plan.** For each quiz, give the counts by outcome, then list by name everyone held (with the reason), every late or still-wrong fix, and every Course not checked. Then show the full text of every comment that will be added, exactly as written. Say how many scores and comments `--apply` would write. Done when Brad has seen every comment.

3. **Apply on his yes.** Only after Brad approves, run the same command with `--apply` added (and without `--json` if you want the printed summary). It writes the scores and comments, saves the report marked Applied, and adds an entry to each changed Course's change log under `$CANVAS_DATA_DIR`. A change to one section of an Offering is checked in the other section in the same run, since both are active. Done when the command has printed the report path.

4. **Check what was written.** Read the printed summary: any "Write failed" line goes to Brad with the student and quiz. Confirm the counts match the preview. If no change log was written because `CANVAS_DATA_DIR` isn't set, tell Brad.

5. **Stop.** Held cases, late fixes and fixes that are still the wrong file stay listed in each later report until Brad scores them. Run `/upload-check` again after a few days to pick up replies inside the Fix window and late quiz submissions.
