---
name: check-notebooks
description: Run the Notebook check on one assignment's uploaded Jupyter notebooks: who uploaded none, which are clearly missing content the prompt requires, with evidence and a proposed deduction for Brad to decide.
disable-model-invocation: true
argument-hint: <course> <assignment>
---

Check the notebooks students uploaded for one assignment in one Course, named with its section (`bana4080-001`); for an Offering, run the whole skill once per section. Notebooks are read, never run. The output is a review Brad reads; nothing is uploaded and no grade changes. The vocabulary (Notebook check, Student data, Grading summary) is the repo's `GLOSSARY.md`.

## UC policy

Using Claude on real student work depends on UC policy on AI tools and student data. Before step 2, in a Course with students, say this to Brad and ask whether this Course is cleared, and go on only after he says yes in this session.

## Ground rules

- **Student data stays in its folder.** The report, the review, and anything a subagent writes go in the assignment's folder under `$CANVAS_DATA_DIR` (scratch under its `grading-work/notebooks/`). Repos and memory get only what identifies no student.
- **Notebooks are never run.** Read the run state from the saved file (error outputs, cells never run, execution order, variables whose defining cell was deleted), and report it as a minor issue.
- **Missing content costs points; how it was run doesn't.** Students work in parts and often don't rerun from the top before submitting, so cells never run, stale error outputs, and a notebook that would stop on a fresh run are never a deduction. A deduction needs something missing: a whole Part, the code behind a block of quiz answers, or essentially all written explanation.
- **Only clear failures.** A filename with Canvas's "(1)" or Colab's "Copy_of_", a few typos, one missing markdown cell, or a few unanswered essay questions is not a failure. Question labels count in any form a reader can follow (headings, bold text, code comments, prints). If the list would make Brad re-review the class, the bar is too low.
- **Brad decides every deduction.** Proposals are starting points; record his decision beside each one.

## Steps

1. **Find the assignment.** Run `canvas assignments <course>` and use the id from here on. Done when you know the assignment and, for a quiz, which question is the notebook upload.

2. **Pass the UC policy gate, then download** if the assignment folder has no `submissions/` yet: `canvas download <course> <id>`. Nothing under `submissions/` is read before Brad clears the Course. Done when `submissions.md` exists.

3. **Write the checklist.** Read the upload prompt (the question's text in any student's `quiz-answers.md`, or the assignment description) and write each requirement as a checklist at the top of `notebook-review.md` in the assignment folder, followed by the proposed deduction bar:
   - 0: meets the bar, or minor issues only;
   - 3: one piece of content clearly missing (e.g. no Part 3, no code behind a block of answers, or no markdown explanations at all);
   - 5: several pieces missing (e.g. most of a Part's answers and the code behind them);
   - 10: no notebook, or a notebook that is essentially empty or unusable. A non-notebook export (HTML, PDF) of a tidy notebook is Brad's call, not automatically 10.

   Done when every requirement in the prompt is on the checklist.

4. **Run the check.** Run `canvas notebooks <course> <id> --questions <first>-<last>` when the prompt asks for numbered questions (the range of questions the notebook should cover), otherwise without `--questions`. Read `notebooks.md`: who did not submit, who uploaded no file, who uploaded something that isn't a notebook, and each notebook's facts and flags. Use `canvas notebooks <course> <id> --json` when you need the facts in a script. Done when you know the flagged students and the flag counts. If most of the class is flagged, tell Brad before reading on: the thresholds may need changing.

5. **Read what needs judgment.** For every flagged notebook, plus 5 unflagged ones chosen at random as a check on the flags: render its cells as plain text into `grading-work/notebooks/<folder>.txt` (markdown as written, code with its execution count, outputs shortened, errors in full) and read that. With more than about ten to read, hand batches to subagents with the checklist, the bar and this step. For each notebook judge the requirements code can't: section headers for each part, markdown explanations, overall organization, whether the code produces the answers. Give a verdict, **meets the bar**, **minor issues** or **content missing**, with the evidence (cell numbers, headings, error names). Put the ground rules in each subagent's brief word for word. When subagents judged batches, read all their verdicts side by side and settle any pair that treats the same problem differently, so equal notebooks get equal deductions. Done when every flagged and sampled notebook has a verdict and the batches agree.

6. **Write the review.** In `notebook-review.md`, after the checklist:
   - **No notebook:** did not submit, no file uploaded, and not a notebook file (with the file names), each with a proposed deduction;
   - **Content missing:** each student with what's missing, the evidence, and a proposed deduction from the bar;
   - **Minor issues:** each student and the issue, no deduction;
   - **The sample:** what the unflagged notebooks showed, and whether the flags missed anything.

   Done when every flagged student appears in one list.

7. **Stop for Brad.** Give him the path to `notebook-review.md`, the counts per list, and the proposed deductions. Record each decision he makes beside the student. Nothing is uploaded: applying a deduction to a grade is a separate step he asks for. On a quiz, it goes in the student's quiz Feedback file as a `## Fudge points: -N` section, with the comment in a `(0/0)` section for the notebook question, and goes up with `canvas upload`. Done when every proposal has his decision, or he says to leave the rest for later.

8. **Draft the comments.** For each deduction Brad agreed to, add a comment to the student under *Comments to students* in `notebook-review.md`, in his voice (the brads-voice skill): what's missing from the notebook, naming the questions or Part; that the upload prompt asked for it; and the points coming off. Nothing is posted until he reviews them. Done when every agreed deduction has a comment.
