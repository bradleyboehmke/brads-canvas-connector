---
name: grade-assignment
description: Grade one Canvas assignment in one guided session: download, Draft grades, Grading summary, Brad's review, upload, Release.
disable-model-invocation: true
argument-hint: <course> <assignment>
---

Grade one assignment in one Course (`bana4080-001`, never a whole Offering: for an Offering, run this once per section). Every step uses the `canvas` command; its `--help` documents each one. The vocabulary (Draft grade, Feedback file, Grading summary, Release, Student data) is the repo's `GLOSSARY.md`.

## UC policy

Using Claude on real student work depends on UC policy on AI tools and student data. Before reading any submission in a Course with students, say so to Brad and ask whether this Course is cleared. Go on only after he says yes in this session. A Sandbox has no students, so it needs no check.

## Ground rules

- **Student data stays in its folder.** Every file you write about students (Feedback files, the Grading summary, notes) goes in the assignment's folder under `$CANVAS_DATA_DIR`. Repos, memory, and anywhere else get only what identifies no student.
- **The Canvas rubric is the standard.** Course repo materials (answer keys, grading notes) help you judge, but points come from the rubric's criteria and ratings.
- **Brad's yes is per action.** `--yes` stands in for a typed confirmation, so run a command with it only right after Brad says yes in chat to that exact action. A yes to uploading never covers Release.

## Steps

1. **Find the assignment.** Run `canvas assignments <course>`; if the name matches more than one, ask which. Then run `canvas rubric <course> <assignment>`. Done when you know its id, points, whether it is a group assignment, and every criterion with its ratings (or that it has no rubric). Use the id from here on.

2. **Gather what the Course repo knows.** If the working directory is the Course repo (or one sits beside it, e.g. `uc-bana-4080`), look in its `instructor/` folder (answer keys, rubrics, grading notes, TA guides) and at the assignment's own file for anything about this assignment. Done when you have read what exists, or found that nothing does.

3. **Download.** Run `canvas download <course> <id>`; it prints the assignment folder. Read `submissions.md` there for who submitted, who was late and who is missing. Run it again later to pick up late submissions.

4. **Start the Feedback files.** Run `canvas feedback <course> <id>`: one blank Feedback file per student (one per group on a group assignment) in `feedback/`. It never replaces a file that exists, so rerunning is safe.

5. **Write the grading standard.** Start `grading-summary.md` in the assignment folder with a *Standard* section: for each criterion, what earns each rating and each partial-credit deduction with its points. Every deduction you give later appears here once, so equal work gets equal points. Done when each criterion has its full-credit bar and the deductions you expect.

6. **Draft every grade.** For each submission, read all of it (every file, notebook outputs, text entries, links, comments), then fill in its Feedback file as written by step 4:
   - each criterion's points, within its range, and a comment naming the specific evidence behind them;
   - the Overall Feedback, written to the student: what went well, what to fix, one next step;
   - `score:` equal to the sum of the criteria's points (with no rubric: the score and Overall Feedback only).

   Grade uncertain cases anyway, and log each in the summary's *Open decisions*. A new deduction goes into the *Standard* first, and back into any file already graded. With more than about ten submissions, hand batches to subagents, each given the rubric, the *Standard*, the Feedback file format and its submission folders, then check their files against the *Standard* yourself. Done when no Feedback file is blank.

7. **Finish the Grading summary.** Add: the score distribution (mean, and counts by band), each deduction with how many submissions got it, *Open decisions* (who, the question, your call and why), class-wide themes worth raising in class, and missing submissions. It is Brad's private file and is never uploaded.

8. **Check.** Run `canvas upload <course> <id> --dry-run`. It checks every Feedback file against the rubric and lists every problem; fix them and rerun until it shows the grades and "Dry run: nothing uploaded."

9. **Stop for Brad's review.** Give him the assignment folder's path, the score distribution, and every Open decision. Wait for him to read and edit the files. His edits are final: keep them as he wrote them. When he is done, run step 8 again.

10. **Upload Draft grades.** Ask: "Upload N Draft grades to <course>? Students see nothing until you Release them." On yes, run `canvas upload <course> <id> --yes`. If it reports a skipped Released grade, give Brad the command it names to run in his own terminal.

11. **Release.** Suggest a last look in SpeedGrader. Run `canvas release-grades <course> <id> --dry-run` for the count, then ask: "Release grades for <assignment> in <course>? N students will see their grade." On yes, run `canvas release-grades <course> <id> --yes`. On anything else, stop: the grades stay Drafts, and Brad can Release them later with `canvas release-grades <course> <id>`.
