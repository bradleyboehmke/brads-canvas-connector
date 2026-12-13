# Curved AUC question: design

Date: 2026-12-12. Status: approach (A) approved by Brad; design approved by Brad 2026-12-12.

## Intent

The BANA 4080 Final Project ends with a modeling competition (Part 3, Question 37, 30 points). Each student uploads `predictions.csv`: a churn probability for each of the 1,000 test customers. The score is the ROC AUC against hidden labels, curved within the section:

```
Score = min(30, max(15, 25 + 5 × (AUC − section average) / (section best − section average)))
```

Last spring this was graded with a one-off notebook and a handful of loose Markdown notes in the old `uc-bana-4080` planning folder. Brad wants it consolidated so a later Term is one guided run:

1. Read each student's upload, even an imperfect one, and get their churn probabilities out of it.
2. Compute the ROC AUC against the hidden labels.
3. Record the AUC in the student's Feedback file in Student data.
4. With every AUC recorded, run one command that curves each section and turns AUCs into points.
5. Give each student a comment: "Great job" near the top, one concrete insight in the middle, and an explanation of the likely cause for very low scores, taken from Part 3 of their notebook.

Success: Sunday 2026-12-13, both sections of the Fall 2026 quiz get Q37 Draft grades and comments in their Feedback files, uploaded later with Q15–36 and the fudge points in one `canvas upload`. Next Term, the same command and skill do it again with no notebook to rewrite.

## Goals

- A tested connector command that scores a predictions question: finds each student's upload, validates it, computes the AUC, and records the result in the Feedback file.
- A tested connector command that curves a Course's recorded AUCs into points and writes the scores.
- A skill branch that recovers predictions from imperfect files, has Brad confirm each recovery, runs both commands, and writes the comments.
- The Regork-specific rules (scoring table, labels location, comment guidance) in a Q37 section of the project's Grading guide in `ds-ai-field-guide`.

## Non-goals

- Uploading. Q37 rides in the existing quiz Feedback files and the existing `canvas upload`. Nothing in this work talks to Canvas except the download that already exists.
- Changing how Q15–36 or the Notebook check are graded.
- A live leaderboard, or showing students each other's scores.
- Running student notebooks. Part 3 is read from the saved file, as the Notebook check does.
- Moving last spring's files out of `uc-bana-4080` (see Follow-ups).

## Anti-goals

- A recovered file scored on a guess. Every recovery has evidence that the rows line up with the test set, and Brad sees it before it counts.
- A student's AUC, score, name or file anywhere in a repo, a commit, an issue or a PR (ADR 0001). The hidden labels are the instructor's, not Student data, and live gitignored in the field guide (ADR 0003).
- Overwriting work in the Feedback files: the Q15–36 sections, the Q38 sections, the fudge points, or a Q37 comment Brad has already edited.
- Students seeing anything before Brad says the final project grades are final.

## Constraints

