# Grading a quiz's Predictions question

A Predictions question is a quiz file-upload question where each student uploads a CSV of predicted probabilities for a hidden test set. It is scored by the ROC AUC of those predictions against hidden labels, then curved with a published formula. It is not graded against a rubric. The quiz branch ([quiz.md](quiz.md)) sends you here for it. Score and recover each Course on its own, then curve the whole Offering at once: one average and best for every section, and a cutoff above which an AUC scores at least 25 ([ADR 0004](../../docs/adr/0004-predictions-curve-across-the-offering-with-a-cutoff.md)).

The ground rules of the skill still apply. The question's scores and comments are ordinary sections of the quiz's Feedback files, so they go up with the quiz's other questions and its Fudge points in one `canvas upload`, when Brad says so.

## Where things live

- **The project's Grading guide** in the Course repo has a section for this question: the scoring table and formula, the AUC cutoff, where the hidden labels live, recovery notes from earlier Terms, common causes of a low AUC, and comment guidance. Read it there. Never copy it, or the labels, into this repo, into memory or into Student data.
- **The hidden labels** are the instructor's, not Student data. They stay in the Course repo, in a folder it ignores.
- **Every result** goes in the assignment folder under `$CANVAS_DATA_DIR`: the Feedback files, `q<N>-predictions.md`, recovered files in `grading-work/q<N>-recovered/`, and the Grading summary.

## Steps

Below, `<N>` is the question's number as `canvas feedback` numbers it (its position in the quiz), and `<labels>` is the hidden labels' path.

1. **Pass the UC policy gate, then confirm the guide and the labels.** Ask Brad where the Grading guide is, and read its section for this question. Check that the Course repo ignores both the guide and the labels (`git check-ignore <path>` prints each). If either isn't ignored, or the guide has no section for the question, stop and tell Brad. Done when you have read the section and both paths are ignored.

2. **Download and score.** Run `canvas download <course> <id>`, and `canvas feedback <course> <id>` if the Feedback files don't exist yet: it keeps the ones that do. Then run `canvas predictions <course> <id> --question <N> --labels <labels>`. It records each student's ROC AUC, status (`valid`, `recovered`, `needs recovery`, `unrecoverable` or `missing`), Format penalty and notes in the question's section of their Feedback file, and writes `q<N>-predictions.md` in the assignment folder. Read that report. Done when you know who needs Recovery and why.

3. **Recover what you can, with evidence.** For each student who needs Recovery, open their file and try to get their predictions out of it: a spreadsheet with every row in one cell, a PDF of the predictions table, a notebook that prints them. Write `grading-work/q<N>-recovered/<student folder>.csv` with `id,prediction` columns, but only with evidence that the rows are the test customers in test-set order. For example, a feature column in the file matches the test features row for row, or the IDs run 1 to the number of test customers. Put the evidence under `### Notes for Brad`. A student with two CSVs needs Brad to pick one; copy the one he picks into the recovered folder. If the predictions can't be recovered (for example, a notebook that never prints them), change the section's line to `Status: unrecoverable` and give the reason under `### Notes for Brad`. Show Brad every recovery and every unrecoverable before going on. Done when he has confirmed each one.

4. **Score again, then curve the Offering.** Run `canvas predictions <course> <id> --question <N> --labels <labels>` again for each Course: recovered files now score, with the Format penalty, and `Status: unrecoverable` lines stay. Then run `canvas curve <offering> "<quiz name>" --question <N> --labels <labels> --cutoff <cutoff> --dry-run`, with the cutoff from the Grading guide (add `--no-penalty` if the Grading guide waives the Format penalty), for example `canvas curve bana4080 "Final Project Quiz" --question 37 --labels <labels> --cutoff 0.8 --dry-run`. Name the quiz, not an id: each Course's copy has its own id. It refuses, writing nothing anywhere, while anyone in any Course still needs Recovery. Show Brad its table: the average and best AUC, and each score. Propose comment tiers from the distribution (about 28 points and up, the middle, the lowest scores) and let him adjust them. On his yes, run the same command without `--dry-run`. It writes each score into the section's heading and the curve into each Course's Grading summary. Done when every section's heading has a score.

5. **Write the comments.** Under `### Comment to student`, in Brad's voice (the brads-voice skill):
   - **Top tier:** a short "Great job", with the AUC and where it placed. The numbers alone are enough.
   - **Middle tier:** one concrete suggestion from the Part 3 section of the student's notebook (their notebook upload in the same folder): what they dropped, engineered, tried and tuned. Read it; never run it.
   - **Low tier:** the likely cause of the low AUC, from reading Part 3. The Grading guide lists the common ones, such as uploading hard labels, the wrong class's probability, rows out of order, or predicting on the training set.
   - **A Format penalty:** say what the format problem was and that it cost 2 points. The section's `Notes:` line names it.

   Subagents may draft comments in batches. Check every low-tier cause against the notebook yourself. Done when every section has a comment.

6. **Finish the Grading summary.** Under the curve section the command wrote, add the recoveries and their evidence, the unrecoverables, and the low-tier causes. Done when each is there.

7. **Stop.** Nothing is uploaded here. Tell Brad the assignment folder's path, the average and best AUC, and the counts by status. The upload waits for his word that the grades are final, and then goes with the rest of the quiz through step 8 of the skill.

## A file that arrives after the upload

A late file must not move grades students have already seen. Run `canvas predictions` as in step 4 so the new file is scored. Then run `canvas curve` for the student's Course with the `--average`, `--best`, `--cutoff` and any `--no-penalty` the Grading summary gives under "To freeze this curve", for example `canvas curve <course> <id> --question <N> --labels <labels> --average <average> --best <best> --cutoff <cutoff> --dry-run`, and check that only the new student's score changed before running it without `--dry-run`.