- Student data stays under `$CANVAS_DATA_DIR`. `canvas download` replaces each student's `submissions/<student>/` folder, so anything the grading writes goes elsewhere in the assignment folder (`grading-work/`, the Feedback files, the Grading summary).
- Tests never contact Canvas. Both commands work on downloaded files, with a temporary Student data folder as in the `matches` and `notebooks` tests.
- Using Claude on student work goes through the same UC policy gate as the grade-assignment skill.
- The quiz's Feedback files already exist for both sections and already hold Q15–36, some Q38 sections and fudge points. The Q37 section is added to them.
- Canvas takes fractional question scores; the curve gives fractions.
- In the Fall 2026 quiz, position 37 is the `predictions.csv` upload, worth 30 points, and position 38 is the notebook upload (titled "Question 39" in Canvas, worth 0). The connector numbers questions by position, so uploads are `question-37-*` and `question-38-*`. (The field guide's `final_project_quiz_FINAL.md` shows an older 25-point version; Canvas is what counts.)
- Canvas held no Q37 score for any student when this was written.

## Approaches considered

- **A. Connector commands plus a Grading guide section and a skill branch (chosen).** The parts that set grades (validation, AUC, curve) are tested and reusable, and write the Feedback format the connector already reads. The judgment work (recovering odd files, comments) is in the skill. Regork-specific material sits with the project's Grading guide. Most to build now.
- **B. Scripts and a skill, all in the field guide.** Everything Regork in one folder, but the scripts would copy the Feedback file format and drift when it changes, and gitignored code has no history, backup or tests.
- **C. Skill only, Claude does the arithmetic each run.** Nothing to build, but the parallel essay graders already drifted; arithmetic that sets grades should be code.

Brad picked A.

## Scoring rules (decided by Brad)

| Submission | Status | Q37 points |
|---|---|---|
| A valid `predictions.csv` in the expected format | `valid` | curved score |
| A file the command can read once small differences are normalized (other column names, 0-based IDs, missing ID column) | `valid, format penalty` | curved score − 2 |
| Wrong file type or layout, predictions recovered and confirmed (for example, rows pasted into one spreadsheet cell, or a PDF table with a probability column) | `recovered` | curved score − 2 |
| Wrong file type, predictions can't be recovered (for example, a notebook that never prints them) | `unrecoverable` | 15 |
| No upload for the question | `missing` | 0 |

Calls made in the conversation and agreed by Brad:

- The format penalty is 2 points once, however many format problems one file has. (Last spring's notebook added 2 per problem.)
- A CSV whose only difference is its filename (`predictions (1).csv`, `predictions .csv`, the student's name in it) has no penalty: the penalty is for contents that had to be fixed. The command never looks at the filename beyond the `question-N-` prefix and the `.csv` extension.
- Nothing that has an AUC drops below 15 after the penalty.
- Recovered files count toward the section's average and best: their AUC is real model performance, and the penalty covers the format.
- Each section is curved separately, as the project write-up says. (Superseded on 2026-12-13 by ADR 0004: the Offering is curved together, with an AUC cutoff.)
- Comment tiers, adjusted after Brad sees the distribution: about 28 points and up, a short "Great job" with the AUC and where it placed; the middle, one concrete suggestion from their Part 3 code; under about 20, the likely cause from reading Part 3.

## Design

### 1. `canvas predictions <course> <assignment> --question N --labels PATH [--term]`

Scores one predictions question for every submission in a Course. Works on downloaded files only.

**Labels.** A CSV with one row per test customer in test-set order. The label column is `Status` with `Left` as the positive class by default (`--label-column`, `--positive`). Row *i* of the labels is the customer with `id` *i* (1-based). The command refuses a labels path inside a git working tree that isn't ignored there, so the labels can't be committed by accident.

**Which file.** The question's uploads are `submissions/<student>/question-N-*`. A recovery, written by the skill, is `grading-work/q<N>-recovered/<student>.csv` and wins over the upload. More than one upload for the question: the one Canvas gave last, as named by the download.

**Validation, in order.** A CSV that reads with pandas' defaults:
- exactly as many data rows as labels;
- an ID column and a prediction column, by name (`id`, `prediction`, any case), or two columns in that order under other names (penalty), or one column read as predictions in order (penalty), or a leftover pandas index column (`Unnamed: 0`) before them, which is dropped (penalty);
- IDs 1..n in order, or 0..n−1 (penalty), or another order that's a permutation of 1..n (reordered, no penalty);
- predictions numeric, no missing values, all in [0, 1].

A failure gives status `needs recovery` with the reason. A non-CSV upload gives `needs recovery` too. No upload gives `missing`. A recovery file is validated the same way and gets status `recovered`.

**AUC.** `sklearn.metrics.roc_auc_score`. Predictions that are all 0s and 1s still get an AUC, with the note `hard labels, not probabilities`. An AUC under 0.5 gets the note `below 0.5: probabilities may be for the wrong class`. The command never flips a file.

**What it writes.**
- In each Feedback file, a `## Question N: <name> (?/30)` section, placed after the last question section before any fudge points section, holding:
  ```
  ROC AUC: 0.8358
  Status: recovered
  Format penalty: 2
  Notes: pasted into one spreadsheet cell
  ### Comment to student
  ### Notes for Brad
  ```
  If Canvas already holds a score for the question when the section is first written, it gets `Existing score:` and `Use: existing` lines, as the quiz's other sections do, so the upload keeps Canvas's score until Brad changes it. When the section already exists, only the `ROC AUC`, `Status`, `Format penalty` and `Notes` lines are rewritten. The heading's score, the comment and the notes are left alone.
- `q<N>-predictions.md` in the assignment folder: one row per student, with status, AUC, penalty and reason, plus a `needs recovery` list.

`needs recovery` and `unrecoverable` students get the section too, with no AUC. `unrecoverable` is only ever set by the skill (step 2), as a line `Status: unrecoverable` in the Feedback file that the command keeps.

### 2. `canvas curve <course> <assignment> --question N [--term]`

Reads the Q*N* sections of a Course's Feedback files and writes each score into the heading.

- Refuses while any student is `needs recovery`, and lists them.
- Section average and best come from every student with an AUC (`valid`, `valid, format penalty`, `recovered`).
- Score = clip(25 + 5 × (AUC − average) / (best − average), 15, 30), minus the format penalty, then floored at 15. `unrecoverable` gets 15 and `missing` gets 0. If every AUC is equal, everyone with an AUC gets 25.
- Scores are rounded to 4 decimals, so close AUCs still separate. (Brad's call.) The defaults are this project's numbers; `--base 25 --spread 5 --floor 15 --top 30 --unrecoverable 15` change them for another competition. The format penalty comes from each file's `Format penalty` line.
- `--dry-run` prints the table without writing.
- Adds a "Question N (curved)" section to the Grading summary: average, best, the score distribution, and each penalty or special status.
- Re-running after a change rewrites the headings. That is safe: the curve depends only on recorded AUCs.

### 3. Grading guide section (field guide, gitignored)

A `## Q37: Modeling competition (30 points)` section in `courses/bana-4080/churn-project/grading-guide.md`:
- the scoring table and formula above;
- the labels path, `instructor/bana-4080/final-project/test_labels_hidden.csv`, and the two commands with their options;
- recovery notes: the shapes seen so far and how each was confirmed;
- comment guidance and common causes of a low AUC: hard labels uploaded, the wrong class's probability, rows out of order, training on noise features (RandomIDHash, InternalCodeFlag), predicting on the training set;
- the class AUCs for reference (last spring's best was about 0.84), with no names.

### 4. Skill branch: `skills/grade-assignment/predictions.md`

Linked from the quiz branch (`quiz.md` step 3 already tells the grader to delete a predictions question's section; that line now points here). Steps:

1. UC policy gate; confirm the Grading guide has the Q37 section and the labels are ignored (`git check-ignore`).
2. Download each Course (existing command), run `canvas predictions`.
3. For each `needs recovery` student: open the file and try to recover the probabilities. Write `grading-work/q37-recovered/<student>.csv` (`id,prediction`) only with evidence the rows are the test customers in order. For example, a feature column in the file matches `test_features.csv` row for row, or the IDs run 1..1,000. Write the evidence under Notes for Brad. If it can't be recovered, set `Status: unrecoverable` with the reason. Show Brad every recovery and every unrecoverable before going on.
4. Re-run `canvas predictions`; then `canvas curve --dry-run`, show Brad the table and the tier cut-offs, then `canvas curve`.
5. Comments, in Brad's voice (brads-voice): top tier from the numbers alone. Middle and low tiers come from reading the Part 3 section of the student's notebook (the question 38 upload): what they dropped, engineered, tried and tuned. For a low score, give the likely cause. A recovered or penalized file's comment says what the format problem was and that it cost 2 points. Subagents may draft in batches; you check every low-tier explanation against the notebook.
6. Grading summary: the curve section from the command, plus the recoveries, unrecoverables and low-tier causes.
7. Stop. Uploading waits for Brad's word that the final project grades are final. It goes with Q15–36 and the fudge points.

### 5. Field guide housekeeping

- The `grading-guide*` ignore rule that protects the Grading guide is an uncommitted edit on the field guide's classification-deck branch and isn't on `main`. Commit it to `main` in its own small change, so the guide and its Q37 section are ignored on every branch.
- `instructor/` is already ignored on `main` and already holds the labels and last spring's notebook. Nothing new to copy.

## Left to the builder

- Module layout (a `predictions.py` beside `notebooks.py` is the natural spot), the CLI wiring, and the report's exact wording.
- Whether to add `scikit-learn` and `pandas` as dependencies or compute the AUC directly. The rank-based AUC is a few lines and avoids two heavy dependencies; either way, tests pin it against known values, ties included.
- Glossary entries for the new terms (Predictions question, Recovery), in the glossary's format.
- README: a short entry under grading.

## Follow-ups (not this work)

- Last spring's submissions sit in `uc-bana-4080/planning/projects/final/grading/` inside that repo's working tree, ignored but against ADR 0001. Move them to `canvas-data/26SS/`.
- Once this is in use, retire the old planning folder's notebook and notes.
